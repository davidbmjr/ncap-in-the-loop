"""ncap/repeticoes.py: N execuções do CCRs e o critério "mesmo resultado" (Pronto quando da Etapa 3).

REPETICOES_PATH aponta para outra versão (mutantes do validacao/etapa-3.sh).
"""
import json
from pathlib import Path

import pytest

from carregar_ncap import carregar

rep = carregar("repeticoes", "REPETICOES_PATH")
config = rep.config


def resultado(veredito="reprovado", v=50.5, passo=713, cheia=None):
    imp = None if v is None else {"v_impacto_kmh": v, "passo": passo, "frame": 1000 + passo}
    if cheia is None:
        cheia = imp is not None and 50.0 <= v <= 51.0
    return {"ccrs": {"veredito": veredito, "velocidade_kmh": 50.0, "impacto": imp,
                     "impacto_velocidade_cheia": cheia, "motivos": []}}


def test_cinco_iguais_reprovados_em_velocidade_cheia_e_pronto():
    c = rep.comparar([resultado() for _ in range(5)], 50.0)
    assert c["consistente"] and c["pronto"] and c["problemas"] == []
    assert c["mediana_v_impacto_kmh"] == 50.5 and c["mediana_passo"] == 713


def test_diferenca_dentro_da_tolerancia_e_consistente():
    rs = [resultado(v=50.5 + d, passo=713 + p) for d, p in ((0, 0), (0.05, 1), (-0.1, -1), (0.1, 0), (0, 1))]
    assert rep.comparar(rs, 50.0)["consistente"]


def test_veredito_diferente_nao_e_consistente():
    rs = [resultado() for _ in range(4)] + [resultado("inválido")]
    c = rep.comparar(rs, 50.0)
    assert not c["consistente"] and not c["pronto"] and any("veredito" in p for p in c["problemas"])


def test_v_impacto_longe_da_mediana_nao_e_consistente():
    rs = [resultado() for _ in range(4)] + [resultado(v=50.75)]
    c = rep.comparar(rs, 50.0)
    assert not c["consistente"] and any("V_impact" in p for p in c["problemas"])


def test_passo_longe_da_mediana_nao_e_consistente():
    rs = [resultado() for _ in range(4)] + [resultado(passo=716)]
    c = rep.comparar(rs, 50.0)
    assert not c["consistente"] and any("passo" in p for p in c["problemas"])


def test_reprovado_com_reducao_de_velocidade_nao_e_pronto():
    """Consistente, mas o impacto não foi em velocidade cheia: não serve de "Pronto quando"."""
    rs = [resultado(v=42.0) for _ in range(5)]
    c = rep.comparar(rs, 50.0)
    assert c["consistente"] and not c["pronto"] and any("velocidade cheia" in p for p in c["problemas"])


def test_aprovado_consistente_nao_e_pronto():
    c = rep.comparar([resultado("aprovado", v=None) for _ in range(5)], 50.0)
    assert c["consistente"] and not c["pronto"]


def test_execucao_sem_json_nao_e_consistente():
    c = rep.comparar([resultado(), None, resultado(), resultado(), resultado()], 50.0)
    assert not c["consistente"] and not c["pronto"]


def test_poucas_repeticoes_nao_e_pronto():
    c = rep.comparar([resultado() for _ in range(3)], 50.0, n_exigido=5)
    assert not c["pronto"]


# --- laço completo, com execução e conferência de sobras falsas --------------------------------

def test_repetir_grava_evidencia_e_sai_com_0(tmp_path):
    chamadas = []

    def executar(i, arq):
        chamadas.append(arq)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(resultado(passo=713 + i % 2), f)
        return 7

    rc = rep.repetir(50.0, 5, str(tmp_path), executar=executar, sobras=lambda: [], log=lambda *a: None)
    assert rc == 0 and len(chamadas) == 5
    resumo = json.loads((tmp_path / "repeticoes-ccrs-50kmh.json").read_text(encoding="utf-8"))
    assert resumo["pronto"] and len(resumo["execucoes"]) == 5
    assert resumo["criterio"]["tol_kmh"] == config.REPETICAO_TOL_KMH


