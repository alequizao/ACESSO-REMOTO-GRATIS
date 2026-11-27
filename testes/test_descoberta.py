import asyncio
import time

from descoberta import Descoberta

PORTA = 47940  # porta de teste (a real é 47930)
G1, G2 = "a" * 32, "b" * 32


def nova(grupo, id, nome, porta_tcp, porta=PORTA, **kw):
    return Descoberta(grupo, id, nome, porta_tcp, porta_udp=porta, destinos=["127.255.255.255"],
                      intervalo=0.1, **kw)


async def esperar(cond, limite=3.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


async def test_mesmo_grupo_se_acha():
    a, b = nova(G1, "aaaaaaaaaaaa", "NITRO", 50001), nova(G1, "bbbbbbbbbbbb", "VLT", 50002)
    achados = []
    a.ao_achar = lambda id, info: achados.append(id)
    await a.iniciar(); await b.iniciar()
    try:
        assert await esperar(lambda: "bbbbbbbbbbbb" in a.pares() and "aaaaaaaaaaaa" in b.pares())
        info = a.pares()["bbbbbbbbbbbb"]
        assert info["nome"] == "VLT" and info["porta"] == 50002 and info["ips"]
        assert "aaaaaaaaaaaa" not in a.pares()  # ignora o próprio
        assert achados == ["bbbbbbbbbbbb"]  # avisa uma vez só
    finally:
        a.parar(); b.parar()


async def test_grupo_diferente_ignora():
    a, b = nova(G1, "aaaaaaaaaaaa", "NITRO", 50001, porta=PORTA + 1), \
        nova(G2, "bbbbbbbbbbbb", "VLT", 50002, porta=PORTA + 1)
    await a.iniciar(); await b.iniciar()
    try:
        await asyncio.sleep(0.6)
        assert a.pares() == {} and b.pares() == {}
    finally:
        a.parar(); b.parar()


async def test_expira():
    a = nova(G1, "aaaaaaaaaaaa", "NITRO", 50001, porta=PORTA + 2, expira=0.5)
    b = nova(G1, "bbbbbbbbbbbb", "VLT", 50002, porta=PORTA + 2)
    await a.iniciar(); await b.iniciar()
    try:
        assert await esperar(lambda: "bbbbbbbbbbbb" in a.pares())
        b.parar()
        assert await esperar(lambda: "bbbbbbbbbbbb" not in a.pares(), 2.0)
    finally:
        a.parar(); b.parar()


async def test_encontro_vps(monkeypatch):
    """Pares vindos do encontro na VPS entram em pares(); erro de rede não derruba."""
    import descoberta
    chamadas = []

    def falso(url, corpo):
        chamadas.append(corpo)
        if len(chamadas) == 1:
            raise OSError("sem internet")
        return {"pares": [{"id": "cccccccccccc", "nome": "LOJA", "ips": ["10.0.0.9"], "porta": 47931}]}

    monkeypatch.setattr(descoberta, "_postar", falso)
    a = nova(G1, "aaaaaaaaaaaa", "NITRO", 50001, porta=PORTA + 3, url_encontro="http://x/encontro.php",
             intervalo_vps=0.1)
    await a.iniciar()
    try:
        assert await esperar(lambda: "cccccccccccc" in a.pares())
        assert a.pares()["cccccccccccc"]["ips"] == ["10.0.0.9"]
        assert chamadas[0]["grupo"] == G1 and chamadas[0]["id"] == "aaaaaaaaaaaa"
    finally:
        a.parar()
