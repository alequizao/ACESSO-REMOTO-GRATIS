from arranjo import Arranjo, borda_saida, y_abs, y_rel


def test_vizinhos():
    a = Arranjo(["a", "b", "c"])
    assert a.vizinho("a", "esq") is None
    assert a.vizinho("a", "dir") == "b"
    assert a.vizinho("b", "esq") == "a"
    assert a.vizinho("c", "dir") is None
    assert a.vizinho("zz", "dir") is None
    a.incluir("d")
    a.incluir("b")
    assert a.ordem == ["a", "b", "c", "d"]


def test_mesclar_ts():
    a = Arranjo(["a", "b"], ts=10.0)
    assert a.mesclar(["b", "a"], 5.0) is False
    assert a.ordem == ["a", "b"]
    assert a.mesclar(["b", "a"], 20.0) is True
    assert a.ordem == ["b", "a"] and a.ts == 20.0
    assert a.mesclar(["b", "a"], 30.0) is False  # mesma ordem
    assert a.ts == 30.0


def test_borda_saida():
    tela = (0, 0, 1920, 1080)
    assert borda_saida((0, 500), (-2, 0), tela) == "esq"
    assert borda_saida((1919, 500), (3, 0), tela) == "dir"
    assert borda_saida((1919, 500), (-3, 0), tela) is None
    assert borda_saida((500, 500), (5, 0), tela) is None


def test_y_proporcional_origem_negativa():
    r = y_rel(384, (-1366, 0, 1366, 768))
    assert r == 0.5
    assert y_abs(r, (0, 0, 2560, 1440)) == 720
    assert y_rel(-200, (0, -100, 100, 100)) == 0.0
    assert y_abs(1.0, (0, -100, 100, 100)) == -1
    assert y_abs(-3, (0, 0, 100, 100)) == 0
