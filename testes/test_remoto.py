"""Controle remoto (1.1): quadros de imagem, tradução, coordenadas, teclas, handshake na 47933."""
import asyncio
import hashlib
import io
import json
import time

import pytest
from PIL import Image

import protocolo as p
import remoto
import teclas
import win_entrada as we
from captura import Qualidade, codificar_jpeg
from remoto import ClienteRemoto, ServidorRemoto, traduzir

CHAVE, GRUPO = bytes(range(32)), "b" * 32


# ---------------------------------------------------------------- protocolo de quadros
def test_imagem_ida_e_volta():
    b = p.codificar_imagem(7, 1920, 1080, b"\xff\xd8jpeg")
    assert p.eh_imagem(b) and not p.eh_imagem(p.codificar({"t": "bate"}))
    assert p.decodificar_imagem(b) == (7, 1920, 1080, b"\xff\xd8jpeg")
    assert b[:9] == b"Q" + (7).to_bytes(4, "big") + (1920).to_bytes(2, "big") + (1080).to_bytes(2, "big")


def test_imagem_invalida():
    with pytest.raises(ValueError):
        p.decodificar_imagem(b"Qcurto")


async def test_quadro_grande_respeita_maximo():
    r = asyncio.StreamReader()
    dados = b"x" * 200_000
    r.feed_data(len(dados).to_bytes(4, "big") + dados)
    assert await p.ler_quadro(r, p.MAX_IMAGEM) == dados
    r2 = asyncio.StreamReader()
    r2.feed_data(len(dados).to_bytes(4, "big") + dados)
    with pytest.raises(ValueError):
        await p.ler_quadro(r2)  # padrão continua 64 KB


def test_tipos_novos():
    for t in ("mov_abs", "ok", "tela", "pede", "fim", "aviso"):
        assert p.decodificar(p.codificar({"t": t}))["t"] == t


# ---------------------------------------------------------------- tradução e coordenadas
def test_traduzir_mov_abs_limita():
    assert traduzir({"t": "mov_abs", "x": 0.5, "y": 0.25}) == {"t": "mov_abs", "x": 0.5, "y": 0.25}
    assert traduzir({"t": "mov_abs", "x": -3, "y": 9}) == {"t": "mov_abs", "x": 0.0, "y": 1.0}
    assert traduzir({"t": "mov_abs", "x": "a", "y": 0}) is None
    assert traduzir({"t": "mov_abs", "x": float("nan"), "y": 0}) is None
    assert traduzir({"t": "mov_abs", "x": True, "y": 0}) is None


def test_traduzir_resto():
    assert traduzir({"t": "bot", "b": "e", "baixo": 1}) == {"t": "bot", "b": "e", "baixo": True}
    assert traduzir({"t": "bot", "b": "zz"}) is None
    assert traduzir({"t": "roda", "d": 99999}) == {"t": "roda", "d": 1200, "h": False}
    assert traduzir({"t": "ok", "seq": 3}) == {"t": "ok", "seq": 3}
    assert traduzir({"t": "ok", "seq": "3"}) is None
    assert traduzir({"t": "entra"}) is None and traduzir([1]) is None
    assert traduzir({"t": "tecla", "code": "KeyA", "baixo": True}) == \
        {"t": "tecla", "vk": 0x41, "scan": 0x1E, "ext": False, "baixo": True, "lay": True}


def test_teclas():
    assert teclas.de_codigo("ArrowLeft", True)["ext"] is True
    assert teclas.de_codigo("Enter", False) == {"t": "tecla", "vk": 0x0D, "scan": 0x1C, "ext": False, "baixo": False}
    assert teclas.de_codigo("NaoExiste", True) is None and teclas.de_codigo(None, True) is None
    assert "lay" not in teclas.de_codigo("ControlRight", True)


def test_coord_primaria():
    prim = (0, 0, 1920, 1080)
    assert we.coord_primaria(0, 0, prim) == (0, 0)
    assert we.coord_primaria(1, 1, prim) == (1919, 1079)
    assert we.coord_primaria(0.5, 0.5, prim) == (960, 540)
    assert we.coord_primaria(-1, 2, (100, 50, 800, 600)) == (100, 649)


