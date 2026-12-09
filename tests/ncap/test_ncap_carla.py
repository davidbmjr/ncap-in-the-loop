"""Integração com o servidor do CARLA (localhost:2000) e o vcan: pytest -m carla.

Roda o ncap/run.py de verdade, como subprocesso, e confere que o servidor volta
ao estado de antes: modo assíncrono, mesmo passo e mesma renderização, e sem
nenhum ator "hero" sobrando. Também interrompe uma execução longa com SIGINT
(Ctrl+C) e com SIGTERM.
"""
import json
import pathlib
import signal
import subprocess
import sys
import time

import pytest

from ncap import config

pytestmark = pytest.mark.carla

REPO = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def carla_cliente():
    import carla
    c = carla.Client(config.HOST, config.PORTA)
    c.set_timeout(config.TIMEOUT_S)
    try:
        c.get_server_version()
    except RuntimeError as erro:
        pytest.fail("servidor do CARLA não responde em %s:%d (%s)" % (config.HOST, config.PORTA, erro))
    return c


def estado(cliente):
    w = cliente.get_world()
    s = w.get_settings()
    herois = [a for a in w.get_actors().filter("vehicle.*") if a.attributes.get("role_name") == "hero"]
    return (s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode), len(herois)


def rodar(args, timeout=240):
    return subprocess.run([sys.executable, "-m", "ncap.run"] + args, cwd=REPO,
                          capture_output=True, text=True, timeout=timeout)


@pytest.mark.parametrize("cenario", ["parado", "andando"])
@pytest.mark.parametrize("modo", [[], ["--realtime"]], ids=["livre", "tempo_real"])
def test_execucao_curta_e_servidor_restaurado(carla_cliente, tmp_path, cenario, modo):
    antes, herois_antes = estado(carla_cliente)
    assert antes[0] is False, "o servidor já estava síncrono antes do teste"
    saida = tmp_path / "r.json"
    p = rodar(["--passos", "50", "--cenario", cenario, "--json", str(saida)] + modo)
    assert p.returncode == 0, p.stdout + p.stderr
    r = json.loads(saida.read_text(encoding="utf-8"))
    assert len(r["amostras_ms"]) == 50 and r["mapa"] == config.MAPA
    assert r["passo_s"] == config.PASSO_S
    if modo:
        assert r["tempo_real"] is not None
    if cenario == "andando":
        assert r["ego"]["distancia_m"] > 0.05, "o ego não andou"
    assert r["colisoes"]["n"] == 0 and r["veredito"] == "ok", r["colisoes"]
    depois, herois = estado(carla_cliente)
    assert depois == antes, "configurações não restauradas: antes %s, depois %s" % (antes, depois)
    assert herois == herois_antes == 0


