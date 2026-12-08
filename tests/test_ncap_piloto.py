"""ncap/piloto.py: piloto PI de velocidade (Etapa 3), com anti-windup, em mundo falso.

A planta é de 1ª ordem, em km/h: dv/dt = KA·acelerador − KD·v − KB·freio, com o
veículo opcionalmente "preso" (v = 0) para forçar a saturação. PILOTO_PATH aponta
para outra versão (mutantes do validacao/etapa-3.sh).
"""
import pytest

from carregar_ncap import carregar

piloto = carregar("piloto", "PILOTO_PATH")
config = piloto.config

PASSO = 0.010
KA, KD, KB = 16.0, 0.08, 30.0      # ~4,4 m/s² com acelerador 1; ~0,35 de acelerador a 50 km/h


def simular(pi, segundos, v0=0.0, preso_ate_s=0.0):
    v, serie = v0, []
    for k in range(int(round(segundos / PASSO))):
        acel, freio = pi.passo(v)
        assert 0.0 <= acel <= pi.acel_max and 0.0 <= freio <= pi.freio_max
        assert acel == 0.0 or freio == 0.0, "acelerador e freio juntos"
        if k * PASSO < preso_ate_s:
            v = 0.0
        else:
            v = max(0.0, v + (KA * acel - KD * v - KB * freio) * PASSO)
        serie.append(v)
    return serie


def novo(alvo=50.5, **kw):
    return piloto.PilotoPI(alvo, PASSO, **kw)


def test_acomoda_na_faixa_e_fica_nela():
    """Alvo 50,5 (meio da faixa [50, 51] do protocolo): a partir de 15 s, sempre na faixa."""
    serie = simular(novo(), 40.0)
    depois = serie[int(15.0 / PASSO):]
    assert min(depois) >= 50.0 and max(depois) <= 51.0, (min(depois), max(depois))


def test_sobressinal_pequeno_na_subida():
    serie = simular(novo(), 40.0)
    assert max(serie) <= 51.0


def test_acima_do_alvo_freia():
    pi = novo(alvo=30.0)
    acel, freio = pi.passo(45.0)
    assert acel == 0.0 and freio > 0.0


def test_satura_no_maximo_longe_do_alvo():
    acel, freio = novo().passo(0.0)
    assert acel == config.PILOTO_ACEL_MAX and freio == 0.0


def test_anti_windup_depois_de_10_s_preso():
    """Preso em 0 km/h por 10 s com o erro máximo: sem anti-windup, o integrador
    acumularia ~500 km/h·s e o sobressinal passaria muito de 1 km/h."""
    serie = simular(novo(), 50.0, preso_ate_s=10.0)
    assert max(serie) <= 51.0, max(serie)
    depois = serie[int(28.0 / PASSO):]
    assert min(depois) >= 50.0 and max(depois) <= 51.0


def test_integrador_limitado():
    pi = novo()
    for _ in range(5000):
        pi.passo(0.0)
    assert abs(pi.integral) <= pi.integral_max + 1e-9


def test_ganhos_e_limites_do_config():
    pi = novo()
    assert (pi.kp, pi.ki, pi.acel_max, pi.freio_max) == (
        config.PILOTO_KP, config.PILOTO_KI, config.PILOTO_ACEL_MAX, config.PILOTO_FREIO_MAX)