# ---------------------------------------------------------------- qualidade e JPEG
def test_qualidade_adapta():
    q = Qualidade()
    for _ in range(20):
        q.medir(400)
    assert q.q == q.q_min and q.escala == 1.0  # nitidez garantida: nunca reduz a resolução
    for _ in range(200):
        q.medir(10)
    assert q.q == q.q_max and q.escala == 1.0


def test_codificar_jpeg():
    w, h = 64, 32
    bgra = bytes([0, 0, 255, 255]) * (w * h)  # vermelho em BGRA
    jpeg, w2, h2 = codificar_jpeg(w, h, w * 4, bgra, 80, 0.5)
    assert (w2, h2) == (32, 16)
    im = Image.open(io.BytesIO(jpeg))
    assert im.size == (32, 16)
    r, g, b = im.convert("RGB").getpixel((5, 5))
    assert r > 200 and g < 60 and b < 60


# ---------------------------------------------------------------- servidor ↔ cliente (porta de teste)
class CapturaFalsa:
    largura, altura = 64, 32

    def __init__(self):
        self.dados = (64, 32, 256, bytes([255, 0, 0, 255]) * 64 * 32)
        self.n = 0

    def pegar(self, espera_ms=100):
        self.n += 1
        time.sleep(0.01)
        if self.n > 3:
            return None
        return (64, 32, 256, bytes([255, self.n * 60, 0, 255]) * 64 * 32)  # cada quadro muda a tela

    def ultimo(self):
        return self.dados

    def fechar(self):
        pass


class InjetorFalso:
    def __init__(self):
        self.feito = []

    def abs(self, x, y):
        self.feito.append(("abs", x, y))

    def botao(self, b, baixo):
        self.feito.append(("bot", b, baixo))

    def roda(self, d, h):
        self.feito.append(("roda", d, h))

    def tecla(self, vk, scan, ext, baixo, lay=False):
        self.feito.append(("tecla", vk, scan, baixo))
        return vk

    def texto(self, txt):
        self.feito.append(("texto", txt))