def test_resumo_registra_o_tempo_no_ar_do_servidor(tmp_path):
    def executar(i, arq):
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(resultado(), f)
        return 7

    u0 = {"pid": 1, "no_ar_s": 30, "cpu_media_pct": 200.0, "cpu_s": 60}
    u1 = dict(u0, no_ar_s=120)
    usos = iter([u0, u1])
    rep.repetir(50.0, 2, str(tmp_path), executar=executar, sobras=lambda: [], log=lambda *a: None,
                uso_servidor=lambda: next(usos))
    resumo = json.loads((tmp_path / "repeticoes-ccrs-50kmh.json").read_text(encoding="utf-8"))
    assert resumo["servidor_uso"] == {"inicio": u0, "fim": u1}


def test_sobra_de_ator_para_antes_da_repeticao(tmp_path):
    n = []

    def executar(i, arq):
        n.append(i)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(resultado(), f)
        return 7

    sobras = iter([[], ["vehicle.lincoln.mkz_2020 (id 31)"]])
    rc = rep.repetir(50.0, 5, str(tmp_path), executar=executar, sobras=lambda: next(sobras),
                     log=lambda *a: None)
    assert rc == 1 and n == [0]


def test_codigo_inesperado_do_run_para(tmp_path):
    rc = rep.repetir(50.0, 5, str(tmp_path), executar=lambda i, arq: 3, sobras=lambda: [],
                     log=lambda *a: None)
    assert rc == 1


def test_divergencia_sai_com_1(tmp_path):
    def executar(i, arq):
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(resultado(v=50.5 if i else 50.9), f)
        return 7

    assert rep.repetir(50.0, 5, str(tmp_path), executar=executar, sobras=lambda: [], log=lambda *a: None) == 1


def test_comando_do_run():
    cmd = rep.comando_run(50.0, "/x/r.json", ["--renderizacao", "manter"])
    assert cmd[1:4] == ["-m", "ncap.run", "--cenario"] and "ccrs" in cmd
    assert cmd[cmd.index("--velocidade") + 1] == "50" and cmd[cmd.index("--json") + 1] == "/x/r.json"
    assert cmd[-2:] == ["--renderizacao", "manter"]


def test_argumentos_padrao():
    op = rep.argumentos([])
    assert op.n == config.REPETICOES_N and op.velocidade == config.CCRS_VELOCIDADE_PADRAO_KMH
    assert op.saida == config.EVIDENCIAS_ETAPA_3
    with pytest.raises(SystemExit):
        rep.argumentos(["--n", "1"])


# --- Etapa 6: com a ECU, o "mesmo resultado" é evitar (ou reduzir) sempre igual ----------------

def com_ecu(veredito="aprovado", v=None, passo=None, pedido=1083, passos=1290, v_kmh=None, gap_final=9.1991):
    r = resultado(veredito, v=v, passo=passo)
    r["ecu"] = {"freio": {"primeiro_pedido_passo": pedido, "atraso_passos": 0}}
    r["passos"] = passos
    r["ccrs"]["serie"] = {"v_kmh": list(v_kmh) if v_kmh is not None else [50.0] * passos, "gap_m": [60.0, gap_final]}
    return r


def test_com_ecu_cinco_aprovadas_iguais_e_pronto():
    c = rep.comparar([com_ecu() for _ in range(5)], 50.0, com_ecu=True)
    assert c["consistente"] and c["pronto"] and c["problemas"] == []
    assert c["primeiro_pedido_passo"] == [1083] * 5 and c["mediana_parada"] == 1290


def test_com_ecu_reprovado_com_reducao_e_pronto():
    c = rep.comparar([com_ecu("reprovado", v=12.3, passo=1300) for _ in range(5)], 50.0, com_ecu=True)
    assert c["pronto"]


