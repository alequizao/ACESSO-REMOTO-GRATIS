"""KeyboardEvent.code (posição física da tecla no navegador) → (vk, scan, estendida) do Windows.

Usado no controle remoto: a janela /remoto manda o `code` de cada tecla e o agente converte
para a mensagem {"t":"tecla"} que o PC controlado injeta. Teclas "de layout" (letras, números,
pontuação) vão com lay=True: o PC controlado recalcula o vk pelo scan no layout DELE
(ABNT2, US…), assim Ç, acentos e símbolos saem iguais aos de quem está teclando ali.
"""

_LETRAS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                   [0x1E, 0x30, 0x2E, 0x20, 0x12, 0x21, 0x22, 0x23, 0x17, 0x24, 0x25, 0x26, 0x32,
                    0x31, 0x18, 0x19, 0x10, 0x13, 0x1F, 0x14, 0x16, 0x2F, 0x11, 0x2D, 0x15, 0x2C]))

# code: (vk, scan, estendida, layout)
TABELA = {}
for _l, _s in _LETRAS.items():
    TABELA["Key" + _l] = (ord(_l), _s, False, True)
for _i, _d in enumerate("1234567890"):
    TABELA["Digit" + _d] = (ord(_d), 0x02 + _i, False, True)
for _i in range(10):
    TABELA[f"F{_i + 1}"] = (0x70 + _i, 0x3B + _i, False, False)
TABELA.update({
    "F11": (0x7A, 0x57, False, False), "F12": (0x7B, 0x58, False, False),
    "Escape": (0x1B, 0x01, False, False),
    "Backquote": (0xC0, 0x29, False, True), "Minus": (0xBD, 0x0C, False, True),
    "Equal": (0xBB, 0x0D, False, True), "Backspace": (0x08, 0x0E, False, False),
    "Tab": (0x09, 0x0F, False, False), "BracketLeft": (0xDB, 0x1A, False, True),
    "BracketRight": (0xDD, 0x1B, False, True), "Backslash": (0xDC, 0x2B, False, True),
    "CapsLock": (0x14, 0x3A, False, False), "Semicolon": (0xBA, 0x27, False, True),
    "Quote": (0xDE, 0x28, False, True), "Enter": (0x0D, 0x1C, False, False),
    "Comma": (0xBC, 0x33, False, True), "Period": (0xBE, 0x34, False, True),
    "Slash": (0xBF, 0x35, False, True), "Space": (0x20, 0x39, False, False),
    "IntlBackslash": (0xE2, 0x56, False, True), "IntlRo": (0xC1, 0x73, False, True),
    "IntlYen": (0xDC, 0x7D, False, True),
    "ShiftLeft": (0xA0, 0x2A, False, False), "ShiftRight": (0xA1, 0x36, False, False),
    "ControlLeft": (0xA2, 0x1D, False, False), "ControlRight": (0xA3, 0x1D, True, False),
    "AltLeft": (0xA4, 0x38, False, False), "AltRight": (0xA5, 0x38, True, False),
    "MetaLeft": (0x5B, 0x5B, True, False), "MetaRight": (0x5C, 0x5C, True, False),
    "ContextMenu": (0x5D, 0x5D, True, False),
    "PrintScreen": (0x2C, 0x37, True, False), "ScrollLock": (0x91, 0x46, False, False),
    "Pause": (0x13, 0x45, False, False),
    "Insert": (0x2D, 0x52, True, False), "Delete": (0x2E, 0x53, True, False),
    "Home": (0x24, 0x47, True, False), "End": (0x23, 0x4F, True, False),
    "PageUp": (0x21, 0x49, True, False), "PageDown": (0x22, 0x51, True, False),
    "ArrowUp": (0x26, 0x48, True, False), "ArrowDown": (0x28, 0x50, True, False),
    "ArrowLeft": (0x25, 0x4B, True, False), "ArrowRight": (0x27, 0x4D, True, False),
    "NumLock": (0x90, 0x45, True, False), "NumpadDivide": (0x6F, 0x35, True, False),
    "NumpadMultiply": (0x6A, 0x37, False, False), "NumpadSubtract": (0x6D, 0x4A, False, False),
    "NumpadAdd": (0x6B, 0x4E, False, False), "NumpadEnter": (0x0D, 0x1C, True, False),
    "NumpadDecimal": (0x6E, 0x53, False, False), "NumpadComma": (0xC2, 0x7E, False, False),
    "Numpad0": (0x60, 0x52, False, False), "Numpad1": (0x61, 0x4F, False, False),
    "Numpad2": (0x62, 0x50, False, False), "Numpad3": (0x63, 0x51, False, False),
    "Numpad4": (0x64, 0x4B, False, False), "Numpad5": (0x65, 0x4C, False, False),
    "Numpad6": (0x66, 0x4D, False, False), "Numpad7": (0x67, 0x47, False, False),
    "Numpad8": (0x68, 0x48, False, False), "Numpad9": (0x69, 0x49, False, False),
    "AudioVolumeMute": (0xAD, 0x20, True, False), "AudioVolumeDown": (0xAE, 0x2E, True, False),
    "AudioVolumeUp": (0xAF, 0x30, True, False), "MediaPlayPause": (0xB3, 0x22, True, False),
    "MediaTrackNext": (0xB0, 0x19, True, False), "MediaTrackPrevious": (0xB1, 0x10, True, False),
    "MediaStop": (0xB2, 0x24, True, False),
})


def de_codigo(code, baixo):
    """code do navegador → mensagem {"t":"tecla"} pronta para o PC controlado; None se não souber."""
    t = TABELA.get(code) if isinstance(code, str) else None
    if t is None:
        return None
    vk, scan, ext, lay = t
    msg = {"t": "tecla", "vk": vk, "scan": scan, "ext": ext, "baixo": bool(baixo)}
    if lay:
        msg["lay"] = True
    return msg
