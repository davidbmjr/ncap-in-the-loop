"""Malha fechada com o servidor do CARLA (pytest -m carla, Etapa 6).

- CCRs 50 km/h com --ecu software: aprovado (parou sem contato) ou reprovado com redução da
  velocidade de impacto; freio no mesmo passo do pedido (atraso 0); nenhum eco duplicado.
- --ecu externa sem ECU nenhuma: reprova com o código 13 no passo 0 e o servidor volta igual.
- frenagem B = 1 a 50 km/h: a faixa crível (0,8 v0 até 25 km/h) fica a ±FRENAGEM_TOL_REL da
  DECEL_MAX_CARLA do config (o MFDD só aparece: inclui o artefato abaixo de ~20 km/h).

Imprime linhas "MALHA:" (rode com -s) com o resultado e a espera pela ECU dentro do laço.
Precisa do radar.dbc (fora do git) para a ECU: sem ele, os testes da ECU pulam.
"""
import json

import pytest

from ncap import config
from ncap import radar as radar_mod
from test_ncap_carla import carla_cliente, estado, rodar, sobras  # noqa: F401

pytestmark = pytest.mark.carla
precisa_do_radar = pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())

V_ETAPA_3 = 50.4897519399514          # sem ECU: validacao/etapa-3.md


@precisa_do_radar
def test_ccrs_50_com_a_ecu_evita_ou_reduz_e_freia_no_passo_do_pedido(carla_cliente, tmp_path):  # noqa: F811
    antes, _ = estado(carla_cliente)
    saida = tmp_path / "ccrs_ecu.json"
    p = rodar(["--cenario", "ccrs", "--velocidade", "50", "--ecu", "software",
               "--ecu-saida", str(tmp_path / "ecu"), "--json", str(saida)])
    assert saida.exists(), p.stdout[-3000:] + p.stderr[-3000:]
    r = json.loads(saida.read_text(encoding="utf-8"))
    c, e = r["ccrs"], r["ecu"]
    imp = c.get("impacto") or {}
    esp = e.get("espera") or {}
    print("MALHA: CCRs 50 com a ECU: rc=%d %s, V_impact %s, 1º pedido no passo %s, atraso %s, espera p99 %s "
          "máx %s ms, duplicados %d" % (p.returncode, c["veredito"], imp.get("v_impacto_kmh"),
                                         e["freio"]["primeiro_pedido_passo"], e["freio"]["atraso_passos"],
                                         esp.get("p99_ms"), esp.get("max_ms"), e["ecos_duplicados"]))
    assert p.returncode in (0, 7), p.stdout[-3000:] + p.stderr[-3000:]
    assert e["sem_resposta"] is None and e["ecos_duplicados"] == 0
    assert e["freio"]["primeiro_pedido_passo"] is not None and e["freio"]["atraso_passos"] == 0
    assert c["veredito"] == "aprovado" or (c["veredito"] == "reprovado" and imp["v_impacto_kmh"] < V_ETAPA_3 - 1.0)
    assert all(t["ok"] for t in c["tolerancias"].values()), c["tolerancias"]
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []


def test_ecu_externa_sem_ecu_reprova_com_13_no_passo_0(carla_cliente, tmp_path):  # noqa: F811
    antes, _ = estado(carla_cliente)
    saida = tmp_path / "externa.json"
    p = rodar(["--passos", "200", "--sem-radar", "--ecu", "externa", "--json", str(saida)])
    assert p.returncode == 13, p.stdout[-3000:] + p.stderr[-3000:]
    e = json.loads(saida.read_text(encoding="utf-8"))["ecu"]
    assert e["sem_resposta"]["passo"] == 0
    assert config.ECU_TIMEOUT_S * 1000 <= e["sem_resposta"]["espera_ms"] < (config.ECU_TIMEOUT_S + 0.02) * 1000
    print("MALHA: --ecu externa sem ECU: rc=13 no passo 0 depois de %.1f ms" % e["sem_resposta"]["espera_ms"])
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []


def test_frenagem_50_com_freio_cheio_bate_com_a_decel_max_do_config(carla_cliente, tmp_path):  # noqa: F811
    antes, _ = estado(carla_cliente)
    saida = tmp_path / "frenagem.json"
    p = rodar(["--cenario", "frenagem", "--velocidade", "50", "--freio", "1", "--json", str(saida)])
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-3000:]
    f = json.loads(saida.read_text(encoding="utf-8"))["frenagem"]
    print("MALHA: frenagem 50 km/h B=1: faixa crível %.2f m/s² (config DECEL_MAX_CARLA %.2f), MFDD %.2f, "
          "parada em %.1f m" % (f["decel_faixa_m_s2"], config.DECEL_MAX_CARLA, f["mfdd_m_s2"],
                                f["distancia_parada_m"]))
    assert f["decel_faixa_m_s2"] == pytest.approx(config.DECEL_MAX_CARLA, rel=config.FRENAGEM_TOL_REL)
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []
