"""Ponte: estado do ego no barramento do veículo (vcan0), Etapa 2.

Layout, ciclos e faixas vêm do ncap/dbc/veiculo.dbc. A cada passo o ncap/run.py:
  1. envia os quadros pendentes (``enviar``): o estado lido depois do tick anterior;
  2. avança a simulação (``world.tick()``);
  3. lê o estado e codifica os quadros da próxima transmissão (``atualizar``).

Convenções (PROPOSTA, plano da Etapa 2):
  - eixos ISO 8855: x para a frente, y para a esquerda, z para cima, guinada
    positiva para a esquerda. O CARLA usa mão esquerda (y para a direita, guinada
    positiva para a direita), então os sinais laterais são invertidos aqui;
  - byte 0 = CRC reservado (0 até a etapa E2E); contador de 0 a 14 (perfil P01),
    +1 a cada transmissão DAQUELA mensagem. O contador do 0x110 identifica o passo;
  - agenda: a mensagem de ciclo C sai na transmissão j em que floor(j·passo/C)
    muda (média exata no ciclo, variação de 1 passo);
  - valor fora da faixa do DBC: saturado no limite e contado.
"""
import math
import time

import can
import cantools

from ncap import config, estatisticas

KMH_POR_M_S = 3.6
ID_VELOCIDADE, ID_RODAS, ID_GUINADA, ID_ACEL, ID_DIRECAO, ID_PEDAIS, ID_CARROCERIA = (
    0x110, 0x111, 0x120, 0x121, 0x130, 0x140, 0x150)


def carregar_dbc(caminho=None):
    return cantools.database.load_file(caminho or config.DBC_VEICULO, strict=True)


# --- conversões (puras) ----------------------------------------------------------------

def produto(a, b):
    return a.x * b.x + a.y * b.y + a.z * b.z


def velocidade_longitudinal_kmh(velocidade, frente):
    """Projeção da velocidade (m/s, mundo) no eixo x do ego, em km/h; positiva para a frente."""
    return produto(velocidade, frente) * KMH_POR_M_S


def guinada_iso_graus_s(angular):
    """get_angular_velocity() vem em °/s, com z positivo girando para a direita (mão esquerda)."""
    return -angular.z


def aceleracoes_iso(aceleracao, frente, direita):
    """(longitudinal, lateral) em m/s²; lateral positiva para a esquerda (ISO)."""
    return produto(aceleracao, frente), -produto(aceleracao, direita)


def angulo_roda_iso_graus(steer, max_steer_graus):
    """steer do CARLA em [-1, 1], positivo para a direita; o ângulo ISO é positivo para a esquerda."""
    return -steer * max_steer_graus


def velocidades_rodas_kmh(v_x_m_s, guinada_graus_s, bitola_m):
    """Modelo cinemático: |v_x ∓ ω·b/2|, ω em rad/s (ISO). As rodas da esquerda com −.

    Virando para a esquerda (ω > 0), as rodas da esquerda ficam por dentro e
    andam mais devagar. O CARLA 0.9.15 não tem telemetria por roda.
    """
    meia = math.radians(guinada_graus_s) * bitola_m / 2.0
    esquerda = abs(v_x_m_s - meia) * KMH_POR_M_S
    direita = abs(v_x_m_s + meia) * KMH_POR_M_S
    return {"WS_FL": esquerda, "WS_FR": direita, "WS_RL": esquerda, "WS_RR": direita}


def bitola_m(rodas):
    """Distância entre as rodas dianteiras; wheels[].position vem em cm, no mundo."""
    a, b = rodas[0].position, rodas[1].position
    cm = math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)
    return cm / 100.0


def agenda(j, passo_s, ciclo_ms):
    """A transmissão j inclui a mensagem de ciclo ciclo_ms? (inteiros em µs: sem erro de float)."""
    passo_us = int(round(passo_s * 1e6))
    ciclo_us = int(round(ciclo_ms * 1000))
    return j == 0 or (j * passo_us) // ciclo_us != ((j - 1) * passo_us) // ciclo_us


