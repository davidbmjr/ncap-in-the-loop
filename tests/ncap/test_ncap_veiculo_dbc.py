"""Layout do ncap/dbc/veiculo.dbc (Etapa 2), sem CARLA nem vcan.

VEICULO_DBC_PATH aponta para outra versão do DBC (negativos do validacao/etapa-2.sh).
"""
import os
import pathlib

import cantools
import pytest

from ncap import config

REPO = pathlib.Path(__file__).resolve().parents[2]
DBC = pathlib.Path(os.environ.get("VEICULO_DBC_PATH", REPO / config.DBC_VEICULO))

# CLAUDE.md, "IDs novos no vcan0": ID -> (nome, ciclo em ms)
ESPERADO = {
    0x110: ("VehicleSpeed", 10),
    0x111: ("WheelSpeeds", 10),
    0x120: ("YawRate", 10),
    0x121: ("Accel", 10),
    0x130: ("Steering", 10),
    0x140: ("Pedals", 10),
    0x150: ("BodyStatus", 100),
}

# sinal -> (início, largura, com sinal, fator, mínimo, máximo): o layout do plano
LAYOUT = {
    "VehicleSpeed": (16, 16, True, 0.01, -327.68, 327.67),
    "WS_FL": (16, 12, False, 0.05, 0, 204.75),
    "WS_FR": (28, 12, False, 0.05, 0, 204.75),
    "WS_RL": (40, 12, False, 0.05, 0, 204.75),
    "WS_RR": (52, 12, False, 0.05, 0, 204.75),
    "YawRate": (16, 16, True, 0.01, -327.68, 327.67),
    "LongAccel": (16, 16, True, 0.001, -32.768, 32.767),
    "LatAccel": (32, 16, True, 0.001, -32.768, 32.767),
    "RoadWheelAngle": (16, 16, True, 0.01, -327.68, 327.67),
    "AccelPedalPos": (16, 8, False, 0.5, 0, 100),
    "BrakePedalPos": (24, 8, False, 0.5, 0, 100),
    "HandBrake": (32, 1, False, 1, 0, 1),
    "Gear": (16, 4, False, 1, 0, 15),
    "Reverse": (20, 1, False, 1, 0, 1),
    "ManualGear": (21, 1, False, 1, 0, 1),
    "LightState": (24, 16, False, 1, 0, 2047),
}


@pytest.fixture(scope="module")
def db():
    return cantools.database.load_file(str(DBC), strict=True)   # strict: sem sobreposição


def test_os_sete_ids_com_nome_ciclo_e_dlc_8(db):
    vistos = {m.frame_id: (m.name, m.cycle_time) for m in db.messages}
    assert vistos == ESPERADO
    for m in db.messages:
        assert m.length == 8 and not m.is_extended_frame
        assert m.senders == ["VEICULO"]


def test_crc_no_byte_0_e_contador_de_0_a_14_nos_bits_8_a_11(db):
    for m in db.messages:
        crc = m.get_signal_by_name(m.name + "_CRC")
        cont = m.get_signal_by_name(m.name + "_Counter")
        assert (crc.start, crc.length, crc.is_signed) == (0, 8, False)
        assert (cont.start, cont.length, cont.is_signed) == (8, 4, False)
        assert (cont.minimum, cont.maximum) == (0, config.CONTADOR_MAX) == (0, 14)
        assert crc.byte_order == cont.byte_order == "little_endian"


def test_layout_dos_sinais(db):
    vistos = {}
    for m in db.messages:
        for s in m.signals:
            if s.name.endswith(("_CRC", "_Counter")):
                continue
            assert s.byte_order == "little_endian", s.name
            assert s.offset == 0, s.name
            vistos[s.name] = (s.start, s.length, s.is_signed, s.scale, s.minimum, s.maximum)
    assert vistos == LAYOUT


def test_faixa_cabe_nos_bits(db):
    """A faixa declarada é representável: o máximo e o mínimo codificam sem estouro."""
    for m in db.messages:
        for s in m.signals:
            bruto_max = round((s.maximum - s.offset) / s.scale)
            bruto_min = round((s.minimum - s.offset) / s.scale)
            if s.is_signed:
                assert -(2 ** (s.length - 1)) <= bruto_min and bruto_max <= 2 ** (s.length - 1) - 1, s.name
            else:
                assert 0 <= bruto_min and bruto_max <= 2 ** s.length - 1, s.name


@pytest.mark.parametrize("frame_id", sorted(ESPERADO))
def test_ida_e_volta_direto_no_cantools(db, frame_id):
    """Limites, zero e meio da faixa: decodificado = original dentro de meio LSB."""
    m = db.get_message_by_frame_id(frame_id)
    for ponto in (0.0, 0.5, 1.0, 0.123):
        valores = {}
        for s in m.signals:
            v = s.minimum + (s.maximum - s.minimum) * ponto
            if s.scale == 1:
                v = round(v)
            valores[s.name] = v
        if all(s.minimum <= 0 <= s.maximum for s in m.signals) and ponto == 0.123:
            valores = {s.name: 0 for s in m.signals}
        dados = m.encode(valores)
        de_volta = m.decode(dados)
        for nome, v in valores.items():
            s = m.get_signal_by_name(nome)
            assert abs(de_volta[nome] - v) <= s.scale / 2 + 1e-9, (m.name, nome, v, de_volta[nome])
