"""ncap/ponte.py sem CARLA nem vcan: conversões ISO, rodas, agenda, contador,
saturação, ida e volta pelo DBC e erros de envio.

PONTE_PATH aponta para outra versão da ponte (mutantes do validacao/etapa-2.sh).
"""
import math
from types import SimpleNamespace

import can
import pytest

from carregar_ncap import carregar
from ncap import config

ponte = carregar("ponte", "PONTE_PATH")


# --- falsos -------------------------------------------------------------------------

def vetor(x=0.0, y=0.0, z=0.0):
    return SimpleNamespace(x=x, y=y, z=z)


def transform(yaw_graus=0.0):
    """Rotação só na guinada, eixos do CARLA (mão esquerda: y para a direita)."""
    r = math.radians(yaw_graus)
    frente = vetor(math.cos(r), math.sin(r), 0.0)
    direita = vetor(-math.sin(r), math.cos(r), 0.0)
    return SimpleNamespace(get_forward_vector=lambda: frente, get_right_vector=lambda: direita)


def controle(throttle=0.0, steer=0.0, brake=0.0, hand_brake=False, reverse=False, manual_gear_shift=False, gear=1):
    return SimpleNamespace(throttle=throttle, steer=steer, brake=brake, hand_brake=hand_brake,
                           reverse=reverse, manual_gear_shift=manual_gear_shift, gear=gear)


class Ego:
    """Bitola de 1,6 m (posições em cm, como no CARLA) e max_steer_angle de 70°."""

    def __init__(self, yaw=0.0, vel=None, ang=None, acel=None, ctrl=None, luzes=0):
        self.t = transform(yaw)
        self.vel, self.ang, self.acel = vel or vetor(), ang or vetor(), acel or vetor()
        self.ctrl = ctrl or controle()
        self.luzes = luzes
        self.chamadas = {}

    def _c(self, nome, v):
        self.chamadas[nome] = self.chamadas.get(nome, 0) + 1
        return v

    def get_transform(self):
        return self._c("get_transform", self.t)

    def get_velocity(self):
        return self._c("get_velocity", self.vel)

    def get_angular_velocity(self):
        return self._c("get_angular_velocity", self.ang)

    def get_acceleration(self):
        return self._c("get_acceleration", self.acel)

    def get_control(self):
        return self._c("get_control", self.ctrl)

    def get_light_state(self):
        return self._c("get_light_state", self.luzes)

    def get_physics_control(self):
        rodas = [SimpleNamespace(position=vetor(100.0, -80.0, 30.0), max_steer_angle=70.0),
                 SimpleNamespace(position=vetor(100.0, 80.0, 30.0), max_steer_angle=70.0),
                 SimpleNamespace(position=vetor(-180.0, -80.0, 30.0), max_steer_angle=0.0),
                 SimpleNamespace(position=vetor(-180.0, 80.0, 30.0), max_steer_angle=0.0)]
        return SimpleNamespace(wheels=rodas)


class Bus:
    def __init__(self, falhar_em=()):
        self.enviados = []
        self.falhar_em = set(falhar_em)

    def send(self, msg):
        if msg.arbitration_id in self.falhar_em:
            raise can.CanOperationError("Failed to transmit: No buffer space available")
        self.enviados.append(msg)


@pytest.fixture(scope="module")
def db():
    return ponte.carregar_dbc()


def nova(db, bus=None, passo=config.PASSO_S):
    return ponte.Ponte(bus if bus is not None else Bus(), passo, db=db)


def decodificar(db, quadros):
    return {q.arbitration_id: db.decode_message(q.arbitration_id, q.data) for q in quadros}


# --- conversões e sinais ISO -------------------------------------------------------------

def test_velocidade_longitudinal_em_kmh_com_sinal():
    frente = transform(90.0).get_forward_vector()           # ego virado para +y do mundo
    assert ponte.velocidade_longitudinal_kmh(vetor(0.0, 10.0), frente) == pytest.approx(36.0)
    assert ponte.velocidade_longitudinal_kmh(vetor(0.0, -10.0), frente) == pytest.approx(-36.0)
    assert ponte.velocidade_longitudinal_kmh(vetor(5.0, 0.0), frente) == pytest.approx(0.0, abs=1e-9)


def test_guinada_iso_positiva_para_a_esquerda():
    # CARLA: z positivo = girando para a direita (visto de cima, mão esquerda)
    assert ponte.guinada_iso_graus_s(vetor(z=10.0)) == -10.0
    assert ponte.guinada_iso_graus_s(vetor(z=-4.0)) == 4.0


def test_aceleracoes_iso_lateral_positiva_para_a_esquerda():
    t = transform(0.0)
    lon, lat = ponte.aceleracoes_iso(vetor(2.0, 3.0, 0.0), t.get_forward_vector(), t.get_right_vector())
    assert lon == pytest.approx(2.0)
    assert lat == pytest.approx(-3.0)          # +y do CARLA é a direita: lateral ISO negativa


def test_angulo_da_roda_iso():
    assert ponte.angulo_roda_iso_graus(0.5, 70.0) == pytest.approx(-35.0)    # steer > 0: direita
    assert ponte.angulo_roda_iso_graus(-1.0, 70.0) == pytest.approx(70.0)


def test_bitola_em_metros_a_partir_de_cm():
    assert ponte.bitola_m(Ego().get_physics_control().wheels) == pytest.approx(1.6)


def test_rodas_com_guinada_em_rad_s():
    # 1 rad/s = 57,2958 °/s; v = 10 m/s; b = 1,6 m: esquerda 9,2 m/s, direita 10,8 m/s
    r = ponte.velocidades_rodas_kmh(10.0, math.degrees(1.0), 1.6)
    assert r["WS_FL"] == r["WS_RL"] == pytest.approx(9.2 * 3.6)
    assert r["WS_FR"] == r["WS_RR"] == pytest.approx(10.8 * 3.6)


def test_rodas_em_linha_reta_iguais_a_velocidade():
    r = ponte.velocidades_rodas_kmh(10.0, 0.0, 1.6)
    assert list(r.values()) == [pytest.approx(36.0)] * 4


@pytest.mark.parametrize("z_carla, fora", [(-20.0, "WS_FR"), (20.0, "WS_FL")],
                         ids=["virando_esquerda", "virando_direita"])
def test_ego_virando_a_roda_de_fora_e_mais_rapida(db, z_carla, fora):
    """Cadeia completa: get_angular_velocity em °/s (CARLA) + bitola em cm -> quadro 0x111."""
    p = nova(db)
    ego = Ego(vel=vetor(15.0), ang=vetor(z=z_carla))
    p.preparar(ego)
    p.atualizar(ego)
    d = decodificar(db, p.pendentes)[0x111]
    dentro = "WS_FL" if fora == "WS_FR" else "WS_FR"
    assert d[fora] > d[dentro]
    # valor exato: |15 ± rad(20)·0,8| m/s
    meia = math.radians(20.0) * 0.8
    assert d[fora] == pytest.approx((15.0 + meia) * 3.6, abs=0.05)
    assert d[dentro] == pytest.approx((15.0 - meia) * 3.6, abs=0.05)


# --- agenda -----------------------------------------------------------------------------

def test_agenda_10_e_100_ms_com_passo_de_10_ms(db):
    p = nova(db)
    for j in range(25):
        ids = p.devidas(j)
        assert ids[:6] == [0x110, 0x111, 0x120, 0x121, 0x130, 0x140]
        assert (0x150 in ids) == (j % 10 == 0), j


def test_agenda_72_ms_media_exata_em_1000_passos():
    """O radar da Etapa 4 (72 ms) com passo de 10 ms: intervalos de 70 ou 80 ms, média 72."""
    js = [j for j in range(1000) if ponte.agenda(j, 0.010, 72)]
    intervalos = [(b - a) * 10 for a, b in zip(js, js[1:])]
    assert set(intervalos) <= {70, 80}
    assert sum(intervalos) / len(intervalos) == pytest.approx(72.0, abs=0.1)


