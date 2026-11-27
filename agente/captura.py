"""Captura da tela principal para o controle remoto.

1º DXGI Desktop Duplication (ctypes puro, sem comtypes): a placa de vídeo diz quando a tela
   mudou, então só codificamos quadros novos. 2º reserva GDI (PIL.ImageGrab/BitBlt) com
   comparação de conteúdo. O JPEG sai do Pillow, com qualidade/escala ajustadas pela latência
   (`Qualidade`, lógica pura testada no Linux).

Tudo de uma captura roda numa thread só (objetos COM não trocam de thread).
"""
import ctypes
import io
import logging
import sys
import zlib

log = logging.getLogger("mouse.captura")
EH_WINDOWS = sys.platform == "win32"


# ======================================================================== qualidade adaptativa
class Qualidade:
    """Ajusta qualidade JPEG e escala pelo tempo de ida e volta (envio → confirmação do quadro).

    Acima de `lento_ms`: piora rápido (qualidade, depois escala). Abaixo de `rapido_ms` por
    alguns quadros seguidos: melhora devagar. Assim a imagem fica fluida mesmo em Wi-Fi ruim.
    """
    # resolução sempre cheia: o usuário precisa LER a tela remota. Em rede lenta cai a taxa de quadros, não a nitidez.
    ESCALAS = (1.0,)

    def __init__(self, q=80, *, q_min=60, q_max=90, lento_ms=120.0, rapido_ms=50.0, calmo=8, escalas=None):
        if escalas:
            self.ESCALAS = tuple(escalas)  # navegador pela internet (1.5.1): pode reduzir a imagem
        self.q, self.q_min, self.q_max = q, q_min, q_max
        self.nivel = 0  # índice em ESCALAS
        self.lento_ms, self.rapido_ms, self.calmo = lento_ms, rapido_ms, calmo
        self._bons = 0
        self.rtt_ms = None

    @property
    def escala(self):
        return self.ESCALAS[self.nivel]

    def medir(self, rtt_ms):
        self.rtt_ms = rtt_ms if self.rtt_ms is None else self.rtt_ms * 0.7 + rtt_ms * 0.3
        r = self.rtt_ms
        if r > self.lento_ms:
            self._bons = 0
            if self.q > self.q_min:
                self.q = max(self.q_min, self.q - (15 if r > 2 * self.lento_ms else 8))
            elif self.nivel < len(self.ESCALAS) - 1:
                self.nivel += 1
                self.q = min(self.q_max, self.q + 15)
                self.rtt_ms = None  # recomeça a média com a escala nova
        elif r < self.rapido_ms:
            self._bons += 1
            if self._bons >= self.calmo:
                self._bons = 0
                if self.nivel > 0 and self.q >= 60:
                    self.nivel -= 1
                    self.q = max(self.q_min, self.q - 10)
                elif self.q < self.q_max:
                    self.q = min(self.q_max, self.q + 5)
        else:
            self._bons = 0


def codificar_jpeg(largura, altura, passo, bgra, qualidade, escala=1.0):
    """Buffer BGRA (passo = bytes por linha) → (jpeg, largura, altura) já na escala pedida."""
    from PIL import Image
    img = Image.frombuffer("RGB", (largura, altura), bgra, "raw", "BGRX", passo, 1)
    if escala < 0.999:
        fator = round(1 / escala)
        if abs(fator * escala - 1) < 0.01 and fator > 1:
            img = img.reduce(fator)
        else:
            img = img.resize((max(1, int(largura * escala)), max(1, int(altura * escala))),
                             Image.BILINEAR)
    saida = io.BytesIO()
    img.save(saida, "JPEG", quality=int(qualidade), optimize=False, subsampling=0)  # 4:4:4 = letras nítidas
    return saida.getvalue(), img.width, img.height


# ======================================================================== COM via vtable
if EH_WINDOWS:
    _FUNC = ctypes.WINFUNCTYPE
else:  # importável no Linux (testes)
    _FUNC = ctypes.CFUNCTYPE

HRESULT = ctypes.c_long
UINT = ctypes.c_uint32
DXGI_ERROR_NOT_FOUND = -2005270526          # 0x887A0002
DXGI_ERROR_WAIT_TIMEOUT = -2005270489       # 0x887A0027
DXGI_ERROR_ACCESS_LOST = -2005270490        # 0x887A0026


class GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16),
                ("d4", ctypes.c_ubyte * 8)]

    @classmethod
    def de(cls, texto):
        h = texto.replace("-", "")
        b = bytes.fromhex(h[16:])
        return cls(int(h[:8], 16), int(h[8:12], 16), int(h[12:16], 16), (ctypes.c_ubyte * 8)(*b))


IID_IDXGIFactory1 = GUID.de("770aae78-f26f-4dba-a829-253c83d1b387")
IID_IDXGIOutput1 = GUID.de("00cddea8-939b-4b83-a340-a685226666cc")
IID_ID3D11Texture2D = GUID.de("6f15aaf2-d208-4e89-9ab4-489535d34f9c")


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long),
                ("bottom", ctypes.c_long)]


class DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", ctypes.c_wchar * 32), ("DesktopCoordinates", RECT),
                ("AttachedToDesktop", ctypes.c_int), ("Rotation", UINT), ("Monitor", ctypes.c_void_p)]


class DXGI_MODE_DESC(ctypes.Structure):
    _fields_ = [("Width", UINT), ("Height", UINT), ("RefNum", UINT), ("RefDen", UINT),
                ("Format", UINT), ("ScanlineOrdering", UINT), ("Scaling", UINT)]


class DXGI_OUTDUPL_DESC(ctypes.Structure):
    _fields_ = [("ModeDesc", DXGI_MODE_DESC), ("Rotation", UINT), ("DesktopImageInSystemMemory", ctypes.c_int)]


class DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
    _fields_ = [("LastPresentTime", ctypes.c_longlong), ("LastMouseUpdateTime", ctypes.c_longlong),
                ("AccumulatedFrames", UINT), ("RectsCoalesced", ctypes.c_int),
                ("ProtectedContentMaskedOut", ctypes.c_int), ("PtrX", ctypes.c_long), ("PtrY", ctypes.c_long),
                ("PtrVisible", ctypes.c_int), ("TotalMetadataBufferSize", UINT),
                ("PointerShapeBufferSize", UINT)]


class D3D11_TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [("Width", UINT), ("Height", UINT), ("MipLevels", UINT), ("ArraySize", UINT),
                ("Format", UINT), ("SampleCount", UINT), ("SampleQuality", UINT), ("Usage", UINT),
                ("BindFlags", UINT), ("CPUAccessFlags", UINT), ("MiscFlags", UINT)]


class D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [("pData", ctypes.c_void_p), ("RowPitch", UINT), ("DepthPitch", UINT)]


