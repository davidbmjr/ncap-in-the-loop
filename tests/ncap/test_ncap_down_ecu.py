"""ncap/down_ncap.sh encerra também a ECU de AEB em software (Etapa 6, ECU órfã), sem sudo.

O padrão do pgrep (pids_aeb_ecu, ncap/lib_ambiente.sh) é conferido contra processos de verdade
criados pelo teste; o bloco do down_ncap que manda o SIGINT roda isolado, com o pgrep restrito
aos PIDs do próprio teste (nunca alcança uma ECU que não seja dele).
DOWN_NCAP_PATH / LIB_AMBIENTE_PATH apontam para mutantes (validacao/etapa-6.sh).
"""
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
DOWN = pathlib.Path(os.environ.get("DOWN_NCAP_PATH") or REPO / "ncap" / "down_ncap.sh")
LIB = pathlib.Path(os.environ.get("LIB_AMBIENTE_PATH") or REPO / "ncap" / "lib_ambiente.sh")


def _dorminhoco(*rotulo):
    """Um python que só dorme, com `rotulo` na linha de comando (e sai com o SIGINT)."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"] + list(rotulo))


def _bash(script, **env):
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, **env))


@pytest.fixture
def processos():
    criados = []
    yield criados
    for p in criados:
        if p.poll() is None:
            p.kill()
        p.wait()


def test_pids_aeb_ecu_acha_so_a_ecu(processos):
    ecu = _dorminhoco("ncap.dut.aeb_ecu", "--pai-pid", "1")
    arquivo = _dorminhoco("ncap/dut/aeb_ecu.py")
    outros = [_dorminhoco("ncap.dut.reproduzir"), _dorminhoco("ncap.dut.aeb_ecu_x"), _dorminhoco("ncap.run")]
    processos += [ecu, arquivo] + outros
    time.sleep(0.2)
    r = _bash('source "$LIB"; pids_aeb_ecu', LIB=str(LIB))
    achados = set(r.stdout.split())
    assert {str(ecu.pid), str(arquivo.pid)} <= achados
    assert not achados & {str(p.pid) for p in outros}


def _bloco_da_ecu(texto):
    m = re.search(r'^ECU_PIDS=\$\(pids_aeb_ecu\)\n.*?^fi\n', texto, re.S | re.M)
    return m.group(0) if m else None


def test_down_ncap_interrompe_a_ecu_depois_do_run_e_antes_do_servidor():
    texto = DOWN.read_text(encoding="utf-8")
    bloco = _bloco_da_ecu(texto)
    assert bloco, "o down_ncap.sh não encerra a ECU de AEB (pids_aeb_ecu)"
    assert texto.index("RUN_PIDS=$(pids_ncap_run)") < texto.index(bloco) < texto.index("CARLA_PIDS=$(pids_carla)")
    assert "kill -INT ${ECU_PIDS}" in bloco


def test_bloco_do_down_ncap_encerra_a_ecu_com_sigint(processos):
    bloco = _bloco_da_ecu(DOWN.read_text(encoding="utf-8"))
    assert bloco, "o down_ncap.sh não encerra a ECU de AEB (pids_aeb_ecu)"
    ecu = _dorminhoco("ncap.dut.aeb_ecu", "--pai-pid", "1")
    processos.append(ecu)
    time.sleep(0.2)
    texto = DOWN.read_text(encoding="utf-8")
    espera = re.search(r'^espera_sair\(\) \{.*?^\}\n', texto, re.S | re.M).group(0)
    # o pgrep de verdade, mas só os PIDs deste teste passam (nunca uma ECU de outra pessoa)
    script = ('source "$LIB"\n'
              'eval "real_$(declare -f pgrep_python)"\n'
              'pgrep_python() { local p; for p in $(real_pgrep_python "$1"); do [[ " $MEUS " == *" $p "* ]] && echo -n "$p "; done; }\n'
              + espera + bloco)
    recolhe = threading.Thread(target=ecu.wait, daemon=True)   # como o pai de verdade: sem zumbi
    recolhe.start()
    r = _bash(script, LIB=str(LIB), MEUS=str(ecu.pid))
    recolhe.join(timeout=10)
    assert ecu.returncode is not None and ecu.returncode != 0   # KeyboardInterrupt (SIGINT), não o fim do sleep
    assert "Interrompendo a ECU de AEB" in r.stdout and str(ecu.pid) in r.stdout, r.stdout + r.stderr
    assert "SIGTERM" not in r.stderr                 # o SIGINT bastou


def test_sem_ecu_o_bloco_nao_faz_nada():
    bloco = _bloco_da_ecu(DOWN.read_text(encoding="utf-8"))
    assert bloco
    r = _bash('source "$LIB"\npgrep_python() { :; }\n' + bloco, LIB=str(LIB))
    assert r.returncode == 0 and r.stdout == ""
