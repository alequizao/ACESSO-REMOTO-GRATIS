import time
"""Ponte pela VPS: dois PCs sem caminho direto (outra rede) se ligam pela ponte, cifrado de PC a PC."""
import asyncio
import importlib.util
import os

import pytest

from rede import Rede
from remoto import ClienteRemoto, ServidorRemoto
from test_rede import CHAVE, GRUPO, TELA, Eventos, esperar

_spec = importlib.util.spec_from_file_location(
    "ponte_servidor", os.path.join(os.path.dirname(__file__), "..", "ponte", "ponte_servidor.py"))
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)


@pytest.fixture
async def ponte():
    ps.ouvintes.clear()
    srv = await asyncio.start_server(ps.atender, "127.0.0.1", 0)
    yield ("127.0.0.1", srv.sockets[0].getsockname()[1])
    srv.close()


async def _rede(meu_id, ponte, porta, grupo=GRUPO, chave=CHAVE):
    r = Rede(chave, grupo, meu_id, meu_id.upper(), TELA, porta=porta, host="127.0.0.1", ponte=ponte)
    await r.iniciar()
    return r


async def test_liga_pela_ponte_sem_caminho_direto(ponte):
    a, b = await _rede("aaaaaaaaaaaa", ponte, 0), await _rede("bbbbbbbbbbbb", ponte, 0)
    try:
        ea, eb = Eventos(a), Eventos(b)
        assert await esperar(lambda: ("a" * 32, "bbbbbbbbbbbb", "rede") in ps.ouvintes)
        assert await a.conectar("bbbbbbbbbbbb", ["127.0.0.9"], 9)  # IP direto não responde → ponte
        assert await esperar(lambda: ea.entrou and eb.entrou)
        assert a.conectados()["bbbbbbbbbbbb"]["via"] == "ponte" and a.conectados()["bbbbbbbbbbbb"]["ip"] is None
        assert a.enviar("bbbbbbbbbbbb", {"t": "mov", "dx": 5, "dy": -1})
        assert b.enviar("aaaaaaaaaaaa", {"t": "solta"})
        assert await esperar(lambda: eb.msgs and ea.msgs)
        assert eb.msgs == [("aaaaaaaaaaaa", {"t": "mov", "dx": 5, "dy": -1})]
        # o ouvinte volta a ouvir depois de atender (outra chamada continua possível)
        assert await esperar(lambda: ("a" * 32, "bbbbbbbbbbbb", "rede") in ps.ouvintes)
        await asyncio.sleep(1.5)
        assert "bbbbbbbbbbbb" in a.conectados()  # batimento passa pela ponte
    finally:
        await a.parar(); await b.parar()


async def test_ponte_com_codigo_errado_nao_liga(ponte):
    a = await _rede("aaaaaaaaaaaa", ponte, 0)
    b = await _rede("bbbbbbbbbbbb", ponte, 0, chave=bytes(32))  # mesmo grupo, chave diferente
    try:
        assert await esperar(lambda: ("a" * 32, "bbbbbbbbbbbb", "rede") in ps.ouvintes)
        assert not await a.conectar("bbbbbbbbbbbb", [], 9)
    finally:
        await a.parar(); await b.parar()


async def test_ausente_na_ponte(ponte):
    a = await _rede("aaaaaaaaaaaa", ponte, 0)
    try:
        assert not await a.conectar("cccccccccccc", [], 9)
    finally:
        await a.parar()


