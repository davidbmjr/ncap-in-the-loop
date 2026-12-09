"""ncap/matriz.py e ncap/relatorio_html.py (Etapa 7), sem CARLA: JSON sintéticos do run.py.

MATRIZ_PATH e RELATORIO_HTML_PATH apontam para cópias com mutação (validacao/etapa-7.sh).
"""
import csv
import json
import os

import pytest

from carregar_ncap import carregar

matriz = carregar("matriz", "MATRIZ_PATH")
rel = carregar("relatorio_html", "RELATORIO_HTML_PATH")
config = matriz.config
cfg = carregar("config", "CONFIG_PATH")      # a cópia com mutação (matriz sem 80 km/h) só neste teste


def tol(lat=0.02, guinada=0.3, vmin=50.1, vmax=50.9):
    return {"velocidade": {"ok": 50 <= vmin and vmax <= 51, "min": vmin, "max": vmax},
            "lateral": {"ok": abs(lat) <= 0.05, "min": -abs(lat), "max": abs(lat)},
            "guinada": {"ok": abs(guinada) <= 1.0, "min": -abs(guinada), "max": abs(guinada)},
            "velocidade_alvo": {"ok": True, "min": 0.0, "max": 0.0}}


def json_run(veredito="reprovado", v_imp=50.49, cheia=True, lat=0.02, guinada=0.3, motivos=None, ecu=False,
             atraso=0, fim=None, gap_final=-0.3, d1_ok=True, serie_v=None):
    t = tol(lat, guinada)
    if motivos is None:
        motivos = ["%s fora da tolerância" % n for n, x in t.items() if not x["ok"]]
    imp = None if v_imp is None else {"v_impacto_kmh": v_imp, "passo": 1283}
    serie_v = serie_v or [10.0, 30.0, 50.4, 50.5, 49.0]
    r = {"passo_s": 0.01, "passos": 1283, "mapa": "Town04",
         "laco": {"p99_ms": 1.3, "max_ms": 4.0},
         "criterio_laco": {"ok": d1_ok, "itens": {}},
         "servidor": {"versao": "0.9.15", "uso": {"no_ar_s": 300, "cpu_media_pct": 90}},
         "ccrs": {"veredito": veredito, "motivos": motivos, "fim": fim or ("impacto" if imp else "parou"),
                  "impacto": imp, "impacto_velocidade_cheia": cheia,
                  "reducao_kmh": None if v_imp is None else 50.0 - v_imp,
                  "t0": {"passo": 1000}, "tolerancias": t, "parada": None,
                  "serie": {"passo": [1000, 1081, 1082, 1083, 1084], "v_kmh": serie_v,
                            "gap_m": [55.0, 20.0, 19.86, 19.72, gap_final]}}}
    if ecu:
        r["ecu"] = {"freio": {"primeiro_pedido_passo": 1083, "atraso_passos": atraso},
                    "espera": {"p99_ms": 0.4}, "sem_resposta": None, "ecos_duplicados": 0}
    return r


# --- velocidades e classificação ------------------------------------------------------------

def test_velocidades_da_matriz_sao_as_do_protocolo_10_a_80_de_5_em_5():
    assert cfg.MATRIZ_VELOCIDADES == tuple(float(v) for v in range(10, 81, 5))
    assert len(cfg.MATRIZ_VELOCIDADES) == 15
    assert cfg.MATRIZ_ECUS == ("nenhuma", "software")


@pytest.mark.parametrize("ecu,r,rc,esperado", [
    ("nenhuma", json_run(), 7, "esperado"),
    ("nenhuma", json_run(v_imp=42.0, cheia=False), 7, "falha"),            # sem ECU, com redução: estranho
    ("nenhuma", json_run("aprovado", v_imp=None, cheia=False), 0, "falha"),
    ("software", json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2), 0, "esperado"),
    ("software", json_run(v_imp=31.0, cheia=False, ecu=True), 7, "esperado"),   # redução
    ("software", json_run(v_imp=50.4, cheia=True, ecu=True), 7, "falha"),       # bateu cheio com a ECU
    ("software", json_run("aprovado", v_imp=None, cheia=False, ecu=True, atraso=2), 0, "falha"),
    ("nenhuma", json_run("inválido", lat=0.15), 8, "limite_bancada"),
    ("software", json_run("inválido", v_imp=None, cheia=False, lat=0.13, guinada=1.4, ecu=True), 8, "limite_bancada"),
    ("nenhuma", json_run("inválido", lat=0.15, motivos=["lateral fora", "T0 (TTC 4,0 s) não alcançado"]), 8, "falha"),
    ("nenhuma", json_run("inválido", motivos=["colisão com outro ator"]), 8, "falha"),
    ("nenhuma", json_run(), 13, "falha"),
    ("nenhuma", None, 1, "falha"),
])
def test_situacao_de_cada_caso(ecu, r, rc, esperado):
    assert matriz.situacao(50.0, ecu, rc, r)[0] == esperado


def test_limite_da_bancada_so_com_lateral_ou_guinada():
    r = json_run("inválido", lat=0.15)
    r["ccrs"]["tolerancias"]["velocidade"] = {"ok": False, "min": 49.0, "max": 50.9}
    r["ccrs"]["motivos"] = ["lateral fora", "velocidade fora"]
    assert matriz.situacao(50.0, "nenhuma", 8, r)[0] == "falha"


def test_d1_reprovada_nao_muda_a_situacao_nem_o_codigo(tmp_path):
    r = json_run(d1_ok=False)
    assert matriz.situacao(50.0, "nenhuma", 7, r)[0] == "esperado"
    linha = matriz.linha_do_caso(50.0, "nenhuma", 7, r)
    assert linha["d1_ok"] is False and linha["situacao"] == "esperado"
    assert matriz.resumo([linha], [50.0], ["nenhuma"])["ok"]
    html = rel.gerar({"linhas": [linha], "resumo": matriz.resumo([linha], [50.0], ["nenhuma"])})
    assert "fora (informativo)" in html
    # a seção da D1 não usa nenhuma classe de selo (nada vermelho por D1)
    d1 = html.split("tempo do laço (D1)")[1]
    assert 'class="selo' not in d1 and "nok" not in d1


def test_linha_com_a_ecu_tem_o_freio_e_o_ttc_do_estado_que_a_ecu_viu():
    r = json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2)
    l = matriz.linha_do_caso(50.0, "software", 0, r, "x.json")
    assert l["freio_passo"] == 1083 and l["freio_atraso_passos"] == 0
    assert l["freio_apos_t0_s"] == pytest.approx(0.83)
    # passo 1082 (o estado depois do tick 1082): gap 19,86 m a 50,4 km/h
    assert l["freio_ttc_s"] == pytest.approx(19.86 / (50.4 / 3.6))
    assert l["distancia_final_m"] == 9.2 and l["assinatura"]


# --- execução (executar falso) --------------------------------------------------------------

def _executor(resultados):
    def executar(v, ecu, arq):
        rc, r = resultados[(v, ecu)]
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(r, f)
        return rc
    return executar


def _resultados_bons(velocidades):
    res = {}
    for v in velocidades:
        res[(v, "nenhuma")] = (7, json_run(v_imp=v + 0.5, serie_v=[v, v + 0.5]))
        res[(v, "software")] = (0, json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=5.0 + v / 10,
                                            serie_v=[v, v / 2, 0.0]))
    return res


def _rodar(tmp_path, nome, resultados, velocidades, sobras=None):
    saida = str(tmp_path / nome)
    rc = matriz.rodar_matriz(velocidades, ("nenhuma", "software"), saida, _executor(resultados),
                             sobras=sobras, log=lambda *a: None, estado_maquina=lambda: {"fonte": "tomada"})
    return rc, saida


