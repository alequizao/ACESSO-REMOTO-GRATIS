"""Entrada no Windows via ctypes: ganchos de baixo nível (captura/supressão) e SendInput (injeção).

O módulo importa em qualquer sistema; fora do Windows as funções que tocam a API levantam
RuntimeError. A lógica de decisão dos ganchos (`Ganchos._tratar_mouse/_tratar_tecla`) e os
mapeamentos (`mapear_botao`, `mapear_roda`, `para_absoluto`) são puros e testados no Linux.

Callbacks de `Ganchos` (rodam na thread do gancho — precisam ser RÁPIDOS, o Windows derruba
ganchos que demoram mais que ~300 ms a 1 s; só enfileire e volte):
  ao_mov(pos, delta)          pos=(x,y) do evento; delta=(dx,dy)=pos − cursor atual
  ao_botao(b, baixo)          b ∈ "e","d","m","x1","x2"
  ao_roda(d, h)               d=delta assinado (±120 por dente), h=True se horizontal
  ao_tecla(vk, scan, ext, baixo)
  ao_emergencia()             Ctrl+Alt+Home (sempre; a tecla Home é suprimida)
  ao_fisico()                 opcional; qualquer entrada física enquanto `sendo_controlado`
"""
import atexit
import ctypes
import sys
import threading

EH_WINDOWS = sys.platform == "win32"

# ---------------------------------------------------------------- tipos (fixos, 64 bits ok)
LONG = ctypes.c_int32
DWORD = ctypes.c_uint32
WORD = ctypes.c_uint16
ULONG_PTR = ctypes.c_size_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
LRESULT = ctypes.c_ssize_t
HANDLE = ctypes.c_void_p
BOOL = ctypes.c_int
UINT = ctypes.c_uint32


class POINT(ctypes.Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", LONG), ("dy", LONG), ("mouseData", DWORD), ("dwFlags", DWORD),
                ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", WORD), ("wScan", WORD), ("dwFlags", DWORD), ("time", DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]


class _ENTRADA(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _ENTRADA)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", POINT), ("mouseData", DWORD), ("flags", DWORD), ("time", DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", DWORD), ("scanCode", DWORD), ("flags", DWORD), ("time", DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", HANDLE), ("message", UINT), ("wParam", WPARAM), ("lParam", LPARAM),
                ("time", DWORD), ("pt", POINT), ("lPrivate", DWORD)]


# ---------------------------------------------------------------- constantes
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP = 0x0080, 0x0100
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002
XBUTTON1, XBUTTON2 = 1, 2

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MOUSEMOVE = 0x200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x201, 0x202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x204, 0x205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x207, 0x208
WM_MOUSEWHEEL = 0x20A
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x20B, 0x20C
WM_MOUSEHWHEEL = 0x20E

LLMHF_INJECTED, LLMHF_LOWER_IL_INJECTED = 0x01, 0x02
LLKHF_EXTENDED, LLKHF_LOWER_IL_INJECTED, LLKHF_INJECTED, LLKHF_UP = 0x01, 0x02, 0x10, 0x80

VK_HOME = 0x24
_VK_CTRL = {0x11, 0xA2, 0xA3}
_VK_ALT = {0x12, 0xA4, 0xA5}

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
SPI_SETCURSORS = 0x57
_OCR = (32512, 32513, 32514, 32515, 32516, 32642, 32643, 32644, 32645, 32646,
        32648, 32649, 32650, 32651)

# ---------------------------------------------------------------- mapeamentos puros
_BOTOES = {
    WM_LBUTTONDOWN: ("e", True), WM_LBUTTONUP: ("e", False),
    WM_RBUTTONDOWN: ("d", True), WM_RBUTTONUP: ("d", False),
    WM_MBUTTONDOWN: ("m", True), WM_MBUTTONUP: ("m", False),
}


def _hiword_assinado(v):
    h = (v >> 16) & 0xFFFF
    return h - 0x10000 if h & 0x8000 else h


def mapear_botao(msg_id, mouseData):
    """Mensagem de botão do gancho → (b, baixo); None se não for botão."""
    if msg_id in _BOTOES:
        return _BOTOES[msg_id]
    if msg_id in (WM_XBUTTONDOWN, WM_XBUTTONUP):
        b = "x2" if ((mouseData >> 16) & 0xFFFF) == XBUTTON2 else "x1"
        return (b, msg_id == WM_XBUTTONDOWN)
    return None


def mapear_roda(msg_id, mouseData):
    """Mensagem de roda do gancho → (delta assinado, horizontal); None se não for roda."""
    if msg_id == WM_MOUSEWHEEL:
        return (_hiword_assinado(mouseData), False)
    if msg_id == WM_MOUSEHWHEEL:
        return (_hiword_assinado(mouseData), True)
    return None


