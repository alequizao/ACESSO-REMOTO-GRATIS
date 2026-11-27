#!/usr/bin/env python3
# Alequizão Remoto — ponte pela VPS. Desenvolvido por Alequizão (instagram.com/alequizao)
"""Ponte do Alequizão Remoto: liga dois PCs do mesmo grupo quando a conexão direta não dá
(cada um em uma rede, em qualquer lugar do mundo, sem abrir porta no roteador).

Fio: quadros de 4 bytes de tamanho + JSON (só no começo); depois de "ligado" a ponte só repassa bytes.
  ouvir:  {"ponte":"ouvir","grupo":G,"id":ID,"canal":C}   ← fica esperando; a ponte manda {"t":"bate"}
          a cada 25 s e {"t":"ligado"} quando alguém disca (a partir daí a conexão é do par).
  discar: {"ponte":"discar","grupo":G,"para":ID,"canal":C} → {"t":"ligado"} ou {"t":"ausente"}.
Navegador (1.5.0, acesso pelo celular em alequizao.com/remoto/web/): WebSocket em 127.0.0.1:47940/ws atrás do
Apache (/remoto/ws). 1ª mensagem texto = o mesmo pedido de discar; depois cada mensagem binária do navegador
vira um quadro (4 bytes + dados) para o PC e cada quadro do PC vira uma mensagem binária.
A ponte não sabe o código do grupo: o que passa por ela já vai cifrado (AES-GCM) de PC a PC.
"""
import asyncio
import json
import logging
import os
import re
import socket
import time
from collections import defaultdict, deque

PORTA = int(os.environ.get("PONTE_PORTA", "47939"))
PORTA_WS = int(os.environ.get("PONTE_PORTA_WS", "47940"))
MAX_QUADRO_WS = 8 * 1024 * 1024 + 64   # imagem cifrada da tela (MAX_IMAGEM do agente + cabeçalhos)
MAX_PEDIDO = 1024
MAX_POR_IP = 64          # conexões abertas por IP
DISCAR_POR_MIN = 300     # discagens por IP por minuto
OCIOSO = 180             # par sem tráfego nenhum por tanto tempo: fecha (os PCs batem a cada 1 s)
BATE = 25
CANAIS = {"rede", "remoto"}
RE_GRUPO, RE_ID = re.compile(r"^[0-9a-f]{32}$"), re.compile(r"^[0-9a-f]{12}$")

log = logging.getLogger("ponte")
ouvintes: dict = {}                 # (grupo, id, canal) -> (reader, writer)
por_ip = defaultdict(int)
discagens = defaultdict(deque)
stats = {"pares": 0, "bytes": 0}


def quadro(w, msg):
    b = json.dumps(msg, separators=(",", ":")).encode()
    w.write(len(b).to_bytes(4, "big") + b)


async def ler_pedido(r):
    n = int.from_bytes(await r.readexactly(4), "big")
    if n > MAX_PEDIDO:
        raise ValueError("pedido grande demais")
    d = json.loads(await r.readexactly(n))
    if not isinstance(d, dict):
        raise ValueError("pedido inválido")
    return d


def sem_atraso(w):
    s = w.get_extra_info("socket")
    if s is not None:
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass


async def copiar(r, w, ultimo):
    try:
        while True:
            b = await r.read(65536)
            if not b:
                break
            ultimo[0] = time.monotonic()
            stats["bytes"] += len(b)
            w.write(b)
            await w.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        w.close()