def test_com_ecu_batida_em_velocidade_cheia_nao_e_pronto():
    c = rep.comparar([com_ecu("reprovado", v=50.5, passo=1283) for _ in range(5)], 50.0, com_ecu=True)
    assert c["consistente"] and not c["pronto"]
    assert any("evitar ou reduzir" in p for p in c["problemas"])


def test_com_ecu_pedido_ou_parada_diferentes_nao_e_consistente():
    rs = [com_ecu() for _ in range(4)] + [com_ecu(pedido=1090)]
    assert not rep.comparar(rs, 50.0, com_ecu=True)["consistente"]
    rs = [com_ecu() for _ in range(4)] + [com_ecu(passos=1300)]
    assert not rep.comparar(rs, 50.0, com_ecu=True)["consistente"]


def test_com_ecu_sem_pedido_de_freio_nao_e_consistente():
    rs = [com_ecu() for _ in range(4)] + [com_ecu(pedido=None)]
    c = rep.comparar(rs, 50.0, com_ecu=True)
    assert not c["consistente"] and any("sem pedido" in p for p in c["problemas"])


def test_com_ecu_repassa_a_opcao_e_grava_com_outro_nome(tmp_path):
    op = rep.argumentos(["--ecu", "software"])
    assert op.ecu == "software" and op.saida == config.EVIDENCIAS_ETAPA_6

    def executar(i, arq):
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(com_ecu(), f)
        return 0
    rc = rep.repetir(50.0, 2, str(tmp_path), executar=executar, sobras=lambda: [], log=lambda *a: None,
                     ecu="software")
    assert rc == 0 and (tmp_path / "repeticoes-ccrs-50kmh-ecu-software.json").exists()


# --- Etapa 6: com a ECU, o resultado é bit a bit idêntico ----------------------------------------
# Séries reais do experimento 3c (2026-12-09, apply_control assíncrono): A02 é a série mais
# comum; A05 e A08 divergem antes da ECU agir. O critério antigo (veredito, 1º freio e parada a
# até 1 passo) aceitava todas.
SERIE_A = json.loads((Path(__file__).parent / "dados" / "repeticoes_serie_a_etapa6.json").read_text(encoding="utf-8"))


def da_serie_a(nome):
    d = SERIE_A[nome]
    return com_ecu(d["veredito"], pedido=d["primeiro_pedido_passo"], passos=d["passos"], v_kmh=d["v_kmh"],
                   gap_final=d["gap_final_m"])


def test_com_ecu_series_identicas_da_serie_a_sao_pronto():
    c = rep.comparar([da_serie_a("referencia_A02") for _ in range(5)], 50.0, com_ecu=True)
    assert c["consistente"] and c["pronto"], c["problemas"]
    assert len(set(c["assinaturas"])) == 1 and c["gap_final_m"] == [9.1991] * 5


@pytest.mark.parametrize("divergente,passo,gap", [("A08", 1181, 9.1956), ("A05", 267, 9.3856)])
def test_com_ecu_serie_divergente_da_serie_a_nao_e_consistente(divergente, passo, gap):
    rs = [da_serie_a("referencia_A02") for _ in range(4)] + [da_serie_a(divergente)]
    c = rep.comparar(rs, 50.0, com_ecu=True)
    assert not c["consistente"] and not c["pronto"]
    [p] = [p for p in c["problemas"] if "bit a bit" in p]
    assert "execução 4 (velocidade diverge a partir do passo %d; distância final %.4f m)" % (passo, gap) in p
    # o critério antigo não pegava: mesmo veredito, 1º freio igual e parada a até 1 passo
    assert all("bit a bit" in p for p in c["problemas"])


def test_com_ecu_sem_a_serie_nao_e_consistente():
    rs = [com_ecu() for _ in range(5)]
    del rs[2]["ccrs"]["serie"]
    c = rep.comparar(rs, 50.0, com_ecu=True)
    assert not c["consistente"] and any("sem a série" in p for p in c["problemas"])