def saturar(valor, minimo, maximo):
    """(valor dentro da faixa, saturou?)"""
    if valor > maximo:
        return maximo, True
    if valor < minimo:
        return minimo, True
    return valor, False


# --- a ponte -------------------------------------------------------------------------

class Ponte:
    def __init__(self, bus, passo_s, db=None, relogio=time.perf_counter):
        self.bus = bus
        self.passo = passo_s
        self.db = db or carregar_dbc()
        self._relogio = relogio
        self.mensagens = {m.frame_id: m for m in sorted(self.db.messages, key=lambda m: m.frame_id)}
        self.sinais = {fid: [s for s in m.signals if not s.name.endswith(("_CRC", "_Counter"))]
                       for fid, m in self.mensagens.items()}
        self.contadores = {fid: 0 for fid in self.mensagens}
        self.enviados = {fid: 0 for fid in self.mensagens}
        self.saturacoes = {}
        self.erros_envio = 0
        self.ultimo_erro = None
        self.j = 0                    # índice da próxima transmissão
        self.pendentes = []
        self.contador_0x110 = None     # contador do último 0x110 enviado (o eco esperado no 0x0A0)
        self._contador_0x110_pendente = None
        self.bitola = None
        self.max_steer = None
        self.tempos = {"leitura": [], "codificacao": [], "envio": []}
        self.getters = {}
        self.luzes = None             # último LightState lido (repetido entre as leituras)
        self.leituras_luzes = 0
        self.repeticoes_luzes = 0

    # -- preparação (uma vez, depois de criar o ego) --
    def preparar(self, ego):
        fisica = ego.get_physics_control()
        self.bitola = bitola_m(fisica.wheels)
        self.max_steer = float(fisica.wheels[0].max_steer_angle)

    def devidas(self, j):
        return [fid for fid, m in self.mensagens.items() if agenda(j, self.passo, m.cycle_time)]

    def _get(self, nome, f):
        t0 = self._relogio()
        v = f()
        self.getters.setdefault(nome, []).append(self._relogio() - t0)
        return v

    def ler_estado(self, ego, ids):
        """Valores físicos (ISO) só dos sinais das mensagens em ids; cada get_* só se for preciso."""
        ids = set(ids)
        e = {}
        if ids & {ID_VELOCIDADE, ID_RODAS, ID_GUINADA, ID_ACEL}:
            t = self._get("get_transform", ego.get_transform)
            frente, direita = t.get_forward_vector(), t.get_right_vector()
        if ids & {ID_VELOCIDADE, ID_RODAS}:
            v = self._get("get_velocity", ego.get_velocity)
            v_x = produto(v, frente)
            e["VehicleSpeed"] = velocidade_longitudinal_kmh(v, frente)
        if ids & {ID_RODAS, ID_GUINADA}:
            guinada = guinada_iso_graus_s(self._get("get_angular_velocity", ego.get_angular_velocity))
            e["YawRate"] = guinada
        if ID_RODAS in ids:
            e.update(velocidades_rodas_kmh(v_x, guinada, self.bitola))
        if ID_ACEL in ids:
            e["LongAccel"], e["LatAccel"] = aceleracoes_iso(
                self._get("get_acceleration", ego.get_acceleration), frente, direita)
        if ids & {ID_DIRECAO, ID_PEDAIS, ID_CARROCERIA}:
            c = self._get("get_control", ego.get_control)
            e["RoadWheelAngle"] = angulo_roda_iso_graus(c.steer, self.max_steer)
            e["AccelPedalPos"] = c.throttle * 100.0
            e["BrakePedalPos"] = c.brake * 100.0
            e["HandBrake"] = int(bool(c.hand_brake))
            e["Gear"] = int(c.gear)
            e["Reverse"] = int(bool(c.reverse))
            e["ManualGear"] = int(bool(c.manual_gear_shift))
        if ID_CARROCERIA in ids:
            # RPC: só a cada PERIODO_LEITURA_LUZES_MS; nos outros 0x150, o último valor lido
            if self.luzes is None or agenda(self.j, self.passo, config.PERIODO_LEITURA_LUZES_MS):
                self.luzes = int(self._get("get_light_state", ego.get_light_state))
                self.leituras_luzes += 1
            else:
                self.repeticoes_luzes += 1
            e["LightState"] = self.luzes
        return e

    def codificar(self, estado, ids):
        """Um can.Message por ID, em ordem de ID; contador +1 por transmissão de cada mensagem."""
        quadros = []
        for fid in sorted(ids):
            m = self.mensagens[fid]
            c = self.contadores[fid]
            valores = {m.name + "_CRC": 0, m.name + "_Counter": c}
            for s in self.sinais[fid]:
                v, saturou = saturar(estado[s.name], s.minimum, s.maximum)
                if saturou:
                    self.saturacoes[s.name] = self.saturacoes.get(s.name, 0) + 1
                valores[s.name] = v
            quadros.append(can.Message(arbitration_id=fid, data=m.encode(valores), is_extended_id=False))
            if fid == ID_VELOCIDADE:
                self._contador_0x110_pendente = c
            self.contadores[fid] = (c + 1) % (config.CONTADOR_MAX + 1)
        return quadros

    # -- o laço --
    def atualizar(self, ego):
        """Lê o estado e prepara os quadros da transmissão j (enviados no próximo enviar())."""
        ids = self.devidas(self.j)
        t0 = self._relogio()
        estado = self.ler_estado(ego, ids)
        t1 = self._relogio()
        self.pendentes = self.codificar(estado, ids)
        t2 = self._relogio()
        self.tempos["leitura"].append(t1 - t0)
        self.tempos["codificacao"].append(t2 - t1)
        return estado

    def enviar(self):
        """Envia os pendentes; um envio que falha é contado e não derruba o laço."""
        t0 = self._relogio()
        for msg in self.pendentes:
            try:
                self.bus.send(msg)
                self.enviados[msg.arbitration_id] += 1
                if msg.arbitration_id == ID_VELOCIDADE:
                    # Etapa 6: o eco que a ECU tem que devolver no 0x0A0 deste passo
                    self.contador_0x110 = self._contador_0x110_pendente
            except (can.CanError, OSError) as erro:
                self.erros_envio += 1
                self.ultimo_erro = "%s: %s" % (hex(msg.arbitration_id), erro)
        self.pendentes = []
        self.j += 1
        self.tempos["envio"].append(self._relogio() - t0)

    def resumo(self, aquecimento=0):
        def estat(amostras):
            return estatisticas.resumo(amostras) if amostras else None
        return {
            "dbc": config.DBC_VEICULO,
            "transmissoes": self.j,
            "quadros": {"0x%03X" % fid: n for fid, n in self.enviados.items()},
            "ciclos_ms": {"0x%03X" % fid: m.cycle_time for fid, m in self.mensagens.items()},
            "saturacoes": dict(self.saturacoes),
            "erros_envio": self.erros_envio,
            "ultimo_erro": self.ultimo_erro,
            "bitola_m": self.bitola,
            "max_steer_graus": self.max_steer,
            "leitura": estat(self.tempos["leitura"][aquecimento:]),
            "codificacao": estat(self.tempos["codificacao"][aquecimento:]),
            "envio": estat(self.tempos["envio"][aquecimento:]),
            "getters": {nome: estat(ts) for nome, ts in sorted(self.getters.items())},
            "luzes": {"periodo_leitura_ms": config.PERIODO_LEITURA_LUZES_MS,
                      "leituras": self.leituras_luzes, "repeticoes": self.repeticoes_luzes},
        }
