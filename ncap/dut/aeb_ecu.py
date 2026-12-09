"""ECU de AEB em software (Etapa 5): o equipamento sob teste, num processo separado.

Uso:  python -m ncap.dut.aeb_ecu [--bus vcan] [--log ARQ.jsonl] [--json RESUMO.json] [--pai-pid PID]

Lê o barramento do veículo (0x110 VehicleSpeed, 0x121 Accel) e o do radar (0x60A/0x60B do
ARS408 emulado), decide com a função pura ncap/dut/aeb_logica.decidir e publica no barramento
do veículo, pelo ncap/dbc/dut.dbc:
  - 0x0A0 AEB_Request: um por 0x110 recebido, com AEB_Echo = o contador daquele 0x110 (passo
    travado, D2), mesmo sem pedido;
  - 0x0A1 AEB_Status: a cada config.AEB_STATUS_A_CADA quadros 0x110 (contados, sem relógio).

Ordem a cada 0x110 (interface da Etapa 6, A2): drena o barramento do radar SEM bloquear e só
então decide. A bancada envia a lista do radar ANTES do 0x110 do mesmo passo, então a lista
daquele passo já está na fila. Uma thread só, sem can.Notifier (na Etapa 4 a thread de escuta
disputou o GIL com o laço).

O relógio do sistema não entra na decisão: o perf_counter só mede o tempo de processamento
para o log de diagnóstico. A latência que vale é a externa (ncap/dut/latencia.py, timestamps
do kernel no candump).

SIGTERM/SIGINT: o handler é idempotente (CLAUDE.md, Etapa 0): ignora os sinais seguintes e
pede a parada; o laço sai no próximo recv (no máximo 0,1 s) e o finally fecha os barramentos.

--pai-pid PID (Etapa 6: a ECU filha do run.py): a ECU não pode sobreviver ao pai, senão ela
continua respondendo 0x0A0 e contamina as execuções seguintes. Duas defesas: o
prctl(PR_SET_PDEATHSIG, SIGTERM) do Linux (o kernel manda o SIGTERM quando o pai morre, mesmo
num SIGKILL) e a conferência do getppid() a cada volta do laço (a cada 0x110 e a cada timeout
do recv). O pai que já morreu antes do prctl é pego pela conferência logo em seguida.

Códigos de saída: 0 parou por sinal ou fim; 1 erro; 2 --bus valuecan (não implementado);
4 barramento indisponível; 10 radar.dbc ausente (fica fora do git).
"""
import argparse
import ctypes
import json
import os
import signal
import sys
import time

import can
import cantools

from ncap import barramento, config, estatisticas
from ncap import radar as radar_mod
from ncap.ponte import saturar
from ncap.dut import aeb_logica as L

ID_VELOCIDADE, ID_ACEL = 0x110, 0x121
ID_LISTA, ID_OBJETO = radar_mod.ID_STATUS, radar_mod.ID_GERAL     # 0x60A, 0x60B
ID_PEDIDO, ID_STATUS = 0x0A0, 0x0A1
OK, ERRO, BUS_NAO_IMPLEMENTADO, BUS_INDISPONIVEL, RADAR_DBC_AUSENTE = 0, 1, 2, 4, 10
SEM_ALVO_ID = 255
PR_SET_PDEATHSIG = 1        # linux/prctl.h


def carregar_dbc(caminho=None):
    return cantools.database.load_file(caminho or config.DBC_DUT, strict=True)


def limiares_dos_dbcs(db_veiculo):
    """Passo = ciclo do 0x110; saturação = limite do LongAccel; ciclo máximo da lista (§10)."""
    passo = db_veiculo.get_message_by_frame_id(ID_VELOCIDADE).cycle_time / 1000.0
    acel = db_veiculo.get_message_by_frame_id(ID_ACEL).get_signal_by_name("LongAccel")
    sat = min(abs(acel.minimum), abs(acel.maximum))
    return L.limiares(config, passo, sat, config.RADAR_CICLO_OBJETOS_FAIXA_MS[1],
                      config.RADAR_MEAS_COUNTER_MODULO)


