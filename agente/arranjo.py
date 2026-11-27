"""Fileira horizontal dos PCs (esquerda -> direita) e geometria das bordas."""

OPOSTO = {"esq": "dir", "dir": "esq"}


class Arranjo:
    def __init__(self, ordem: list[str] | None = None, ts: float = 0.0):
        self.ordem: list[str] = list(ordem or [])
        self.ts: float = ts

    def vizinho(self, id: str, lado: str) -> str | None:
        if id not in self.ordem:
            return None
        i = self.ordem.index(id) + (1 if lado == "dir" else -1)
        return self.ordem[i] if 0 <= i < len(self.ordem) else None

    def incluir(self, id: str) -> None:
        if id not in self.ordem:
            self.ordem.append(id)

    def mesclar(self, ordem: list[str], ts: float) -> bool:
        """A edição mais nova (maior ts) vence. True se a ordem mudou."""
        if ts <= self.ts:
            return False
        mudou = list(ordem) != self.ordem
        self.ordem, self.ts = list(ordem), ts
        return mudou


def borda_saida(pos, delta, tela) -> str | None:
    x, dx = pos[0], delta[0]
    tx, _, w, _ = tela
    if x <= tx and dx < 0:
        return "esq"
    if x >= tx + w - 1 and dx > 0:
        return "dir"
    return None


def y_rel(y, tela) -> float:
    _, ty, _, h = tela
    return min(1.0, max(0.0, (y - ty) / h))


def y_abs(yrel, tela) -> int:
    _, ty, _, h = tela
    return ty + min(h - 1, max(0, round(min(1.0, max(0.0, yrel)) * h)))