def _chamar(obj, indice, *args, tipos=(), res=HRESULT):
    """Chama o método `indice` da vtable do objeto COM `obj` (c_void_p)."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    f = _FUNC(res, ctypes.c_void_p, *tipos)(vtbl[indice])
    return f(obj, *args)


def _ok(hr, onde):
    if hr < 0:
        raise OSError(hr & 0xFFFFFFFF, f"{onde} falhou (0x{hr & 0xFFFFFFFF:08X})")


def _soltar(obj):
    if obj:
        try:
            _chamar(obj, 2, res=ctypes.c_ulong)  # IUnknown::Release
        except Exception:
            pass


_P = ctypes.c_void_p
_PP = ctypes.POINTER(ctypes.c_void_p)


class CapturaDXGI:
    """Desktop Duplication do monitor principal (o que começa em 0,0)."""
    nome = "DXGI"

    def __init__(self):
        if not EH_WINDOWS:
            raise RuntimeError("DXGI só no Windows")
        self._objs = []
        self.largura = self.altura = 0
        self._ultimo = None
        self._abrir()

    def _abrir(self):
        dxgi = ctypes.WinDLL("dxgi")
        d3d11 = ctypes.WinDLL("d3d11")
        fab = _P()
        _ok(dxgi.CreateDXGIFactory1(ctypes.byref(IID_IDXGIFactory1), ctypes.byref(fab)), "CreateDXGIFactory1")
        self._objs.append(fab)
        adaptador = saida = None
        i = 0
        while adaptador is None:
            a = _P()
            hr = _chamar(fab, 7, i, ctypes.byref(a), tipos=(UINT, _PP))  # EnumAdapters
            if hr == DXGI_ERROR_NOT_FOUND:
                break
            _ok(hr, "EnumAdapters")
            j = 0
            while True:
                o = _P()
                hr = _chamar(a, 7, j, ctypes.byref(o), tipos=(UINT, _PP))  # EnumOutputs
                if hr == DXGI_ERROR_NOT_FOUND:
                    break
                _ok(hr, "EnumOutputs")
                d = DXGI_OUTPUT_DESC()
                _chamar(o, 7, ctypes.byref(d), tipos=(ctypes.POINTER(DXGI_OUTPUT_DESC),))  # GetDesc
                r = d.DesktopCoordinates
                if d.AttachedToDesktop and r.left == 0 and r.top == 0:
                    adaptador, saida = a, o
                    break
                _soltar(o)
                j += 1
            if adaptador is None:
                _soltar(a)
            i += 1
        if saida is None:
            raise OSError("monitor principal não encontrado no DXGI")
        self._objs += [adaptador, saida]
        saida1 = _P()
        _ok(_chamar(saida, 0, ctypes.byref(IID_IDXGIOutput1), ctypes.byref(saida1),
                    tipos=(ctypes.POINTER(GUID), _PP)), "QueryInterface(IDXGIOutput1)")
        self._objs.append(saida1)
        disp, ctx, nivel = _P(), _P(), UINT()
        d3d11.D3D11CreateDevice.argtypes = [_P, UINT, _P, UINT, _P, UINT, UINT, _PP,
                                            ctypes.POINTER(UINT), _PP]
        d3d11.D3D11CreateDevice.restype = HRESULT
        _ok(d3d11.D3D11CreateDevice(adaptador, 0, None, 0, None, 0, 7, ctypes.byref(disp),
                                    ctypes.byref(nivel), ctypes.byref(ctx)), "D3D11CreateDevice")
        self._disp, self._ctx = disp, ctx
        self._objs += [disp, ctx]
        dup = _P()
        _ok(_chamar(saida1, 22, disp, ctypes.byref(dup), tipos=(_P, _PP)), "DuplicateOutput")
        self._dup = dup
        self._objs.append(dup)
        dd = DXGI_OUTDUPL_DESC()
        _chamar(dup, 7, ctypes.byref(dd), tipos=(ctypes.POINTER(DXGI_OUTDUPL_DESC),), res=None)
        self.largura, self.altura = dd.ModeDesc.Width, dd.ModeDesc.Height
        td = D3D11_TEXTURE2D_DESC(self.largura, self.altura, 1, 1, 87, 1, 0, 3, 0, 0x20000, 0)
        tex = _P()
        _ok(_chamar(disp, 5, ctypes.byref(td), None, ctypes.byref(tex),
                    tipos=(ctypes.POINTER(D3D11_TEXTURE2D_DESC), _P, _PP)), "CreateTexture2D")
        self._staging = tex
        self._objs.append(tex)

    def pegar(self, espera_ms=100):
        """(largura, altura, passo, bgra) se a tela mudou; None se nada mudou no tempo dado."""
        info = DXGI_OUTDUPL_FRAME_INFO()
        rec = _P()
        hr = _chamar(self._dup, 8, int(espera_ms), ctypes.byref(info), ctypes.byref(rec),
                     tipos=(UINT, ctypes.POINTER(DXGI_OUTDUPL_FRAME_INFO), _PP))
        if hr == DXGI_ERROR_WAIT_TIMEOUT:
            return None
        _ok(hr, "AcquireNextFrame")  # ACCESS_LOST (troca de resolução, UAC…) sobe como OSError
        try:
            if info.LastPresentTime == 0 and self._ultimo is not None:
                return None  # só o ponteiro mexeu
            tex = _P()
            _ok(_chamar(rec, 0, ctypes.byref(IID_ID3D11Texture2D), ctypes.byref(tex),
                        tipos=(ctypes.POINTER(GUID), _PP)), "QueryInterface(Texture2D)")
            try:
                _chamar(self._ctx, 47, self._staging, tex, tipos=(_P, _P), res=None)  # CopyResource
            finally:
                _soltar(tex)
        finally:
            _soltar(rec)
            _chamar(self._dup, 14)  # ReleaseFrame
        m = D3D11_MAPPED_SUBRESOURCE()
        _ok(_chamar(self._ctx, 14, self._staging, 0, 1, 0, ctypes.byref(m),
                    tipos=(_P, UINT, UINT, UINT, ctypes.POINTER(D3D11_MAPPED_SUBRESOURCE))), "Map")
        try:
            dados = ctypes.string_at(m.pData, m.RowPitch * self.altura)
        finally:
            _chamar(self._ctx, 15, self._staging, 0, tipos=(_P, UINT), res=None)  # Unmap
        self._ultimo = (self.largura, self.altura, m.RowPitch, dados)
        return self._ultimo

    def ultimo(self):
        return self._ultimo

    def fechar(self):
        for o in reversed(self._objs):
            _soltar(o)
        self._objs = []


class CapturaGDI:
    """Reserva: BitBlt pelo Pillow; compara o conteúdo para só mandar o que mudou."""
    nome = "GDI"

    def __init__(self):
        from PIL import ImageGrab  # noqa: F401  (falha cedo se não houver)
        import win_entrada as we
        self._ultimo = None
        self._crc = None
        _, _, self.largura, self.altura = we.tela_primaria()

    def pegar(self, espera_ms=100):
        import time
        from PIL import ImageGrab
        import win_entrada as we
        _, _, w, h = we.tela_primaria()
        img = ImageGrab.grab(bbox=(0, 0, w, h))
        dados = img.convert("RGB").tobytes("raw", "BGRX")  # mesmo formato do DXGI
        crc = zlib.crc32(dados)
        self.largura, self.altura = img.width, img.height
        if crc == self._crc and self._ultimo is not None:
            time.sleep(min(espera_ms, 50) / 1000)
            return None
        self._crc = crc
        self._ultimo = (img.width, img.height, img.width * 4, dados)
        return self._ultimo

    def ultimo(self):
        return self._ultimo

    def fechar(self):
        pass


def nova_captura():
    """DXGI se der; senão GDI. Levanta RuntimeError se nenhuma funcionar (ex.: Linux)."""
    if not EH_WINDOWS:
        raise RuntimeError("captura de tela só no Windows")
    try:
        return CapturaDXGI()
    except Exception as e:
        log.warning("DXGI indisponível (%s): usando GDI", e)
    return CapturaGDI()


class Codificador:
    """Manda só o que mudou: compara com o quadro anterior (ImageChops, em C) e codifica o retângulo alterado.

    Digitar ou rolar um texto vira um JPEG pequeno → chega quase na hora. Tela inteira só no começo,
    quando pedem (`cheio=True`) ou quando a mudança é grande.
    """
    BLOCO = 16          # alinhamento do retângulo (blocos JPEG) — sem bordas borradas
    LIMITE_CHEIO = 0.6  # mudou mais que 60% da tela → manda inteira

    def __init__(self):
        self.anterior = None

    def proximo(self, largura, altura, passo, bgra, qualidade, cheio=False, escala=1.0, sub=0):
        """→ None (nada mudou) | ("Q", 0, 0, w, h, jpeg) | ("R", x, y, w, h, jpeg).

        `escala` < 1 reduz a imagem (coordenadas já na escala); `sub`=2 é 4:2:0 (menor, para o celular)."""
        from PIL import Image, ImageChops
        img = Image.frombuffer("RGB", (largura, altura), bgra, "raw", "BGRX", passo, 1)
        if escala < 0.999:
            largura, altura = max(16, int(largura * escala)), max(16, int(altura * escala))
            img = img.resize((largura, altura), Image.Resampling.BILINEAR, reducing_gap=2.0)
        else:
            img = img.copy()
        ant, self.anterior = self.anterior, img
        caixa = None
        if not cheio and ant is not None and ant.size == img.size:
            caixa = ImageChops.difference(ant, img).getbbox()
            if caixa is None:
                return None
            b = self.BLOCO
            x0, y0 = caixa[0] // b * b, caixa[1] // b * b
            x1, y1 = min(largura, -(-caixa[2] // b) * b), min(altura, -(-caixa[3] // b) * b)
            if (x1 - x0) * (y1 - y0) > self.LIMITE_CHEIO * largura * altura:
                caixa = None
            else:
                caixa = (x0, y0, x1, y1)
        parte = img if caixa is None else img.crop(caixa)
        saida = io.BytesIO()
        parte.save(saida, "JPEG", quality=int(qualidade), optimize=False, subsampling=sub)
        if caixa is None:
            return ("Q", 0, 0, largura, altura, saida.getvalue())
        return ("R", caixa[0], caixa[1], caixa[2] - caixa[0], caixa[3] - caixa[1], saida.getvalue())
