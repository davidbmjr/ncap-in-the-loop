"""--visual, --gravar e o replay com o servidor do CARLA real (pytest -m carla).

Prova que o visual e a gravação NÃO mudam a simulação: o mesmo CCRs 50 km/h, com e sem
--visual e com e sem --gravar, dá o veredito, a V_impact e o passo da Etapa 3, bit a bit.
Depois, o replay da gravação termina com o servidor assíncrono e sem vehicle/sensor.

Painel do replay (feat/replay-painel): durante o --gravar, o teste escuta o próprio CAN (0x110
no vcan0; 0x60A/0x60B no vcan2) e confere que o texto refeito do JSON pelo replay
(replay.textos_do_painel) é, passo a passo, o que um visual.Painel lendo o CAN mostraria.

Imprime linhas "VISUAL:" (rode com -s) com o tick, o laço e a D1 de cada combinação e o tamanho
da gravação: o validacao/visual.sh guarda essas linhas como evidência (efeito do gravador no tick).
Rode num servidor SEM janela e recém-iniciado (com janela, o --visual também roda, mais devagar),
com NCAP_VISUAL_CARLA=1. Depois dele, reinicie o servidor antes de medir.
"""
import json
import os
import pathlib
import socket
import subprocess
import sys
import time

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


RCVBUF_PEDIDO = 8 * 1024 * 1024     # o kernel limita pelo net.core.rmem_max; o efetivo vai no relatório


class CapturaPainel:
    """Escuta o que a ECU (e o painel do --visual) leem: 0x110 no vcan0 e 0x60A/0x60B no vcan2,
    com filtro no socket, SO_RCVBUF maior e o timestamp do kernel (o mesmo relógio nos dois)."""

    FILTROS = {"veiculo": [{"can_id": 0x110, "can_mask": 0x7FF}],
               "radar": [{"can_id": 0x60A, "can_mask": 0x7FF}, {"can_id": 0x60B, "can_mask": 0x7FF}]}

    def __init__(self):
        import can
        from ncap import config
        canais = config.BARRAMENTOS["vcan"]
        self.buses, self.rcvbuf, self.quadros = [], {}, []
        for papel in ("veiculo", "radar"):
            bus = can.Bus(interface="socketcan", channel=canais[papel], can_filters=self.FILTROS[papel])
            bus.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF_PEDIDO)
            self.rcvbuf[canais[papel]] = bus.socket.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
            self.buses.append(bus)
        self.notifier = can.Notifier(self.buses, [self.quadros.append], timeout=0.1)

    def fechar(self):
        time.sleep(0.3)               # os últimos quadros chegam
        self.notifier.stop()
        for bus in self.buses:
            bus.shutdown()
        self.quadros.sort(key=lambda q: q.timestamp)


def conferir_captura(quadros, r, db_veiculo):
    """Lista do que faltou na captura (vazia = completa): um 0x110 por transmissão, contador do
    0x110 sem salto, um 0x60A por item do radar.historico e um 0x60B por objeto."""
    from ncap import config
    n110 = [q for q in quadros if q.arbitration_id == 0x110]
    n60a = sum(q.arbitration_id == 0x60A for q in quadros)
    n60b = sum(q.arbitration_id == 0x60B for q in quadros)
    hist = r["radar"]["historico"]
    esperado = {"0x110": r["ponte"]["quadros"]["0x110"], "0x60A": len(hist),
                "0x60B": sum(len(h["objetos"]) for h in hist)}
    perdidos = {"0x110": esperado["0x110"] - len(n110), "0x60A": esperado["0x60A"] - n60a,
                "0x60B": esperado["0x60B"] - n60b}
    contadores = [db_veiculo.decode_message(0x110, bytes(q.data))["VehicleSpeed_Counter"] for q in n110]
    saltos = sum((b - a) % (config.CONTADOR_MAX + 1) != 1 for a, b in zip(contadores, contadores[1:]))
    total = sum(max(0, n) for n in perdidos.values())
    return total, perdidos, saltos


def textos_do_can(quadros, db_veiculo, db_radar):
    """O texto de um visual.Painel lendo a captura: textos[j] = depois da transmissão j (cada
    0x110 abre uma transmissão; a ponte envia antes do radar, e os dois antes do tick)."""
    from ncap import visual
    painel = visual.Painel(None, None, db_veiculo=db_veiculo, db_radar=db_radar)
    textos, v_can, dist_can = [], [], []
    for q in quadros:
        if q.arbitration_id == 0x110:
            if v_can:
                textos.append(painel.texto())
            v_can.append(db_veiculo.decode_message(0x110, bytes(q.data))["VehicleSpeed"])
        elif q.arbitration_id == 0x60B:
            dist_can.append(db_radar.decode_message(0x60B, bytes(q.data))["Obj_DistLong"])
        painel.processar(q)
    textos.append(painel.texto())
    return textos, v_can, dist_can


