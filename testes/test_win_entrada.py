"""Testes da camada Windows que rodam no Linux (só lógica pura, sem chamar a API)."""
import ctypes
import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agente"))

import win_entrada as we  # noqa: E402


def _hiword(v):
    return (v & 0xFFFF) << 16


# ---------- mapear_botao ----------
@pytest.mark.parametrize("msg,dados,esperado", [
    (0x201, 0, ("e", True)),
    (0x202, 0, ("e", False)),
    (0x204, 0, ("d", True)),
    (0x205, 0, ("d", False)),
    (0x207, 0, ("m", True)),
    (0x208, 0, ("m", False)),
    (0x20B, _hiword(1), ("x1", True)),
    (0x20B, _hiword(2), ("x2", True)),
    (0x20C, _hiword(2), ("x2", False)),
])
def test_mapear_botao(msg, dados, esperado):
    assert we.mapear_botao(msg, dados) == esperado


def test_mapear_botao_desconhecido():
    assert we.mapear_botao(0x200, 0) is None


# ---------- mapear_roda ----------
def test_roda_vertical_negativa():
    assert we.mapear_roda(0x20A, _hiword(-120)) == (-120, False)


def test_roda_vertical_positiva():
    assert we.mapear_roda(0x20A, _hiword(240)) == (240, False)


def test_roda_horizontal():
    assert we.mapear_roda(0x20E, _hiword(120)) == (120, True)


def test_roda_desconhecida():
    assert we.mapear_roda(0x201, 0) is None


# ---------- estruturas 64 bits ----------
@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="só 64 bits")
def test_tamanhos_estruturas():
    assert ctypes.sizeof(we.MOUSEINPUT) == 32
    assert ctypes.sizeof(we.KEYBDINPUT) == 24
    assert ctypes.sizeof(we.INPUT) == 40
    assert ctypes.sizeof(we.MSLLHOOKSTRUCT) == 32
    assert ctypes.sizeof(we.KBDLLHOOKSTRUCT) == 24


# ---------- coordenada absoluta ----------
def test_absoluto_cantos():
    tela = (0, 0, 1920, 1080)
    assert we.para_absoluto(0, 0, tela) == (0, 0)
    assert we.para_absoluto(1919, 1079, tela) == (65535, 65535)


def test_absoluto_tela_com_origem_negativa_e_limite():
    tela = (-1920, 0, 3840, 1080)
    assert we.para_absoluto(-1920, 0, tela) == (0, 0)
    assert we.para_absoluto(5000, -50, tela) == (65535, 0)
    nx, _ = we.para_absoluto(0, 0, tela)
    assert abs(nx - 32776) <= 1


# ---------- fora do Windows ----------
@pytest.mark.skipif(sys.platform == "win32", reason="só fora do Windows")
def test_funcoes_windows_levantam_fora_do_windows():
    for f, a in [(we.pos_cursor, ()), (we.tela_virtual, ()), (we.injetar_mov, (1, 1)),
                 (we.injetar_tecla, (65, 30, False, True)), (we.ocultar_cursor, ())]:
        with pytest.raises(RuntimeError):
            f(*a)
    we.mostrar_cursor()  # seguro sempre


# ---------- lógica dos ganchos (sem hook real) ----------
class Registro:
    def __init__(self):
        self.mov, self.bot, self.roda, self.tecla = [], [], [], []
        self.emerg = 0
        self.fis = 0


def _ganchos(cursor=(100, 100)):
    r = Registro()
    g = we.Ganchos(lambda p, d: r.mov.append((p, d)),
                   lambda b, baixo: r.bot.append((b, baixo)),
                   lambda d, h: r.roda.append((d, h)),
                   lambda vk, sc, ext, baixo: r.tecla.append((vk, sc, ext, baixo)),
                   lambda: setattr(r, "emerg", r.emerg + 1),
                   ao_fisico=lambda: setattr(r, "fis", r.fis + 1))
    g._pos = lambda: cursor
    return g, r


def test_mov_sem_captura_passa_e_informa_posicao():
    g, r = _ganchos()
    assert g._tratar_mouse(0x200, 105, 98, 0, 0) is False
    assert r.mov == [((105, 98), (5, -2))]


def test_mov_capturando_suprime_e_da_delta():
    g, r = _ganchos()
    g.capturando = True
    assert g._tratar_mouse(0x200, 103, 100, 0, 0) is True
    assert r.mov == [((103, 100), (3, 0))]


def test_evento_injetado_ignorado():
    g, r = _ganchos()
    g.capturando = True
    assert g._tratar_mouse(0x201, 0, 0, 0, we.LLMHF_INJECTED) is False
    assert g._tratar_tecla(0x100, 65, 30, we.LLKHF_INJECTED) is False
    assert r.bot == [] and r.tecla == []


def test_botao_e_roda():
    g, r = _ganchos()
    g._tratar_mouse(0x20B, 0, 0, _hiword(2), 0)
    g._tratar_mouse(0x20A, 0, 0, _hiword(-120), 0)
    assert r.bot == [("x2", True)]
    assert r.roda == [(-120, False)]


def test_tecla_extendida_e_soltar():
    g, r = _ganchos()
    g._tratar_tecla(0x100, 0x25, 0x4B, we.LLKHF_EXTENDED)
    g._tratar_tecla(0x101, 0x25, 0x4B, we.LLKHF_EXTENDED | we.LLKHF_UP)
    assert r.tecla == [(0x25, 0x4B, True, True), (0x25, 0x4B, True, False)]


def test_emergencia_sem_capturar_suprime_home():
    g, r = _ganchos()
    g._tratar_tecla(0x100, 0xA2, 0x1D, 0)          # LCtrl
    g._tratar_tecla(0x104, 0xA4, 0x38, 0)          # LAlt (syskeydown)
    assert g._tratar_tecla(0x104, 0x24, 0x47, we.LLKHF_EXTENDED) is True
    assert r.emerg == 1
    assert g._tratar_tecla(0x105, 0x24, 0x47, we.LLKHF_EXTENDED | we.LLKHF_UP) is True
    assert (0x24, 0x47, True, True) not in r.tecla


def test_emergencia_capturando():
    g, r = _ganchos()
    g.capturando = True
    g._tratar_tecla(0x100, 0xA3, 0x1D, we.LLKHF_EXTENDED)  # RCtrl
    g._tratar_tecla(0x104, 0xA5, 0x38, we.LLKHF_EXTENDED)  # RAlt
    assert g._tratar_tecla(0x104, 0x24, 0x47, 0) is True
    assert r.emerg == 1


def test_home_sem_modificadoras_nao_e_emergencia():
    g, r = _ganchos()
    g._tratar_tecla(0x100, 0xA2, 0x1D, 0)
    g._tratar_tecla(0x101, 0xA2, 0x1D, we.LLKHF_UP)
    g._tratar_tecla(0x100, 0x24, 0x47, 0)
    assert r.emerg == 0


def test_ao_fisico_quando_sendo_controlado():
    g, r = _ganchos()
    g._tratar_mouse(0x200, 101, 100, 0, 0)
    assert r.fis == 0
    g.sendo_controlado = True
    g._tratar_mouse(0x200, 101, 100, 0, 0)
    g._tratar_tecla(0x100, 65, 30, 0)
    g._tratar_mouse(0x200, 101, 100, 0, we.LLMHF_INJECTED)  # injetado não conta
    assert r.fis == 2


def test_callback_com_erro_nao_derruba():
    g, _ = _ganchos()
    g.ao_mov = lambda p, d: 1 / 0
    g.capturando = True
    assert g._tratar_mouse(0x200, 1, 1, 0, 0) is True
