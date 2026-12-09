"""ncap/demo_resumo.py (feat/demos), sem CARLA: JSON sintéticos do run.py (os da matriz).

DEMO_RESUMO_PATH aponta para uma cópia com mutação (validacao/demos.sh).
"""
import json
import re
from pathlib import Path

import pytest

from carregar_ncap import carregar
from test_ncap_matriz import json_run

demo = carregar("demo_resumo", "DEMO_RESUMO_PATH")
RAIZ = Path(__file__).resolve().parents[2]


def gravar(tmp_path, nome, r):
    arq = tmp_path / nome
    arq.write_text(json.dumps(r), encoding="utf-8")
    return str(arq)


@pytest.mark.parametrize("v,ecu,rc,r,esperado", [
    (50.0, "nenhuma", 7, json_run(), "esperado"),
    (50.0, "software", 0, json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2), "esperado"),
    (75.0, "software", 8, json_run("inválido", v_imp=None, cheia=False, lat=0.17, ecu=True), "limite_bancada"),
    (75.0, "nenhuma", 8, json_run("inválido", lat=0.17), "limite_bancada"),
    (50.0, "nenhuma", 8, json_run("inválido", motivos=["colisão com outro ator"]), "falha"),
    (50.0, "software", 13, json_run(ecu=True), "falha"),
])
def test_situacao_igual_a_da_matriz(tmp_path, v, ecu, rc, r, esperado):
    arq = gravar(tmp_path, "caso.json", r)
    assert demo.situacao(v, ecu, rc, arq)[0] == esperado
    assert demo.situacao(v, ecu, rc, arq) == demo.matriz.situacao(v, ecu, rc, r)


def test_situacao_sem_json_e_falha(tmp_path):
    assert demo.situacao(50.0, "nenhuma", 7, str(tmp_path / "nao_existe.json"))[0] == "falha"


def test_cli_situacao_imprime_situacao_e_motivo(tmp_path):
    arq = gravar(tmp_path, "c.json", json_run("inválido", lat=0.17))
    saida = []
    assert demo.main(["situacao", "75", "nenhuma", "8", arq], saida=saida.append) == 0
    sit, motivo = saida[0].split("\t")
    assert sit == "limite_bancada" and "lateral" in motivo


def test_tabela_impacto_parada_e_freio(tmp_path):
    sem = gravar(tmp_path, "sem.json", json_run())
    com = gravar(tmp_path, "com.json", json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2))
    lim = gravar(tmp_path, "lim.json", json_run("inválido", v_imp=None, cheia=False, lat=0.17, ecu=True,
                                                 gap_final=4.04))
    t = demo.tabela([(50.0, "nenhuma", 7, sem), (50.0, "software", 0, com), (75.0, "software", 8, lim)])
    linhas = t.splitlines()
    assert len(linhas) == 5
    assert "REPROVADO" in linhas[2] and "esperado" in linhas[2] and "impacto a 50,49 km/h" in linhas[2]
    assert "APROVADO" in linhas[3] and "parou a 9,20 m do alvo" in linhas[3] and "passo 1083" in linhas[3]
    assert "INVÁLIDO" in linhas[4] and "limite da bancada" in linhas[4] and "parou a 4,04 m" in linhas[4]


def test_tabela_marca_falha(tmp_path):
    arq = gravar(tmp_path, "f.json", json_run(ecu=True))
    assert "FALHA" in demo.tabela([(50.0, "software", 13, arq)]).splitlines()[2]


def codigos_do_readme():
    texto = (RAIZ / "README.md").read_text(encoding="utf-8")
    secao = texto.split("## Códigos de saída", 1)[1].split("\n---", 1)[0]
    codigos = set()
    for linha in secao.splitlines():
        m = re.match(r"^\|\s*([0-9][0-9 /]*)\s*\|", linha)
        if m:
            codigos |= {int(c) for c in m.group(1).split("/")}
    return codigos


def test_codigos_iguais_aos_da_tabela_do_readme():
    assert codigos_do_readme() == set(demo.CODIGOS)


def test_explicar_codigo():
    assert demo.explicar_codigo(13).startswith("código 13: ECU sem resposta")
    assert "down_ncap" in demo.explicar_codigo("3")
    assert "inesperado" in demo.explicar_codigo(99)


def test_argumentos_errados_saem_com_2():
    assert demo.main(["tabela"], saida=lambda *_: None) == 2
    assert demo.main(["outra"], saida=lambda *_: None) == 2