def test_matriz_inteira_grava_json_csv_e_html(tmp_path):
    vs = list(config.MATRIZ_VELOCIDADES)
    rc, saida = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    assert rc == 0
    dados = json.load(open(os.path.join(saida, "matriz.json"), encoding="utf-8"))
    assert dados["resumo"]["casos"] == 30 and dados["resumo"]["ok"]
    assert dados["resumo"]["com_ecu"]["evitadas"] == 15
    assert dados["resumo"]["sem_ecu"]["batidas_velocidade_cheia"] == 15
    assert len(dados["resumo"]["velocidades_validas"]) == 15
    assert dados["protocolo"]["versao"] == "4.3.1" and dados["data"]
    with open(os.path.join(saida, "matriz.csv"), encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    assert len(linhas) == 30 and set(matriz.COLUNAS_CSV) == set(linhas[0])
    assert {float(l["velocidade_kmh"]) for l in linhas} == set(vs)
    html = open(os.path.join(saida, "matriz.html"), encoding="utf-8").read()
    assert html.startswith("<!DOCTYPE html>") and "4.3.1" in html and "80 km/h" in html


def test_matriz_com_limite_da_bancada_sai_com_0_e_conta_a_velocidade_como_nao_valida(tmp_path):
    vs = [50.0, 80.0]
    res = _resultados_bons(vs)
    res[(80.0, "nenhuma")] = (8, json_run("inválido", lat=0.15))
    rc, saida = _rodar(tmp_path, "b", res, vs)
    assert rc == 0
    r = json.load(open(os.path.join(saida, "matriz.json"), encoding="utf-8"))["resumo"]
    assert r["limite_bancada"] == ["ccrs-80kmh-sem-ecu"] and r["velocidades_validas"] == [50.0]


def test_matriz_com_falha_sai_com_1(tmp_path):
    vs = [50.0]
    res = _resultados_bons(vs)
    res[(50.0, "software")] = (7, json_run(v_imp=50.4, ecu=True))
    assert _rodar(tmp_path, "c", res, vs)[0] == 1


def test_sobras_no_mundo_interrompem_a_matriz(tmp_path):
    vs = [50.0, 80.0]
    chamadas = []
    rc, saida = _rodar(tmp_path, "d", _resultados_bons(vs), vs,
                       sobras=lambda: chamadas.append(1) or (["vehicle.x (id 3)"] if len(chamadas) > 1 else []))
    assert rc == 1
    r = json.load(open(os.path.join(saida, "matriz.json"), encoding="utf-8"))["resumo"]
    assert r["casos"] == 2 and "ccrs-80kmh-sem-ecu" in r["faltando"]


# --- comparação de duas execuções -----------------------------------------------------------

def test_duas_execucoes_iguais_sao_identicas(tmp_path):
    vs = [10.0, 50.0, 80.0]
    _, a = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    _, b = _rodar(tmp_path, "b", _resultados_bons(vs), vs)
    assert matriz.main(["--comparar", a, b], log=lambda *x: None) == 0


def test_veredito_diferente_na_segunda_execucao(tmp_path):
    vs = [50.0]
    _, a = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    res = _resultados_bons(vs)
    res[(50.0, "software")] = (7, json_run(v_imp=20.0, cheia=False, ecu=True, serie_v=[50.0, 25.0, 20.0]))
    _, b = _rodar(tmp_path, "b", res, vs)
    c = matriz.comparar(matriz.carregar(a), matriz.carregar(b), a, b)
    assert not c["iguais"] and any("veredito" in p for p in c["problemas"])


def test_mesmo_veredito_mas_serie_diferente_nao_e_bit_a_bit(tmp_path):
    vs = [50.0]
    _, a = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    res = _resultados_bons(vs)
    res[(50.0, "software")] = (0, json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=10.0,
                                           serie_v=[50.0, 25.0001, 0.0]))
    _, b = _rodar(tmp_path, "b", res, vs)
    c = matriz.comparar(matriz.carregar(a), matriz.carregar(b), a, b)
    assert not c["iguais"] and any("bit a bit" in p and "passo 1" in p for p in c["problemas"])


