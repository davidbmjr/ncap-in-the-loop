"""Matriz do CCRs com o servidor real (Etapa 7, "Pronto quando").

    NCAP_MATRIZ_CARLA=1 NCAP_MATRIZ_SAIDA=DIR python -m pytest -m carla tests/ncap/test_ncap_matriz_carla.py -k ccrs

Um teste por caso (15 velocidades do protocolo x {sem ECU, ECU em software}), ids como
"ccrs-50kmh-ecu-software". Cada caso é um processo novo do ncap.run. No fim da sessão, grava
matriz.json/csv/html em NCAP_MATRIZ_SAIDA (padrão: validacao/evidencias/etapa-7/matriz-pytest).
Casos "limite da bancada" (inválidos só pela lateral/guinada: o ego anda com steer = 0) viram
xfail, visível no resumo. A D1 é só informação.

Só roda com NCAP_MATRIZ_CARLA=1: os etapa-N.sh antigos rodam o "-m carla tests/" inteiro, e a
matriz somaria ~5 min a cada regressão.
"""
import os
from pathlib import Path

import pytest

from carregar_ncap import carregar

matriz = carregar("matriz", "MATRIZ_PATH")
config = matriz.config
REPO = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.carla,
    pytest.mark.skipif(os.environ.get("NCAP_MATRIZ_CARLA") != "1",
                       reason="a matriz leva ~5 min: rode com NCAP_MATRIZ_CARLA=1"),
]

CASOS = [(v, e) for v in config.MATRIZ_VELOCIDADES for e in config.MATRIZ_ECUS]


@pytest.fixture(scope="session")
def coletor():
    saida = os.path.abspath(os.environ.get("NCAP_MATRIZ_SAIDA")
                            or str(REPO / config.EVIDENCIAS_ETAPA_7 / "matriz-pytest"))
    os.makedirs(saida, exist_ok=True)
    estado = {"saida": saida, "linhas": [], "maquina_inicio": matriz.maquina.estado(),
              "uso_inicio": matriz.servidor_local.estado(config.HOST, config.PORTA).get("uso")}
    yield estado
    if estado["linhas"]:
        meta = matriz.metadados(estado["linhas"], saida, estado["maquina_inicio"], matriz.maquina.estado())
        meta.update(velocidades=list(config.MATRIZ_VELOCIDADES), ecus=list(config.MATRIZ_ECUS),
                    servidor_uso={"inicio": estado["uso_inicio"],
                                  "fim": matriz.servidor_local.estado(config.HOST, config.PORTA).get("uso")})
        matriz.gravar(saida, estado["linhas"], meta)


@pytest.mark.parametrize("v,ecu", CASOS, ids=[matriz.nome_caso(v, e) for v, e in CASOS])
def test_ccrs_matriz(coletor, v, ecu):
    saida = coletor["saida"]

    def executar(v_kmh, e, arq):
        return matriz.executar_run(v_kmh, e, arq, saida, ["--host", config.HOST, "--porta", str(config.PORTA)])

    linha = matriz.rodar_caso(v, ecu, saida, executar, lambda: matriz.repeticoes.sobras_no_mundo())
    linha.pop("abortar", None)
    coletor["linhas"].append(linha)
    if linha["situacao"] == matriz.LIMITE_BANCADA:
        pytest.xfail("limite da bancada: %s" % linha["motivo_situacao"])
    assert linha["situacao"] == matriz.ESPERADO, "%s: %s" % (linha["caso"], linha["motivo_situacao"])
