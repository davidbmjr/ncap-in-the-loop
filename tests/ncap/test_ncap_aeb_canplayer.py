"""Etapa 5, "Pronto quando": reproduzindo um log com o canplayer, a ECU pede frenagem no instante
esperado, sem o CARLA. Marcador vcan: precisa do vcan0 e do vcan2 (sem sudo, sem servidor).

Rodar:  python -m pytest -m vcan tests/ncap/test_ncap_aeb_canplayer.py -v -s

O instante esperado vem da verdade do log (TTC real = gap / v, da série do CARLA ou da
cinemática do sintético), nunca da função de decisão. Cada caso também exige 0 listas do radar
chegando depois do 0x110 do mesmo passo (pelos timestamps do kernel, ajuste 2 da aprovação).
"""
import json
import os
import pathlib
import shutil

import pytest

from ncap import radar as radar_mod

pytestmark = [pytest.mark.vcan,
              pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())]

from ncap.dut import log_ccrs, reproduzir  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[2]
# o CCRs real a 50 km/h, sem ECU, da rodada decisiva da Etapa 4 (evidência: fora do git)
JSON_REAL = REPO / "validacao" / "evidencias" / "etapa-4" / "ccrs_realtime.json"


@pytest.fixture(autouse=True)
def ferramentas():
    for prog in ("canplayer", "candump", "stdbuf"):
        if shutil.which(prog) is None:
            pytest.fail("%s não encontrado (can-utils/coreutils)" % prog)
    for c in reproduzir.CANAIS.values():
        if not reproduzir.vcan_existe(c):
            pytest.fail("%s não existe: suba os barramentos (./ncap/up_ncap.sh)" % c)


def _rodar(g, verdade, pasta, espera_freio=True):
    r = reproduzir.reproduzir(g, verdade, str(pasta), espera_freio=espera_freio)
    print("\n" + reproduzir.texto(r))
    (pathlib.Path(pasta) / "relatorio.json").write_text(json.dumps(r, ensure_ascii=False, indent=1))
    return r


def test_ccrs_real_50kmh_freia_no_instante_esperado(tmp_path):
    if not JSON_REAL.exists():
        pytest.skip("AVISO: %s não existe (evidência da Etapa 4, fora do git); o sintético cobre o resto" % JSON_REAL)
    with open(JSON_REAL, encoding="utf-8") as f:
        g, verdade = log_ccrs.do_run(json.load(f))
    r = _rodar(g, verdade, tmp_path)
    assert r["ok"], {k: v for k, v in r["itens"].items() if not v}
    assert r["ordem"]["depois_do_0x110"] == 0


def test_sintetico_80kmh_objeto_novo_some_a_1m_e_picos_no_0x121(tmp_path):
    g, verdade = log_ccrs.sintetico(80.0, perder_a=1.0, picos=True)
    r = _rodar(g, verdade, tmp_path)
    assert r["ok"], {k: v for k, v in r["itens"].items() if not v}
    assert r["ordem"]["depois_do_0x110"] == 0


def test_negativo_sem_alvo_a_verificacao_reprova(tmp_path):
    """O log sem o alvo, conferido como se houvesse um: o "instante esperado" tem que reprovar
    (a ECU não freia), e o resto da interface continua certo."""
    g, verdade_sem = log_ccrs.sintetico(50.0, d0=60.0, sem_alvo=True)
    _, verdade_com = log_ccrs.sintetico(50.0, d0=60.0)
    verdade = dict(verdade_sem, passos=verdade_com["passos"][:len(verdade_sem["passos"])])
    r = _rodar(g, verdade, tmp_path)
    assert not r["ok"]
    assert r["instantes"]["parcial"]["j_ecu"] is None
    assert r["itens"]["um 0x0A0 por 0x110"] and r["itens"]["nenhum eco errado"]
    assert not os.environ.get("AEB_ECU_PATH"), "este teste usa a ECU de verdade"
