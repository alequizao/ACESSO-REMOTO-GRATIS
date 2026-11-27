"""Aviso discreto "Controlado por <nome>" no topo da tela do PC controlado.

Janela própria (ctypes): sempre por cima, semitransparente, não pega foco nem clique
(WS_EX_TRANSPARENT) e fica de fora da captura (WDA_EXCLUDEFROMCAPTURE), então quem controla
não vê a faixa. Roda numa thread com laço de mensagens própria. Fora do Windows não faz nada.
"""
import ctypes
import logging
import sys
import threading

log = logging.getLogger("mouse.aviso")
EH_WINDOWS = sys.platform == "win32"

if EH_WINDOWS:
    from ctypes import wintypes as wt
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                    ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                    ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

    class PAINTSTRUCT(ctypes.Structure):
        _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT), ("fRestore", wt.BOOL),
                    ("fIncUpdate", wt.BOOL), ("rgbReserved", ctypes.c_byte * 32)]

    def _t(f, a, r):
        f.argtypes, f.restype = a, r

    _t(user32.DefWindowProcW, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM], LRESULT)
    _t(user32.RegisterClassExW, [ctypes.POINTER(WNDCLASSEXW)], wt.ATOM)
    _t(user32.CreateWindowExW, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID], wt.HWND)
    _t(user32.SetLayeredWindowAttributes, [wt.HWND, wt.COLORREF, wt.BYTE, wt.DWORD], wt.BOOL)
    _t(user32.SetWindowDisplayAffinity, [wt.HWND, wt.DWORD], wt.BOOL)
    _t(user32.ShowWindow, [wt.HWND, ctypes.c_int], wt.BOOL)
    _t(user32.DestroyWindow, [wt.HWND], wt.BOOL)
    _t(user32.PostMessageW, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM], wt.BOOL)
    _t(user32.GetMessageW, [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT], wt.BOOL)
    _t(user32.TranslateMessage, [ctypes.POINTER(wt.MSG)], wt.BOOL)
    _t(user32.DispatchMessageW, [ctypes.POINTER(wt.MSG)], LRESULT)
    _t(user32.BeginPaint, [wt.HWND, ctypes.POINTER(PAINTSTRUCT)], wt.HDC)
    _t(user32.EndPaint, [wt.HWND, ctypes.POINTER(PAINTSTRUCT)], wt.BOOL)
    _t(user32.GetClientRect, [wt.HWND, ctypes.POINTER(wt.RECT)], wt.BOOL)
    _t(user32.FillRect, [wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH], ctypes.c_int)
    _t(user32.DrawTextW, [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT], ctypes.c_int)
    _t(user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)
    _t(user32.PostQuitMessage, [ctypes.c_int], None)
    _t(gdi32.CreateSolidBrush, [wt.COLORREF], wt.HBRUSH)
    _t(gdi32.SetTextColor, [wt.HDC, wt.COLORREF], wt.COLORREF)
    _t(gdi32.SetBkMode, [wt.HDC, ctypes.c_int], ctypes.c_int)
    _t(gdi32.SelectObject, [wt.HDC, wt.HGDIOBJ], wt.HGDIOBJ)
    _t(gdi32.DeleteObject, [wt.HGDIOBJ], wt.BOOL)
    _t(gdi32.CreateFontW, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR], wt.HFONT)
    _t(kernel32.GetModuleHandleW, [wt.LPCWSTR], wt.HMODULE)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x8, 0x20, 0x80
WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80000, 0x08000000
WM_PAINT, WM_CLOSE, WM_DESTROY = 0x000F, 0x0010, 0x0002
LWA_ALPHA, WDA_EXCLUDEFROMCAPTURE = 0x2, 0x11
COR_FUNDO = 0x00EB6325   # #2563EB em COLORREF (0x00BBGGRR)
COR_TEXTO = 0x00FFFFFF
LARGURA, ALTURA = 300, 30


class Aviso:
    def __init__(self):
        self._hwnd = None
        self._thread = None
        self._texto = ""
        self._trava = threading.Lock()
        self._proc = WNDPROC(self._wndproc) if EH_WINDOWS else None
        self._classe = None

    def mostrar(self, texto):
        if not EH_WINDOWS:
            return
        with self._trava:
            self.esconder_sem_trava()
            self._texto = texto
            pronto = threading.Event()
            self._thread = threading.Thread(target=self._laco, args=(pronto,), name="aviso", daemon=True)
            self._thread.start()
            pronto.wait(2)

    def esconder(self):
        if not EH_WINDOWS:
            return
        with self._trava:
            self.esconder_sem_trava()

    def esconder_sem_trava(self):
        h, t = self._hwnd, self._thread
        self._hwnd = self._thread = None
        if h:
            user32.PostMessageW(h, WM_CLOSE, 0, 0)
        if t:
            t.join(2)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_PAINT:
                ps = PAINTSTRUCT()
                hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
                r = wt.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(r))
                pincel = gdi32.CreateSolidBrush(COR_FUNDO)
                user32.FillRect(hdc, ctypes.byref(r), pincel)
                gdi32.DeleteObject(pincel)
                fonte = gdi32.CreateFontW(-15, 0, 0, 0, 600, 0, 0, 0, 0, 0, 0, 5, 0, "Segoe UI")
                velha = gdi32.SelectObject(hdc, fonte)
                gdi32.SetTextColor(hdc, COR_TEXTO)
                gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
                user32.DrawTextW(hdc, self._texto, -1, ctypes.byref(r), 0x1 | 0x4 | 0x20 | 0x8000)
                gdi32.SelectObject(hdc, velha)
                gdi32.DeleteObject(fonte)
                user32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _laco(self, pronto):
        try:
            inst = kernel32.GetModuleHandleW(None)
            if self._classe is None:
                wc = WNDCLASSEXW()
                wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
                wc.lpfnWndProc = self._proc
                wc.hInstance = inst
                wc.lpszClassName = "AlequizaoMouseAviso"
                user32.RegisterClassExW(ctypes.byref(wc))  # se já existir, segue
                self._classe = wc
            largura_tela = user32.GetSystemMetrics(0)
            h = user32.CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE,
                "AlequizaoMouseAviso", "Alequizão Remoto", WS_POPUP,
                (largura_tela - LARGURA) // 2, 0, LARGURA, ALTURA, None, None, inst, None)
            if not h:
                raise OSError(ctypes.get_last_error())
            user32.SetLayeredWindowAttributes(h, 0, 215, LWA_ALPHA)
            user32.SetWindowDisplayAffinity(h, WDA_EXCLUDEFROMCAPTURE)  # Windows 10 2004+; senão ignora
            user32.ShowWindow(h, 4)  # SW_SHOWNOACTIVATE
            self._hwnd = h
        except Exception as e:
            log.warning("aviso na tela indisponível: %s", e)
            pronto.set()
            return
        pronto.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