async def test_controle_remoto_pela_ponte(ponte):
    class Cap:
        largura, altura = 64, 32
        def __init__(self, *a, **k): pass
        def quadro(self, *a, **k): return None
        def pegar(self, espera_ms=100): time.sleep(0.02); return None
        def ultimo(self): return None
        def fechar(self): pass
    srv = ServidorRemoto(CHAVE, GRUPO, "bbbbbbbbbbbb", "B", "1.3.0", 0, host="127.0.0.1",
                         fabrica_captura=Cap, injetor=object(), ponte=ponte)
    await srv.iniciar()
    try:
        assert await esperar(lambda: ("a" * 32, "bbbbbbbbbbbb", "remoto") in ps.ouvintes)
        cli = ClienteRemoto(CHAVE, GRUPO, "aaaaaaaaaaaa", "A", "1.3.0")
        assert await cli.conectar(["127.0.0.9"], 9, espera=0.3, para="bbbbbbbbbbbb", ponte=ponte)
        assert cli.via == "ponte" and cli.ola["nome"] == "B"
        await cli.fechar()
    finally:
        await srv.parar()


async def test_navegador_pelo_websocket(ponte):
    """1.5.0: o celular disca pela porta WebSocket da ponte e controla o PC (mesma cripto do JS)."""
    import json
    import aiohttp
    import aiohttp.web
    from cripto import Sessao
    pytest.importorskip("aiohttp")

    class Cap:
        largura, altura = 64, 32
        def __init__(self, *a, **k): pass
        def quadro(self, *a, **k): return None
        def pegar(self, espera_ms=100): time.sleep(0.02); return None
        def ultimo(self): return None
        def fechar(self): pass

    class Inj:
        def __init__(self): self.textos, self.movs = [], []
        def texto(self, t): self.textos.append(t)
        def mover_abs(self, *a, **k): self.movs.append(a)
        def __getattr__(self, n): return lambda *a, **k: None

    inj = Inj()
    srv = ServidorRemoto(CHAVE, GRUPO, "bbbbbbbbbbbb", "B", "1.5.0", 0, host="127.0.0.1",
                         fabrica_captura=Cap, injetor=inj, ponte=ponte)
    await srv.iniciar()
    app = aiohttp.web.Application(); app.router.add_get("/ws", ps.atender_ws)
    run = aiohttp.web.AppRunner(app); await run.setup()
    site = aiohttp.web.TCPSite(run, "127.0.0.1", 0); await site.start()
    porta_ws = site._server.sockets[0].getsockname()[1]
    try:
        assert await esperar(lambda: (GRUPO, "bbbbbbbbbbbb", "remoto") in ps.ouvintes)
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{porta_ws}/ws") as ws:
            # PC desconhecido → ausente
            await ws.send_str(json.dumps({"ponte": "discar", "grupo": GRUPO, "para": "cccccccccccc", "canal": "remoto"}))
            assert json.loads((await ws.receive(timeout=5)).data)["t"] != "ligado"
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{porta_ws}/ws") as ws:
            await ws.send_str(json.dumps({"ponte": "discar", "grupo": GRUPO, "para": "bbbbbbbbbbbb", "canal": "remoto"}))
            assert json.loads((await ws.receive(timeout=5)).data)["t"] == "ligado"
            nonce = os.urandom(16)
            await ws.send_bytes(json.dumps({"t": "oi", "grupo": GRUPO, "nonce": nonce.hex()}).encode())
            oi = json.loads((await ws.receive(timeout=5)).data)
            assert oi["t"] == "oi"
            ses = Sessao(CHAVE, nonce, bytes.fromhex(oi["nonce"]), True)
            env = lambda m: ws.send_bytes(ses.cifrar(json.dumps(m).encode()))
            await env({"t": "ola", "id": "dddddddddddd", "nome": "Celular", "versao": "1.5.0", "tela": None, "remoto": True})
            ola = json.loads(ses.decifrar((await ws.receive(timeout=5)).data))
            assert ola["t"] == "ola" and ola["versao"] == "1.5.0"
            await env({"t": "texto", "txt": "olá ção"})
            await env({"t": "mov_abs", "x": 0.5, "y": 0.5})
            assert await esperar(lambda: inj.textos == ["olá ção"])
            await env({"t": "fim"})
    finally:
        await run.cleanup()
        await srv.parar()
