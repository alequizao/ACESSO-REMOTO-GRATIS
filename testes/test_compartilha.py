"""1.4.0: pastas compartilhadas por PC e área de transferência entre PCs (porta do remoto, cifrado)."""
import asyncio
import os

import pytest

import compartilha as cp
from area import AreaFalsa
from remoto import ClienteRemoto, ServidorRemoto

CHAVE, GRUPO = bytes(range(32)), "c" * 32
A, B = "aaaaaaaaaaaa", "bbbbbbbbbbbb"


async def esperar(cond, t=8.0):
    fim = asyncio.get_running_loop().time() + t
    while asyncio.get_running_loop().time() < fim:
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


class Lado:
    def __init__(self, tmp, meu, nome, versao="1.4.1"):
        self.meu, self.nome, self.versao = meu, nome, versao
        self.base = str(tmp / nome / "Alequizão Remoto")
        os.makedirs(tmp / nome / "estado", exist_ok=True)
        self.area = AreaFalsa()
        self.avisos = []
        self.outro = None
        self.lixeira = []  # o que foi "para a Lixeira" (no teste: movido para cá)
        self.pasta_lixo = str(tmp / nome / "lixeira")
        os.makedirs(self.pasta_lixo, exist_ok=True)
        self.srv = ServidorRemoto(CHAVE, GRUPO, meu, nome, versao, 0, host="127.0.0.1")
        self.c = cp.Compartilha(self.base, str(tmp / nome / "estado"), self.pares, self.discar, area=self.area,
                                avisar=lambda t, x: self.avisos.append((t, x)),
                                lixeira=self._lixo)

    def _lixo(self, caminho):
        self.lixeira.append(os.path.basename(caminho))
        os.replace(caminho, os.path.join(self.pasta_lixo, f"{len(self.lixeira)}-{os.path.basename(caminho)}"))

    def pares(self):
        o = self.outro
        return {o.meu: {"nome": o.nome, "versao": o.versao}} if o and cp.versao_ok(o.versao) else {}

    async def discar(self, id):
        cli = ClienteRemoto(CHAVE, GRUPO, self.meu, self.nome, self.versao, extra={"arquivo": True})
        if not await cli.conectar(["127.0.0.1"], self.outro.srv.porta_real):
            return None
        return cli.r, cli.w, cli.sessao

    async def iniciar(self):
        self.srv.ao_arquivo = self.c.receber
        await self.srv.iniciar()

    async def parar(self):
        await self.c.parar()
        await self.srv.parar()


@pytest.fixture
async def dupla(tmp_path, monkeypatch):
    monkeypatch.setattr(cp, "VARREDURA", 0.1)
    a, b = Lado(tmp_path, A, "NITRO"), Lado(tmp_path, B, "VLT")
    a.outro, b.outro = b, a
    await a.iniciar(); await b.iniciar()
    a.c.iniciar(); b.c.iniciar()
    yield a, b
    await a.parar(); await b.parar()


def test_nomes_e_caminhos():
    assert cp.nome_pasta('PC: "sala"/1') == "PC_ _sala__1"
    assert cp.nome_pasta("con") == "_con" and cp.nome_pasta("") == "PC"
    assert cp.rel_seguro("sub/arq.txt") == ["sub", "arq.txt"]
    for ruim in ("../x", "a/../b", "/abs", "c:\\x", "a\\b", "", "a/", "x. "):
        assert cp.rel_seguro(ruim) is None
    assert cp.ignorar("x.alqtmp") and cp.ignorar("~$doc.docx") and cp.ignorar("Thumbs.db")
    assert not cp.ignorar("video.mp4") and not cp.ignorar("instalador.exe") and not cp.ignorar("a.tmp")
    assert cp.versao_ok("1.4.0") and cp.versao_ok("1.10.2") and not cp.versao_ok("1.3.1") and not cp.versao_ok("")


async def test_pasta_espelhada_dos_dois_lados(dupla):
    a, b = dupla
    pa = os.path.join(a.base, "VLT")
    pb = os.path.join(b.base, "NITRO")
    assert await esperar(lambda: os.path.isdir(pa) and os.path.isdir(pb))
    os.makedirs(os.path.join(pa, "sub"))
    grande = os.urandom(300_000)
    with open(os.path.join(pa, "sub", "foto.jpg"), "wb") as f:
        f.write(grande)
    with open(os.path.join(pa, "nota.txt"), "w", encoding="utf-8") as f:
        f.write("olá")
    alvo = os.path.join(pb, "sub", "foto.jpg")
    assert await esperar(lambda: os.path.exists(alvo) and os.path.exists(os.path.join(pb, "nota.txt")))
    assert open(alvo, "rb").read() == grande
    assert os.stat(alvo).st_mtime_ns // 1_000_000 == os.stat(os.path.join(pa, "sub", "foto.jpg")).st_mtime_ns // 1_000_000
    assert await esperar(lambda: b.avisos)
    # volta: B põe um arquivo na pasta do NITRO → chega em A dentro da pasta VLT
    with open(os.path.join(pb, "de_volta.bin"), "wb") as f:
        f.write(b"x" * 10)
    assert await esperar(lambda: os.path.exists(os.path.join(pa, "de_volta.bin")))
    # sem eco: o recebido não volta, e nada de .alqtmp sobrando
    await asyncio.sleep(0.6)
    assert not a.c.transf and not b.c.transf
    assert not [n for r, d, fs in os.walk(a.base) for n in fs if n.endswith(".alqtmp")]
    # alteração do arquivo também vai
    with open(os.path.join(pa, "nota.txt"), "w", encoding="utf-8") as f:
        f.write("mudou")
    assert await esperar(lambda: open(os.path.join(pb, "nota.txt"), encoding="utf-8").read() == "mudou")
    # 1.4.1: apagar apaga do outro lado, indo para a Lixeira de lá
    os.remove(os.path.join(pa, "nota.txt"))
    assert await esperar(lambda: not os.path.exists(os.path.join(pb, "nota.txt")))
    assert b.lixeira == ["nota.txt"]
    assert await esperar(lambda: any(r["dir"] == "apaga" for r in a.c.recentes))