def para_absoluto(x, y, tela):
    """Pixel (x,y) → coordenada 0..65535 da área de trabalho virtual (limitado às bordas)."""
    vx, vy, vw, vh = tela
    x = min(max(x, vx), vx + vw - 1)
    y = min(max(y, vy), vy + vh - 1)
    nx = round((x - vx) * 65535 / max(vw - 1, 1))
    ny = round((y - vy) * 65535 / max(vh - 1, 1))
    return (nx, ny)


def coord_primaria(x, y, primaria):
    """Controle remoto: (x,y) em 0..1 sobre o monitor principal → pixel (limitado às bordas)."""
    px, py, pw, ph = primaria
    x = min(max(float(x), 0.0), 1.0)
    y = min(max(float(y), 0.0), 1.0)
    return (px + min(int(x * pw), pw - 1), py + min(int(y * ph), ph - 1))


# ---------------------------------------------------------------- DLLs (protegidas)
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
HOOKPROC = _WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)

user32 = kernel32 = None
if EH_WINDOWS:
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (AttributeError, OSError):
        user32 = kernel32 = None


def _tipos(f, args, res):
    f.argtypes = args
    f.restype = res


if user32 is not None:
    _tipos(user32.SetWindowsHookExW, [ctypes.c_int, HOOKPROC, HANDLE, DWORD], HANDLE)
    _tipos(user32.UnhookWindowsHookEx, [HANDLE], BOOL)
    _tipos(user32.CallNextHookEx, [HANDLE, ctypes.c_int, WPARAM, LPARAM], LRESULT)
    _tipos(user32.GetMessageW, [ctypes.POINTER(MSG), HANDLE, UINT, UINT], BOOL)
    _tipos(user32.TranslateMessage, [ctypes.POINTER(MSG)], BOOL)
    _tipos(user32.DispatchMessageW, [ctypes.POINTER(MSG)], LRESULT)
    _tipos(user32.PostThreadMessageW, [DWORD, UINT, WPARAM, LPARAM], BOOL)
    _tipos(user32.SendInput, [UINT, ctypes.POINTER(INPUT), ctypes.c_int], UINT)
    _tipos(user32.GetCursorPos, [ctypes.POINTER(POINT)], BOOL)
    _tipos(user32.SetCursorPos, [ctypes.c_int, ctypes.c_int], BOOL)
    _tipos(user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)
    _tipos(user32.MapVirtualKeyExW, [UINT, UINT, HANDLE], UINT)
    _tipos(user32.GetForegroundWindow, [], HANDLE)
    _tipos(user32.GetWindowThreadProcessId, [HANDLE, ctypes.c_void_p], DWORD)
    _tipos(user32.GetKeyboardLayout, [DWORD], HANDLE)
    _tipos(user32.CreateCursor, [HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_void_p, ctypes.c_void_p], HANDLE)
    _tipos(user32.SetSystemCursor, [HANDLE, DWORD], BOOL)
    _tipos(user32.SystemParametersInfoW, [UINT, UINT, ctypes.c_void_p, UINT], BOOL)
    _tipos(kernel32.GetModuleHandleW, [ctypes.c_wchar_p], HANDLE)
    _tipos(kernel32.GetCurrentThreadId, [], DWORD)
    # DPI: per-monitor v2 (-4); fallback para o antigo SetProcessDPIAware
    try:
        _tipos(user32.SetProcessDpiAwarenessContext, [ctypes.c_ssize_t], BOOL)
        if not user32.SetProcessDpiAwarenessContext(-4):
            raise OSError
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _exigir():
    if user32 is None:
        raise RuntimeError("win_entrada: só funciona no Windows")


# ---------------------------------------------------------------- cursor e tela
def pos_cursor():
    _exigir()
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


def por_cursor(x, y):
    _exigir()
    user32.SetCursorPos(int(x), int(y))


def tela_virtual():
    """(x, y, largura, altura) da área de trabalho virtual (todos os monitores)."""
    _exigir()
    g = user32.GetSystemMetrics
    return (g(SM_XVIRTUALSCREEN), g(SM_YVIRTUALSCREEN),
            g(SM_CXVIRTUALSCREEN), g(SM_CYVIRTUALSCREEN))


def tela_primaria():
    """(x, y, largura, altura) do monitor principal (sempre começa em 0,0)."""
    _exigir()
    return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def vk_do_scan(scan, padrao):
    """vk da tecla `scan` no layout de teclado da janela em foco deste PC (MAPVK_VSC_TO_VK)."""
    _exigir()
    try:
        tid = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        hkl = user32.GetKeyboardLayout(tid)
    except Exception:
        hkl = None
    vk = user32.MapVirtualKeyExW(int(scan) & 0xFF, 1, hkl)
    return vk or padrao