async def esperar(cond, limite=3.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


@pytest.fixture
async def servidor():
    inj = InjetorFalso()
    srv = ServidorRemoto(CHAVE, GRUPO, "cccccccccccc", "CONTROLADO", "1.1.0", 0, host="127.0.0.1",
                         fabrica_captura=CapturaFalsa, injetor=inj)
    eventos = []
    srv.ao_inicio = lambda i, n: eventos.append(("inicio", i, n))
    srv.ao_fim = lambda i: eventos.append(("fim", i))
    await srv.iniciar()
    srv.inj, srv.eventos = inj, eventos
    yield srv
    await srv.parar()


async def test_handshake_quadros_e_entrada(servidor):
    cli = ClienteRemoto(CHAVE, GRUPO, "aaaaaaaaaaaa", "CONTROLADOR", "1.1.0")
    assert await cli.conectar(["127.0.0.1"], servidor.porta_real)
    assert cli.ola["nome"] == "CONTROLADO" and cli.ola["remoto"] is True
    tipo, m = await cli.receber()
    assert tipo == "msg" and m == {"t": "tela", "w": 64, "h": 32, "nome": "CONTROLADO"}
    tipo, img = await cli.receber()
    assert tipo == "img"
    seq, w, h, jpeg = p.decodificar_imagem(img)
    assert (seq, w, h) == (1, 64, 32) and jpeg[:2] == b"\xff\xd8"
    assert await esperar(lambda: servidor.ativo == "CONTROLADOR")
    assert servidor.eventos[0] == ("inicio", "aaaaaaaaaaaa", "CONTROLADOR")

    cli.enviar({"t": "ok", "seq": seq})
    cli.enviar(traduzir({"t": "mov_abs", "x": 0.5, "y": 0.5}))
    cli.enviar(traduzir({"t": "bot", "b": "e", "baixo": True}))
    cli.enviar(traduzir({"t": "tecla", "code": "KeyA", "baixo": True}))
    assert await esperar(lambda: len(servidor.inj.feito) >= 3)
    assert servidor.inj.feito[:3] == [("abs", 0.5, 0.5), ("bot", "e", True), ("tecla", 0x41, 0x1E, True)]

    await cli.fechar()  # fim com botão e tecla descidos: o servidor solta os dois
    assert await esperar(lambda: servidor.ativo is None and ("fim", "aaaaaaaaaaaa") in servidor.eventos)
    assert ("bot", "e", False) in servidor.inj.feito and ("tecla", 0x41, 0x1E, False) in servidor.inj.feito


async def test_fluxo_limita_quadros_sem_ok(servidor):
    cli = ClienteRemoto(CHAVE, GRUPO, "aaaaaaaaaaaa", "X", "1.1.0")
    assert await cli.conectar(["127.0.0.1"], servidor.porta_real)
    imgs = 0
    try:
        while True:
            tipo, _ = await asyncio.wait_for(cli.receber(), 0.6)
            imgs += tipo == "img"
    except asyncio.TimeoutError:
        pass
    assert imgs == remoto.EM_VOO  # sem "ok" o servidor para em EM_VOO quadros
    await cli.fechar()


async def test_fisico_ganha(servidor):
    cli = ClienteRemoto(CHAVE, GRUPO, "aaaaaaaaaaaa", "X", "1.1.0")
    assert await cli.conectar(["127.0.0.1"], servidor.porta_real)
    assert await esperar(lambda: servidor.ativo == "X")
    servidor.fisico()
    cli.enviar({"t": "mov_abs", "x": 0.1, "y": 0.1})
    cli.enviar({"t": "roda", "d": 120, "h": False})
    await asyncio.sleep(0.3)
    assert not any(f[0] in ("abs", "roda") for f in servidor.inj.feito)
    await cli.fechar()


async def test_codigo_errado_recusado(servidor):
    cli = ClienteRemoto(bytes(32), GRUPO, "aaaaaaaaaaaa", "X", "1.1.0")
    assert not await cli.conectar(["127.0.0.1"], servidor.porta_real)
    cli2 = ClienteRemoto(CHAVE, "f" * 32, "aaaaaaaaaaaa", "X", "1.1.0")
    assert not await cli2.conectar(["127.0.0.1"], servidor.porta_real)
    assert servidor.ativo is None


async def test_porta_comum_nao_aceita_como_remoto(servidor):
    """Uma conexão de mouse normal (sem 'remoto' no ola) não vira controle remoto."""
    from rede import apertar
    r, w = await asyncio.open_connection("127.0.0.1", servidor.porta_real)
    await apertar(r, w, CHAVE, GRUPO, "aaaaaaaaaaaa", "X", "1.1.0", None, True)
    assert await r.read() == b""  # servidor fechou
    assert servidor.ativo is None


# ---------------------------------------------------------------- atualização forçada (sha256)
def test_baixar_atualizacao_confere_sha(tmp_path, monkeypatch):
    import mouse
    arquivos = {"mouse.py": b"print(1)", "web/app.js": b"var a;"}
    monkeypatch.setattr(mouse, "baixar", lambda url, *a, **k: arquivos[url.split("/agente/")[1].split("?")[0]])
    man = {"versao": "9.9.9", "arquivos": list(arquivos),
           "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in arquivos.items()}}
    pares = mouse.baixar_atualizacao(man, str(tmp_path))
    mouse.aplicar_atualizacao(pares)
    assert (tmp_path / "mouse.py").read_bytes() == b"print(1)"
    assert (tmp_path / "web" / "app.js").read_bytes() == b"var a;"

    man["sha256"]["mouse.py"] = "0" * 64
    (tmp_path / "mouse.py").write_bytes(b"velho")
    with pytest.raises(ValueError):
        mouse.baixar_atualizacao(man, str(tmp_path))
    assert (tmp_path / "mouse.py").read_bytes() == b"velho"  # nada aplicado


def test_estado_tem_campos_remotos(tmp_path):
    import mouse
    ag = mouse.Agente(str(tmp_path))
    e = ag.estado()
    assert e["vendo"] == [] and e["remoto_por"] is None and e["atualizando"] is None
    assert ag.ocioso()
    json.dumps(e)


# ---------------------------------------------------------------- atraso da borda: IP local primeiro
def test_ordenar_ips_local_primeiro():
    from descoberta import ordenar_ips
    assert ordenar_ips(["192.168.0.5"], ["10.0.0.9", "192.168.0.5", "192.168.1.7"], ["192.168.1.2"]) == \
        ["192.168.0.5", "192.168.1.7", "10.0.0.9"]
    assert ordenar_ips([], ["8.8.8.8", "192.168.0.9"], ["192.168.0.2"]) == ["192.168.0.9", "8.8.8.8"]


def test_movimento_sai_na_hora():
    import mouse
    assert not hasattr(mouse, "AGRUPAR_MOV")


def test_codificador_so_o_que_mudou():
    from captura import Codificador
    w, h = 320, 240
    tela = bytearray(b"\x10\x20\x30\x00" * w * h)
    c = Codificador()
    assert c.proximo(w, h, w * 4, bytes(tela), 80)[0] == "Q"
    assert c.proximo(w, h, w * 4, bytes(tela), 80) is None           # nada mudou
    for yy in range(100, 110):                                        # muda um pedacinho
        for xx in range(50, 60):
            tela[(yy * w + xx) * 4:(yy * w + xx) * 4 + 3] = b"\xff\xff\xff"
    tipo, x, y, rw, rh, jpeg = c.proximo(w, h, w * 4, bytes(tela), 80)
    assert tipo == "R" and (x, y) == (48, 96) and (rw, rh) == (16, 16) and jpeg[:2] == b"\xff\xd8"
    assert c.proximo(w, h, w * 4, bytes(tela), 80, cheio=True)[0] == "Q"


def test_regiao_protocolo():
    b = p.codificar_regiao(5, 48, 96, 16, 16, b"\xff\xd8j")
    assert p.eh_imagem(b) and b[:13] == b"R" + (5).to_bytes(4, "big") + bytes([0, 48, 0, 96, 0, 16, 0, 16])


def test_qualidade_navegador_reduz_escala():
    """1.5.1: celular pela internet lenta → qualidade cai e depois a imagem diminui."""
    q = Qualidade(70, q_min=40, q_max=85, lento_ms=350.0, rapido_ms=150.0, calmo=6, escalas=(1.0, 0.75, 0.5))
    for _ in range(10):
        q.medir(3000)
    assert q.escala < 1.0
    assert Qualidade().escala == 1.0  # entre PCs continua resolução cheia


def test_codificador_escala_reduzida():
    from captura import Codificador
    c = Codificador()
    w, h = 64, 32
    r = c.proximo(w, h, w * 4, b"\x10\x20\x30\xff" * (w * h), 70, True, 0.5, 2)
    assert r[0] == "Q" and (r[3], r[4]) == (32, 16)


async def test_mais_novo_assume_e_o_antigo_recebe_fim(servidor):
    """1.5.3: o último que conecta fica; o anterior recebe fim com motivo (e não reconecta)."""
    a = ClienteRemoto(CHAVE, GRUPO, "aaaaaaaaaaaa", "PRIMEIRO", "1.5.3")
    assert await a.conectar(["127.0.0.1"], servidor.porta_real)
    assert await esperar(lambda: servidor.ativo == "PRIMEIRO")
    b = ClienteRemoto(CHAVE, GRUPO, "bbbbbbbbbbbb", "SEGUNDO", "1.5.3")
    assert await b.conectar(["127.0.0.1"], servidor.porta_real)
    assert await esperar(lambda: servidor.ativo == "SEGUNDO")
    fim = None
    for _ in range(20):
        tipo, m = await a.receber()
        if tipo == "msg" and m["t"] == "fim":
            fim = m
            break
    assert fim and fim["motivo"] == "assumido" and "SEGUNDO" in fim["txt"]
    await a.fechar()
    await b.fechar()