async def test_renomear_mover_e_pastas(dupla):
    a, b = dupla
    pa, pb = os.path.join(a.base, "VLT"), os.path.join(b.base, "NITRO")
    assert await esperar(lambda: os.path.isdir(pa) and os.path.isdir(pb))
    os.makedirs(os.path.join(pa, "vazia"))
    dados = os.urandom(50_000)
    with open(os.path.join(pa, "a.bin"), "wb") as f:
        f.write(dados)
    assert await esperar(lambda: os.path.exists(os.path.join(pb, "a.bin")) and os.path.isdir(os.path.join(pb, "vazia")))
    await asyncio.sleep(0.5)
    # renomeia e move para dentro de outra pasta: do outro lado acontece igual, sem reenviar
    os.makedirs(os.path.join(pa, "docs"))
    os.replace(os.path.join(pa, "a.bin"), os.path.join(pa, "docs", "b.bin"))
    assert await esperar(lambda: os.path.exists(os.path.join(pb, "docs", "b.bin"))
                         and not os.path.exists(os.path.join(pb, "a.bin")))
    assert open(os.path.join(pb, "docs", "b.bin"), "rb").read() == dados
    assert b.lixeira == []  # mover não joga nada na Lixeira
    # apagar pasta vazia
    os.rmdir(os.path.join(pa, "vazia"))
    assert await esperar(lambda: not os.path.exists(os.path.join(pb, "vazia")))


async def test_apagar_nao_leva_o_que_mudou_do_outro_lado(dupla):
    a, b = dupla
    pa, pb = os.path.join(a.base, "VLT"), os.path.join(b.base, "NITRO")
    assert await esperar(lambda: os.path.isdir(pa) and os.path.isdir(pb))
    with open(os.path.join(pa, "x.txt"), "w") as f:
        f.write("1")
    assert await esperar(lambda: os.path.exists(os.path.join(pb, "x.txt")))
    await asyncio.sleep(0.5)
    await b.c.parar()  # B fora do ar: muda o arquivo lá enquanto A apaga
    with open(os.path.join(pb, "x.txt"), "w") as f:
        f.write("mexido no B")
    os.remove(os.path.join(pa, "x.txt"))
    await asyncio.sleep(0.6)
    b.c.iniciar()
    await asyncio.sleep(1.5)
    assert b.lixeira == [] and open(os.path.join(pb, "x.txt")).read() == "mexido no B"
    # e o que ficou do lado B volta para A
    assert await esperar(lambda: os.path.exists(os.path.join(pa, "x.txt")))


async def test_par_140_nao_recebe_exclusao(tmp_path, monkeypatch):
    monkeypatch.setattr(cp, "VARREDURA", 0.1)
    a, b = Lado(tmp_path, A, "NITRO"), Lado(tmp_path, B, "VLT", versao="1.4.0")
    a.outro, b.outro = b, a
    await a.iniciar(); await b.iniciar(); a.c.iniciar(); b.c.iniciar()
    try:
        pa, pb = os.path.join(a.base, "VLT"), os.path.join(b.base, "NITRO")
        assert await esperar(lambda: os.path.isdir(pa))
        with open(os.path.join(pa, "y.txt"), "w") as f:
            f.write("y")
        assert await esperar(lambda: os.path.exists(os.path.join(pb, "y.txt")))
        await asyncio.sleep(0.5)
        os.remove(os.path.join(pa, "y.txt"))
        await asyncio.sleep(1.0)
        assert os.path.exists(os.path.join(pb, "y.txt"))  # 1.4.0 só recebe arquivos novos/alterados
    finally:
        await a.parar(); await b.parar()


async def test_area_de_transferencia(dupla):
    a, b = dupla
    a.area.copiar("txt", "texto copiado ✓".encode())
    assert await esperar(lambda: b.area.conteudo == ("txt", "texto copiado ✓".encode()))
    img = os.urandom(200_000)
    b.area.copiar("dib", img)
    assert await esperar(lambda: a.area.conteudo == ("dib", img))


async def test_desligado_nao_manda(dupla):
    a, b = dupla
    a.c.cfg["area_transf"] = False
    a.area.copiar("txt", b"nao vai")
    await asyncio.sleep(0.5)
    assert b.area.conteudo is None


async def test_versao_antiga_fica_de_fora(tmp_path):
    a, b = Lado(tmp_path, A, "NITRO"), Lado(tmp_path, B, "VELHO", versao="1.3.1")
    a.outro, b.outro = b, a
    assert a.pares() == {}
    # servidor antigo (sem ao_arquivo) recusa conexão de arquivo
    await b.srv.iniciar()
    try:
        con = await a.discar(B)  # o aperto passa, mas o PC antigo fecha logo em seguida
        assert con is None or await asyncio.wait_for(con[0].read(1), 3) == b""
    finally:
        await b.srv.parar()
