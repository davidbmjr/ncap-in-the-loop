"""--visual, --gravar e o replay com o servidor do CARLA real (pytest -m carla).

Prova que o visual e a gravação NÃO mudam a simulação: o mesmo CCRs 50 km/h, com e sem
--visual e com e sem --gravar, dá o veredito, a V_impact e o passo da Etapa 3, bit a bit.
Depois, o replay da gravação termina com o servidor assíncrono e sem vehicle/sensor.

Imprime linhas "VISUAL:" (rode com -s) com o tick, o laço e a D1 de cada combinação e o tamanho
da gravação: o validacao/visual.sh guarda essas linhas como evidência (efeito do gravador no tick).
Rode num servidor SEM janela e recém-iniciado (com janela, o --visual também roda, mais devagar),
com NCAP_VISUAL_CARLA=1. Depois dele, reinicie o servidor antes de medir.
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from test_ncap_carla import carla_cliente, estado, sobras  # noqa: F401

# Só com NCAP_VISUAL_CARLA=1 (o validacao/visual.sh define): o --visual liga a renderização e,
# logo depois dele, a D1 reprovou pelo tick (1ª rodada do visual.sh). No "pytest -m carla" dos
# etapa-N.sh, que roda antes de outras D1 da regressão, estes testes ficam pulados.
pytestmark = [pytest.mark.carla,
              pytest.mark.skipif(os.environ.get("NCAP_VISUAL_CARLA") != "1",
                                 reason="só no validacao/visual.sh (NCAP_VISUAL_CARLA=1): o --visual afeta a D1 seguinte")]

REPO = pathlib.Path(__file__).resolve().parents[2]
V_ETAPA_3, PASSO_ETAPA_3 = 50.4897519399514, 1283       # validacao/etapa-3.md (5 de 5 idênticas)
COMBINACOES = {"base": [], "gravar": ["--gravar"], "visual": ["--visual"], "visual_gravar": ["--visual", "--gravar"]}


def _rodar(args, timeout):
    return subprocess.run([sys.executable, "-m", "ncap.run"] + args, cwd=REPO,
                          capture_output=True, text=True, timeout=timeout)


@pytest.fixture(scope="module")
def execucoes(carla_cliente, tmp_path_factory):  # noqa: F811
    pasta = tmp_path_factory.mktemp("visual")
    antes, _ = estado(carla_cliente)
    resultados = {}
    for nome, extra in COMBINACOES.items():
        args = ["--cenario", "ccrs", "--velocidade", "50", "--json", str(pasta / (nome + ".json"))]
        for x in extra:
            args += [x, str(pasta / (nome + ".log"))] if x == "--gravar" else [x]
        p = _rodar(args, timeout=600)
        r = json.loads((pasta / (nome + ".json")).read_text(encoding="utf-8")) if (pasta / (nome + ".json")).exists() else None
        resultados[nome] = (p, r)
        if r:
            d1 = r.get("criterio_laco") or {}
            print("VISUAL: %-13s rc=%d %s V_impact %r passo %s | tick p50 %.2f p99 %.2f máx %.2f ms | laço p99 %.2f "
                  "máx %.2f ms, > passo %d | D1 %s%s" % (
                      nome, p.returncode, r["ccrs"]["veredito"], r["ccrs"]["impacto"]["v_impacto_kmh"],
                      r["ccrs"]["impacto"]["passo"], r["tick"]["p50_ms"], r["tick"]["p99_ms"], r["tick"]["max_ms"],
                      r["laco"]["p99_ms"], r["laco"]["max_ms"], r["laco_acima_do_passo"],
                      "não se aplica" if d1.get("aplica") is False else ("ok" if d1.get("ok") else "REPROVADA %s" % d1),
                      " | gravação %d bytes" % r["gravacao"]["tamanho_bytes"] if r.get("gravacao") else ""))
    return pasta, resultados, antes


@pytest.mark.parametrize("nome", list(COMBINACOES))
def test_visual_e_gravacao_nao_mudam_o_ccrs(execucoes, nome):
    _, resultados, _ = execucoes
    p, r = resultados[nome]
    assert p.returncode == 7, p.stdout[-2000:] + p.stderr[-2000:]
    c = r["ccrs"]
    assert c["veredito"] == "reprovado"
    assert c["impacto"]["v_impacto_kmh"] == V_ETAPA_3 and c["impacto"]["passo"] == PASSO_ETAPA_3
    assert r["renderizacao"] == ("manter" if "visual" in nome else "desligar")


def test_mesma_serie_nas_quatro(execucoes):
    _, resultados, _ = execucoes
    series = {n: r["ccrs"]["serie"] for n, (_, r) in resultados.items() if r}
    assert len(series) == 4
    for n, s in series.items():
        assert s == series["base"], "a série do CCRs mudou com %s" % n


def test_gravacao_absoluta_com_o_ego_e_os_passos(execucoes):
    pasta, resultados, _ = execucoes
    for nome in ("gravar", "visual_gravar"):
        g = resultados[nome][1]["gravacao"]
        assert g["arquivo"] == str(pasta / (nome + ".log")) and pathlib.Path(g["arquivo"]).is_absolute()
        assert pathlib.Path(g["arquivo"]).stat().st_size == g["tamanho_bytes"] > 100_000
        assert g["impacto_passo"] == PASSO_ETAPA_3 and g["t0_passo"] is not None


def test_visual_leu_o_can_e_d1_nao_se_aplica(execucoes):
    _, resultados, _ = execucoes
    r = resultados["visual"][1]
    assert r["criterio_laco"]["aplica"] is False
    assert r["visual"]["listas_radar"] > 100 and r["visual"]["quadros_lidos"]["0x110"] > 1000


def test_servidor_volta_igual_e_sem_sobras(execucoes, carla_cliente):  # noqa: F811
    _, _, antes = execucoes
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []


def test_replay_da_gravacao_termina_limpo(execucoes, carla_cliente):  # noqa: F811
    pasta, resultados, antes = execucoes
    arq = resultados["gravar"][1]["gravacao"]["arquivo"]
    saida = pasta / "replay.json"
    p = subprocess.run([sys.executable, "-m", "ncap.replay", arq, "--json", str(pasta / "gravar.json"),
                        "--fator", "4", "--saida", str(saida)],
                       cwd=REPO, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    res = json.loads(saida.read_text(encoding="utf-8"))
    assert [m["vista"] for m in res["marcas"]] == [True, True]
    assert res["fim"]["sincrono"] is False and res["fim"]["sobras"] == []
    print("VISUAL: replay rc=0, %d ticks, %.1f FPS do servidor, destruídos pelo id: %s" % (
        res["ticks"], res["fps_servidor"], res["fim"]["destruidos_pelo_id"]))
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []
