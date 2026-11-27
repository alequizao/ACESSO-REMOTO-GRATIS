import pytest

import cripto
from cripto import Sessao, derivar, codigo_curto


def test_codigo_normalizado():
    assert derivar("Alequizao ") == derivar("alequizao")


def test_codigos_diferentes():
    assert derivar("alequizao")[1] != derivar("123456")[1]


def test_id_nao_contem_codigo():
    chave, idg = derivar("alequizao")
    assert len(chave) == 32 and len(idg) == 32
    assert "alequizao" not in idg and b"alequizao" not in chave
    int(idg, 16)  # é hex


def test_codigo_curto():
    assert codigo_curto("123456") is True
    assert codigo_curto("alequizao") is False
    assert codigo_curto("  1234567 ") is True


def _par(chave_a, chave_b):
    na, nb = b"a" * 16, b"b" * 16
    return Sessao(chave_a, na, nb, True), Sessao(chave_b, nb, na, False)


def test_sessao_ida_volta():
    chave = bytes(range(32))
    a, b = _par(chave, chave)
    for i in range(3):
        assert b.decifrar(a.cifrar(b"ola %d" % i)) == b"ola %d" % i
        assert a.decifrar(b.cifrar(b"volta")) == b"volta"


def test_chave_errada_invalido():
    a, b = _par(bytes(32), bytes([1]) * 32)
    with pytest.raises(cripto.Invalido):
        b.decifrar(a.cifrar(b"segredo"))


def test_replay_invalido():
    chave = bytes(range(32))
    a, b = _par(chave, chave)
    c1 = a.cifrar(b"um")
    c2 = a.cifrar(b"dois")
    assert b.decifrar(c2) == b"dois"
    with pytest.raises(cripto.Invalido):
        b.decifrar(c1)  # contador decrescente
    with pytest.raises(cripto.Invalido):
        b.decifrar(c2)  # repetido
    with pytest.raises(cripto.Invalido):
        a.decifrar(a.cifrar(b"eco"))  # a própria direção é recusada
