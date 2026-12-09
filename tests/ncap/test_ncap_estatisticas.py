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


# --- critério do laço (Etapa 2, D1) --------------------------------------------------------

def execucao(p99=1.5, maximo=4.0, acima=0, n=4980, tempo_real=None):
    r = {"passo_s": 0.010, "laco": {"n": n, "p99_ms": p99, "max_ms": maximo}, "laco_acima_do_passo": acima,
         "tempo_real": None}
    if tempo_real is not None:
        ov, atraso = tempo_real
        r["tempo_real"] = {"overruns": ov, "overruns_apos_aquecimento": ov, "atraso_max_ms": atraso,
                           "atraso_max_apos_aquecimento_ms": atraso}
    return r


def test_criterio_do_laco_passa_com_folga():
    a = estatisticas.avaliar_laco(execucao(tempo_real=(0, 0.0)))
    assert a["ok"] and set(a["itens"]) == {"p99", "acima_do_passo", "maximo", "overruns", "atraso_max"}


def test_criterio_livre_nao_tem_itens_de_tempo_real():
    assert set(estatisticas.avaliar_laco(execucao())["itens"]) == {"p99", "acima_do_passo", "maximo"}


@pytest.mark.parametrize("kw, item", [
    (dict(p99=7.0), "p99"),                         # p99 < 7 ms, estrito
    (dict(acima=5), "acima_do_passo"),              # <= 0,1 % de 4980 = 4,98
    (dict(maximo=20.0), "maximo"),                  # < 2 passos, estrito
    (dict(tempo_real=(5, 1.0)), "overruns"),        # <= 0,1 %
    (dict(tempo_real=(1, 10.0)), "atraso_max"),     # < 1 passo, estrito
])
def test_criterio_do_laco_reprova_cada_item(kw, item):
    a = estatisticas.avaliar_laco(execucao(**kw))
    assert not a["ok"]
    assert [k for k, v in a["itens"].items() if not v["ok"]] == [item]


def test_criterio_aceita_picos_raros():
    """4 laços acima do passo em 4980 e um máximo de 15 ms: dentro (picos isolados da Etapa 1)."""
    assert estatisticas.avaliar_laco(execucao(acima=4, maximo=15.0, tempo_real=(4, 5.0)))["ok"]


# --- Etapa 6: o laço por parcela e a atribuição dos laços acima do passo ---------------------

def test_parcelas_separa_tick_espera_ponte_radar_e_resto():
    """3 passos de aquecimento + 4 medidos (passo 10 ms):
    - o 4º: tick de 9,5 ms + 1 ms de espera -> laço de 11 ms, culpa do TICK (não da ECU);
    - o 5º: espera de 8 ms + tick de 3 ms -> culpa da ESPERA;
    - o 6º e o 7º dentro do passo."""
    ms = 0.001
    tick = [2 * ms] * 3 + [9.5 * ms, 3 * ms, 2 * ms, 2 * ms]
    espera = [0.3 * ms] * 3 + [1 * ms, 8 * ms, 0.3 * ms, 0.3 * ms]
    ponte = [0.3 * ms] * 7
    radar = [0.1 * ms] * 7
    resto = [0.05 * ms] * 7
    lacos = [a + b + c + d + e for a, b, c, d, e in zip(tick, espera, ponte, radar, resto)]
    p = estatisticas.parcelas({"radar": radar, "ponte": ponte, "espera_ecu": espera}, tick, lacos, 3, 0.010)
    assert p["laco_acima_do_passo_por_parcela"] == {"tick": 1, "radar": 0, "ponte": 0, "espera_ecu": 1, "resto": 0}
    s = p["series"]
    assert s["tick"]["n"] == 4 and s["tick"]["max_ms"] == pytest.approx(9.5)
    assert s["espera_ecu"]["max_ms"] == pytest.approx(8.0)
    assert s["resto"]["max_ms"] == pytest.approx(0.05)
    assert s["ponte"]["media_ms"] == pytest.approx(0.3)


def test_parcelas_sem_amostras_depois_do_aquecimento():
    p = estatisticas.parcelas({"radar": [], "ponte": [], "espera_ecu": []}, [], [], 5, 0.010)
    assert p["series"]["tick"] is None and sum(p["laco_acima_do_passo_por_parcela"].values()) == 0
