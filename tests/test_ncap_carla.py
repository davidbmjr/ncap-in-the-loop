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

REPO = pathlib.Path(__file__).resolve().parents[1]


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