def test_agenda_com_passo_maior_que_o_ciclo_sai_todo_passo():
    assert all(ponte.agenda(j, 0.020, 10) for j in range(50))


# --- contador, CRC, ida e volta ------------------------------------------------------------

def test_contador_de_0_a_14_por_mensagem(db):
    p = nova(db)
    ego = Ego()
    p.preparar(ego)
    vistos = {}
    for _ in range(40):
        p.atualizar(ego)
        for fid, d in decodificar(db, p.pendentes).items():
            nome = db.get_message_by_frame_id(fid).name
            vistos.setdefault(fid, []).append(d[nome + "_Counter"])
            assert d[nome + "_CRC"] == 0
        p.enviar()
    assert vistos[0x110] == [k % 15 for k in range(40)]
    assert vistos[0x150] == [0, 1, 2, 3]            # +1 a cada transmissão do 0x150 (j = 0, 10, 20, 30)
    assert all(q.data[0] == 0 for q in p.bus.enviados)
    assert all(q.data[1] >> 4 == 0 for q in p.bus.enviados)   # bits 12-15 livres


ESTADOS = [
    {"VehicleSpeed": 0.0, "YawRate": 0.0, "LongAccel": 0.0, "LatAccel": 0.0, "RoadWheelAngle": 0.0,
     "WS_FL": 0.0, "WS_FR": 0.0, "WS_RL": 0.0, "WS_RR": 0.0, "AccelPedalPos": 0.0, "BrakePedalPos": 0.0,
     "HandBrake": 0, "Gear": 0, "Reverse": 0, "ManualGear": 0, "LightState": 0},
    {"VehicleSpeed": 81.234, "YawRate": -12.345, "LongAccel": -9.8765, "LatAccel": 3.2101,
     "RoadWheelAngle": -35.123, "WS_FL": 80.01, "WS_FR": 82.47, "WS_RL": 80.01, "WS_RR": 82.47,
     "AccelPedalPos": 37.3, "BrakePedalPos": 99.9, "HandBrake": 1, "Gear": 4, "Reverse": 0,
     "ManualGear": 1, "LightState": 0b101000},
    {"VehicleSpeed": -327.68, "YawRate": 327.67, "LongAccel": 32.767, "LatAccel": -32.768,
     "RoadWheelAngle": 327.67, "WS_FL": 204.75, "WS_FR": 0.05, "WS_RL": 204.75, "WS_RR": 0.0,
     "AccelPedalPos": 100.0, "BrakePedalPos": 0.5, "HandBrake": 0, "Gear": 15, "Reverse": 1,
     "ManualGear": 0, "LightState": 2047},
]


@pytest.mark.parametrize("estado", ESTADOS, ids=["zero", "meio", "limites"])
def test_ida_e_volta_de_cada_mensagem_pela_ponte(db, estado):
    p = nova(db)
    quadros = p.codificar(estado, list(p.mensagens))
    assert [q.arbitration_id for q in quadros] == [0x110, 0x111, 0x120, 0x121, 0x130, 0x140, 0x150]
    assert all(len(q.data) == 8 and not q.is_extended_id for q in quadros)
    for fid, d in decodificar(db, quadros).items():
        for s in p.sinais[fid]:
            assert abs(d[s.name] - estado[s.name]) <= s.scale / 2 + 1e-9, (s.name, estado[s.name], d[s.name])
    assert p.saturacoes == {}


def test_fora_da_faixa_satura_e_conta(db):
    p = nova(db)
    e = dict(ESTADOS[0], VehicleSpeed=400.0, LatAccel=-50.0, Gear=-1, WS_FL=250.0)
    d = decodificar(db, p.codificar(e, list(p.mensagens)))
    assert d[0x110]["VehicleSpeed"] == pytest.approx(327.67)
    assert d[0x121]["LatAccel"] == pytest.approx(-32.768)
    assert d[0x150]["Gear"] == 0
    assert d[0x111]["WS_FL"] == pytest.approx(204.75)
    assert p.saturacoes == {"VehicleSpeed": 1, "LatAccel": 1, "Gear": 1, "WS_FL": 1}


