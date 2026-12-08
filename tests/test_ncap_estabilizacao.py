"""Estabilização depois de carregar o mapa: ticks E relógio, com teto."""
import pytest

from carregar_ncap import carregar

estabilizacao = carregar("estabilizacao", "ESTABILIZACAO_PATH")


class Mundo:
    """O tick avança o relógio falso em `duracao` segundos."""

    def __init__(self, duracao):
        self.duracao, self.t, self.ticks = duracao, 0.0, 0

    def relogio(self):
        return self.t

    def tick(self):
        self.ticks += 1
        self.t += self.duracao


def estabilizar(duracao, passos=300, segundos=3.0, teto=20000):
    m = Mundo(duracao)
    return m, estabilizacao.estabilizar(m, passos, segundos, teto, relogio=m.relogio)


def test_ticks_rapidos_o_relogio_manda():
    m, r = estabilizar(0.001)             # 300 ticks seriam só 0,3 s de relógio
    assert m.ticks == pytest.approx(3000, abs=1)
    assert r["segundos"] >= 3.0 and not r["teto_atingido"]


def test_ticks_lentos_os_passos_mandam():
    m, r = estabilizar(0.020)             # 3 s de relógio seriam só 150 ticks
    assert m.ticks == 300
    assert r["n"] == 300 and r["segundos"] == pytest.approx(6.0)
    assert r["max_ms"] == pytest.approx(20.0)


def test_teto_impede_laco_sem_fim():
    m, r = estabilizar(0.0, teto=500)     # relógio parado: nunca cumpre os 3 s
    assert m.ticks == 500 and r["teto_atingido"]


def test_sem_estabilizacao_pedida():
    m, r = estabilizar(0.001, passos=0, segundos=0.0)
    assert m.ticks == 0 and r["n"] == 0 and r["max_ms"] is None
