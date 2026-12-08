"""Relatório e decisão do ncap/medir_desempenho.py, sem CARLA."""
import pytest

from carregar_ncap import carregar

medir = carregar("medir_desempenho", "MEDIR_PATH")


def resultado(cenario, modo, p99, media=1.0, passo=0.010, overruns=None):
    r = {"cenario": cenario, "modo": modo, "passo_s": passo,
         "tick": {"n": 980, "media_ms": media, "p50_ms": media, "p95_ms": p99 / 2, "p99_ms": p99, "max_ms": p99 * 2},
         "tempo_real": None, "acima_do_passo": 0}
    if overruns is not None:
        r["tempo_real"] = {"overruns": overruns, "overruns_apos_aquecimento": overruns, "atraso_max_ms": 1.0}
    return r


def medicao(p99s, passo=0.010):
    rs = [resultado(c, m, p, passo=passo) for (c, m), p in zip(
        [("parado", "livre"), ("andando", "livre"), ("parado", "tempo_real"), ("andando", "tempo_real")], p99s)]
    return {"passo_s": passo, "resultados": rs, "decisao": medir.consolidar(rs)}


def test_decisao_usa_o_pior_p99():
    d = medir.consolidar(medicao([2.0, 6.5, 3.0, 9.0])["resultados"])
    assert d["p99_pior_ms"] == 9.0
    assert d["execucao_pior"] == "andando_tempo_real_10ms"
    assert d["passo_escolhido_s"] == 0.020


def test_todos_abaixo_de_7ms_dao_10ms():
    assert medir.consolidar(medicao([2.0, 6.9, 3.0, 4.0])["resultados"])["passo_escolhido_s"] == 0.010


def test_acima_de_14ms_nao_decide():
    assert medir.consolidar(medicao([2.0, 15.0, 3.0, 4.0])["resultados"])["passo_escolhido_s"] is None


@pytest.mark.parametrize("p99s_20ms, esperado", [
    ([8.0, 9.0, 8.5, 13.0], 0.020),    # confirma 20 ms
    ([3.0, 4.0, 3.5, 5.0], 0.020),     # a 20 ms deu < 7 ms: fica 20 ms (conservador)
    ([8.0, 9.0, 8.5, 14.5], None),     # nem 20 ms cabe
])
def test_decisao_final_pela_ultima_medicao(p99s_20ms, esperado):
    medicoes = [medicao([5.0, 9.0, 6.0, 8.0]), medicao(p99s_20ms, passo=0.020)]
    assert medir.decisao_final(medicoes)["passo_escolhido_s"] == esperado


def test_decisao_final_com_uma_medicao():
    assert medir.decisao_final([medicao([2.0, 3.0, 2.5, 4.0])])["passo_escolhido_s"] == 0.010


def estado(fonte="tomada", governor="performance"):
    return {"fonte": fonte, "baterias": [{"nome": "BAT0", "status": "Not charging", "capacidade_pct": 76}],
            "governor": governor, "driver": "amd-pstate-epp", "epp": "performance",
            "platform_profile": "performance", "perfil": "performance",
            "kernel": "7.0.0", "cpu": "AMD Ryzen 7 7735HS"}


LINHA_LOW = ("65052 /proj/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 "
             "-RenderOffScreen -quality-level=Low -nosound")


def relatorio(inicio, fim, medicoes, servidor=None):
    return {"data": "2026-12-08T02:00:00-03:00", "mapa": "Town04", "passos": 1000, "aquecimento": 20,
            "servidor": "0.9.15", "regra_passo": [[0.007, 0.010], [0.014, 0.020]],
            "servidor_processo": servidor or {"linha": LINHA_LOW, "processos": [LINHA_LOW], "avisos": []},
            "maquina": {"inicio": inicio, "fim": fim,
                        "mudancas": medir.maquina.mudancas(inicio, fim)},
            "medicoes": medicoes, "decisao": medir.decisao_final(medicoes)}


def test_resumo_tem_tabela_maquina_e_decisao():
    m = medicao([2.0, 3.0, 2.5, 4.0])
    m["resultados"][2]["tempo_real"] = {"overruns": 3, "overruns_apos_aquecimento": 2, "atraso_max_ms": 1.5}
    m["resultados"][1]["acima_do_passo"] = 7
    texto = medir.texto_resumo(relatorio(estado(), estado(), [m]))
    assert "máquina (início): tomada | bateria 76% Not charging | governor performance" in texto
    assert "AMD Ryzen 7 7735HS" in texto
    assert "parado_tempo_real_10ms" in texto and "2/980" in texto
    linha_andando = next(l for l in texto.splitlines() if l.startswith("andando_livre_10ms"))
    assert linha_andando.split()[-2:] == ["7", "-"], "coluna '> passo' do andando_livre"
    assert "DECISÃO: passo de 10 ms (pior p99 4.00 ms" in texto
    assert "AVISO" not in texto


def test_resumo_avisa_quando_a_maquina_muda_no_meio():
    texto = medir.texto_resumo(relatorio(estado(), estado(fonte="bateria"), [medicao([2.0, 3.0, 2.5, 4.0])]))
    assert "AVISO: o estado da máquina mudou durante a medição: fonte tomada -> bateria" in texto


def test_resumo_mostra_o_servidor_e_os_avisos():
    m = [medicao([2.0, 3.0, 2.5, 4.0])]
    texto = medir.texto_resumo(relatorio(estado(), estado(), m))
    assert "servidor: " + LINHA_LOW in texto and "AVISO (servidor)" not in texto
    epic = {"linha": "1 CarlaUE4-Linux-Shipping CarlaUE4", "processos": [],
            "avisos": ["servidor sem -RenderOffScreen (com janela)"]}
    texto = medir.texto_resumo(relatorio(estado(), estado(), m, servidor=epic))
    assert "AVISO (servidor): servidor sem -RenderOffScreen (com janela)" in texto


def test_resumo_sem_passo_pede_decisao():
    texto = medir.texto_resumo(relatorio(estado(), estado(), [medicao([2.0, 30.0, 2.5, 4.0])]))
    assert "DECISÃO: nenhum passo cabe (pior p99 30.00 ms)" in texto