@pytest.mark.parametrize("sinal", [signal.SIGINT, signal.SIGTERM], ids=["SIGINT", "SIGTERM"])
def test_interrupcao_no_meio_restaura_o_servidor(carla_cliente, sinal):
    antes, _ = estado(carla_cliente)
    p = subprocess.Popen([sys.executable, "-u", "-m", "ncap.run", "--passos", "1000000"],
                         cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        limite = time.time() + 120
        for linha in p.stdout:                # espera começar a medir
            if linha.startswith("medindo") or time.time() > limite:
                break
        assert p.poll() is None, "o run.py terminou antes da interrupção"
        time.sleep(1.0)
        assert estado(carla_cliente)[0][0] is True, "durante a medição o servidor deveria estar síncrono"
        p.send_signal(sinal)
        rc = p.wait(timeout=30)
    finally:
        if p.poll() is None:
            p.kill()
    assert rc == 130
    depois, herois = estado(carla_cliente)
    assert depois == antes and herois == 0


# --- Etapa 2: a ponte no vcan0 com o CARLA de verdade -----------------------------------------

class Escuta:
    """Listener no vcan0 numa thread (can.Notifier): 1000 passos dão ~6000 quadros, mais
    do que o buffer do socket guarda sem alguém lendo."""

    def __init__(self, canal="vcan0"):
        import can
        self.bus = can.Bus(interface="socketcan", channel=canal)
        self.quadros = []
        self.notifier = can.Notifier(self.bus, [self.quadros.append], timeout=0.1)

    def fechar(self):
        time.sleep(0.3)               # os últimos quadros chegam
        self.notifier.stop()
        self.bus.shutdown()

    def por_id(self, fid):
        return [q for q in self.quadros if q.arbitration_id == fid]


def executar_com_ponte(argv, ao_passo):
    """O run.executar no mesmo processo, com a ponte num socket próprio do vcan0."""
    import can
    from ncap import run
    envio = can.Bus(interface="socketcan", channel="vcan0")
    escuta = Escuta()
    try:
        c = run.carla.Client(config.HOST, config.PORTA)
        c.set_timeout(config.TIMEOUT_S)
        r = run.executar(c, run.argumentos(argv), log=lambda *a: None, bus=envio, ao_passo=ao_passo)
    finally:
        escuta.fechar()
        envio.shutdown()
    return r, escuta


def test_velocidade_no_can_bate_com_get_velocity_e_quadros_por_passo(carla_cliente):
    """Acelerador constante, modo livre: o VehicleSpeed de cada quadro do 0x110 bate com a
    projeção de get_velocity() no eixo x do ego, lida pelo teste no mesmo passo (até 1 LSB).
    No modo livre, os períodos não valem: a conferência é quadros = passos e contador sem salto."""
    import numpy as np
    from ncap import periodos, ponte
    db = ponte.carregar_dbc()
    passos = config.PASSOS_VELOCIDADE
    esperado = {}

    def ao_passo(j, ego):
        v = ego.get_velocity()
        f = ego.get_transform().get_forward_vector()
        esperado[j] = float(np.dot([v.x, v.y, v.z], [f.x, f.y, f.z])) * 3.6

    antes, _ = estado(carla_cliente)
    r, escuta = executar_com_ponte(["--cenario", "andando", "--passos", str(passos),
                                     "--velocidade-max", "0"], ao_passo)   # ROADMAP: acelerador CONSTANTE
    assert estado(carla_cliente) == (antes, 0), "servidor não restaurado"

    quadros = escuta.por_id(0x110)
    assert len(quadros) == passos
    lsb = db.get_message_by_frame_id(0x110).get_signal_by_name("VehicleSpeed").scale
    erros = []
    for j, q in enumerate(quadros):
        d = db.decode_message(0x110, q.data)
        assert d["VehicleSpeed_Counter"] == j % 15
        if j >= config.AQUECIMENTO_PASSOS:
            erros.append(abs(d["VehicleSpeed"] - esperado[j]))
    assert max(erros) <= config.TOL_VELOCIDADE_LSB * lsb + 1e-9, "erro máximo %.4f km/h" % max(erros)
    assert max(esperado.values()) > config.VELOCIDADE_MIN_TESTE_KMH, "o ego não passou de %.0f km/h" % (
        config.VELOCIDADE_MIN_TESTE_KMH)

    esp = periodos.esperados(db, passos, config.PASSO_S)
    for m in db.messages:
        qs = escuta.por_id(m.frame_id)
        assert len(qs) == esp[m.frame_id], m.name
        cont = [m.decode(q.data)[m.name + "_Counter"] for q in qs]
        assert periodos.saltos_de_contador(cont, 15) == 0, m.name
    assert r["ponte"]["erros_envio"] == 0 and r["ponte"]["saturacoes"] == {}


def test_virando_a_esquerda_sinais_iso(carla_cliente):
    """Esterço para a esquerda (steer < 0 no CARLA): YawRate > 0, RoadWheelAngle > 0 e a
    roda da direita (de fora) mais rápida que a da esquerda."""
    import carla
    from ncap import ponte
    db = ponte.carregar_dbc()

    def ao_passo(j, ego):
        if j == 0:   # o motorista: acelera e vira à esquerda (o run.py só acelera)
            # esterço suave: com -0,3 o ego sai da pista e bate em ~4 s
            ego.apply_control(carla.VehicleControl(throttle=0.5, steer=-0.05, brake=0.0))

    r, escuta = executar_com_ponte(["--cenario", "andando", "--passos", "400", "--velocidade-max", "0"], ao_passo)
    ultimos = lambda fid: [db.decode_message(fid, q.data) for q in escuta.por_id(fid)[-50:]]   # noqa: E731
    assert all(d["VehicleSpeed"] > 10.0 for d in ultimos(0x110)), "o ego parou (bateu?)"
    assert all(d["YawRate"] > 1.0 for d in ultimos(0x120))
    assert all(d["RoadWheelAngle"] == pytest.approx(0.05 * r["ponte"]["max_steer_graus"], abs=0.01)
               for d in ultimos(0x130))
    assert all(d["WS_FR"] > d["WS_FL"] for d in ultimos(0x111))
    assert r["ponte"]["bitola_m"] == pytest.approx(1.6, abs=0.3)


def sobras(cliente):
    w = cliente.get_world()
    w.wait_for_tick(5.0)          # o snapshot atrasa 1 frame depois de uma destruição
    atores = w.get_actors()
    return [a.type_id for a in atores if a.type_id.startswith(("vehicle.", "sensor."))]


def test_ccrs_50_kmh_reprova_em_velocidade_cheia(carla_cliente, tmp_path):
    """Etapa 3 (Pronto quando): sem ECU, o ego bate no alvo parado em velocidade cheia."""
    antes, _ = estado(carla_cliente)
    saida = tmp_path / "ccrs.json"
    p = rodar(["--cenario", "ccrs", "--velocidade", "50", "--json", str(saida)])
    assert p.returncode == 7, p.stdout + p.stderr
    c = json.loads(saida.read_text(encoding="utf-8"))["ccrs"]
    assert c["veredito"] == "reprovado" and c["motivos"] == []
    assert c["impacto"]["outro"] == config.CCRS_ALVO_BLUEPRINT and c["impacto_velocidade_cheia"]
    assert 50.0 <= c["impacto"]["v_impacto_kmh"] <= 51.0
    assert all(t["ok"] for t in c["tolerancias"].values()), c["tolerancias"]
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []


def test_ccrs_alvo_na_faixa_vizinha_nao_bate_e_e_invalido(carla_cliente, tmp_path):
    saida = tmp_path / "vizinha.json"
    p = rodar(["--cenario", "ccrs", "--velocidade", "50", "--alvo-lateral", "3.5", "--json", str(saida)])
    assert p.returncode == 8, p.stdout + p.stderr
    c = json.loads(saida.read_text(encoding="utf-8"))["ccrs"]
    assert c["impacto"] is None and c["veredito"] == "inválido"
    assert c["tolerancias"]["lateral"]["ok"] is False
    assert sobras(carla_cliente) == []


# --- Etapa 4: radar ARS408 emulado no vcan2 ------------------------------------------------------

def executar_com_radar(argv, ao_passo):
    """O run.executar no mesmo processo, com a ponte (vcan0) e o radar (vcan2) em sockets próprios,
    e uma escuta no vcan2 (com o timestamp do kernel)."""
    import can
    from ncap import run
    envio = can.Bus(interface="socketcan", channel="vcan0")
    envio_radar = can.Bus(interface="socketcan", channel="vcan2")
    escuta = Escuta("vcan2")
    try:
        c = run.carla.Client(config.HOST, config.PORTA)
        c.set_timeout(config.TIMEOUT_S)
        r = run.executar(c, run.argumentos(argv), log=lambda *a: None, bus=envio, ao_passo=ao_passo,
                         bus_radar=envio_radar)
    finally:
        escuta.fechar()
        envio.shutdown()
        envio_radar.shutdown()
    return r, escuta


class Verdade:
    """A referência das medidas, calculada aqui sem o código do radar (plano da Etapa 4):
    da origem do radar (centro do para-choque dianteiro do ego) ao centro da traseira do alvo,
    nos eixos do ego; "esquerda" pelo mundo do CARLA: (ego->alvo) · get_right_vector() < 0."""

    def __init__(self):
        self.alvo = None
        self.por_j = {}

    def __call__(self, j, ego):
        import math
        if self.alvo is None:
            self.alvo = next(a for a in ego.get_world().get_actors().filter("vehicle.*")
                             if a.attributes.get("role_name") == "alvo")
        te, ta = ego.get_transform(), self.alvo.get_transform()
        fe, re_ = te.get_forward_vector(), te.get_right_vector()
        n = math.hypot(fe.x, fe.y)
        fx, fy = fe.x / n, fe.y / n
        m = math.hypot(re_.x, re_.y)
        rx, ry = re_.x / m, re_.y / m
        fa = ta.get_forward_vector()
        na = math.hypot(fa.x, fa.y)
        be, ba = ego.bounding_box, self.alvo.bounding_box
        ox = te.location.x + fx * (be.location.x + be.extent.x)
        oy = te.location.y + fy * (be.location.x + be.extent.x)
        px = ta.location.x + fa.x / na * (ba.location.x - ba.extent.x)
        py = ta.location.y + fa.y / na * (ba.location.x - ba.extent.x)
        dx, dy = px - ox, py - oy
        centro = (ta.location.x - te.location.x, ta.location.y - te.location.y)
        self.por_j[j] = {"long": dx * fx + dy * fy, "lat": -(dx * rx + dy * ry),
                         "a_esquerda": centro[0] * rx + centro[1] * ry < 0.0}


def ciclos_do_radar(escuta):
    """[(0x60A decodificado, [0x60B decodificados])], agrupando pela ordem de chegada no vcan2."""
    from ncap import radar
    db = radar.carregar_dbc()
    ciclos = []
    for q in escuta.quadros:
        if q.arbitration_id == 0x60A:
            ciclos.append((db.decode_message(0x60A, q.data, decode_choices=False), []))
        elif q.arbitration_id == 0x60B:
            ciclos[-1][1].append(db.decode_message(0x60B, q.data, decode_choices=False))
    return ciclos


def _precisa_radar_dbc():
    from ncap import radar
    if not radar.dbc_existe():
        pytest.skip("%s ausente (fora do git)" % config.DBC_RADAR)


def test_radar_ccrs_distancia_segue_a_real_do_passo_em_que_o_quadro_foi_gerado(carla_cliente):
    """Etapa 4 (Pronto quando): DistLong decodificada x distância real do passo de geração (até 0,2 m)."""
    _precisa_radar_dbc()
    verdade = Verdade()
    antes, _ = estado(carla_cliente)
    r, escuta = executar_com_radar(["--cenario", "ccrs", "--velocidade", "50"], verdade)
    assert estado(carla_cliente)[0] == antes and sobras(carla_cliente) == []
    assert r["ccrs"]["veredito"] == "reprovado"
    impacto_j = r["ccrs"]["impacto"]["passo"] + 1         # transmissão j = passo i + 1 (depois do tick i)
    por_meas = {h["meas"]: h["j"] for h in r["radar"]["historico"]}
    ciclos = ciclos_do_radar(escuta)
    assert all(s["Obj_NofObjects"] == len(gs) for s, gs in ciclos)
    erros, ids, contato = [], set(), []
    for s, gs in ciclos:
        j = por_meas[s["Obj_MeasCounter"]]
        if j >= impacto_j:       # depois do evento de colisão: fora da comparação
            continue
        if verdade.por_j[j]["long"] <= 0.0:
            # caixas já encostadas antes do evento (a malha física é menor que a bounding_box):
            # a traseira do alvo está atrás do plano do radar, que corretamente não a mostra
            contato.append(j)
            assert gs == [], "objeto com DistLong <= 0 na lista (j=%d)" % j
            continue
        assert len(gs) == 1, "ciclo %d (j=%d, impacto j=%d) sem o alvo: verdade %s" % (
            s["Obj_MeasCounter"], j, impacto_j, verdade.por_j[j])
        g = gs[0]
        ids.add(g["Obj_ID"])
        erros.append(abs(g["Obj_DistLong"] - verdade.por_j[j]["long"]))
        assert g["Obj_DynProp"] == 1, "alvo parado: 0x1 stationary (j=%d)" % j
        assert abs(g["Obj_DistLat"]) <= 0.2 + config.CCRS_TOL_LATERAL_M
    assert all(j >= impacto_j - 10 for j in contato), "contato longe do impacto: %s" % contato
    print("\nDistLong x real no passo de geração: %d ciclos, erro máximo %.3f m, média %.3f m; "
          "ciclos com as caixas encostadas antes do evento: %s" % (
              len(erros), max(erros), sum(erros) / len(erros), contato))
    assert len(erros) > 100 and max(erros) <= 0.2, "erro máximo %.3f m" % max(erros)
    assert ids == {0}
    assert r["radar"]["erros_envio"] == 0 and "Obj_DistLong" not in r["radar"]["saturacoes"]


def test_radar_alvo_2m_a_esquerda_tem_dist_lat_positiva(carla_cliente):
    """Etapa 4 (Pronto quando): --alvo-lateral 2 (ISO, + à esquerda). "À esquerda" vem primeiro do
    mundo do CARLA (independente do radar e do --alvo-lateral); só então o sinal do DistLat."""
    _precisa_radar_dbc()
    verdade = Verdade()
    r, escuta = executar_com_radar(["--cenario", "ccrs", "--velocidade", "50", "--alvo-lateral", "2"], verdade)
    assert sobras(carla_cliente) == []
    por_meas = {h["meas"]: h["j"] for h in r["radar"]["historico"]}
    pares = [(s, gs[0]) for s, gs in ciclos_do_radar(escuta) if gs]
    assert len(pares) > 50
    for s, g in pares:
        v = verdade.por_j[por_meas[s["Obj_MeasCounter"]]]
        assert v["a_esquerda"], "o alvo não está à esquerda pelo mundo do CARLA"
        assert g["Obj_DistLat"] > 0.0
        assert g["Obj_DistLat"] == pytest.approx(v["lat"], abs=0.2)
        assert g["Obj_DistLat"] == pytest.approx(2.0, abs=0.2 + 0.1)
    print("\nDistLat com o alvo 2 m à esquerda: %d ciclos, de %.1f a %.1f m" % (
        len(pares), min(g["Obj_DistLat"] for _, g in pares), max(g["Obj_DistLat"] for _, g in pares)))


def test_radar_realtime_periodos_ordem_e_meas_counter(carla_cliente, tmp_path):
    """Etapa 4 (Pronto quando), --realtime: intervalos do 0x60A em [70, 80] ms (com o jitter
    tolerado), média 72 ms ± 1 %, 0x60B depois do 0x60A, MeasCounter sem salto e 0x201 a 1 s."""
    _precisa_radar_dbc()
    from ncap import periodos_radar
    # O run.py num processo à parte: com ele no mesmo processo, a thread do Notifier disputa o
    # GIL com o laço e atrasa o envio (medido: um intervalo de 96 ms, que o candump de um
    # ncap.run separado não mostra). É assim que o radar roda de verdade.
    escuta = Escuta("vcan2")
    try:
        p = rodar(["--cenario", "ccrs", "--velocidade", "50", "--realtime", "--json", str(tmp_path / "r.json")])
    finally:
        escuta.fechar()
    assert p.returncode == 7, p.stdout + p.stderr        # CCRs sem ECU: reprovado
    r = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    linhas = ["(%.6f)  vcan2  %03X   [%d]  %s" % (q.timestamp, q.arbitration_id, q.dlc,
                                                 " ".join("%02X" % b for b in q.data)) for q in escuta.quadros]
    (tmp_path / "vcan2.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    rel = periodos_radar.analisar(linhas)
    print("\n" + periodos_radar.texto(rel))
    assert rel["ok"], periodos_radar.texto(rel)
    assert rel["objetos"]["ciclos"] > 150 and rel["estado"]["n"] >= 12
    assert r["tempo_real"]["overruns_apos_aquecimento"] <= 0.001 * r["passos"] + 1
