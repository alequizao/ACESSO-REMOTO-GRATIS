#!/usr/bin/env python3
# Alequizão Remoto — ponte pela VPS. Desenvolvido por Alequizão (instagram.com/alequizao)
"""Ponte do Alequizão Remoto: liga dois PCs do mesmo grupo quando a conexão direta não dá
(cada um em uma rede, em qualquer lugar do mundo, sem abrir porta no roteador).

Fio: quadros de 4 bytes de tamanho + JSON (só no começo); depois de "ligado" a ponte só repassa bytes.
  ouvir:  {"ponte":"ouvir","grupo":G,"id":ID,"canal":C}   ← fica esperando; a ponte manda {"t":"bate"}
          a cada 25 s e {"t":"ligado"} quando alguém disca (a partir daí a conexão é do par).
  discar: {"ponte":"discar","grupo":G,"para":ID,"canal":C} → {"t":"ligado"} ou {"t":"ausente"}.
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
            fila = discagens[ip]
            agora = time.monotonic()
            while fila and agora - fila[0] > 60:
                fila.popleft()
            if len(fila) >= DISCAR_POR_MIN:
                quadro(w, {"t": "devagar"}); await w.drain(); w.close(); return
            fila.append(agora)
            para = d.get("para")
            alvo = ouvintes.pop((grupo, para, canal), None) if isinstance(para, str) else None
            if alvo is not None:
                ra, wa, fim = alvo
                if fim.done() or wa.is_closing():
                    wa.close(); alvo = None
                else:
                    fim.cancel()
                    await asyncio.sleep(0)
            if alvo is None:
                quadro(w, {"t": "ausente"}); await w.drain(); w.close(); return
            quadro(wa, {"t": "ligado"}); quadro(w, {"t": "ligado"})
            await asyncio.gather(wa.drain(), w.drain())
            log.info("ligado %s… %s (%s) a partir de %s", grupo[:6], para, canal, ip)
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


async def relatorio():
    while True:
        await asyncio.sleep(600)
        log.info("ouvintes %d · pares %d · %.1f MB repassados", len(ouvintes), stats["pares"], stats["bytes"] / 1e6)


async def principal():
    srv = await asyncio.start_server(atender, "0.0.0.0", PORTA, backlog=256)
    log.info("ponte ouvindo na porta %s", PORTA)
    asyncio.ensure_future(relatorio())
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    asyncio.run(principal())
