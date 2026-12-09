"""Malha fechada ponta a ponta no vcan, sem CARLA (Etapa 6): o run.main de verdade (ponte, radar,
espera do 0x0A0) num CCRs falso, com a ECU de software REAL como processo filho e um
`candump -ta any` gravando. O conferir_laco confere pela captura: nenhuma lista do radar
depois do 0x110, um 0x0A0 por 0x110 e o freio no 0x140 sem atraso.

Marcador vcan: precisa só do vcan0/vcan2 (e do radar.dbc). O candump é filho deste teste e
recebe SIGINT no fim.
"""
import json
import signal
import subprocess
import time

import pytest

from ncap import radar as radar_mod
from ncap.dut import conferir_laco as cl
from ncap.dut import reproduzir

pytestmark = [pytest.mark.vcan,
              pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())]

from test_ncap_ccrs import Cliente, transform_falso  # noqa: E402,F401
from test_ncap_conferir_laco import MundoCaptura  # noqa: E402
from test_ncap_malha import modulos_do_run  # noqa: E402,F401
from test_ncap_radar import radar_do_run  # noqa: E402,F401
from test_ncap_run import run  # noqa: E402


def test_ccrs_com_a_ecu_real_no_vcan(tmp_path):
    if not reproduzir.em_silencio(("vcan0", "vcan2")):
        pytest.skip("há tráfego no vcan0/vcan2 (outro processo publicando)")
    cap = tmp_path / "captura.txt"
    with open(cap, "w", encoding="utf-8") as f:
        candump = subprocess.Popen(["stdbuf", "-oL", "candump", "-ta", "any"], stdout=f, stderr=subprocess.STDOUT)
        try:
            time.sleep(0.3)
            rc = run.main(["--cenario", "ccrs", "--velocidade", "50", "--ecu", "software",
                           "--ecu-saida", str(tmp_path / "ecu"), "--json", str(tmp_path / "r.json")],
                          fabrica_cliente=lambda h, p: Cliente(MundoCaptura()))
            time.sleep(0.3)
        finally:
            candump.send_signal(signal.SIGINT)
            candump.wait(timeout=5)
    r = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    # o falso ignora o freio: bate (reprovado), mas a malha tem que estar certa
    assert rc == 7 and r["ecu"]["sem_resposta"] is None and r["ecu"]["ecos_duplicados"] == 0
    assert r["ecu"]["processo"]["rc"] == 0 and r["ecu"]["processo"]["resumo"]["quadros_0x110"] == r["passos"]
    assert r["ecu"]["freio"]["primeiro_pedido_passo"] is not None and r["ecu"]["freio"]["atraso_passos"] == 0
    assert cl.main([str(cap), str(tmp_path / "r.json"), "--saida", str(tmp_path / "laco.json")]) == 0
    a = json.loads((tmp_path / "laco.json").read_text(encoding="utf-8"))
    assert a["ordem"]["depois_do_0x110"] == 0 and a["ordem"]["comparadas"] > 100
    assert a["freio_pelo_can"]["atraso_passos"] == 0
