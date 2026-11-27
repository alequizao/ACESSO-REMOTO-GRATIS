"""Conexões TCP diretas PC<->PC: handshake com o código, quadros cifrados e batimento."""
import asyncio
import logging
import os
import socket
import time

import ponte as pt
import protocolo as p
from cripto import Invalido, Sessao

log = logging.getLogger("mouse.rede")
ESPERA_DUPLICADA = 2.0  # dá tempo do outro lado trocar para a conexão que fica


ERROS_APERTO = (Invalido, ValueError, KeyError, TypeError, OSError, asyncio.TimeoutError,
                asyncio.IncompleteReadError)


KEEPALIVE_S = 5  # TCP keepalive: sonda a conexão parada a cada 5 s (além do batimento)


def sem_atraso(w):
    """TCP_NODELAY (cada movimento sai na hora, sem o Nagle segurar) + TCP keepalive."""
    sock = w.get_extra_info("socket")
    if sock is None:
        return
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "SIO_KEEPALIVE_VALS"):  # Windows
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, KEEPALIVE_S * 1000, 1000))
        else:
            for nome, v in (("TCP_KEEPIDLE", KEEPALIVE_S), ("TCP_KEEPINTVL", 1), ("TCP_KEEPCNT", 5)):
                if hasattr(socket, nome):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, nome), v)
    except (OSError, AttributeError, ValueError):
        pass


async def apertar(r, w, chave, id_grupo, meu_id, nome, versao, tela, iniciei, extra=None):
    """Handshake com o código do grupo (o mesmo nas portas 47931 e 47933).

    Troca {"t":"oi"} em claro (grupo + nonce), cria a Sessao e troca {"t":"ola"} cifrado.
    Devolve (sessao, ola_dele); levanta um dos ERROS_APERTO se o outro lado não for do grupo.
    """
    sem_atraso(w)
    nonce = os.urandom(16)
    p.escrever_quadro(w, p.codificar({"t": "oi", "grupo": id_grupo, "nonce": nonce.hex()}))
    await w.drain()
    oi = p.decodificar(await asyncio.wait_for(p.ler_quadro(r), 3))
    if oi["t"] != "oi" or oi.get("grupo") != id_grupo:
        raise Invalido("grupo diferente")
    nonce_dele = bytes.fromhex(oi["nonce"])
    if len(nonce_dele) != 16:
        raise Invalido("nonce inválido")
    sessao = Sessao(chave, nonce, nonce_dele, iniciei)
    ola = {"t": "ola", "id": meu_id, "nome": nome, "versao": versao, "tela": tela, **(extra or {})}
    p.escrever_quadro(w, sessao.cifrar(p.codificar(ola)))
    await w.drain()
    ola_dele = p.decodificar(sessao.decifrar(await asyncio.wait_for(p.ler_quadro(r), 3)))
    if ola_dele["t"] != "ola" or not isinstance(ola_dele.get("id"), str) or ola_dele["id"] == meu_id:
        raise Invalido("apresentação inválida")
    return sessao, ola_dele


class _Conexao:
    def __init__(self, reader, writer, sessao, ola, iniciador, via="direto"):
        self.reader, self.writer, self.sessao = reader, writer, sessao
        self.id, self.nome, self.tela = ola["id"], str(ola.get("nome", ""))[:40], ola.get("tela")
        self.ola, self.iniciador = ola, iniciador  # iniciador = id de quem discou
        self.ultimo = time.monotonic()
        self.latencia_ms = None
        self.mudo = False
        self.tarefa = None
        self.via = via  # "direto" (rede local/IP) ou "ponte" (pela VPS)
        self.ip = (writer.get_extra_info("peername") or (None,))[0] if via == "direto" else None


