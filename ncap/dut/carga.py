"""Carga de CPU para medir a ECU sob carga (Etapa 6): stress-ng, se estiver instalado, ou
processos Python em laço ocupado (um por CPU).

São processos filhos deste: parar() manda SIGTERM a eles (e SIGKILL se não saírem).
"""
import os
import shutil
import signal
import subprocess
import sys

LACO_OCUPADO = "while True:\n    pass\n"


class CargaCPU:
    def __init__(self, n=None, metodo="auto"):
        self.n = n or os.cpu_count() or 1
        if metodo == "auto":
            metodo = "stress-ng" if shutil.which("stress-ng") else "python"
        if metodo == "stress-ng" and not shutil.which("stress-ng"):
            raise RuntimeError("stress-ng não está instalado (sudo apt install stress-ng); use --carga python")
        self.metodo = metodo
        self.procs = []

    @property
    def descricao(self):
        if self.metodo == "stress-ng":
            return "stress-ng --cpu %d" % self.n
        return "%d processos Python em laço ocupado (stress-ng ausente)" % self.n

    def iniciar(self):
        if self.metodo == "stress-ng":
            self.procs = [subprocess.Popen(["stress-ng", "--cpu", str(self.n), "--quiet"],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        else:
            self.procs = [subprocess.Popen([sys.executable, "-c", LACO_OCUPADO]) for _ in range(self.n)]
        return self

    def vivos(self):
        return sum(1 for p in self.procs if p.poll() is None)

    def parar(self):
        for p in self.procs:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        for p in self.procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.procs = []

    def __enter__(self):
        return self.iniciar()

    def __exit__(self, *exc):
        self.parar()
