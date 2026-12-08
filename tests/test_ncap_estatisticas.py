"""Estatísticas do tick, regra do passo e escolha da reta, sem CARLA."""
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar

estatisticas = carregar("estatisticas", "ESTAT_PATH")
reta = carregar("reta", "RETA_PATH")


def test_resumo_de_amostras_conhecidas():
    amostras = [i / 1000.0 for i in range(1, 101)]  # 1..100 ms
    r = estatisticas.resumo(amostras)
    assert r["n"] == 100
    assert r["media_ms"] == pytest.approx(50.5)
    assert r["p50_ms"] == pytest.approx(50.5)
    assert r["p95_ms"] == pytest.approx(95.05)
    assert r["p99_ms"] == pytest.approx(99.01)
    assert r["max_ms"] == pytest.approx(100.0)


def test_resumo_sem_amostras():
    with pytest.raises(ValueError):
        estatisticas.resumo([])


@pytest.mark.parametrize("p99_ms, passo", [
    (1.0, 0.010), (6.99, 0.010),
    (7.0, 0.020), (13.99, 0.020),
])
def test_regra_do_passo_nas_fronteiras(p99_ms, passo):
    assert estatisticas.escolher_passo(p99_ms / 1000.0) == passo


@pytest.mark.parametrize("p99_ms", [14.0, 20.0, 150.0])
def test_regra_do_passo_acima_do_limite_nao_escolhe(p99_ms):
    assert estatisticas.escolher_passo(p99_ms / 1000.0) is None


# --- reta --------------------------------------------------------------------------

class FakeWaypoint:
    """Uma faixa de N waypoints com as guinadas dadas (a cada passo)."""

    def __init__(self, guinadas, i=0):
        self.guinadas, self.i = guinadas, i
        self.transform = SimpleNamespace(rotation=SimpleNamespace(yaw=guinadas[i]))

    def next(self, distancia):
        return [FakeWaypoint(self.guinadas, self.i + 1)] if self.i + 1 < len(self.guinadas) else []


def test_diferenca_de_angulo_passa_por_180():
    assert reta.diferenca_angulo(179.0, -179.0) == pytest.approx(-2.0)
    assert reta.diferenca_angulo(-179.0, 179.0) == pytest.approx(2.0)


def test_escolhe_o_trecho_mais_reto():
    faixas = {
        "curva": [0, 5, 15, 30, 45],
        "reta_com_180": [179, -179, 180, 179.5, -180],   # reta, cruzando ±180
        "quase_reta": [90, 91, 92, 93, 94],
    }
    pontos = list(faixas)
    indice, desvios = reta.escolher_ponto_reto(pontos, lambda p: FakeWaypoint(faixas[p]), 20, 5)
    assert pontos[indice] == "reta_com_180"
    assert desvios[0] == pytest.approx(45)


def test_via_que_acaba_antes_da_distancia_nao_serve():
    faixas = {"curta": [0, 0], "longa_curva": [0, 3, 6, 9, 12]}
    pontos = list(faixas)
    indice, _ = reta.escolher_ponto_reto(pontos, lambda p: FakeWaypoint(faixas[p]), 20, 5)
    assert pontos[indice] == "longa_curva"


def test_empate_fica_com_o_menor_indice():
    faixas = {"a": [0] * 5, "b": [0] * 5}
    indice, _ = reta.escolher_ponto_reto(list(faixas), lambda p: FakeWaypoint(faixas[p]), 20, 5)
    assert indice == 0