class Rede:
    def __init__(self, chave, id_grupo, meu_id, nome, tela, porta=47931, *, host="0.0.0.0",
                 versao="1.0.0", intervalo=1.0, limite=10.0, limite_mudo=3.0, ponte=None):
        self.chave, self.id_grupo, self.meu_id, self.nome = chave, id_grupo, meu_id, nome
        self.tela, self.porta, self.host, self.versao = list(tela), porta, host, versao
        # limite: sem nada do outro lado por tanto tempo = conexão morta (fecha e reconecta);
        # limite_mudo: aviso antecipado (ao_mudo) para o mouse voltar para casa em ≤3 s
        self.intervalo, self.limite, self.limite_mudo = intervalo, limite, limite_mudo
        self.ao_mudo = None     # (id) — sem batimento há limite_mudo s (a conexão continua)
        self.ao_receber = None  # (id, msg)
        self.ao_entrar = None   # (id, ola)
        self.ao_sair = None     # (id)
        self._conns: dict[str, _Conexao] = {}
        self._servidor = None
        self._tarefas: set[asyncio.Task] = set()
        self.ponte = ponte      # (host, porta) da ponte na VPS: plano B quando a conexão direta não dá
        self._ouvinte = None

    # ---------- ciclo de vida ----------
    async def iniciar(self):
        self._servidor = await asyncio.start_server(self._aceitar, self.host, self.porta)
        self._criar(self._laco_batimento())
        if self.ponte:
            self._ouvinte = pt.Ouvinte(self.id_grupo, self.meu_id, "rede",
                                       lambda r, w: self._aperto(r, w, iniciei=False, via="ponte"), self.ponte)
            self._ouvinte.iniciar()

    async def parar(self):
        if self._servidor:
            self._servidor.close()
        if self._ouvinte:
            self._ouvinte.parar()
            self._ouvinte = None
        for c in list(self._conns.values()):
            self._fechar(c, avisar=False)
        for t in list(self._tarefas):
            t.cancel()
        self._tarefas.clear()

    def _criar(self, coro):
        t = asyncio.create_task(coro)
        self._tarefas.add(t)
        t.add_done_callback(self._tarefas.discard)
        return t

    # ---------- API ----------
    async def conectar(self, id, ips, porta) -> bool:
        if id in self._conns:
            return True
        for ip in ips:
            try:
                r, w = await asyncio.wait_for(asyncio.open_connection(ip, porta), 1.5)
            except (OSError, asyncio.TimeoutError):
                continue
            conn = await self._aperto(r, w, iniciei=True)
            if conn:
                return True
        if self.ponte and id not in self._conns:  # outra rede / outro lugar do mundo: pela ponte na VPS
            rw = await pt.discar(self.id_grupo, id, "rede", self.ponte)
            if rw and await self._aperto(*rw, iniciei=True, via="ponte"):
                return True
        return id in self._conns

    def enviar(self, id, msg) -> bool:
        c = self._conns.get(id)
        if c is None or c.writer.is_closing():
            return False
        if not self._direto(c, msg):
            self._fechar(c)
            return False
        return True

    def conectados(self) -> dict:
        return {i: {"nome": c.nome, "tela": c.tela, "latencia_ms": c.latencia_ms, "ip": c.ip, "via": c.via,
                    "versao": str((c.ola or {}).get("versao") or "")}
                for i, c in self._conns.items()}

    # ---------- handshake ----------
    async def _aceitar(self, r, w):
        await self._aperto(r, w, iniciei=False)

    async def _aperto(self, r, w, iniciei: bool, via="direto"):
        try:
            sessao, ola_dele = await apertar(r, w, self.chave, self.id_grupo, self.meu_id, self.nome,
                                             self.versao, self.tela, iniciei)
        except ERROS_APERTO as e:
            log.info("conexão recusada (%s): %s", w.get_extra_info("peername"), e)
            w.close()
            return None
        conn = _Conexao(r, w, sessao, ola_dele, self.meu_id if iniciei else ola_dele["id"], via)
        conn.tarefa = self._criar(self._ler(conn))
        self._registrar(conn)
        return conn

    def _registrar(self, conn):
        velho = self._conns.get(conn.id)
        if velho is None:
            self._conns[conn.id] = conn
            log.info("conectado a %s (%s, %s)", conn.nome, conn.id, conn.via)
            if self.ao_entrar:
                self.ao_entrar(conn.id, conn.ola)
            return
        # duas conexões com o mesmo PC: fica a iniciada pelo id menor (os dois lados decidem igual)
        menor = min(self.meu_id, conn.id)
        if conn.iniciador == menor or velho.iniciador != menor:
            self._conns[conn.id], sobra = conn, velho
        else:
            sobra = conn
        asyncio.get_running_loop().call_later(ESPERA_DUPLICADA, self._fechar, sobra, False)

    # ---------- leitura e batimento ----------
    async def _ler(self, c):
        try:
            while True:
                msg = p.decodificar(c.sessao.decifrar(await p.ler_quadro(c.reader)))
                c.ultimo = time.monotonic()
                c.mudo = False
                if msg["t"] == "bate":
                    if "ts" in msg:  # responde o eco na mesma conexão
                        self._direto(c, {"t": "bate", "eco": msg["ts"]})
                    elif isinstance(msg.get("eco"), (int, float)):
                        c.latencia_ms = round((time.monotonic() - msg["eco"]) * 1000, 1)
                elif msg["t"] != "ola" and self.ao_receber:
                    self.ao_receber(c.id, msg)
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, OSError, Invalido, ValueError) as e:
            log.info("conexão com %s caiu: %s", c.nome, e)
        except Exception:
            log.exception("erro tratando mensagem de %s", c.nome)
        self._fechar(c)

    def _direto(self, c, msg) -> bool:
        try:
            p.escrever_quadro(c.writer, c.sessao.cifrar(p.codificar(msg)))
            return True
        except (OSError, RuntimeError):
            return False

    async def _laco_batimento(self):
        proximo = 0.0
        while True:  # confere a cada 0,25 s; bate a cada `intervalo`
            agora = time.monotonic()
            bater = agora >= proximo
            if bater:
                proximo = agora + self.intervalo
            for c in list(self._conns.values()):
                if agora - c.ultimo > self.limite:
                    log.info("%s sem batimento há %.1f s: reconectando", c.nome, agora - c.ultimo)
                    self._fechar(c)
                    continue
                if not c.mudo and agora - c.ultimo > self.limite_mudo:
                    c.mudo = True
                    log.info("%s sem batimento há %.1f s", c.nome, agora - c.ultimo)
                    if self.ao_mudo:
                        try:
                            self.ao_mudo(c.id)
                        except Exception:
                            log.exception("ao_mudo")
                if bater:
                    self.enviar(c.id, {"t": "bate", "ts": agora})
            await asyncio.sleep(0.25)

    def _fechar(self, c, avisar=True):
        if c.tarefa and c.tarefa is not asyncio.current_task():
            c.tarefa.cancel()
        c.writer.close()
        if self._conns.get(c.id) is c:
            del self._conns[c.id]
            if avisar and self.ao_sair:
                self.ao_sair(c.id)