_cursor_oculto = False
_trava_cursor = threading.Lock()


def ocultar_cursor(estacionar=None):
    """Troca os cursores do sistema por um transparente. `estacionar=(x,y)` posiciona antes."""
    global _cursor_oculto
    _exigir()
    if estacionar is not None:
        por_cursor(*estacionar)
    with _trava_cursor:
        if _cursor_oculto:
            return
        e = (ctypes.c_ubyte * 128)(*([0xFF] * 128))   # máscara AND: tudo transparente
        x = (ctypes.c_ubyte * 128)()                   # máscara XOR: nada
        inst = kernel32.GetModuleHandleW(None)
        for ocr in _OCR:
            # SetSystemCursor destrói o cursor recebido → um novo para cada OCR
            c = user32.CreateCursor(inst, 0, 0, 32, 32, e, x)
            if c:
                user32.SetSystemCursor(c, ocr)
        _cursor_oculto = True


def mostrar_cursor():
    """Restaura os cursores do sistema. Seguro chamar quantas vezes quiser (e fora do Windows)."""
    global _cursor_oculto
    if user32 is None:
        return
    with _trava_cursor:
        if _cursor_oculto:
            user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0)
            _cursor_oculto = False


atexit.register(mostrar_cursor)


# ---------------------------------------------------------------- injeção (SendInput)
def _enviar(*entradas):
    _exigir()
    n = len(entradas)
    arr = (INPUT * n)(*entradas)
    return user32.SendInput(n, arr, ctypes.sizeof(INPUT))


def _mouse(flags, dx=0, dy=0, dados=0):
    i = INPUT(type=INPUT_MOUSE)
    i.mi = MOUSEINPUT(dx, dy, dados & 0xFFFFFFFF, flags, 0, 0)
    return i


def injetar_mov(dx, dy):
    """Move o cursor (dx,dy) pixels. Usa absoluto (pos atual + delta) para fugir da aceleração."""
    _exigir()
    x, y = pos_cursor()
    nx, ny = para_absoluto(x + int(dx), y + int(dy), tela_virtual())
    return _enviar(_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                          nx, ny))


def injetar_abs(x, y, primaria=None):
    """Controle remoto: põe o ponteiro em (x,y) 0..1 do monitor principal."""
    _exigir()
    px, py = coord_primaria(x, y, primaria or tela_primaria())
    nx, ny = para_absoluto(px, py, tela_virtual())
    return _enviar(_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                          nx, ny))


_FLAGS_BOTAO = {
    "e": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0),
    "d": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
    "m": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
    "x1": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON1),
    "x2": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON2),
}


def injetar_botao(b, baixo):
    _exigir()
    desce, sobe, dados = _FLAGS_BOTAO[b]
    return _enviar(_mouse(desce if baixo else sobe, dados=dados))


def injetar_roda(d, h=False):
    _exigir()
    return _enviar(_mouse(MOUSEEVENTF_HWHEEL if h else MOUSEEVENTF_WHEEL, dados=int(d)))


def injetar_tecla(vk, scan, ext, baixo):
    _exigir()
    flags = (KEYEVENTF_EXTENDEDKEY if ext else 0) | (0 if baixo else KEYEVENTF_KEYUP)
    i = INPUT(type=INPUT_KEYBOARD)
    i.ki = KEYBDINPUT(int(vk) & 0xFFFF, int(scan) & 0xFFFF, flags, 0, 0)
    return _enviar(i)


KEYEVENTF_UNICODE = 0x0004


def injetar_texto(txt):
    """Digita texto pronto (teclado do celular, 1.5.0): KEYEVENTF_UNICODE, independe do layout."""
    _exigir()
    entradas = []
    for ch in str(txt).replace("\r\n", "\n"):
        if ch == "\n":
            for baixo in (True, False):
                i = INPUT(type=INPUT_KEYBOARD)
                i.ki = KEYBDINPUT(0x0D, 0x1C, 0 if baixo else KEYEVENTF_KEYUP, 0, 0)
                entradas.append(i)
            continue
        b = ch.encode("utf-16-le")
        for k in range(0, len(b), 2):  # fora do BMP (emoji) vão os dois substitutos
            u = int.from_bytes(b[k:k + 2], "little")
            for baixo in (True, False):
                i = INPUT(type=INPUT_KEYBOARD)
                i.ki = KEYBDINPUT(0, u, KEYEVENTF_UNICODE | (0 if baixo else KEYEVENTF_KEYUP), 0, 0)
                entradas.append(i)
    return _enviar(*entradas) if entradas else 0