class MontadorDeListas:
    """Junta o 0x60A e os NofObjects 0x60B numa lista; uma lista incompleta é descartada."""

    def __init__(self, db_radar):
        self.m_lista = db_radar.get_message_by_frame_id(ID_LISTA)
        self.m_objeto = db_radar.get_message_by_frame_id(ID_OBJETO)
        self.aberta = None            # (meas, n esperados, [objetos])
        self.completa = None          # a última lista completa ainda não entregue
        self.incompleta = False
        self.n_listas = self.n_incompletas = 0

    def processar(self, msg):
        if msg.arbitration_id == ID_LISTA:
            if self.aberta is not None:
                self.incompleta = True
                self.n_incompletas += 1
            d = self.m_lista.decode(msg.data, decode_choices=False)
            self.aberta = (int(d["Obj_MeasCounter"]), int(d["Obj_NofObjects"]), [])
        elif msg.arbitration_id == ID_OBJETO and self.aberta is not None:
            d = self.m_objeto.decode(msg.data, decode_choices=False)
            self.aberta[2].append(L.Objeto(int(d["Obj_ID"]), float(d["Obj_DistLong"]),
                                           float(d["Obj_DistLat"]), float(d["Obj_VrelLong"])))
        else:
            return
        meas, n, objetos = self.aberta
        if len(objetos) >= n:
            self.completa = L.Lista(meas, tuple(objetos))
            self.aberta = None
            self.n_listas += 1

    def tomar(self):
        """(lista completa ou None, houve lista incompleta?) desde a última tomada."""
        r = (self.completa, self.incompleta)
        self.completa, self.incompleta = None, False
        return r


