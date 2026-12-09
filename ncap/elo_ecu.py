"""O lado da bancada da malha fechada (Etapa 6): espera, a cada passo, o 0x0A0 da ECU.

Passo travado (D2): depois de enviar o 0x110 da transmissão j, o run.py espera o 0x0A0 com
AEB_Echo = o contador daquele 0x110, e só então avança a simulação (tick). Regras:
  - o único 0x0A0 aceito no passo é o 1º com o eco do passo;
  - qualquer outro 0x0A0 (o mesmo eco de novo, ou o eco de um passo já respondido, venha no
    dreno logo depois do aceito ou na espera do passo seguinte) conta em ecos_duplicados.
    Uma ECU legítima nunca manda isso: o teste fica inválido ("mais de uma ECU?"). Com o eco
    de 4 bits, um eco velho e um eco sem sentido não se distinguem em 30 ms: mesmo contador;
  - sem resposta em config.ECU_TIMEOUT_S: EcuSemResposta (a ECU morreu ou travou; reprova).

O timeout NÃO é o orçamento de tempo real: a distribuição da espera (esperas) é medida à
parte e entra no relatório do laço, separada do tick e da ponte.

silencio(): antes de começar, nenhum 0x0A0 pode estar circulando (uma ECU esquecida).
"""
import time

from ncap.arbitragem import Pedido

ID_PEDIDO = 0x0A0
EXEMPLOS_MAX = 10


class EcuSemResposta(RuntimeError):
    def __init__(self, passo, contador, espera_s):
        super().__init__("ECU sem resposta no passo %d (0x110 com contador %d): nenhum 0x0A0 com esse eco "
                         "em %.1f ms (ECU_TIMEOUT_S)" % (passo, contador, espera_s * 1000.0))
        self.passo, self.contador, self.espera_s = passo, contador, espera_s


def filtrar_0x0a0(bus):
    if hasattr(bus, "set_filters"):
        bus.set_filters([{"can_id": ID_PEDIDO, "can_mask": 0x7FF, "extended": False}])


def silencio(bus, segundos, relogio=time.monotonic):
    """Quantos 0x0A0 apareceram em `segundos` (0 = ninguém respondendo)."""
    filtrar_0x0a0(bus)
    n, fim = 0, relogio() + segundos
    while True:
        resta = fim - relogio()
        if resta <= 0:
            return n
        msg = bus.recv(timeout=resta)
        if msg is not None and msg.arbitration_id == ID_PEDIDO:
            n += 1


class EsperaEcu:
    def __init__(self, bus, timeout_s, db_dut=None, relogio=time.perf_counter, agora=time.monotonic):
        """relogio: só mede a espera (o do run.py); agora: os prazos (sempre o relógio real)."""
        if db_dut is None:
            from ncap.dut.aeb_ecu import carregar_dbc
            db_dut = carregar_dbc()
        self.bus, self.timeout_s, self._relogio, self._agora = bus, timeout_s, relogio, agora
        self.m = db_dut.get_message_by_frame_id(ID_PEDIDO)
        filtrar_0x0a0(bus)
        self.esperas = []           # s, por passo respondido
        self.ecos_duplicados = 0
        self.duplicados = []        # exemplos: {passo, eco, esperado}
        self.respondidos = 0

    def decodificar(self, msg):
        d = self.m.decode(msg.data, decode_choices=False)
        return Pedido(eco=int(d["AEB_Echo"]), freio=bool(d["AEB_BrakeRequest"]),
                      alerta=bool(d["AEB_WarningRequest"]), estagio=int(d["AEB_Stage"]),
                      decel=float(d["AEB_DecelRequest"]))

    def _duplicado(self, passo, pedido, esperado):
        self.ecos_duplicados += 1
        if len(self.duplicados) < EXEMPLOS_MAX:
            self.duplicados.append({"passo": passo, "eco": pedido.eco, "esperado": esperado})

    def esperar(self, passo, contador):
        """O Pedido do 0x0A0 que ecoa `contador`; levanta EcuSemResposta no timeout."""
        t0, a0 = self._relogio(), self._agora()
        fim = a0 + self.timeout_s
        aceito = None
        while aceito is None:
            resta = fim - self._agora()
            if resta <= 0:
                raise EcuSemResposta(passo, contador, self._agora() - a0)
            msg = self.bus.recv(timeout=resta)
            if msg is None or msg.arbitration_id != ID_PEDIDO:
                continue
            p = self.decodificar(msg)
            if p.eco == contador:
                aceito = p
            else:
                self._duplicado(passo, p, contador)
        self.esperas.append(self._relogio() - t0)
        self.respondidos += 1
        self.drenar(passo, contador)
        return aceito

    def drenar(self, passo, contador=None, segundos=0.0):
        """Todo 0x0A0 que já estiver na fila (ou chegar em `segundos`, no dreno final) é um duplicado."""
        fim = self._agora() + segundos
        while True:
            msg = self.bus.recv(timeout=max(0.0, fim - self._agora()))
            if msg is None:
                if self._agora() >= fim:
                    return
                continue
            if msg.arbitration_id == ID_PEDIDO:
                self._duplicado(passo, self.decodificar(msg), contador)

    def resumo(self, aquecimento=0):
        from ncap import estatisticas
        esperas = self.esperas[aquecimento:]
        return {
            "timeout_s": self.timeout_s,
            "respondidos": self.respondidos,
            "ecos_duplicados": self.ecos_duplicados,
            "duplicados_exemplos": list(self.duplicados),
            "espera": estatisticas.resumo(esperas) if esperas else None,
        }
