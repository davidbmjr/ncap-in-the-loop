"""Relógio de tempo real e contagem de overruns, com relógio falso."""
import pytest

from carregar_ncap import carregar

tempo_real = carregar("tempo_real", "TEMPO_REAL_PATH")


class Tempo:
    """Relógio falso: o tick avança o tempo; o dormir também (e é registrado)."""

    def __init__(self):
        self.t = 100.0
        self.sonos = []

    def relogio(self):
        return self.t

    def dormir(self, d):
        assert d >= 0
        self.sonos.append(d)
        self.t += d


def rodar(duracoes_tick, passo=0.010):
    t = Tempo()
    r = tempo_real.RelogioTempoReal(passo, relogio=t.relogio, dormir=t.dormir)
    r.iniciar()
    for d in duracoes_tick:
        t.t += d              # o world.tick()
        r.esperar_proximo()
    return r, t


def test_ticks_rapidos_sem_overrun_e_periodo_fixo():
    r, t = rodar([0.003] * 5)
    assert r.overruns == 0
    assert t.sonos == pytest.approx([0.007] * 5)
    assert r.periodos == pytest.approx([0.010] * 5)
    assert t.t == pytest.approx(100.05)


def test_tick_lento_conta_overrun_e_atraso():
    r, _ = rodar([0.003, 0.012, 0.003])
    assert r.overruns == 1
    assert r.atrasos == pytest.approx([0.002])
    assert r.resumo() == {"overruns": 1, "atraso_max_ms": pytest.approx(2.0)}


def test_depois_do_atraso_nao_ha_rajada():
    # depois do overrun os prazos recomeçam do fim do tick lento: o passo seguinte
    # ainda dura um passo inteiro (não dispara ticks seguidos para recuperar)
    r, t = rodar([0.003, 0.025, 0.003, 0.003])
    assert r.overruns == 1
    assert r.periodos[2:] == pytest.approx([0.010, 0.010])
    assert t.sonos[-2:] == pytest.approx([0.007, 0.007])


def test_varios_overruns_seguidos():
    r, _ = rodar([0.015] * 4)
    assert r.overruns == 4
    assert r.resumo()["atraso_max_ms"] == pytest.approx(5.0)


def test_tick_exatamente_no_prazo_nao_e_overrun():
    r, _ = rodar([0.010, 0.010])
    assert r.overruns == 0


def test_precisa_iniciar():
    r = tempo_real.RelogioTempoReal(0.01)
    with pytest.raises(RuntimeError):
        r.esperar_proximo()
