"""ncap/periodos.py com capturas sintéticas no formato do candump -ta (sem vcan).

PERIODOS_PATH aponta para outra versão (mutantes do validacao/etapa-2.sh).
"""
import random

import pytest

from carregar_ncap import carregar
from ncap import config, ponte

periodos = carregar("periodos", "PERIODOS_PATH")

PASSOS = 1000


@pytest.fixture(scope="module")
def db():
    return ponte.carregar_dbc()


def captura(db, passos=PASSOS, jitter_s=0.00005, perder=(), congelar=None, periodo_s=0.010, extra=None, semente=1):
    """Linhas do candump -ta como a ponte as produziria: transmissão j em j·periodo + jitter."""
    rnd = random.Random(semente)
    cont = {m.frame_id: 0 for m in db.messages}
    linhas = []
    t0 = 1765200000.0
    for j in range(passos):
        t = t0 + j * periodo_s + rnd.uniform(-jitter_s, jitter_s)
        if extra:
            t += extra(j)
        for m in sorted(db.messages, key=lambda m: m.frame_id):
            if not ponte.agenda(j, config.PASSO_S, m.cycle_time):
                continue
            c = cont[m.frame_id]
            if congelar is None or m.frame_id != congelar:
                cont[m.frame_id] = (c + 1) % 15
            if (m.frame_id, j) in perder:
                continue
            valores = {s.name: 0 for s in m.signals}
            valores[m.name + "_Counter"] = c
            dados = m.encode(valores)
            linhas.append("(%.6f)  vcan0  %03X   [8]  %s\n" % (
                t, m.frame_id, " ".join("%02X" % b for b in dados)))
    return linhas


def test_le_o_formato_do_candump_ta():
    q = periodos.ler_candump([
        "(1765200000.123456)  vcan0  110   [8]  00 03 2E FB 00 00 00 00\n",
        "lixo\n",
        " (1765200000.133456)  vcan0  110   [8]  00 04 2E FB 00 00 00 00\n",
    ])
    assert list(q) == [0x110]
    assert q[0x110][1][0] == pytest.approx(1765200000.133456)
    assert q[0x110][0][1] == bytes.fromhex("00032EFB00000000")


def test_captura_boa_passa(db):
    rel = periodos.analisar(captura(db), db=db, passos=PASSOS)
    assert rel["ok"], periodos.texto(rel)
    r110, r150 = rel["ids"]["0x110"], rel["ids"]["0x150"]
    assert r110["n"] == 1000 and r110["esperado"] == 1000
    assert r150["n"] == 100 and r150["esperado"] == 100
    assert r110["media_ms"] == pytest.approx(10.0, abs=0.01)
    assert r150["media_ms"] == pytest.approx(100.0, abs=0.01)
    assert "RESULTADO: todos os IDs dentro" in periodos.texto(rel)


def test_separa_por_id_e_nao_pelo_quadro_anterior(db):
    """Os 6 IDs de 10 ms saem juntos (µs de distância): se o período fosse o -td de qualquer
    ID, a média seria ~1,4 ms. Separado por ID, é 10 ms."""
    rel = periodos.analisar(captura(db), db=db)
    assert all(r["media_ms"] > 9.9 for r in rel["ids"].values())


def test_quadro_perdido_reprova(db):
    rel = periodos.analisar(captura(db, perder={(0x120, 500)}), db=db, passos=PASSOS)
    r = rel["ids"]["0x120"]
    assert not rel["ok"] and not r["ok"]
    assert r["itens"]["maximo"] is False and r["itens"]["contador"] is False
    assert r["itens"]["quadros"] is False
    assert rel["ids"]["0x110"]["ok"]


def test_jitter_de_2_ms_reprova(db):
    rel = periodos.analisar(captura(db, jitter_s=0.002), db=db, passos=PASSOS)
    r = rel["ids"]["0x110"]
    assert not r["ok"] and (r["itens"]["p1"] is False or r["itens"]["p99"] is False)


def test_contador_congelado_reprova(db):
    rel = periodos.analisar(captura(db, congelar=0x140), db=db, passos=PASSOS)
    assert rel["ids"]["0x140"]["saltos_contador"] == 999
    assert rel["ids"]["0x140"]["itens"]["contador"] is False and not rel["ok"]


def test_periodo_medio_fora_reprova(db):
    rel = periodos.analisar(captura(db, periodo_s=0.0102), db=db)
    assert rel["ids"]["0x110"]["itens"]["media"] is False and not rel["ok"]


def test_atraso_isolado_de_um_passo_passa_e_dois_ciclos_reprova(db):
    """Um overrun isolado de 5 ms (o RelogioTempoReal recomeça sem rajada: um período de 15 ms
    e depois 10 ms) fica dentro; um buraco de 2 ciclos ou mais, não."""
    um = periodos.analisar(captura(db, extra=lambda j: 0.005 if j >= 500 else 0.0), db=db, passos=PASSOS)
    assert um["ids"]["0x110"]["ok"], periodos.texto(um)
    dois = periodos.analisar(captura(db, extra=lambda j: 0.0105 if j >= 500 else 0.0), db=db, passos=PASSOS)
    assert dois["ids"]["0x110"]["itens"]["maximo"] is False


def test_poucos_quadros_reprova(db):
    rel = periodos.analisar(captura(db, passos=900), db=db, passos=PASSOS)
    assert rel["ids"]["0x110"]["itens"]["quadros"] is False and not rel["ok"]


def test_cli_codigos_de_saida(db, tmp_path, capsys):
    boa = tmp_path / "boa.txt"
    boa.write_text("".join(captura(db)), encoding="utf-8")
    assert periodos.main([str(boa), "--passos", str(PASSOS), "--json", str(tmp_path / "r.json")]) == 0
    ruim = tmp_path / "ruim.txt"
    ruim.write_text("".join(captura(db, congelar=0x110)), encoding="utf-8")
    assert periodos.main([str(ruim)]) == 1
    vazia = tmp_path / "vazia.txt"
    vazia.write_text("", encoding="utf-8")
    assert periodos.main([str(vazia)]) == 2
    assert "FORA: contador" in capsys.readouterr().out