def test_caso_faltando_numa_execucao(tmp_path):
    _, a = _rodar(tmp_path, "a", _resultados_bons([50.0, 80.0]), [50.0, 80.0])
    _, b = _rodar(tmp_path, "b", _resultados_bons([50.0]), [50.0])
    c = matriz.comparar(matriz.carregar(a), matriz.carregar(b))
    assert not c["iguais"] and any("só na execução A" in p for p in c["problemas"])


# --- HTML -----------------------------------------------------------------------------------

@pytest.mark.parametrize("ecu,r,rc,classe", [
    ("nenhuma", json_run(), 7, "reprovado"),
    ("software", json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2), 0, "aprovado"),
    ("nenhuma", json_run("inválido", lat=0.15), 8, "limite"),
    ("nenhuma", json_run("inválido", motivos=["colisão com outro ator"]), 8, "falha"),
    ("nenhuma", None, 1, "falha"),
])
def test_cor_do_selo_por_veredito(ecu, r, rc, classe):
    linha = matriz.linha_do_caso(50.0, ecu, rc, r)
    assert rel.classe_selo(linha) == classe
    assert ('class="selo %s"' % classe) in rel.selo(linha)


def test_html_tem_data_protocolo_commit_e_os_dois_lados(tmp_path):
    vs = [50.0, 80.0]
    res = _resultados_bons(vs)
    res[(80.0, "nenhuma")] = (8, json_run("inválido", lat=0.15))
    _, saida = _rodar(tmp_path, "h", res, vs)
    dados = matriz.carregar(saida)
    html = rel.gerar(dados)
    assert rel.data_legivel(dados["data"]) in html and "4.3.1" in html
    assert (dados["commit"] or "desconhecido") in html
    assert "Sem a ECU" in html and "Com a ECU" in html and "limite da bancada" in html
    assert "parou a" in html and "impacto a" in html
    assert "<script" not in html and "http" not in html.split("<body>")[1]   # autocontido


def test_html_escapa_o_texto_dos_motivos():
    r = json_run("inválido", motivos=["<script>alert(1)</script>"])
    linha = matriz.linha_do_caso(50.0, "nenhuma", 8, r)
    html = rel.gerar({"linhas": [linha], "resumo": matriz.resumo([linha], [50.0], ["nenhuma"])})
    assert "<script>alert" not in html and "&lt;script&gt;" in html


# --- ajustes depois da parada com o servidor (cartões, gráfico, data, D1, reprodutibilidade) -----

def _matriz_com_limite(tmp_path, nome="m", reduzida=False):
    """15 velocidades; 70, 75 e 80 km/h no limite da bancada nas duas colunas (como na parada de 2026-12-09)."""
    vs = list(config.MATRIZ_VELOCIDADES)
    res = _resultados_bons(vs)
    for v in (70.0, 75.0, 80.0):
        res[(v, "nenhuma")] = (8, json_run("inválido", lat=0.12, serie_v=[v, v + 0.5]))
        res[(v, "software")] = (8, json_run("inválido", v_imp=None, cheia=False, lat=0.08, ecu=True,
                                            serie_v=[v, v / 2, 0.0]))
    if reduzida:
        res[(65.0, "software")] = (7, json_run(v_imp=12.0, cheia=False, ecu=True, serie_v=[65.0, 30.0, 12.0]))
    _, saida = _rodar(tmp_path, nome, res, vs)
    return matriz.carregar(saida), saida


def test_cartoes_usam_as_velocidades_validas_como_denominador(tmp_path):
    dados, _ = _matriz_com_limite(tmp_path)
    c = [(n, l.replace("\u00a0", " ")) for n, l in rel.cartoes(dados["linhas"], dados["resumo"])]
    assert c[0] == ("12 de 12", "colisões evitadas com a ECU (velocidades válidas)")
    assert c[1] == ("12 de 12", "batidas em velocidade cheia sem a ECU (referência)")
    assert c[2] == ("3", "velocidades fora da validade: limite da bancada (70–80 km/h)")
    assert len(c) == 3                                   # sem redução: o cartão não aparece
    html = rel.gerar(dados)
    assert "12 de 12" in html and "15 de 15" not in html and "70–80\u00a0km/h" in html


