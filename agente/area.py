"""Área de transferência do Windows (texto e imagem) para o Alequizão Remoto (1.4.0).

Uma thread só cuida da área de transferência: a cada 0,4 s confere GetClipboardSequenceNumber e, se mudou
por cópia do usuário, chama ao_mudar(formato, dados) com formato "txt" (UTF-8) ou "dib" (imagem CF_DIB crua).
definir(formato, dados) põe o que veio de outro PC (sem eco: o hash do que gravamos é lembrado).
Fora do Windows (testes) existe AreaFalsa com a mesma interface.
"""
import hashlib
import logging
import queue
import sys
import threading
import time

log = logging.getLogger("mouse.area")
CF_UNICODETEXT, CF_DIB = 13, 8
GMEM_MOVEABLE = 0x0002
HWND_MESSAGE = -3
INTERVALO = 0.4
MAX_TEXTO = 4 * 1024 * 1024
MAX_DIB = 64 * 1024 * 1024


def resumo(formato, dados):
    return hashlib.sha256(formato.encode() + b"\0" + dados).hexdigest()


class AreaFalsa:
    """Para testes: guarda o conteúdo na memória; copiar() simula o Ctrl+C do usuário."""

    def __init__(self):
        self.ao_mudar = None
        self.conteudo = None
        self._ultimo = None

    def iniciar(self):
        pass

    def parar(self):
        pass

    def copiar(self, formato, dados):
        self.conteudo = (formato, dados)
        h = resumo(formato, dados)
        if h != self._ultimo and self.ao_mudar:
            self._ultimo = h
            self.ao_mudar(formato, dados)

    def definir(self, formato, dados):
        self._ultimo = resumo(formato, dados)
        self.conteudo = (formato, dados)


class AreaWin:
    def __init__(self):
        self.ao_mudar = None
        self._fila = queue.Queue()
        self._parar = threading.Event()
        self._ultimo = None
        self._thread = None

    def iniciar(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._rodar, name="area", daemon=True)
            self._thread.start()

    def parar(self):
        self._parar.set()

    def definir(self, formato, dados):
        self._fila.put((formato, dados))

    # ------------------------------------------------------------ thread
    def _api(self):
        import ctypes
        from ctypes import wintypes as wt
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.GetClipboardSequenceNumber.restype = wt.DWORD
        u.OpenClipboard.argtypes = [wt.HWND]
        u.OpenClipboard.restype = wt.BOOL
        u.CloseClipboard.restype = wt.BOOL
        u.EmptyClipboard.restype = wt.BOOL
        u.IsClipboardFormatAvailable.argtypes = [wt.UINT]
        u.IsClipboardFormatAvailable.restype = wt.BOOL
        u.GetClipboardData.argtypes = [wt.UINT]
        u.GetClipboardData.restype = wt.HANDLE
        u.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
        u.SetClipboardData.restype = wt.HANDLE
        u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        u.CreateWindowExW.restype = wt.HWND
        k.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
        k.GlobalAlloc.restype = wt.HGLOBAL
        k.GlobalLock.argtypes = [wt.HGLOBAL]
        k.GlobalLock.restype = wt.LPVOID
        k.GlobalUnlock.argtypes = [wt.HGLOBAL]
        k.GlobalUnlock.restype = wt.BOOL
        k.GlobalSize.argtypes = [wt.HGLOBAL]
        k.GlobalSize.restype = ctypes.c_size_t
        k.GlobalFree.argtypes = [wt.HGLOBAL]
        k.GlobalFree.restype = wt.HGLOBAL
        return ctypes, u, k

    def _abrir(self, u, hwnd):
        for _ in range(20):  # outro programa pode estar com ela aberta
            if u.OpenClipboard(hwnd):
                return True
            time.sleep(0.05)
        return False

    def _ler(self, ctypes, u, k, hwnd):
        if not self._abrir(u, hwnd):
            return None
        try:
            if u.IsClipboardFormatAvailable(CF_UNICODETEXT):
                h = u.GetClipboardData(CF_UNICODETEXT)
                p = k.GlobalLock(h) if h else None
                if p:
                    try:
                        n = k.GlobalSize(h) // 2
                        txt = ctypes.wstring_at(p, n).split("\0", 1)[0]
                    finally:
                        k.GlobalUnlock(h)
                    dados = txt.encode("utf-8", "replace")
                    return ("txt", dados) if 0 < len(dados) <= MAX_TEXTO else None
            if u.IsClipboardFormatAvailable(CF_DIB):
                h = u.GetClipboardData(CF_DIB)
                p = k.GlobalLock(h) if h else None
                if p:
                    try:
                        n = k.GlobalSize(h)
                        dados = ctypes.string_at(p, n) if 40 <= n <= MAX_DIB else None
                    finally:
                        k.GlobalUnlock(h)
                    return ("dib", dados) if dados else None
            return None
        finally:
            u.CloseClipboard()

    def _gravar(self, ctypes, u, k, hwnd, formato, dados):
        if formato == "txt":
            bruto, cf = (dados.decode("utf-8", "replace") + "\0").encode("utf-16-le"), CF_UNICODETEXT
        elif formato == "dib":
            bruto, cf = dados, CF_DIB
        else:
            return False
        if not self._abrir(u, hwnd):
            return False
        try:
            u.EmptyClipboard()
            h = k.GlobalAlloc(GMEM_MOVEABLE, len(bruto))
            if not h:
                return False
            p = k.GlobalLock(h)
            ctypes.memmove(p, bruto, len(bruto))
            k.GlobalUnlock(h)
            if not u.SetClipboardData(cf, h):
                k.GlobalFree(h)
                return False
            return True
        finally:
            u.CloseClipboard()

    def _rodar(self):
        try:
            ctypes, u, k = self._api()
            # janela invisível só de mensagens: SetClipboardData precisa de um dono
            hwnd = u.CreateWindowExW(0, "STATIC", "AlequizaoRemotoArea", 0, 0, 0, 0, 0, HWND_MESSAGE,
                                     None, None, None)
            seq = u.GetClipboardSequenceNumber()
        except Exception:
            log.exception("área de transferência indisponível")
            return
        while not self._parar.is_set():
            try:
                formato, dados = self._fila.get(timeout=INTERVALO)
                self._ultimo = resumo(formato, dados)
                if self._gravar(ctypes, u, k, hwnd, formato, dados):
                    seq = u.GetClipboardSequenceNumber()
                continue
            except queue.Empty:
                pass
            except Exception:
                log.exception("gravar área de transferência")
            try:
                s = u.GetClipboardSequenceNumber()
                if s == seq:
                    continue
                seq = s
                lido = self._ler(ctypes, u, k, hwnd)
                if not lido:
                    continue
                h = resumo(*lido)
                if h == self._ultimo:
                    continue  # é o que veio de outro PC: não devolve
                self._ultimo = h
                if self.ao_mudar:
                    self.ao_mudar(*lido)
            except Exception:
                log.exception("ler área de transferência")
                time.sleep(1)


def criar():
    return AreaWin() if sys.platform == "win32" else AreaFalsa()
