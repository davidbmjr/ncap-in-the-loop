"""ncap/periodos_radar.py (Etapa 4) com capturas sintéticas no formato do candump -ta.

As capturas saem do próprio radar num mundo falso (tempo = passo × 10 ms + jitter) e depois são
estragadas de propósito: ciclo perdido, 0x60B antes do 0x60A, intervalo de 90 ms, 0x201 faltando.
Precisa do ncap/dbc/radar.dbc (fora do git): sem ele, pula com aviso.
"""
import random

import pytest

from carregar_ncap import carregar
from test_ncap_radar import ALVO, Bus, Mundo, Obj, db  # noqa: F401  (db: fixture)

periodos_radar = carregar("periodos_radar", "PERIODOS_RADAR_PATH")
radar = periodos_radar.radar_mod
config = periodos_radar.config
T0 = 1765000000.0


def captura(db, passos=1500, jitter_ms=0.05, semente=1, ciclo_ms=None):
    """Linhas do candump -ta vcan2 de uma execução falsa (ego a 10 m/s, alvo parado e mais um)."""
    rnd = random.Random(semente)
    mundo = Mundo(Obj(1, 0.0, vx=10.0), [Obj(ALVO, 200.0), Obj(77, 190.0, y=-3.5)])
    bus = Bus()
    r = radar.Radar(bus, 0.01, db=db)
    if ciclo_ms:
        r.ciclo_objetos = ciclo_ms
    r.preparar(mundo, mundo.ego)
    r.atualizar()
    linhas = []
    for i in range(passos):
        antes = len(bus.enviados)
        r.enviar()
        t = T0 + i * 0.01 + rnd.uniform(-jitter_ms, jitter_ms) / 1000.0
        for k, q in enumerate(bus.enviados[antes:]):
            linhas.append("(%.6f)  vcan2  %03X   [%d]  %s" % (t + k * 2e-6, q.arbitration_id, q.dlc,
                                                           " ".join("%02X" % b for b in q.data)))
        mundo.andar()
        r.atualizar()
    return linhas


def ids(linhas):
    return [l.split()[2] for l in linhas]


def test_captura_boa_passa(db):
    rel = periodos_radar.analisar(captura(db), db=db)
    o = rel["objetos"]
    assert rel["ok"], periodos_radar.texto(rel)
    assert o["intervalos_nominais_ms"] == [70.0, 80.0] and o["objetos_por_ciclo"] == [2]
    assert o["intervalos"]["media_ms"] == pytest.approx(72.0, rel=0.01)
    assert rel["estado"]["n"] == 15


def test_jitter_que_passa_de_80_ms_cabe_na_folga(db):
    """O motivo do jitter tolerado (plano, D1): um intervalo de 80 ms medido como 80,03 ms."""
    rel = periodos_radar.analisar(captura(db, jitter_ms=0.5), db=db)
    assert rel["objetos"]["intervalos"]["max_ms"] > 80.0 and rel["ok"]


def _sem_ciclo(linhas, n):
    """Tira o n-ésimo 0x60A e os 0x60B que vêm depois dele."""
    inicio = [k for k, i in enumerate(ids(linhas)) if i == "60A"][n]
    fim = inicio + 1
    while ids(linhas)[fim] == "60B":
        fim += 1
    return linhas[:inicio] + linhas[fim:]


def test_ciclo_perdido_reprova(db):
    rel = periodos_radar.analisar(_sem_ciclo(captura(db), 40), db=db)
    o = rel["objetos"]
    assert not rel["ok"] and o["saltos_meas_counter"] == 1 and o["n_fora_da_faixa"] == 1
    assert not o["itens"]["nominal"]


def test_0x60b_antes_do_0x60a_reprova(db):
    linhas = captura(db)
    k = ids(linhas).index("60A", 50)
    linhas[k], linhas[k + 1] = linhas[k + 1], linhas[k]
    rel = periodos_radar.analisar(linhas, db=db)
    assert not rel["objetos"]["itens"]["ordem"] and not rel["ok"]


def test_0x60b_antes_do_primeiro_0x60a_reprova(db):
    linhas = captura(db)
    k = ids(linhas).index("60B")
    rel = periodos_radar.analisar([linhas[k]] + linhas, db=db)
    assert any("antes do 1º 0x60A" in e for e in rel["objetos"]["erros_ordem"])


def test_ciclo_de_90_ms_reprova(db):
    rel = periodos_radar.analisar(captura(db, ciclo_ms=90), db=db)
    o = rel["objetos"]
    assert not o["itens"]["faixa"] and not o["itens"]["nominal"] and not o["itens"]["media"]


def test_0x201_faltando_e_0x700_fora_de_lugar_reprovam(db):
    linhas = captura(db)
    k, k2 = [n for n, i in enumerate(ids(linhas)) if i == "201"][5:7]
    sem_dois = linhas[:k] + linhas[k + 2:k2] + linhas[k2 + 2:]             # 2 x (0x201 e 0x700) a menos
    assert not periodos_radar.analisar(sem_dois, db=db)["estado"]["itens"]["maximo"]
    rel = periodos_radar.analisar(linhas[:k + 1] + linhas[k + 2:], db=db)  # sem só o 0x700
    assert rel["estado"]["sem_0x700_logo_depois"] == 1 and not rel["estado"]["ok"]


def test_main_codigos(db, tmp_path, capsys):
    boa = tmp_path / "boa.txt"
    boa.write_text("\n".join(captura(db)) + "\n", encoding="utf-8")
    assert periodos_radar.main([str(boa), "--json", str(tmp_path / "r.json")]) == 0
    ruim = tmp_path / "ruim.txt"
    ruim.write_text("\n".join(_sem_ciclo(captura(db), 10)) + "\n", encoding="utf-8")
    assert periodos_radar.main([str(ruim)]) == 1
    vazia = tmp_path / "vazia.txt"
    vazia.write_text("", encoding="utf-8")
    assert periodos_radar.main([str(vazia)]) == 2
    assert "RESULTADO: radar FORA" in capsys.readouterr().out
