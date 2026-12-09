"""A ECU de software como processo filho (Etapa 6: o run.py com --ecu software; também os testes).

  - comando_ecu: python -m ncap.dut.aeb_ecu (ou a cópia do AEB_ECU_PATH, para os negativos);
  - EcuFilha.subir: sobe a ECU com --pai-pid = este processo (ela sai sozinha se o pai morrer)
    e espera a linha "ECU pronta";
  - EcuFilha.parar: SIGTERM (handler idempotente na ECU) e espera; só no processo que esta
    classe criou.
"""
import os
import select
import signal
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class EcuNaoPronta(RuntimeError):
    """A ECU filha não disse "ECU pronta" no prazo (ou saiu antes)."""


def esperar_linha(proc, prefixo, timeout):
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        if proc.poll() is not None:
            return False
        pronto, _, _ = select.select([proc.stdout], [], [], 0.1)
        if pronto:
            linha = proc.stdout.readline()
            if linha.startswith(prefixo):
                return True
    return False


def comando_ecu(python=None, log=None, resumo=None, pai_pid=None):
    python = python or sys.executable
    caminho = os.environ.get("AEB_ECU_PATH")
    cmd = [python, caminho] if caminho else [python, "-m", "ncap.dut.aeb_ecu"]
    if log:
        cmd += ["--log", log]
    if resumo:
        cmd += ["--json", resumo]
    if pai_pid is not None:
        cmd += ["--pai-pid", str(pai_pid)]
    return cmd


def ambiente():
    return dict(os.environ, PYTHONPATH=REPO + os.pathsep + os.environ.get("PYTHONPATH", ""))


class EcuFilha:
    def __init__(self, log=None, resumo=None, stderr=None, python=None, timeout_pronta=15.0):
        self.cmd = comando_ecu(python, log, resumo, pai_pid=os.getpid())
        self.stderr_arq = stderr
        self.timeout_pronta = timeout_pronta
        self.proc = None
        self.saida = ""
        self.rc = None

    def subir(self):
        f_err = open(self.stderr_arq, "w", encoding="utf-8") if self.stderr_arq else subprocess.DEVNULL
        try:
            self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=f_err, text=True,
                                         cwd=REPO, env=ambiente())
        finally:
            if f_err is not subprocess.DEVNULL:
                f_err.close()        # o filho tem a própria cópia do descritor
        if not esperar_linha(self.proc, "ECU pronta", self.timeout_pronta):
            self.parar()
            raise EcuNaoPronta("a ECU não ficou pronta em %.0f s (rc=%s; veja %s)" % (
                self.timeout_pronta, self.rc, self.stderr_arq or "o stderr dela"))
        return self

    @property
    def pid(self):
        return self.proc.pid if self.proc else None

    def parar(self, timeout=10.0):
        """SIGTERM no processo que esta classe criou; devolve o código de saída."""
        if self.proc is None:
            return None
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
        try:
            resto, _ = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            resto, _ = self.proc.communicate()
        self.saida += resto or ""
        self.rc = self.proc.returncode
        return self.rc