def test_estado_do_ego_vira_quadros_iso(db):
    """Ego virado 90° no mundo, a 20 m/s, virando à esquerda e freando."""
    ego = Ego(yaw=90.0, vel=vetor(0.0, 20.0), ang=vetor(z=-5.0), acel=vetor(-1.0, -3.0),
              ctrl=controle(throttle=0.0, brake=0.4, steer=-0.25, gear=3), luzes=0b1000)
    p = nova(db)
    p.preparar(ego)
    p.atualizar(ego)
    d = decodificar(db, p.pendentes)
    assert d[0x110]["VehicleSpeed"] == pytest.approx(72.0, abs=0.005)
    assert d[0x120]["YawRate"] == pytest.approx(5.0)
    # frente = +y do mundo; direita = -x do mundo: lateral ISO = -(a·direita) = -(1) = -1
    assert d[0x121]["LongAccel"] == pytest.approx(-3.0)
    assert d[0x121]["LatAccel"] == pytest.approx(-1.0)
    assert d[0x130]["RoadWheelAngle"] == pytest.approx(17.5)
    assert d[0x140]["BrakePedalPos"] == pytest.approx(40.0) and d[0x140]["AccelPedalPos"] == 0
    assert d[0x150]["Gear"] == 3 and d[0x150]["LightState"] == 0b1000


def test_luzes_so_sao_lidas_a_cada_periodo_de_leitura(db):
    """fix/light-state: o get_light_state (RPC, picos de ~9 ms) só a cada PERIODO_LEITURA_LUZES_MS
    (1 s, PROPOSTA); o 0x150 continua saindo a cada 100 ms, repetindo o último valor lido."""
    assert config.PERIODO_LEITURA_LUZES_MS == 1000
    p = nova(db)
    ego = Ego()
    p.preparar(ego)
    for _ in range(201):
        p.atualizar(ego)
        p.enviar()
    assert ego.chamadas["get_light_state"] == 3        # j = 0, 100, 200
    assert ego.chamadas["get_velocity"] == 201
    r = p.resumo()
    assert r["getters"]["get_light_state"]["n"] == 3
    assert r["quadros"]["0x110"] == 201 and r["quadros"]["0x150"] == 21
    assert r["luzes"] == {"periodo_leitura_ms": 1000, "leituras": 3, "repeticoes": 18}


def test_luzes_repetem_o_ultimo_valor_e_mudanca_aparece_na_leitura_seguinte(db):
    p = nova(db)
    ego = Ego(luzes=0b1000)
    p.preparar(ego)
    vistos = []
    for j in range(201):
        if j == 50:
            ego.luzes = 0b0001                         # muda entre duas leituras
        p.atualizar(ego)
        d = decodificar(db, p.pendentes)
        if 0x150 in d:
            vistos.append((j, d[0x150]["LightState"]))
        p.enviar()
    assert [j for j, _ in vistos] == list(range(0, 201, 10))      # o 0x150 não perde ciclo
    assert all(v == 0b1000 for j, v in vistos if j < 100)         # repete o lido em j = 0
    assert all(v == 0b0001 for j, v in vistos if j >= 100)        # a mudança entra em j = 100


# --- envio ---------------------------------------------------------------------------------

def test_erro_de_envio_e_contado_e_nao_derruba(db):
    bus = Bus(falhar_em={0x121})
    p = nova(db, bus=bus)
    ego = Ego()
    p.preparar(ego)
    for _ in range(3):
        p.atualizar(ego)
        p.enviar()
    assert p.erros_envio == 3 and "0x121" in p.ultimo_erro
    assert p.j == 3
    assert sum(1 for q in bus.enviados if q.arbitration_id == 0x110) == 3
    assert p.resumo()["quadros"]["0x121"] == 0


def test_enviar_esvazia_os_pendentes(db):
    p = nova(db)
    ego = Ego()
    p.preparar(ego)
    p.atualizar(ego)
    p.enviar()
    p.enviar()                         # sem atualizar: nada a reenviar
    assert len(p.bus.enviados) == 7
