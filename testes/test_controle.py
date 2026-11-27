from arranjo import Arranjo
from controle import Alvo, Controle

TELA = (0, 0, 1920, 1080)
NOTE = (0, 0, 1366, 768)
CTRL, SHIFT, A = 0xA2, 0xA0, 0x41


def novo(ordem=("a", "b", "c"), meu="a"):
    return Controle(meu, Arranjo(list(ordem)))


def test_atravessa_direita():
    c = novo()
    assert c.mov_local((1000, 540), (5, 0), TELA) == []
    acoes = c.mov_local((1919, 540), (4, 0), TELA)
    assert acoes == [("b", {"t": "entra", "lado": "esq", "y": 0.5}), ("local", {"ocultar": True})]
    assert c.alvo == "b"
    assert c.mov_local((1919, 540), (3, -2), TELA) == [("b", {"t": "mov", "dx": 3, "dy": -2})]
    assert c.botao_local("e", True) == [("b", {"t": "bot", "b": "e", "baixo": True})]
    assert c.roda_local(120, False) == [("b", {"t": "roda", "d": 120, "h": False})]


def test_sem_vizinho_nao_sai():
    c = novo()
    assert c.mov_local((0, 540), (-5, 0), TELA) == []
    assert c.alvo is None
    assert c.botao_local("e", True) == []
    assert c.tecla_local(A, 30, False, True) == []


def test_volta_para_casa():
    c = novo()
    c.mov_local((1919, 540), (4, 0), TELA)
    acoes = c.saiu("b", "esq", 0.25)
    assert acoes == [("b", {"t": "solta"}), ("local", {"mostrar": True, "lado": "dir", "y": 0.25})]
    assert c.alvo is None


def test_segue_para_terceiro():
    c = novo()
    c.mov_local((1919, 540), (4, 0), TELA)
    assert c.saiu("c", "dir", 0.5) == []  # não é o alvo atual: ignora
    acoes = c.saiu("b", "dir", 0.75)
    assert acoes == [("b", {"t": "solta"}), ("c", {"t": "entra", "lado": "esq", "y": 0.75})]
    assert c.alvo == "c"
    c2 = novo(meu="a")
    c2.mov_local((1919, 540), (4, 0), TELA)
    c2.mov_local((1919, 540), (4, 0), TELA)
    assert c2.saiu("b", "dir", 0.1)[-1][0] == "c"
    assert c2.saiu("c", "dir", 0.1) == []  # fim da fileira
    assert c2.alvo == "c"


def test_troca_solta_modificadoras():
    c = novo()
    c.mov_local((1919, 540), (4, 0), TELA)
    c.tecla_local(CTRL, 29, False, True)
    c.tecla_local(SHIFT, 42, False, True)
    c.tecla_local(A, 30, False, True)
    c.tecla_local(SHIFT, 42, False, False)  # já soltou: não precisa repetir
    c.tecla_local(SHIFT, 42, False, True)
    acoes = c.saiu("b", "dir", 0.5)
    soltas = [m for d, m in acoes if d == "b" and m["t"] == "tecla"]
    assert soltas == [{"t": "tecla", "vk": CTRL, "scan": 29, "ext": False, "baixo": False},
                      {"t": "tecla", "vk": SHIFT, "scan": 42, "ext": False, "baixo": False}]
    assert acoes[-1] == ("c", {"t": "entra", "lado": "esq", "y": 0.5})
    # no novo alvo nada fica preso
    assert [m for d, m in c.saiu("c", "esq", 0.5) if m["t"] == "tecla"] == []


def test_emergencia_volta():
    c = novo()
    assert c.emergencia() == []  # já está local
    c.mov_local((1919, 540), (4, 0), TELA)
    c.tecla_local(CTRL, 29, False, True)
    acoes = c.emergencia()
    assert ("b", {"t": "tecla", "vk": CTRL, "scan": 29, "ext": False, "baixo": False}) in acoes
    assert ("b", {"t": "solta"}) in acoes
    assert acoes[-1] == ("local", {"mostrar": True})
    assert c.alvo is None


def test_perdeu_volta_sem_enviar():
    c = novo()
    c.mov_local((1919, 540), (4, 0), TELA)
    c.tecla_local(CTRL, 29, False, True)
    assert c.perdeu("c") == []  # não era o alvo
    assert c.perdeu("b") == [("local", {"mostrar": True})]
    assert c.alvo is None and c.teclas_presas == {}


def test_entrada_do_alvo():
    alvo = Alvo("b", Arranjo(["a", "b", "c"]))
    pos = alvo.entrou("a", "esq", 0.5, NOTE)
    assert pos == (1, 384) and alvo.controlador == "a"
    assert alvo.apos_mov((700, 384), (5, 0), NOTE) is None
    assert alvo.apos_mov((0, 192), (-3, 0), NOTE) == {"t": "saiu", "lado": "esq", "y": 0.25}
    assert alvo.entrou("a", "dir", 0.0, NOTE) == (1364, 0)
    ponta = Alvo("c", Arranjo(["a", "b", "c"]))
    ponta.entrou("a", "esq", 0.5, NOTE)
    assert ponta.apos_mov((1365, 100), (5, 0), NOTE) is None  # não há ninguém à direita
    alvo.liberado("c")
    assert alvo.controlador == "a"
    alvo.liberado("a")
    assert alvo.controlador is None
    assert alvo.apos_mov((0, 192), (-3, 0), NOTE) is None


def test_local_fisico_retoma():
    alvo = Alvo("b", Arranjo(["a", "b"]))
    assert alvo.local_fisico() is None  # ninguém controlando
    alvo.entrou("a", "esq", 0.5, NOTE)
    assert alvo.local_fisico() == {"t": "solta"}
    assert alvo.controlador is None
    # o controlador recebe o solta e volta para a própria tela
    c = Controle("a", Arranjo(["a", "b"]))
    c.mov_local((1919, 540), (4, 0), TELA)
    c.tecla_local(CTRL, 29, False, True)
    acoes = c.solta("b")
    assert acoes[-1] == ("local", {"mostrar": True}) and c.alvo is None
    assert ("b", {"t": "tecla", "vk": CTRL, "scan": 29, "ext": False, "baixo": False}) in acoes
