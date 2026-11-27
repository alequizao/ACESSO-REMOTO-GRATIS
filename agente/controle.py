"""Máquinas de estado: Controle (PC com o mouse físico) e Alvo (PC sendo controlado).

Ações devolvidas: lista de (destino, msg). destino = id de outro PC (enviar pela Rede)
ou "local" (ocultar/mostrar o ponteiro deste PC).
"""
from arranjo import OPOSTO, Arranjo, borda_saida, y_abs, y_rel

# Shift, Ctrl, Alt (genéricos e esquerdo/direito) e Win
MODIFICADORAS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}


class Controle:
    def __init__(self, meu_id: str, arranjo: Arranjo):
        self.meu_id = meu_id
        self.arranjo = arranjo
        self.alvo: str | None = None
        self.teclas_presas: dict[int, tuple[int, bool]] = {}  # vk -> (scan, ext) enviadas ao alvo

    def _soltar(self) -> list:
        acoes = [(self.alvo, {"t": "tecla", "vk": vk, "scan": s, "ext": e, "baixo": False})
                 for vk, (s, e) in self.teclas_presas.items()]
        self.teclas_presas = {}
        return acoes

    def _voltar(self, avisar_alvo: bool) -> list:
        if self.alvo is None:
            return []
        acoes = (self._soltar() + [(self.alvo, {"t": "solta"})]) if avisar_alvo else []
        self.teclas_presas = {}
        self.alvo = None
        return acoes

    def mov_local(self, pos, delta, tela) -> list:
        if self.alvo is not None:
            return [(self.alvo, {"t": "mov", "dx": delta[0], "dy": delta[1]})]
        lado = borda_saida(pos, delta, tela)
        viz = self.arranjo.vizinho(self.meu_id, lado) if lado else None
        if viz is None:
            return []
        self.alvo = viz
        return [(viz, {"t": "entra", "lado": OPOSTO[lado], "y": y_rel(pos[1], tela)}),
                ("local", {"ocultar": True})]

    def botao_local(self, b: str, baixo: bool) -> list:
        return [] if self.alvo is None else [(self.alvo, {"t": "bot", "b": b, "baixo": baixo})]

    def roda_local(self, d: int, h: bool) -> list:
        return [] if self.alvo is None else [(self.alvo, {"t": "roda", "d": d, "h": h})]

    def tecla_local(self, vk: int, scan: int, ext: bool, baixo: bool) -> list:
        if self.alvo is None:
            return []
        if vk in MODIFICADORAS:
            if baixo:
                self.teclas_presas[vk] = (scan, ext)
            else:
                self.teclas_presas.pop(vk, None)
        return [(self.alvo, {"t": "tecla", "vk": vk, "scan": scan, "ext": ext, "baixo": baixo})]

    def saiu(self, de_id: str, lado: str, y: float) -> list:
        """O alvo avisou que o ponteiro dele saiu por uma borda."""
        if de_id != self.alvo:
            return []
        novo = self.arranjo.vizinho(de_id, lado)
        if novo is None:
            return []
        acoes = self._soltar() + [(de_id, {"t": "solta"})]
        if novo == self.meu_id:
            self.alvo = None
            return acoes + [("local", {"mostrar": True, "lado": OPOSTO[lado], "y": y})]
        self.alvo = novo
        return acoes + [(novo, {"t": "entra", "lado": OPOSTO[lado], "y": y})]

    def solta(self, de_id: str) -> list:
        """O alvo retomou o próprio mouse (entrada física lá ganhou)."""
        if de_id != self.alvo:
            return []
        acoes = self._soltar()
        self.alvo = None
        return acoes + [("local", {"mostrar": True})]

    def emergencia(self) -> list:
        acoes = self._voltar(avisar_alvo=True)
        return acoes + [("local", {"mostrar": True})] if acoes else []

    def perdeu(self, id: str) -> list:
        """Conexão com o PC caiu: se era o alvo, volta ao local sem enviar nada."""
        if id != self.alvo:
            return []
        self._voltar(avisar_alvo=False)
        return [("local", {"mostrar": True})]


class Alvo:
    def __init__(self, meu_id: str, arranjo: Arranjo):
        self.meu_id = meu_id
        self.arranjo = arranjo
        self.controlador: str | None = None

    def entrou(self, de_id: str, lado: str, y: float, tela) -> tuple[int, int]:
        """Ponteiro chegou; devolve onde posicionar o cursor (1 px para dentro da borda)."""
        self.controlador = de_id
        tx, _, w, _ = tela
        return (tx + 1 if lado == "esq" else tx + w - 2, y_abs(y, tela))

    def apos_mov(self, pos, delta, tela) -> dict | None:
        if self.controlador is None:
            return None
        lado = borda_saida(pos, delta, tela)
        if lado is None or self.arranjo.vizinho(self.meu_id, lado) is None:
            return None
        return {"t": "saiu", "lado": lado, "y": y_rel(pos[1], tela)}

    def liberado(self, de_id: str) -> None:
        """O controlador mandou solta: deixou de controlar este PC."""
        if de_id == self.controlador:
            self.controlador = None

    def local_fisico(self) -> dict | None:
        """Mexeram no mouse/teclado deste PC: retoma e avisa o controlador."""
        if self.controlador is None:
            return None
        self.controlador = None
        return {"t": "solta"}