def test_cartao_de_reducao_so_aparece_quando_ha_reducao(tmp_path):
    dados, _ = _matriz_com_limite(tmp_path, reduzida=True)
    c = dict((l, n) for n, l in rel.cartoes(dados["linhas"], dados["resumo"]))
    assert c["colisões evitadas com a ECU (velocidades válidas)"] == "11 de 12"
    assert c["com a ECU, impacto com redução de velocidade (velocidades válidas)"] == "1 de 12"


def test_faixas_de_velocidade():
    assert rel.faixas([80.0, 70.0, 75.0]) == "70–80\u00a0km/h"
    assert rel.faixas([10.0, 70.0, 75.0]) == "10 e 70–75\u00a0km/h"
    assert rel.faixas([60.0]) == "60\u00a0km/h"


def test_grafico_marca_as_colunas_do_limite_da_bancada(tmp_path):
    dados, _ = _matriz_com_limite(tmp_path)
    svg = rel.grafico(dados["linhas"], dados["resumo"]["velocidades"])
    # 3 velocidades x 2 colunas hachuradas, e uma marca "limite da bancada" por velocidade
    assert svg.count('class="limite-bancada"') == 6
    assert svg.count('class="marca-limite"') == 3
    assert svg.count("(inválido: limite da bancada)") == 3      # as barras de impacto (sem a ECU)
    # as válidas continuam com a cor cheia
    assert svg.count('fill="%s"' % rel.COR["serie_sem"]) == 12


def test_data_legivel():
    assert rel.data_legivel("2026-12-09T13:16:05-03:00") == "09/12/2026, 13:16"
    assert rel.data_legivel(None) == "—"


def test_d1_em_uma_linha_com_a_tabela_recolhida(tmp_path):
    dados, _ = _matriz_com_limite(tmp_path)
    html = rel.gerar(dados)
    d1 = html.split("tempo do laço (D1)")[1]
    assert "p99 do laço de 1,30\u00a0ms a 1,30\u00a0ms; máximo de 4,00\u00a0ms em 30 casos." in d1
    assert d1.index("<details>") < d1.index('<table class="info">')


def test_comparar_anotar_grava_a_reprodutibilidade_no_relatorio(tmp_path):
    vs = [50.0, 80.0]
    _, a = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    _, b = _rodar(tmp_path, "b", _resultados_bons(vs), vs)
    assert "não conferida" in open(os.path.join(a, "matriz.html"), encoding="utf-8").read()
    assert matriz.main(["--comparar", a, b, "--anotar"], log=lambda *x: None) == 0
    for d in (a, b):
        r = matriz.carregar(d)["reprodutibilidade"]
        assert r["identicas"] and r["casos_iguais"] == 4 and r["casos"] == 4
        assert ("2 execuções independentes, resultado idêntico bit a bit (4 de 4 casos)"
                in open(os.path.join(d, "matriz.html"), encoding="utf-8").read())


def test_comparar_sem_anotar_nao_mexe_nos_relatorios(tmp_path):
    vs = [50.0]
    _, a = _rodar(tmp_path, "a", _resultados_bons(vs), vs)
    _, b = _rodar(tmp_path, "b", _resultados_bons(vs), vs)
    matriz.main(["--comparar", a, b], log=lambda *x: None)
    assert "reprodutibilidade" not in matriz.carregar(a)


def test_reprodutibilidade_diferente_aparece_no_texto():
    t = rel.texto_reprodutibilidade({"execucoes": 2, "identicas": False, "casos": 30, "casos_diferentes": 2})
    assert "2 de 30 casos diferentes" in t
