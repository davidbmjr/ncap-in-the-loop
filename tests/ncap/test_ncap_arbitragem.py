"""ncap/arbitragem.py (Etapa 6): freio = max(piloto, ECU), acelerador cortado com o AEB ativo e a
conversão m/s² -> pedal pela tabela medida. ARBITRAGEM_PATH aponta para mutantes (etapa-6.sh)."""
import pytest

from carregar_ncap import carregar

arb = carregar("arbitragem", "ARBITRAGEM_PATH")

TAB = ((0.0, 0.0), (0.5, 3.0), (1.0, 8.0))


def pedido(freio=True, decel=9.8, estagio=3):
    return arb.Pedido(eco=0, freio=freio, alerta=True, estagio=estagio, decel=decel)


@pytest.mark.parametrize("decel,esperado", [
    (0.0, 0.0), (-1.0, 0.0), (1.5, 0.25), (3.0, 0.5), (5.5, 0.75), (8.0, 1.0), (9.8, 1.0), (50.0, 1.0)])
def test_conversao_pela_interpolacao_inversa_saturada_em_1(decel, esperado):
    assert arb.freio_do_pedido(decel, TAB) == pytest.approx(esperado)


@pytest.mark.parametrize("piloto,ped,esperado", [
    # sem ECU / sem pedido de freio: o piloto passa direto (alerta sozinho não freia)
    ((0.4, 0.0), None, (0.4, 0.0, 0.0, False)),
    ((0.4, 0.0), pedido(freio=False, decel=0.0, estagio=1), (0.4, 0.0, 0.0, False)),
    # pedido: acelerador cortado, freio = max
    ((0.4, 0.0), pedido(decel=3.0, estagio=2), (0.0, 0.5, 0.5, True)),
    ((0.0, 0.8), pedido(decel=3.0, estagio=2), (0.0, 0.8, 0.5, True)),      # o piloto freia mais
    ((0.0, 0.2), pedido(decel=9.8), (0.0, 1.0, 1.0, True)),
])
def test_arbitragem_em_tabela(piloto, ped, esperado):
    assert tuple(arb.arbitrar(piloto, ped, TAB)) == pytest.approx(esperado)


def test_tabela_invalida_e_recusada():
    for ruim in (((0.0, 0.0),), ((0.1, 0.0), (1.0, 8.0)), ((0.0, 0.0), (1.0, 8.0), (0.9, 9.0)),
                 ((0.0, 0.0), (0.5, 5.0), (1.0, 4.0)), ((0.0, 0.0), (1.2, 8.0))):
        with pytest.raises(ValueError):
            arb.validar_tabela(ruim)
    assert arb.validar_tabela(TAB) == TAB


def test_tabela_do_config_e_valida_e_a_decel_max_e_a_do_pedal_1():
    from ncap import config as cfg
    arb.validar_tabela(cfg.FREIO_DECEL_TABELA)
    assert cfg.FREIO_DECEL_TABELA[-1][0] == 1.0
    assert cfg.DECEL_MAX_CARLA == cfg.FREIO_DECEL_TABELA[-1][1]
    # o pedido total da ECU satura o pedal (frenagem máxima)
    assert arb.freio_do_pedido(cfg.AEB_DECEL_TOTAL, cfg.FREIO_DECEL_TABELA) == 1.0
