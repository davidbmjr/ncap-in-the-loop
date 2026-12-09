"""ncap/dbc/dut.dbc (Etapa 5): saídas da ECU de AEB, com as convenções do veiculo.dbc."""
import os
import pathlib

import cantools
import pytest

from ncap import config

REPO = pathlib.Path(__file__).resolve().parents[2]
DBC = pathlib.Path(os.environ.get("DUT_DBC_PATH", REPO / config.DBC_DUT))


@pytest.fixture(scope="module")
def db():
    return cantools.database.load_file(str(DBC), strict=True)


def test_mensagens_ids_ciclos_e_layout(db):
    m = {x.frame_id: x for x in db.messages}
    assert set(m) == {0x0A0, 0x0A1}
    assert m[0x0A0].name == "AEB_Request" and m[0x0A1].name == "AEB_Status"
    assert m[0x0A0].cycle_time == 10, "um 0x0A0 por 0x110 (10 ms)"
    assert m[0x0A1].cycle_time == 100
    for x in db.messages:
        assert x.length == 8
        assert x.senders == ["DUT"]
        for s in x.signals:
            assert s.byte_order == "little_endian", "Intel, como o veiculo.dbc"
            assert s.receivers == ["VEICULO"]


def test_crc_e_contador_nos_bytes_reservados(db):
    for x in db.messages:
        crc = x.get_signal_by_name(x.name + "_CRC")
        cont = x.get_signal_by_name(x.name + "_Counter")
        assert (crc.start, crc.length, crc.is_signed) == (0, 8, False)
        assert (cont.start, cont.length, cont.minimum, cont.maximum) == (8, 4, 0, config.CONTADOR_MAX)


def test_eco_tem_a_faixa_do_contador_do_0x110(db):
    eco = db.get_message_by_frame_id(0x0A0).get_signal_by_name("AEB_Echo")
    assert (eco.start, eco.length, eco.minimum, eco.maximum) == (12, 4, 0, config.CONTADOR_MAX)


VALORES = {
    0x0A0: [
        {"AEB_Echo": 0, "AEB_BrakeRequest": 0, "AEB_WarningRequest": 0, "AEB_Stage": 0, "AEB_DecelRequest": 0.0},
        {"AEB_Echo": 14, "AEB_BrakeRequest": 1, "AEB_WarningRequest": 1, "AEB_Stage": 4, "AEB_DecelRequest": 20.0},
        {"AEB_Echo": 7, "AEB_BrakeRequest": 1, "AEB_WarningRequest": 1, "AEB_Stage": 3, "AEB_DecelRequest": 9.8},
        {"AEB_Echo": 3, "AEB_BrakeRequest": 1, "AEB_WarningRequest": 1, "AEB_Stage": 2, "AEB_DecelRequest": 4.0},
    ],
    0x0A1: [
        {"AEB_State": 0, "AEB_TargetID": 255, "AEB_TTC": 65.535, "AEB_TargetDist": 0.0, "AEB_FlagTargetHeld": 0,
         "AEB_FlagAccelDiscarded": 0, "AEB_FlagMeasJump": 0, "AEB_FlagListIncomplete": 0, "AEB_EgoAccelFilt": -12.8},
        {"AEB_State": 2, "AEB_TargetID": 0, "AEB_TTC": 1.234, "AEB_TargetDist": 409.5, "AEB_FlagTargetHeld": 1,
         "AEB_FlagAccelDiscarded": 1, "AEB_FlagMeasJump": 1, "AEB_FlagListIncomplete": 1, "AEB_EgoAccelFilt": 12.7},
        {"AEB_State": 1, "AEB_TargetID": 17, "AEB_TTC": 0.0, "AEB_TargetDist": 27.9, "AEB_FlagTargetHeld": 0,
         "AEB_FlagAccelDiscarded": 1, "AEB_FlagMeasJump": 0, "AEB_FlagListIncomplete": 0, "AEB_EgoAccelFilt": -3.3},
    ],
}


@pytest.mark.parametrize("fid,i", [(f, i) for f, vs in VALORES.items() for i in range(len(vs))])
def test_ida_e_volta(db, fid, i):
    m = db.get_message_by_frame_id(fid)
    valores = dict(VALORES[fid][i])
    valores[m.name + "_CRC"] = 0
    valores[m.name + "_Counter"] = i % (config.CONTADOR_MAX + 1)
    dados = m.encode(valores)
    assert dados[0] == 0, "CRC reservado = 0 até a etapa E2E"
    d = m.decode(dados, decode_choices=False)
    for s in m.signals:
        assert abs(d[s.name] - valores[s.name]) <= s.scale / 2 + 1e-9, s.name
