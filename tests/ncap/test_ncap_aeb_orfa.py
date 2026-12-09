"""ECU órfã (Etapa 6, acréscimo do usuário): a ECU filha não pode sobreviver ao pai.

Um processo intermediário (filho deste teste) sobe a ECU com --pai-pid = ele mesmo e morre com
SIGKILL (sem finally). A ECU tem que sumir em menos de 1 s (PR_SET_PDEATHSIG + getppid).

Marcador vcan: precisa do vcan0/vcan2 (sem CARLA). AEB_ECU_PATH roda um mutante da ECU; se ela
sobreviver, o teste encerra a ECU órfã (é um processo que ele mesmo criou) e falha.
"""
import os
import signal
import subprocess
import sys
import time

import pytest

from ncap import radar as radar_mod
from ncap.dut import processo

pytestmark = [pytest.mark.vcan,
              pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())]

INTERMEDIARIO = r"""
import os, subprocess, sys, time
from ncap.dut import processo
p = subprocess.Popen(processo.comando_ecu(pai_pid=os.getpid()), stdout=subprocess.PIPE, text=True,
                     cwd=processo.REPO, env=processo.ambiente())
ok = processo.esperar_linha(p, "ECU pronta", 15.0)
print("%d %s" % (p.pid, "pronta" if ok else "NAO"), flush=True)
time.sleep(120)
"""


def vivo(pid):
    """Pelo /proc (sem mandar sinal): existe e não é zumbi."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ")[-1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def test_ecu_sai_sozinha_quando_o_pai_morre_com_sigkill():
    inter = subprocess.Popen([sys.executable, "-c", INTERMEDIARIO], stdout=subprocess.PIPE, text=True,
                             cwd=processo.REPO, env=processo.ambiente())
    ecu_pid = None
    try:
        linha = inter.stdout.readline().split()
        assert len(linha) == 2 and linha[1] == "pronta", "a ECU não ficou pronta: %r" % linha
        ecu_pid = int(linha[0])
        assert vivo(ecu_pid)
        inter.kill()                     # SIGKILL no intermediário: sem finally, sem SIGTERM à ECU
        inter.wait()
        fim = time.monotonic() + 1.0
        while vivo(ecu_pid) and time.monotonic() < fim:
            time.sleep(0.02)
        assert not vivo(ecu_pid), "a ECU %d sobreviveu ao pai (órfã)" % ecu_pid
    finally:
        if inter.poll() is None:
            inter.kill()
            inter.wait()
        if ecu_pid is not None and vivo(ecu_pid):
            os.kill(ecu_pid, signal.SIGTERM)       # a órfã que este teste criou
