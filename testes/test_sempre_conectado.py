"""1.1 — "nunca pode desconectar": queda e retomada sozinha da conexão e do controle remoto."""
import asyncio
import time

from aiohttp.test_utils import TestClient, TestServer

import mouse
from test_api_local import GanchosFalsos
from test_remoto import CapturaFalsa, InjetorFalso


def agente(pasta, **kw):
    return mouse.Agente(str(pasta), porta_tcp=0, porta_udp=0, url_encontro=None, destinos=[],
                        fabrica_ganchos=GanchosFalsos, porta_remoto=0, **kw)


async def esperar(cond, limite):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


async def par(tmp_path):
    a = agente(tmp_path / "a")
    b = agente(tmp_path / "b", fabrica_captura=CapturaFalsa, injetor=InjetorFalso())
    for ag in (a, b):
        await ag.iniciar()
        await ag.definir_codigo("mesmo-codigo-123")
    porta_b = b.rede._servidor.sockets[0].getsockname()[1]
    a._discar(b.meu_id, {"ips": ["127.0.0.1"], "porta": porta_b})
    assert await esperar(lambda: b.meu_id in a._conectados() and a.meu_id in b._conectados(), 5)
    return a, b


async def test_queda_volta_sozinha(tmp_path):
    a, b = await par(tmp_path)
    try:
        assert a.cfg["ips"][b.meu_id]["ips"][0] == "127.0.0.1"  # endereço lembrado
        for _ in range(3):  # mata o socket várias vezes: sempre volta sozinho
            a.rede._conns[b.meu_id].writer.transport.abort()
            assert await esperar(lambda: b.meu_id not in a._conectados(), 2)
            t0 = time.monotonic()
            assert await esperar(lambda: b.meu_id in a._conectados(), 4)
            assert time.monotonic() - t0 < 3
            assert await esperar(lambda: a.meu_id in b._conectados(), 3)
    finally:
        await a.parar()
        await b.parar()


async def test_reinicio_religa_com_codigo_salvo(tmp_path):
    """Depois da atualização forçada o agente sobe de novo e reconecta sozinho (código e endereços salvos)."""
    a, b = await par(tmp_path)
    await a.parar()
    try:
        a2 = agente(tmp_path / "a")
        await a2.iniciar()
        assert a2.rede is not None and a2.meu_id == a.meu_id
        assert await esperar(lambda: b.meu_id in a2._conectados(), 5)
        await a2.parar()
    finally:
        await b.parar()


async def test_vigia_religa_rede_parada(tmp_path, monkeypatch):
    a = agente(tmp_path / "a")
    await a.iniciar()
    await a.definir_codigo("mesmo-codigo-123")
    try:
        a.rede._servidor.close()  # simula o laço de rede morto
        assert not a._rede_viva()
        assert await esperar(lambda: a._rede_viva(), 5)
    finally:
        await a.parar()


async def test_controle_remoto_reconecta(tmp_path):
    a, b = await par(tmp_path)
    a.porta_remoto = b.remoto.porta_real
    cli = TestClient(TestServer(mouse.criar_app(a)))
    await cli.start_server()
    try:
        ws = await cli.ws_connect(f"/ws/remoto/{b.meu_id}")

        async def ate(tipo, limite=5):
            fim = time.monotonic() + limite
            while time.monotonic() < fim:
                m = await asyncio.wait_for(ws.receive(), fim - time.monotonic())
                if m.type.name == "TEXT" and m.json()["t"] == tipo:
                    return m.json()
                if m.type.name == "BINARY":
                    seq = int.from_bytes(m.data[1:5], "big")
                    await ws.send_json({"t": "ok", "seq": seq})
            raise AssertionError(f"não chegou {tipo}")

        assert (await ate("conectado"))["nome"] == b.nome
        assert await esperar(lambda: b.remoto.ativo == a.nome, 3)
        assert a.estado()["vendo"] == [b.nome]
        b.remoto._atual.w.transport.abort()  # a conexão de controle cai…
        assert (await ate("reconectando"))["txt"].startswith("Reconectando")
        await ate("conectado")               # …e volta sozinha, sem fechar a janela
        await ws.send_json({"t": "mov_abs", "x": 0.25, "y": 0.75})
        assert await esperar(lambda: ("abs", 0.25, 0.75) in b.injetor.feito, 3)
        await ws.close()
        assert await esperar(lambda: a.estado()["vendo"] == [] and b.remoto.ativo is None, 3)
    finally:
        await cli.close()
        await a.parar()
        await b.parar()
