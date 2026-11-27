import asyncio

import pytest

import protocolo as p

EXEMPLOS = [
    {"t": "ola", "id": "a1b2c3d4e5f6", "nome": "NITRO", "versao": "1.0.0", "tela": [-1366, 0, 1366, 768]},
    {"t": "bate"},
    {"t": "entra", "lado": "esq", "y": 0.5},
    {"t": "mov", "dx": -3, "dy": 7},
    {"t": "bot", "b": "x2", "baixo": True},
    {"t": "roda", "d": -120, "h": False},
    {"t": "tecla", "vk": 0x41, "scan": 30, "ext": False, "baixo": True},
    {"t": "saiu", "lado": "dir", "y": 0.25},
    {"t": "solta"},
    {"t": "arranjo", "ordem": ["a", "b"], "ts": 1764150000.5},
    {"t": "oi", "grupo": "0" * 32, "nonce": "ab" * 16},
]


@pytest.mark.parametrize("msg", EXEMPLOS, ids=[m["t"] for m in EXEMPLOS])
def test_ida_e_volta(msg):
    b = p.codificar(msg)
    assert b" " not in b  # JSON compacto
    assert p.decodificar(b) == msg


def test_tipo_desconhecido():
    with pytest.raises(ValueError):
        p.decodificar(b'{"t":"xyz"}')
    with pytest.raises(ValueError):
        p.codificar({"t": "xyz"})
    with pytest.raises(ValueError):
        p.decodificar(b"[1,2]")


class _Escritor:
    def __init__(self):
        self.buf = bytearray()

    def write(self, b):
        self.buf += b


async def test_quadro_ida_e_volta():
    w = _Escritor()
    p.escrever_quadro(w, b"abc")
    p.escrever_quadro(w, b"")
    r = asyncio.StreamReader()
    r.feed_data(bytes(w.buf))
    assert await p.ler_quadro(r) == b"abc"
    assert await p.ler_quadro(r) == b""


async def test_quadro_grande_recusado():
    r = asyncio.StreamReader()
    r.feed_data((65537).to_bytes(4, "big") + b"x" * 10)
    with pytest.raises(ValueError):
        await p.ler_quadro(r)
    with pytest.raises(ValueError):
        p.escrever_quadro(_Escritor(), b"x" * 65537)