# ---------------------------------------------------------------- ganchos
def _chamar(f, *a):
    if f is None:
        return
    try:
        f(*a)
    except Exception:
        pass  # erro no callback nunca derruba o gancho do sistema


class Ganchos:
    """Ganchos WH_MOUSE_LL + WH_KEYBOARD_LL numa thread própria.

    capturando=True        → eventos físicos são suprimidos (hook devolve 1) e só vão aos callbacks.
    sendo_controlado=True  → toda entrada física chama ao_fisico() (regra "físico local ganha").
    Eventos injetados (SendInput, inclusive os nossos) são ignorados e passam adiante.
    """

    def __init__(self, ao_mov, ao_botao, ao_roda, ao_tecla, ao_emergencia, ao_fisico=None):
        self.ao_mov = ao_mov
        self.ao_botao = ao_botao
        self.ao_roda = ao_roda
        self.ao_tecla = ao_tecla
        self.ao_emergencia = ao_emergencia
        self.ao_fisico = ao_fisico
        self.capturando = False
        self.sendo_controlado = False
        self._pos = pos_cursor
        self._ctrl = set()
        self._alt = set()
        self._home_engolido = False
        self._thread = None
        self._tid = 0
        self._hooks = []
        self._pronto = threading.Event()
        # referências fixas: o GC não pode coletar os callbacks enquanto o hook existir
        self._proc_mouse_c = HOOKPROC(self._proc_mouse)
        self._proc_tecla_c = HOOKPROC(self._proc_tecla)

    # ---- lógica pura (testada no Linux); devolve True = suprimir
    def _tratar_mouse(self, msg, x, y, dados, flags):
        if flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED):
            return False
        if self.sendo_controlado:
            _chamar(self.ao_fisico)
        if msg == WM_MOUSEMOVE:
            try:
                cx, cy = self._pos()
            except Exception:
                cx, cy = x, y
            _chamar(self.ao_mov, (x, y), (x - cx, y - cy))
        else:
            b = mapear_botao(msg, dados)
            if b is not None:
                _chamar(self.ao_botao, *b)
            else:
                r = mapear_roda(msg, dados)
                if r is not None:
                    _chamar(self.ao_roda, *r)
        return bool(self.capturando)

    def _tratar_tecla(self, msg, vk, scan, flags):
        if flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED):
            return False
        baixo = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if self.sendo_controlado:
            _chamar(self.ao_fisico)
        for grupo, vks in ((self._ctrl, _VK_CTRL), (self._alt, _VK_ALT)):
            if vk in vks:
                (grupo.add if baixo else grupo.discard)(vk)
        if vk == VK_HOME:
            if baixo and self._ctrl and self._alt:
                self._home_engolido = True
                _chamar(self.ao_emergencia)
                return True
            if not baixo and self._home_engolido:
                self._home_engolido = False
                return True
        _chamar(self.ao_tecla, vk, scan, bool(flags & LLKHF_EXTENDED), baixo)
        return bool(self.capturando)

    # ---- procedimentos nativos
    def _proc_mouse(self, n, wparam, lparam):
        try:
            if n == 0:
                s = MSLLHOOKSTRUCT.from_address(lparam)
                if self._tratar_mouse(int(wparam), s.pt.x, s.pt.y, s.mouseData, s.flags):
                    return 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, n, wparam, lparam)

    def _proc_tecla(self, n, wparam, lparam):
        try:
            if n == 0:
                s = KBDLLHOOKSTRUCT.from_address(lparam)
                if self._tratar_tecla(int(wparam), s.vkCode, s.scanCode, s.flags):
                    return 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, n, wparam, lparam)

    def _laco(self):
        self._tid = kernel32.GetCurrentThreadId()
        inst = kernel32.GetModuleHandleW(None)
        hm = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc_mouse_c, inst, 0)
        ht = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc_tecla_c, inst, 0)
        self._hooks = [h for h in (hm, ht) if h]
        self.erro = None if (hm and ht) else ctypes.get_last_error()
        self._pronto.set()
        msg = MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for h in self._hooks:
                user32.UnhookWindowsHookEx(h)
            self._hooks = []

    def iniciar(self):
        """Instala os ganchos numa thread daemon. Levanta OSError se o Windows recusar."""
        _exigir()
        if self._thread and self._thread.is_alive():
            return
        self._pronto.clear()
        self._thread = threading.Thread(target=self._laco, name="ganchos", daemon=True)
        self._thread.start()
        self._pronto.wait(5)
        if getattr(self, "erro", None) is not None:
            self.parar()
            raise OSError("SetWindowsHookExW falhou (erro %s)" % self.erro)

    def parar(self):
        self.capturando = False
        if self._thread and self._thread.is_alive() and self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(2)
        self._thread = None