class Ecu:
    def __init__(self, bus_veiculo, bus_radar, db_veiculo=None, db_radar=None, db_dut=None, lim=None,
                 log=None, relogio=time.perf_counter):
        from ncap import ponte as ponte_mod
        self.bus_veiculo, self.bus_radar = bus_veiculo, bus_radar
        self.db_veiculo = db_veiculo or ponte_mod.carregar_dbc()
        self.db_radar = db_radar or radar_mod.carregar_dbc()
        self.db_dut = db_dut or carregar_dbc()
        self.lim = lim or limiares_dos_dbcs(self.db_veiculo)
        self.m_velocidade = self.db_veiculo.get_message_by_frame_id(ID_VELOCIDADE)
        self.m_acel = self.db_veiculo.get_message_by_frame_id(ID_ACEL)
        self.m_pedido = self.db_dut.get_message_by_frame_id(ID_PEDIDO)
        self.m_status = self.db_dut.get_message_by_frame_id(ID_STATUS)
        self.listas = MontadorDeListas(self.db_radar)
        self.estado = L.estado_inicial()
        self.accels = []
        self.contadores = {ID_PEDIDO: 0, ID_STATUS: 0}
        self.enviados = {ID_PEDIDO: 0, ID_STATUS: 0}
        self.flags = {"held": False, "accel": False, "meas": False, "incompleta": False}
        self.n_0x110 = 0
        self.erros_envio = 0
        self.ultimo_erro = None
        self.tempos = []
        self.primeiro_freio = None    # (n do 0x110, eco) do 1º pedido de freio
        self.log = log
        self._relogio = relogio
        self.ultima_saida = None
        self._filtrar()

    def _filtrar(self):
        """Filtros no kernel: só o que a ECU usa (o 0x0A0 dela mesma nunca volta)."""
        for bus, ids in ((self.bus_veiculo, (ID_VELOCIDADE, ID_ACEL)), (self.bus_radar, (ID_LISTA, ID_OBJETO))):
            if hasattr(bus, "set_filters"):
                bus.set_filters([{"can_id": i, "can_mask": 0x7FF, "extended": False} for i in ids])

    # -- entrada --
    def drenar_radar(self):
        """Lê tudo o que já está na fila do radar, sem bloquear."""
        while True:
            msg = self.bus_radar.recv(timeout=0)
            if msg is None:
                return
            self.listas.processar(msg)

    def ao_quadro_veiculo(self, msg):
        """Um quadro do barramento do veículo; devolve a Saida se ele foi um 0x110."""
        if msg.arbitration_id == ID_ACEL:
            d = self.m_acel.decode(msg.data, decode_choices=False)
            self.accels.append(float(d["LongAccel"]))
            return None
        if msg.arbitration_id != ID_VELOCIDADE:
            return None
        t0 = self._relogio()
        d = self.m_velocidade.decode(msg.data, decode_choices=False)
        saida = self.passo(int(d["VehicleSpeed_Counter"]), float(d["VehicleSpeed"]))
        self.tempos.append(self._relogio() - t0)
        return saida

    # -- um passo --
    def passo(self, contador, v_kmh):
        self.drenar_radar()                 # antes de decidir (A2)
        lista, incompleta = self.listas.tomar()
        entrada = L.Entrada(v_kmh=v_kmh, lista=lista, lista_incompleta=incompleta, accels=tuple(self.accels))
        self.accels = []
        self.estado, s = L.decidir(self.estado, entrada, self.lim)
        self.n_0x110 += 1
        self._enviar(ID_PEDIDO, self.m_pedido, {
            "AEB_Echo": contador, "AEB_BrakeRequest": int(s.freio), "AEB_WarningRequest": int(s.alerta),
            "AEB_Stage": s.estagio, "AEB_DecelRequest": s.decel})
        self.flags["held"] |= s.alvo_mantido
        self.flags["accel"] |= s.accel_descartada
        self.flags["meas"] |= s.meas_salto
        self.flags["incompleta"] |= s.lista_incompleta
        if self.n_0x110 % config.AEB_STATUS_A_CADA == 0:
            self._enviar(ID_STATUS, self.m_status, {
                "AEB_State": s.estado,
                "AEB_TargetID": SEM_ALVO_ID if s.alvo_id is None else s.alvo_id,
                "AEB_TTC": 65.535 if s.ttc is None else s.ttc,
                "AEB_TargetDist": 0.0 if s.distancia is None else s.distancia,
                "AEB_FlagTargetHeld": int(self.flags["held"]), "AEB_FlagAccelDiscarded": int(self.flags["accel"]),
                "AEB_FlagMeasJump": int(self.flags["meas"]), "AEB_FlagListIncomplete": int(self.flags["incompleta"]),
                "AEB_EgoAccelFilt": 0.0 if s.accel_filt is None else s.accel_filt})
            self.flags = dict.fromkeys(self.flags, False)
        if s.freio and self.primeiro_freio is None:
            self.primeiro_freio = (self.n_0x110, contador)
        self.ultima_saida = s
        if self.log is not None:
            self.log.write(json.dumps({
                "n": self.n_0x110, "eco": contador, "v_kmh": v_kmh, "estagio": s.estagio, "freio": s.freio,
                "decel": s.decel, "ttc": s.ttc, "alvo": s.alvo_id, "dist": s.distancia, "mantido": s.alvo_mantido,
                "estado": s.estado, "meas_usada": s.meas_usada, "lista_nova": lista is not None,
                "motivo": s.motivo}) + "\n")
        return s

    def _enviar(self, fid, m, valores):
        valores = dict(valores)
        valores[m.name + "_CRC"] = 0
        valores[m.name + "_Counter"] = self.contadores[fid]
        for sinal in m.signals:
            valores[sinal.name], _ = saturar(valores[sinal.name], sinal.minimum, sinal.maximum)
        # já saturado na faixa do DBC: sem a conferência estrita do cantools (era ~60 % do passo)
        msg = can.Message(arbitration_id=fid, data=m.encode(valores, strict=False), is_extended_id=False)
        try:
            self.bus_veiculo.send(msg)
            self.enviados[fid] += 1
        except (can.CanError, OSError) as erro:
            self.erros_envio += 1
            self.ultimo_erro = "%s: %s" % (hex(fid), erro)
        self.contadores[fid] = (self.contadores[fid] + 1) % (config.CONTADOR_MAX + 1)

    # -- o laço --
    def rodar(self, parar=lambda: False, timeout=0.1):
        while not parar():
            msg = self.bus_veiculo.recv(timeout=timeout)
            if msg is not None:
                self.ao_quadro_veiculo(msg)

    def resumo(self):
        return {
            "dbc": config.DBC_DUT,
            "quadros_0x110": self.n_0x110,
            "enviados": {"0x%03X" % fid: n for fid, n in sorted(self.enviados.items())},
            "listas_radar": self.listas.n_listas,
            "listas_incompletas": self.listas.n_incompletas,
            "erros_envio": self.erros_envio,
            "ultimo_erro": self.ultimo_erro,
            "primeiro_freio": None if self.primeiro_freio is None else
            {"n_0x110": self.primeiro_freio[0], "eco": self.primeiro_freio[1]},
            "processamento": estatisticas.resumo(self.tempos) if self.tempos else None,
            "limiares": self.lim._asdict(),
        }