@pytest.fixture(scope="module")
def execucoes(carla_cliente, tmp_path_factory):  # noqa: F811
    pasta = tmp_path_factory.mktemp("visual")
    antes, _ = estado(carla_cliente)
    resultados = {}
    for nome, extra in COMBINACOES.items():
        args = ["--cenario", "ccrs", "--velocidade", "50", "--json", str(pasta / (nome + ".json"))]
        for x in extra:
            args += [x, str(pasta / (nome + ".log"))] if x == "--gravar" else [x]
        captura = CapturaPainel() if nome == "gravar" else None
        try:
            p = _rodar(args, timeout=600)
        finally:
            if captura:
                captura.fechar()
                resultados["captura_gravar"] = captura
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
    series = {n: resultados[n][1]["ccrs"]["serie"] for n in COMBINACOES if resultados[n][1]}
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
    assert res["painel"]["textos_desenhados"] > 0 and res["painel"]["radar"] is True, res["painel"]
    print("VISUAL: replay rc=0, %d ticks, %.1f FPS do servidor, destruídos pelo id: %s, textos do painel: %d" % (
        res["ticks"], res["fps_servidor"], res["fim"]["destruidos_pelo_id"], res["painel"]["textos_desenhados"]))
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []


def test_painel_do_replay_igual_ao_can(execucoes):
    """O texto que o replay desenha (refeito do JSON) é o que o CAN mostrou, passo a passo.

    Primeiro, a captura tem que estar completa: senão a falha é "captura incompleta", não um
    texto diferente. No passo 0, a velocidade do CAN é o estado de antes do laço (fora do JSON):
    lá só se compara o radar."""
    from ncap import ponte, radar, replay
    _, resultados, _ = execucoes
    r = resultados["gravar"][1]
    cap = resultados["captura_gravar"]
    db_v, db_r = ponte.carregar_dbc(), radar.carregar_dbc()
    perdidos, por_id, saltos = conferir_captura(cap.quadros, r, db_v)
    assert perdidos == 0 and saltos == 0, "captura incompleta (%d quadros perdidos; %s; %d saltos de contador; " \
        "SO_RCVBUF efetivo %s)" % (perdidos, por_id, saltos, cap.rcvbuf)
    do_can, v_can, dist_can = textos_do_can(cap.quadros, db_v, db_r)
    do_replay, info = replay.textos_do_painel(r)
    assert info["radar"] and info["velocidade"] and len(do_can) == len(do_replay) == r["ponte"]["quadros"]["0x110"]
    diferentes = [(j, do_can[j], do_replay[j]) for j in range(1, len(do_can)) if do_can[j] != do_replay[j]]
    assert do_can[0].split(" | ", 1)[1] == do_replay[0].split(" | ", 1)[1]
    # informação: diferenças de 1 LSB nos valores (a série e o histórico têm 4 casas no JSON)
    serie = r["ccrs"]["serie"]["v_kmh"]
    p = ponte.Ponte(None, r["passo_s"], db=db_v)
    v_rep = [db_v.decode_message(0x110, bytes(m.data))["VehicleSpeed"]
             for j in range(1, len(v_can)) for m in p.codificar({"VehicleSpeed": serie[j - 1]}, {0x110})]
    rad = radar.Radar(None, r["passo_s"], db=db_r)
    dist_rep = [db_r.decode_message(0x60B, bytes(m.data))["Obj_DistLong"]
                for h in r["radar"]["historico"] for m in rad.quadros_objetos([dict(o) for o in h["objetos"]])
                if m.arbitration_id == 0x60B]
    lsb_v = sum(a != b for a, b in zip(v_can[1:], v_rep))
    lsb_d = sum(a != b for a, b in zip(dist_can, dist_rep))
    print("VISUAL: painel do replay x CAN: %d textos comparados (j >= 1), %d diferentes; captura completa "
          "(%s, SO_RCVBUF %s); LSB diferentes: VehicleSpeed %d de %d, DistLong %d de %d" % (
              len(do_can) - 1, len(diferentes), r["ponte"]["quadros"]["0x110"], cap.rcvbuf,
              lsb_v, len(v_rep), lsb_d, len(dist_rep)))
    assert len(v_rep) == len(v_can) - 1 and len(dist_rep) == len(dist_can)
    assert diferentes == [], "textos diferentes do CAN (j, CAN, replay): %s" % diferentes[:10]
