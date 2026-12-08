"""ncap/piloto.py: limite de velocidade provisório do "andando" (a Etapa 3 troca pelo PI)."""
import pytest

from ncap import piloto


def test_abaixo_do_alvo_satura_no_maximo():
    assert piloto.acelerador(0.0, 30.0, 0.5, 0.1) == 0.5


def test_proporcional_perto_do_alvo():
    assert piloto.acelerador(28.0, 30.0, 0.5, 0.1) == pytest.approx(0.2)


def test_acima_do_alvo_corta_sem_frear():
    assert piloto.acelerador(35.0, 30.0, 0.5, 0.1) == 0.0


def test_alvo_zero_e_sem_limite():
    assert piloto.acelerador(100.0, 0.0, 0.5, 0.1) == 0.5