_parar = {"pedido": False, "motivo": None}
_getppid = os.getppid


def avisar_quando_o_pai_morrer(sinal=signal.SIGTERM):
    """prctl(PR_SET_PDEATHSIG): o kernel manda o sinal quando o pai morre. True se ligou."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(PR_SET_PDEATHSIG, int(sinal), 0, 0, 0) == 0
    except (OSError, AttributeError):
        return False


def deve_parar(pai_pid):
    """Pedido por sinal, ou o pai (--pai-pid) não é mais o pai (morreu: a ECU foi adotada)."""
    if _parar["pedido"]:
        return True
    if pai_pid is not None and _getppid() != pai_pid:
        _parar["pedido"], _parar["motivo"] = True, "pai morreu (pid %d)" % pai_pid
        return True
    return False


def _sinal(signum, frame):
    # Idempotente (CLAUDE.md, Etapa 0): os sinais seguintes são ignorados e a limpeza segue.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _parar["pedido"] = True
    _parar["motivo"] = _parar["motivo"] or "sinal %d" % signum


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.dut.aeb_ecu", description=__doc__.split("\n")[0])
    p.add_argument("--bus", choices=barramento.opcoes(), default=config.BUS_PADRAO)
    p.add_argument("--log", help="uma linha JSON por 0x110 (diagnóstico)")
    p.add_argument("--json", help="resumo ao sair")
    p.add_argument("--pai-pid", type=int,
                   help="sai sozinha quando este processo (o run.py) morrer (PR_SET_PDEATHSIG + getppid)")
    return p.parse_args(argv)


def main(argv=None, fabrica_bus=None):
    op = argumentos(argv)
    if not radar_mod.dbc_existe():
        print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
        return RADAR_DBC_AUSENTE
    _parar["pedido"], _parar["motivo"] = False, None
    signal.signal(signal.SIGTERM, _sinal)
    signal.signal(signal.SIGINT, _sinal)
    if op.pai_pid is not None:
        if not avisar_quando_o_pai_morrer():
            print("aviso: prctl(PR_SET_PDEATHSIG) indisponível; só a conferência do getppid", file=sys.stderr)
        if deve_parar(op.pai_pid):         # o pai morreu antes do prctl
            print("ECU: %s antes de começar; saindo" % _parar["motivo"], file=sys.stderr)
            return OK
    try:
        barramentos = barramento.abrir(op.bus, **({"fabrica": fabrica_bus} if fabrica_bus else {}))
    except barramento.NaoImplementado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return BUS_NAO_IMPLEMENTADO
    except OSError as erro:
        print("ERRO: barramento %s indisponível (%s)" % (op.bus, erro), file=sys.stderr)
        return BUS_INDISPONIVEL
    log = None
    ecu = None
    codigo = OK
    try:
        log = open(op.log, "w", encoding="utf-8") if op.log else None
        ecu = Ecu(barramentos["veiculo"], barramentos["radar"], log=log)
        print("ECU pronta: %s" % ", ".join("%s=%s" % (p, getattr(b, "channel_info", "?"))
                                             for p, b in sorted(barramentos.items())), flush=True)
        ecu.rodar(parar=lambda: deve_parar(op.pai_pid))
    except Exception as erro:  # noqa: BLE001
        print("ERRO: %s" % erro, file=sys.stderr)
        codigo = ERRO
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            if log is not None:
                log.close()
        except Exception as erro:  # noqa: BLE001
            print("aviso: log: %s" % erro, file=sys.stderr)
        try:
            if ecu is not None:
                r = ecu.resumo()
                r["parada"] = _parar["motivo"]
                print("ECU: %d quadros 0x110, %s, %d listas (%d incompletas), %d erros de envio; 1º freio: %s;"
                      " parada: %s" % (r["quadros_0x110"], r["enviados"], r["listas_radar"],
                                       r["listas_incompletas"], r["erros_envio"], r["primeiro_freio"],
                                       r["parada"] or "fim"), flush=True)
                if op.json:
                    with open(op.json, "w", encoding="utf-8") as f:
                        json.dump(r, f, ensure_ascii=False, indent=1)
        except Exception as erro:  # noqa: BLE001
            print("aviso: resumo: %s" % erro, file=sys.stderr)
        for e in barramento.fechar(barramentos):
            print("aviso: shutdown %s" % e, file=sys.stderr)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
