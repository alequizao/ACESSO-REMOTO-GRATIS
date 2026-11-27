"""Descoberta dos PCs do grupo: broadcast UDP na rede local + encontro na VPS."""
import asyncio
import json
import logging
import socket
import time
import urllib.request

log = logging.getLogger("mouse.descoberta")
EXPIRA_VPS = 40.0  # o encontro é consultado a cada 15 s; validade maior para não piscar


def ips_locais() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # IP da rota padrão (não envia nada)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))[:6]


def ordenar_ips(lan, reportados, meus=()):
    """IP local antes do da VPS: primeiro os vistos por broadcast, depois os reportados que
    estão na mesma sub-rede /24 que eu, depois o resto (sem repetir)."""
    minhas = {ip.rsplit(".", 1)[0] for ip in meus}
    vistos, saida = set(), []
    perto = [ip for ip in reportados if ip.rsplit(".", 1)[0] in minhas]
    for ip in [*lan, *perto, *reportados]:
        if ip not in vistos:
            vistos.add(ip)
            saida.append(ip)
    return saida


def _postar(url: str, corpo: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(corpo).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "AlequizaoMouse"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


class _Protocolo(asyncio.DatagramProtocol):
    def __init__(self, dono):
        self.dono = dono

    def datagram_received(self, data, addr):
        self.dono._recebido(data, addr[0])


class Descoberta:
    def __init__(self, id_grupo, meu_id, nome, porta_tcp, url_encontro=None, porta_udp=47930, *,
                 destinos=None, intervalo=2.0, intervalo_vps=15.0, expira=10.0):
        self.id_grupo, self.meu_id, self.nome, self.porta_tcp = id_grupo, meu_id, nome, porta_tcp
        self.url_encontro, self.porta_udp = url_encontro, porta_udp
        self.destinos = destinos  # None = 255.255.255.255 + broadcast /24 de cada interface
        self.intervalo, self.intervalo_vps, self.expira = intervalo, intervalo_vps, expira
        self.ao_achar = None  # callback(id, info) quando um PC novo aparece
        self._pares: dict[str, dict] = {}
        self._transp = None
        self._tarefas: list[asyncio.Task] = []
        self._ev_udp, self._ev_vps = asyncio.Event(), asyncio.Event()

    async def iniciar(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind(("", self.porta_udp))
        loop = asyncio.get_running_loop()
        self._transp, _ = await loop.create_datagram_endpoint(lambda: _Protocolo(self), sock=s)
        self._tarefas = [asyncio.create_task(self._laco_udp())]
        if self.url_encontro:
            self._tarefas.append(asyncio.create_task(self._laco_vps()))

    def parar(self):
        for t in self._tarefas:
            t.cancel()
        self._tarefas = []
        if self._transp:
            self._transp.close()
            self._transp = None

    def _meus_ips(self):
        agora = time.monotonic()
        if agora - getattr(self, "_meus_ts", -99) > 30:
            try:
                self._meus = ips_locais()
            except Exception:
                self._meus = []
            self._meus_ts = agora
        return self._meus

    def pares(self) -> dict:
        agora = time.time()
        for id in [i for i, p in self._pares.items() if p["_ate"] < agora]:
            del self._pares[id]
        return {i: {k: v for k, v in p.items() if not k.startswith("_")} for i, p in self._pares.items()}

    def _anotar(self, id, nome, ips, porta, validade, lan=False):
        if id == self.meu_id or not isinstance(id, str):
            return
        agora = time.time()
        novo = id not in self.pares()
        p = self._pares.setdefault(id, {"ips": [], "_lan": [], "_vps": []})
        ips = [ip for ip in ips if isinstance(ip, str)][:8]
        if lan:  # visto por broadcast na rede local: é o caminho mais curto
            p["_lan"] = ips + [ip for ip in p["_lan"] if ip not in ips][:3]
        else:
            p["_vps"] = ips
        p.update(nome=str(nome)[:40], porta=int(porta), visto=agora,
                 ips=ordenar_ips(p["_lan"], p["_vps"], self._meus_ips()),
                 _ate=max(p.get("_ate", 0), agora + validade))
        if novo and self.ao_achar:
            self.ao_achar(id, self.pares()[id])

    def _recebido(self, data, ip):
        try:
            m = json.loads(data)
            if m.get("t") != "mouse" or m.get("g") != self.id_grupo:
                return
            self._anotar(m["id"], m["nome"], [ip], m["porta"], self.expira, lan=True)
        except (ValueError, KeyError, TypeError, AttributeError):
            pass

    def _alvos(self):
        if self.destinos is not None:
            return self.destinos
        return ["255.255.255.255"] + [ip.rsplit(".", 1)[0] + ".255" for ip in ips_locais()]

    async def _laco_udp(self):
        pacote = json.dumps({"t": "mouse", "g": self.id_grupo, "id": self.meu_id,
                             "nome": self.nome, "porta": self.porta_tcp}).encode()
        while True:
            for destino in self._alvos():
                try:
                    self._transp.sendto(pacote, (destino, self.porta_udp))
                except OSError as e:
                    log.debug("broadcast %s falhou: %s", destino, e)
            await self._dormir(self._ev_udp, self.intervalo)

    async def _laco_vps(self):
        while True:
            corpo = {"grupo": self.id_grupo, "id": self.meu_id, "nome": self.nome,
                     "ips": ips_locais(), "porta": self.porta_tcp}
            try:
                r = await asyncio.to_thread(_postar, self.url_encontro, corpo)
                for p in r.get("pares", []):
                    self._anotar(p["id"], p["nome"], p.get("ips", []), p["porta"], EXPIRA_VPS)
            except Exception as e:  # rede fora, resposta ruim: só registra
                log.info("encontro na VPS falhou: %s", e)
            await self._dormir(self._ev_vps, self.intervalo_vps)

    @staticmethod
    async def _dormir(ev, segundos):
        try:
            await asyncio.wait_for(ev.wait(), segundos)
        except asyncio.TimeoutError:
            pass
        ev.clear()

    def agora(self):
        """Volta da suspensão / troca de rede: anuncia e consulta a VPS já, sem esperar o intervalo."""
        self._meus_ts = -99
        self._ev_udp.set()
        self._ev_vps.set()
