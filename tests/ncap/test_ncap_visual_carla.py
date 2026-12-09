"""--visual, --gravar e o replay com o servidor do CARLA real (pytest -m carla).

Prova que o visual e a gravação NÃO mudam a simulação: o mesmo CCRs 50 km/h, com e sem
--visual e com e sem --gravar, dá o veredito, a V_impact e o passo da Etapa 3, bit a bit.
Depois, o replay da gravação termina com o servidor assíncrono e sem vehicle/sensor.

Painel do replay (feat/replay-painel): durante o --gravar, o teste escuta o próprio CAN (0x110
no vcan0; 0x60A/0x60B no vcan2) e confere que o texto refeito do JSON pelo replay
(replay.textos_do_painel) é, passo a passo, o que um visual.Painel lendo o CAN mostraria.

Com a ECU (Etapa 6, marco-2): o mesmo CCRs com --ecu software, sem nada, com --gravar e com
--visual --gravar, dá o mesmo resultado (veredito, 1º pedido de freio, série do CCRs e da ECU),
com o freio no mesmo passo do pedido; o painel do replay (com o segmento "AEB" do 0x0A0) bate
com o CAN capturado, e o replay dessa gravação termina limpo.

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
COMBINACOES_ECU = {"ecu": ["--ecu", "software"], "ecu_gravar": ["--ecu", "software", "--gravar"],
                   "ecu_visual_gravar": ["--ecu", "software", "--visual", "--gravar"]}
CAPTURADAS = ("gravar", "ecu_gravar")


def _rodar(args, timeout):
    return subprocess.run([sys.executable, "-m", "ncap.run"] + args, cwd=REPO,
                          capture_output=True, text=True, timeout=timeout)


RCVBUF_PEDIDO = 8 * 1024 * 1024     # o kernel limita pelo net.core.rmem_max; o efetivo vai no relatório


class CapturaPainel:
    """Escuta o que a ECU (e o painel do --visual) leem: 0x110 (e o 0x0A0 da ECU) no vcan0 e
    0x60A/0x60B no vcan2, com filtro no socket, SO_RCVBUF maior e o timestamp do kernel (o mesmo
    relógio nos dois)."""

    FILTROS = {"veiculo": [{"can_id": 0x110, "can_mask": 0x7FF}, {"can_id": 0x0A0, "can_mask": 0x7FF}],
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


def textos_do_can(quadros, db_veiculo, db_radar, ecu=False):
    """O texto de um visual.Painel lendo a captura: textos[j] = no fim da transmissão j, que é o
    que o vis.passo(j) lê depois do tick j. Ordem no passo (Etapa 6): a lista do radar, o 0x110
    (que fecha o envio do passo) e, com a ECU, o 0x0A0 que ecoa esse 0x110 (antes do tick). A
    transmissão j termina no 1º quadro do radar ou no 0x110 da transmissão j+1."""
    from ncap import visual
    painel = visual.Painel(None, None, db_veiculo=db_veiculo, db_radar=db_radar, ecu=ecu)
    textos, v_can, dist_can = [], [], []
    aberta = False                # já passou o 0x110 da transmissão atual
    for q in quadros:
        fid = q.arbitration_id
        if aberta and fid in (0x110, 0x60A, 0x60B):
            textos.append(painel.texto())
            aberta = False
        if fid == 0x110:
            v_can.append(db_veiculo.decode_message(0x110, bytes(q.data))["VehicleSpeed"])
            aberta = True
        elif fid == 0x60B:
            dist_can.append(db_radar.decode_message(0x60B, bytes(q.data))["Obj_DistLong"])
        painel.processar(q)
    if aberta:
        textos.append(painel.texto())
    return textos, v_can, dist_can


@pytest.fixture(scope="module")
def execucoes(carla_cliente, tmp_path_factory):  # noqa: F811
    pasta = tmp_path_factory.mktemp("visual")
    antes, _ = estado(carla_cliente)
    resultados = {}
    for nome, extra in list(COMBINACOES.items()) + list(COMBINACOES_ECU.items()):
        args = ["--cenario", "ccrs", "--velocidade", "50", "--json", str(pasta / (nome + ".json"))]
        for x in extra:
            args += [x, str(pasta / (nome + ".log"))] if x == "--gravar" else [x]
        if "--ecu" in extra:
            args += ["--ecu-saida", str(pasta / ("ecu_" + nome))]
        captura = CapturaPainel() if nome in CAPTURADAS else None
        try:
            p = _rodar(args, timeout=600)
        finally:
            if captura:
                captura.fechar()
                resultados["captura_" + nome] = captura
        r = json.loads((pasta / (nome + ".json")).read_text(encoding="utf-8")) if (pasta / (nome + ".json")).exists() else None
        resultados[nome] = (p, r)
        if r:
            d1 = r.get("criterio_laco") or {}
            imp = r["ccrs"].get("impacto") or {}
            ecu = r.get("ecu") or {}
            print("VISUAL: %-13s rc=%d %s V_impact %r passo %s | tick p50 %.2f p99 %.2f máx %.2f ms | laço p99 %.2f "
                  "máx %.2f ms, > passo %d | D1 %s%s" % (
                      nome, p.returncode, r["ccrs"]["veredito"], imp.get("v_impacto_kmh"),
                      imp.get("passo"), r["tick"]["p50_ms"], r["tick"]["p99_ms"], r["tick"]["max_ms"],
                      r["laco"]["p99_ms"], r["laco"]["max_ms"], r["laco_acima_do_passo"],
                      "não se aplica" if d1.get("aplica") is False else ("ok" if d1.get("ok") else "REPROVADA %s" % d1),
                      " | gravação %d bytes" % r["gravacao"]["tamanho_bytes"] if r.get("gravacao") else ""))
            if ecu:
                print("VISUAL: %-13s ECU: 1º pedido no passo %s, atraso %s passo(s), espera p99 %s ms, duplicados %s" % (
                    nome, (ecu.get("freio") or {}).get("primeiro_pedido_passo"),
                    (ecu.get("freio") or {}).get("atraso_passos"), (ecu.get("espera") or {}).get("p99_ms"),
                    ecu.get("ecos_duplicados")))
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
    _comparar_painel(execucoes, "gravar")


def _comparar_painel(execucoes, nome):
    from ncap import ponte, radar, replay
    _, resultados, _ = execucoes
    r = resultados[nome][1]
    cap = resultados["captura_" + nome]
    com_ecu = r.get("ecu") is not None
    db_v, db_r = ponte.carregar_dbc(), radar.carregar_dbc()
    perdidos, por_id, saltos = conferir_captura(cap.quadros, r, db_v)
    if com_ecu:
        n0a0 = sum(q.arbitration_id == 0x0A0 for q in cap.quadros)
        por_id["0x0A0"] = r["ecu"]["respondidos"] - n0a0
        perdidos += abs(por_id["0x0A0"])
    assert perdidos == 0 and saltos == 0, "captura incompleta (%d quadros perdidos; %s; %d saltos de contador; " \
        "SO_RCVBUF efetivo %s)" % (perdidos, por_id, saltos, cap.rcvbuf)
    do_can, v_can, dist_can = textos_do_can(cap.quadros, db_v, db_r, ecu=com_ecu)
    do_replay, info = replay.textos_do_painel(r)
    if com_ecu:
        assert info["ecu"] and any(t.endswith(", FREIO") for t in do_replay), info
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
    print("VISUAL: painel do replay x CAN (%s): %d textos comparados (j >= 1), %d diferentes; captura completa "
          "(%s, SO_RCVBUF %s); LSB diferentes: VehicleSpeed %d de %d, DistLong %d de %d" % (
              nome, len(do_can) - 1, len(diferentes), r["ponte"]["quadros"]["0x110"], cap.rcvbuf,
              lsb_v, len(v_rep), lsb_d, len(dist_rep)))
    assert len(v_rep) == len(v_can) - 1 and len(dist_rep) == len(dist_can)
    assert diferentes == [], "textos diferentes do CAN (j, CAN, replay): %s" % diferentes[:10]


# --- com a ECU no laço (Etapa 6, marco-2) ---------------------------------------------------------

@pytest.mark.parametrize("nome", list(COMBINACOES_ECU))
def test_com_a_ecu_freia_no_passo_do_pedido(execucoes, nome):
    _, resultados, _ = execucoes
    p, r = resultados[nome]
    assert r is not None and p.returncode in (0, 7), p.stdout[-2000:] + p.stderr[-2000:]
    e = r["ecu"]
    assert e["modo"] == "software" and e["sem_resposta"] is None and e["ecos_duplicados"] == 0
    assert e["freio"]["primeiro_pedido_passo"] is not None and e["freio"]["atraso_passos"] == 0
    c = r["ccrs"]
    assert c["veredito"] == "aprovado" or (c["veredito"] == "reprovado" and c["impacto"]["v_impacto_kmh"] < V_ETAPA_3)
    assert r["renderizacao"] == ("manter" if "visual" in nome else "desligar")


def test_com_a_ecu_visual_e_gravacao_nao_mudam_o_resultado(execucoes):
    _, resultados, _ = execucoes
    rs = {n: resultados[n][1] for n in COMBINACOES_ECU}
    base = rs["ecu"]
    for n, r in rs.items():
        assert r["ccrs"]["veredito"] == base["ccrs"]["veredito"], n
        assert r["ccrs"].get("impacto") == base["ccrs"].get("impacto"), n
        assert r["ccrs"]["serie"] == base["ccrs"]["serie"], "a série do CCRs mudou com %s" % n
        assert r["ecu"]["serie"] == base["ecu"]["serie"], "a série da ECU mudou com %s" % n
        assert r["ecu"]["freio"] == base["ecu"]["freio"], n


def test_com_a_ecu_o_visual_desenhou_o_0x0a0(execucoes):
    _, resultados, _ = execucoes
    r = resultados["ecu_visual_gravar"][1]
    assert r["visual"]["quadros_lidos"]["0xa0"] == r["ecu"]["respondidos"]
    assert r["visual"]["ultima_leitura"]["aeb"] is not None


def test_com_a_ecu_painel_do_replay_igual_ao_can(execucoes):
    _comparar_painel(execucoes, "ecu_gravar")


def test_com_a_ecu_replay_termina_limpo_e_desenha_o_pedido(execucoes, carla_cliente):  # noqa: F811
    pasta, resultados, antes = execucoes
    arq = resultados["ecu_visual_gravar"][1]["gravacao"]["arquivo"]
    saida = pasta / "replay_ecu.json"
    p = subprocess.run([sys.executable, "-m", "ncap.replay", arq, "--json", str(pasta / "ecu_visual_gravar.json"),
                        "--fator", "4", "--saida", str(saida)],
                       cwd=REPO, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    res = json.loads(saida.read_text(encoding="utf-8"))
    assert res["fim"]["sincrono"] is False and res["fim"]["sobras"] == []
    assert res["painel"]["ecu"] is True and res["painel"]["textos_desenhados"] > 0, res["painel"]
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []
