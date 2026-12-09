"""ncap/dut/conferir_laco.py (Etapa 6) com uma captura sintética no formato do `candump -ta any`.

A captura sai de um CCRs num mundo falso com o radar, a ponte e uma ECU falsa que pede freio a
partir de um passo: cada quadro enviado (e cada 0x0A0 gerado) vira uma linha, na ordem real
do laço. Negativos: a ordem antiga (radar depois do 0x110), um 0x0A0 a mais e o freio que só
aparece no 0x140 um passo depois. Precisa do radar.dbc (fora do git): sem ele, pula.
CONFERIR_LACO_PATH aponta para mutantes (validacao/etapa-6.sh).
"""
import copy
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from ncap import radar as radar_mod
from ncap.dut import latencia

cl = carregar("dut.conferir_laco", "CONFERIR_LACO_PATH")

pytestmark = pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())

from test_ncap_ccrs import Carro, Cliente, transform_falso  # noqa: E402,F401
from test_ncap_malha import EcuFalsa, freio_a_partir_de, modulos_do_run, m_pedido, m_vel  # noqa: E402,F401
from test_ncap_radar import MundoRadar, radar_do_run  # noqa: E402,F401
from test_ncap_run import run  # noqa: E402

PEDIDO = 600


class CarroQueObedece(Carro):
    def get_control(self):
        c = self.controles[-1] if self.controles else SimpleNamespace(throttle=0.0, brake=0.0)
        return SimpleNamespace(throttle=c.throttle, steer=0.0, brake=c.brake, hand_brake=False, reverse=False,
                               manual_gear_shift=False, gear=1)


class MundoCaptura(MundoRadar):
    def try_spawn_actor(self, bp, tr):
        c = super().try_spawn_actor(bp, tr)
        if len(self.carros) == 1:
            o = CarroQueObedece(self, c.id, c.tr, c.perfil)
            self.carros[0] = o
            return o
        return c


class Captura:
    def __init__(self):
        self.linhas, self.t = [], 1000.0

    def gravar(self, canal, msg):
        self.t += 0.00001
        self.linhas.append(" (%.6f)  %s  %03X   [%d]  %s" % (self.t, canal, msg.arbitration_id, len(msg.data),
                                                            " ".join("%02X" % b for b in msg.data)))


class BusGravado:
    def __init__(self, cap, canal):
        self.cap, self.canal, self.enviados = cap, canal, []

    def send(self, msg):
        self.enviados.append((None, msg))
        self.cap.gravar(self.canal, msg)


class EcuGravada(EcuFalsa):
    def __init__(self, cap, *a, **k):
        super().__init__(*a, **k)
        self.cap = cap

    def _quadro(self, *a):
        q = super()._quadro(*a)
        self.cap.gravar("vcan0", q)
        return q


@pytest.fixture
def rodada(m_pedido, m_vel):
    """Os fixtures autouse importados (transform_falso, modulos_do_run, radar_do_run) valem aqui."""
    cap = Captura()
    veiculo, radar = BusGravado(cap, "vcan0"), BusGravado(cap, "vcan2")
    ecu = EcuGravada(cap, m_pedido, m_vel, freio_a_partir_de(PEDIDO, decel=4.0))
    ecu.veiculo = veiculo
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50", "--ecu", "externa"])
    r = run.executar(Cliente(MundoCaptura()), op, log=lambda *a: None, bus=veiculo, bus_radar=radar, bus_ecu=ecu)
    return cap.linhas, r


def analisar(linhas, r):
    return cl.analisar(latencia.ler(linhas), r)


def test_captura_do_laco_passa_em_tudo(rodada):
    linhas, r = rodada
    a = analisar(linhas, r)
    itens = cl.conferir(a)
    assert all(itens.values()), cl.texto(a, itens)
    assert a["ordem"]["comparadas"] > 50 and a["ordem"]["depois_do_0x110"] == 0
    assert a["freio_pelo_can"]["j_pedido"] == PEDIDO and a["freio_pelo_can"]["atraso_passos"] == 0
    assert a["freio_pelo_run"] == {"primeiro_pedido_passo": PEDIDO, "atraso_passos": 0}
    assert a["quadros_0x0a0"] == a["quadros_0x110"] == r["ponte"]["quadros"]["0x110"]


def _passos(linhas):
    """Quebra a captura em passos: cada passo termina no 0x0A0."""
    passos, atual = [], []
    for l in linhas:
        atual.append(l)
        if " 0A0 " in l:
            passos.append(atual)
            atual = []
    return passos, atual


def _retimbrar(linhas):
    out, t = [], 2000.0
    for l in linhas:
        t += 0.00001
        out.append(" (%.6f)" % t + l.split(")", 1)[1])
    return out


def test_negativo_ordem_antiga_radar_depois_do_0x110(rodada):
    linhas, r = rodada
    passos, resto = _passos(linhas)
    trocadas = []
    for p in passos:
        do_radar = [l for l in p if "vcan2" in l]
        outros = [l for l in p if "vcan2" not in l]
        trocadas += outros[:-1] + do_radar + outros[-1:]      # o 0x110 antes do radar, como antes da Etapa 6
    a = analisar(_retimbrar(trocadas + resto), r)
    assert a["ordem"]["depois_do_0x110"] > 50
    assert not cl.conferir(a)["nenhuma lista do radar depois do 0x110 do mesmo passo"]


def test_negativo_0x0a0_a_mais(rodada):
    linhas, r = rodada
    k = next(i for i, l in enumerate(linhas) if " 0A0 " in l)
    a = analisar(_retimbrar(linhas[:k + 1] + [linhas[k]] + linhas[k + 1:]), r)
    assert a["quadros_0x0a0"] == a["quadros_0x110"] + 1
    assert not cl.conferir(a)["um 0x0A0 por 0x110 (sem resposta 0, eco errado 0, nenhum a mais)"]


def test_negativo_freio_um_passo_depois_no_0x140(rodada, m_vel):
    """O 0x140 da transmissão j + 1 ainda sem o freio (aplicado depois do tick): atraso 1 pelo CAN."""
    from ncap.ponte import carregar_dbc
    m = carregar_dbc().get_message_by_frame_id(0x140)
    linhas, r = rodada
    alteradas, k = [], 0
    for l in linhas:
        if " 140 " in l:
            if k == PEDIDO + 1:
                d = m.decode(bytes.fromhex(l.split("]")[1].replace(" ", "")))
                d["BrakePedalPos"] = 0.0
                dados = m.encode(d)
                l = l.split("]")[0] + "]  " + " ".join("%02X" % b for b in dados)
            k += 1
        alteradas.append(l)
    a = analisar(alteradas, copy.deepcopy(r))
    assert a["freio_pelo_can"]["atraso_passos"] == 1
    itens = cl.conferir(a)
    assert itens["freio aplicado no máximo 1 passo depois do pedido (pelo 0x140)"]     # 1 ainda vale
    # com 2 passos, reprova
    a["freio_pelo_run"]["atraso_passos"] = 2
    assert not cl.conferir(a)["freio aplicado no máximo 1 passo depois do pedido (pelo run.py)"]


def test_main_grava_o_resultado(rodada, tmp_path):
    import json
    linhas, r = rodada
    (tmp_path / "cap.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    (tmp_path / "r.json").write_text(json.dumps(r), encoding="utf-8")
    assert cl.main([str(tmp_path / "cap.txt"), str(tmp_path / "r.json"), "--saida", str(tmp_path / "a.json")]) == 0
    assert json.loads((tmp_path / "a.json").read_text())["ok"] is True
    assert cl.main([str(tmp_path / "nada.txt"), str(tmp_path / "r.json")]) == 2