async def emendar(a, b):
    """Liga os dois lados até um deles fechar ou o par ficar ocioso."""
    (ra, wa), (rb, wb) = a, b
    ultimo = [time.monotonic()]
    stats["pares"] += 1
    t1 = asyncio.ensure_future(copiar(ra, wb, ultimo))
    t2 = asyncio.ensure_future(copiar(rb, wa, ultimo))
    try:
        while not (t1.done() or t2.done()):
            await asyncio.wait({t1, t2}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
            if time.monotonic() - ultimo[0] > OCIOSO:
                break
    finally:
        wa.close(); wb.close()
        await asyncio.gather(t1, t2, return_exceptions=True)
        stats["pares"] -= 1


async def pegar_ouvinte(ip, grupo, para, canal):
    """Discagem: tira o ouvinte da fila (a conexão passa a ser do par) ou devolve "ausente"/"devagar"."""
    fila = discagens[ip]
    agora = time.monotonic()
    while fila and agora - fila[0] > 60:
        fila.popleft()
    if len(fila) >= DISCAR_POR_MIN:
        return "devagar"
    fila.append(agora)
    alvo = ouvintes.pop((grupo, para, canal), None) if isinstance(para, str) else None
    if alvo is not None:
        ra, wa, fim = alvo
        if fim.done() or wa.is_closing():
            wa.close()
            return "ausente"
        fim.cancel()
        await asyncio.sleep(0)
        return alvo
    return "ausente"


async def atender(r, w):
    ip = (w.get_extra_info("peername") or ("?",))[0]
    if por_ip[ip] >= MAX_POR_IP:
        w.close(); return
    por_ip[ip] += 1
    sem_atraso(w)
    chave = None
    try:
        d = await asyncio.wait_for(ler_pedido(r), 10)
        modo, grupo, canal = d.get("ponte"), d.get("grupo"), d.get("canal")
        if not (isinstance(grupo, str) and RE_GRUPO.match(grupo) and canal in CANAIS):
            raise ValueError("pedido inválido")
        if modo == "ouvir":
            pc = d.get("id")
            if not (isinstance(pc, str) and RE_ID.match(pc)):
                raise ValueError("id inválido")
            chave = (grupo, pc, canal)
            # o ouvinte não manda nada enquanto espera: se mandar/fechar, acabou. Quem disca cancela
            # esta leitura antes de emendar (o cancelamento não consome bytes do StreamReader).
            fim = asyncio.ensure_future(r.read(1))
            eu = (r, w, fim)
            velho = ouvintes.get(chave)
            ouvintes[chave] = eu
            if velho:
                velho[2].cancel(); velho[1].close()
            while ouvintes.get(chave) is eu:
                await asyncio.wait({fim}, timeout=BATE)
                if fim.done() or w.is_closing():
                    break
                quadro(w, {"t": "bate"}); await w.drain()
            if ouvintes.get(chave) is eu:   # caiu sem ser chamado
                del ouvintes[chave]
                fim.cancel(); w.close()
            return                         # se virou par, quem fecha é o emendar
        if modo == "discar":
            alvo = await pegar_ouvinte(ip, grupo, d.get("para"), canal)
            if isinstance(alvo, str):
                quadro(w, {"t": alvo}); await w.drain(); w.close(); return
            ra, wa, fim = alvo
            quadro(wa, {"t": "ligado"}); quadro(w, {"t": "ligado"})
            await asyncio.gather(wa.drain(), w.drain())
            log.info("ligado %s… %s (%s) a partir de %s", grupo[:6], d.get("para"), canal, ip)
            await emendar((r, w), (ra, wa))
            return
        raise ValueError("modo inválido")
    except (ValueError, KeyError, OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
        log.debug("%s: %s", ip, e)
        w.close()
    finally:
        por_ip[ip] -= 1
        if por_ip[ip] <= 0:
            por_ip.pop(ip, None)


# ======================================================================== navegador (WebSocket, 1.5.0)
async def atender_ws(req):
    from aiohttp import web, WSMsgType
    ip = (req.headers.get("CF-Connecting-IP") or req.headers.get("X-Forwarded-For", "").split(",")[0].strip()
          or req.remote or "?")
    ws = web.WebSocketResponse(max_msg_size=MAX_QUADRO_WS, heartbeat=20, compress=False)
    await ws.prepare(req)
    if por_ip[ip] >= MAX_POR_IP:
        await ws.close(); return ws
    por_ip[ip] += 1
    wa = None
    try:
        m = await ws.receive(timeout=15)
        if m.type != WSMsgType.TEXT or len(m.data) > MAX_PEDIDO:
            raise ValueError("pedido inválido")
        d = json.loads(m.data)
        grupo, canal = d.get("grupo"), d.get("canal")
        if not (isinstance(d, dict) and d.get("ponte") == "discar" and isinstance(grupo, str)
                and RE_GRUPO.match(grupo) and canal == "remoto"):
            raise ValueError("pedido inválido")
        alvo = await pegar_ouvinte(ip, grupo, d.get("para"), canal)
        if isinstance(alvo, str):
            await ws.send_str(json.dumps({"t": alvo})); return ws
        ra, wa, _ = alvo
        quadro(wa, {"t": "ligado"}); await wa.drain()
        await ws.send_str(json.dumps({"t": "ligado"}))
        log.info("navegador ligado %s… %s a partir de %s", grupo[:6], d.get("para"), ip)
        stats["pares"] += 1
        ultimo = [time.monotonic()]

        async def do_pc():
            try:
                while True:
                    n = int.from_bytes(await ra.readexactly(4), "big")
                    if n > MAX_QUADRO_WS:
                        break
                    b = await ra.readexactly(n)
                    ultimo[0] = time.monotonic(); stats["bytes"] += n
                    await ws.send_bytes(b)
            except (OSError, asyncio.IncompleteReadError, ConnectionError):
                pass

        async def do_navegador():
            async for msg in ws:
                if msg.type != WSMsgType.BINARY:
                    break
                ultimo[0] = time.monotonic(); stats["bytes"] += len(msg.data)
                wa.write(len(msg.data).to_bytes(4, "big") + msg.data)
                await wa.drain()

        t1, t2 = asyncio.ensure_future(do_pc()), asyncio.ensure_future(do_navegador())
        try:
            while not (t1.done() or t2.done()):
                await asyncio.wait({t1, t2}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
                if time.monotonic() - ultimo[0] > OCIOSO:
                    break
        finally:
            for t in (t1, t2):
                t.cancel()
            await asyncio.gather(t1, t2, return_exceptions=True)
            stats["pares"] -= 1
    except (ValueError, KeyError, TypeError, OSError, asyncio.TimeoutError, json.JSONDecodeError) as e:
        log.debug("ws %s: %s", ip, e)
    finally:
        if wa is not None:
            wa.close()
        por_ip[ip] -= 1
        if por_ip[ip] <= 0:
            por_ip.pop(ip, None)
        await ws.close()
    return ws


async def iniciar_ws(host="127.0.0.1", porta=PORTA_WS):
    """Sobe o WebSocket do navegador (aiohttp); sem aiohttp a ponte segue só com os PCs."""
    try:
        from aiohttp import web
    except ImportError:
        log.warning("aiohttp ausente: acesso pelo navegador desligado")
        return None
    app = web.Application()
    app.router.add_get("/ws", atender_ws)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host, porta)
    await site.start()
    log.info("websocket do navegador em %s:%s/ws", host, porta)
    return runner


async def relatorio():
    while True:
        await asyncio.sleep(600)
        log.info("ouvintes %d · pares %d · %.1f MB repassados", len(ouvintes), stats["pares"], stats["bytes"] / 1e6)


async def principal():
    srv = await asyncio.start_server(atender, "0.0.0.0", PORTA, backlog=256)
    log.info("ponte ouvindo na porta %s", PORTA)
    await iniciar_ws()
    asyncio.ensure_future(relatorio())
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    asyncio.run(principal())
