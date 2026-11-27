import asyncio
import time

import pytest

from arranjo import Arranjo
from controle import Controle
from cripto import derivar
from rede import Rede

CHAVE, GRUPO = bytes(range(32)), "a" * 32  # derivar() é lento de propósito; aqui não precisa
TELA = [0, 0, 1920, 1080]
BASE = 47950  # portas de teste (a real é 47931)


async def esperar(cond, limite=3.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


class Eventos:
    def __init__(self, rede):
        self.msgs, self.entrou, self.saiu = [], [], []
        rede.ao_receber = lambda id, m: self.msgs.append((id, m))
        rede.ao_entrar = lambda id, ola: self.entrou.append((id, ola))
        rede.ao_sair = lambda id: self.saiu.append(id)


@pytest.fixture
async def redes():
    criadas = []

    async def criar(meu_id, porta, chave=CHAVE, grupo=GRUPO, nome=None):
        r = Rede(chave, grupo, meu_id, nome or meu_id.upper(), TELA, porta=porta, host="127.0.0.1")
        await r.iniciar()
        criadas.append(r)
        return r

    yield criar
    for r in criadas:
        await r.parar()


async def test_conecta_e_troca_mensagens(redes):
    a, b = await redes("aaaaaaaaaaaa", BASE), await redes("bbbbbbbbbbbb", BASE + 1)
    ea, eb = Eventos(a), Eventos(b)
    assert await a.conectar("bbbbbbbbbbbb", ["127.0.0.9", "127.0.0.1"], BASE + 1)
    assert await esperar(lambda: ea.entrou and eb.entrou)
    assert ea.entrou[0][0] == "bbbbbbbbbbbb" and ea.entrou[0][1]["tela"] == TELA
    assert eb.entrou[0][1]["nome"] == "AAAAAAAAAAAA"
    assert a.enviar("bbbbbbbbbbbb", {"t": "mov", "dx": 5, "dy": -1})
    assert b.enviar("aaaaaaaaaaaa", {"t": "saiu", "lado": "esq", "y": 0.5})
    assert not a.enviar("cccccccccccc", {"t": "solta"})
    assert await esperar(lambda: eb.msgs and ea.msgs)
    assert eb.msgs == [("aaaaaaaaaaaa", {"t": "mov", "dx": 5, "dy": -1})]
    assert ea.msgs == [("bbbbbbbbbbbb", {"t": "saiu", "lado": "esq", "y": 0.5})]
    assert await esperar(lambda: a.conectados()["bbbbbbbbbbbb"]["latencia_ms"] is not None, 2.5)
    assert a.conectados()["bbbbbbbbbbbb"]["nome"] == "BBBBBBBBBBBB"
    await asyncio.sleep(1.5)  # batimentos mantêm a conexão viva
    assert ea.saiu == [] and eb.saiu == []


async def test_codigo_errado_recusado(redes):
    a, b = await redes("aaaaaaaaaaaa", BASE + 10), await redes("bbbbbbbbbbbb", BASE + 11)
    ea, eb = Eventos(a), Eventos(b)
    assert await a.conectar("bbbbbbbbbbbb", ["127.0.0.1"], BASE + 11)
    chave_x, grupo_x = derivar("outro codigo")
    x = await redes("cccccccccccc", BASE + 12, chave=chave_x, grupo=grupo_x)  # grupo diferente
    y = await redes("dddddddddddd", BASE + 13, chave=bytes(32))  # mesmo grupo, chave falsa
    ex, ey = Eventos(x), Eventos(y)
    assert not await x.conectar("aaaaaaaaaaaa", ["127.0.0.1"], BASE + 10)
    assert not await y.conectar("aaaaaaaaaaaa", ["127.0.0.1"], BASE + 10)
    assert not await a.conectar("dddddddddddd", ["127.0.0.1"], BASE + 13)
    await asyncio.sleep(0.3)
    assert set(a.conectados()) == {"bbbbbbbbbbbb"}
    assert ex.entrou == ey.entrou == [] and x.conectados() == y.conectados() == {}
    assert [i for i, _ in ea.entrou] == ["bbbbbbbbbbbb"] and ea.saiu == []
    assert a.enviar("bbbbbbbbbbbb", {"t": "solta"})  # sessão dos outros continua
    assert await esperar(lambda: eb.msgs == [("aaaaaaaaaaaa", {"t": "solta"})])


async def _proxy(destino_porta, porta):
    """Encaminha TCP e, ao 'congelar', para de repassar sem fechar (Wi-Fi que some)."""
    estado = {"congelado": False}

    async def bombear(r, w):
        try:
            while data := await r.read(65536):
                if estado["congelado"]:
                    continue
                w.write(data)
        except (ConnectionError, asyncio.CancelledError):
            pass

    async def lidar(r1, w1):
        r2, w2 = await asyncio.open_connection("127.0.0.1", destino_porta)
        estado.setdefault("tarefas", []).extend(
            [asyncio.create_task(bombear(r1, w2)), asyncio.create_task(bombear(r2, w1))])

    estado["srv"] = await asyncio.start_server(lidar, "127.0.0.1", porta)
    return estado


async def test_queda_devolve_controle(redes):
    a, b = await redes("aaaaaaaaaaaa", BASE + 20), await redes("bbbbbbbbbbbb", BASE + 21)
    proxy = await _proxy(BASE + 21, BASE + 22)
    controle = Controle("aaaaaaaaaaaa", Arranjo(["aaaaaaaaaaaa", "bbbbbbbbbbbb"]))
    acoes = []
    a.ao_mudo = lambda id: acoes.extend(controle.perdeu(id))  # 3 s mudo: mouse volta para casa
    assert await a.conectar("bbbbbbbbbbbb", ["127.0.0.1"], BASE + 22)
    controle.mov_local((1919, 500), (5, 0), TELA)
    controle.tecla_local(0xA2, 29, False, True)
    assert controle.alvo == "bbbbbbbbbbbb"
    await asyncio.sleep(1.2)
    proxy["congelado"] = True
    t0 = time.monotonic()
    assert await esperar(lambda: controle.alvo is None, 4.0)
    assert time.monotonic() - t0 <= 3.5
    assert acoes == [("local", {"mostrar": True})] and controle.teclas_presas == {}
    assert "bbbbbbbbbbbb" in a.conectados()  # a conexão segue de pé (tolera até 10 s sem batimento)
    for t in proxy["tarefas"]:
        t.cancel()
    proxy["srv"].close()


async def test_sem_conexao_duplicada(redes):
    a, b = await redes("aaaaaaaaaaaa", BASE + 30), await redes("bbbbbbbbbbbb", BASE + 31)
    c = await redes("cccccccccccc", BASE + 32)
    ea, eb = Eventos(a), Eventos(b)
    r = await asyncio.gather(a.conectar("bbbbbbbbbbbb", ["127.0.0.1"], BASE + 31),
                             b.conectar("aaaaaaaaaaaa", ["127.0.0.1"], BASE + 30),
                             c.conectar("aaaaaaaaaaaa", ["127.0.0.1"], BASE + 30),
                             c.conectar("bbbbbbbbbbbb", ["127.0.0.1"], BASE + 31))
    assert all(r)
    assert await a.conectar("bbbbbbbbbbbb", ["127.0.0.1"], BASE + 31)  # já conectado: reaproveita
    await asyncio.sleep(2.5)  # passa o tempo de fechar a conexão sobrando
    assert set(a.conectados()) == {"bbbbbbbbbbbb", "cccccccccccc"}
    assert set(b.conectados()) == {"aaaaaaaaaaaa", "cccccccccccc"}
    assert sorted(i for i, _ in ea.entrou) == ["bbbbbbbbbbbb", "cccccccccccc"]  # uma vez cada
    assert [i for i, _ in eb.entrou].count("aaaaaaaaaaaa") == 1
    assert ea.saiu == [] and eb.saiu == []
    assert a._conns["bbbbbbbbbbbb"].iniciador == "aaaaaaaaaaaa"  # fica a do id menor
    assert b._conns["aaaaaaaaaaaa"].iniciador == "aaaaaaaaaaaa"
    assert a.enviar("bbbbbbbbbbbb", {"t": "solta"}) and b.enviar("aaaaaaaaaaaa", {"t": "solta"})
    assert await esperar(lambda: eb.msgs == [("aaaaaaaaaaaa", {"t": "solta"})]
                         and ea.msgs == [("bbbbbbbbbbbb", {"t": "solta"})])
