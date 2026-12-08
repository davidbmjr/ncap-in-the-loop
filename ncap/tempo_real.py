"""Relógio de passo fixo no tempo real (modo --realtime do ncap/run.py).

A ECU das próximas etapas roda em outro processo, no tempo real: a simulação
tem que acompanhar o relógio. Depois de cada tick, o relógio dorme até o prazo
do passo. Se o tick terminou depois do prazo, conta um overrun e recomeça os
prazos a partir de agora (sem rajada de ticks para "recuperar" o atraso).
"""
import time


class RelogioTempoReal:
    def __init__(self, passo_s, relogio=time.perf_counter, dormir=time.sleep):
        if passo_s <= 0:
            raise ValueError("passo tem que ser positivo")
        self.passo = passo_s
        self._relogio = relogio
        self._dormir = dormir
        self.overruns = 0
        self.atrasos = []     # s, um por overrun
        self.periodos = []    # s, tempo real entre o fim de um passo e o do seguinte
        self._prazo = None
        self._ultimo = None

    def iniciar(self):
        agora = self._relogio()
        self._prazo = agora + self.passo
        self._ultimo = agora

    def esperar_proximo(self):
        """Chamar depois de cada tick. Devolve o atraso em s (0 se dentro do prazo)."""
        if self._prazo is None:
            raise RuntimeError("chame iniciar() antes")
        agora = self._relogio()
        if agora > self._prazo:
            atraso = agora - self._prazo
            self.overruns += 1
            self.atrasos.append(atraso)
            base = agora                      # recomeça daqui: sem rajada
        else:
            atraso = 0.0
            self._dormir(self._prazo - agora)
            base = self._prazo                # prazos fixos: sem deriva
        fim = self._relogio()
        self.periodos.append(fim - self._ultimo)
        self._ultimo = fim
        self._prazo = base + self.passo
        return atraso

    def resumo(self):
        return {
            "overruns": self.overruns,
            "atraso_max_ms": max(self.atrasos) * 1000.0 if self.atrasos else 0.0,
        }
