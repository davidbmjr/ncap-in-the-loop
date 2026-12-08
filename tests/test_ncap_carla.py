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
