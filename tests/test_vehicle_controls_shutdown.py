"""keyboard_parser_loop deve fechar o barramento CAN em qualquer saída.

Sem o shutdown, o python-can avisa "SocketcanBus was not properly shut down"
quando o módulo é encerrado (ESC, SIGTERM do 2_down_environment.sh ou erro).

Roda sem CARLA, sem vcan e sem tela: o carla é o stub do conftest, o pygame usa
o driver de vídeo "dummy", e o tk e o CAN_Network são substituídos por falsos.

A variável VCM_PATH aponta para outro vehicle_controls_module.py; o
validacao/etapa-0.sh a usa no teste negativo, contra a versão antiga.
"""
import importlib.util
import os
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
VCM_PATH = pathlib.Path(os.environ.get("VCM_PATH", REPO / "vehicle_controls_module.py"))


class FakeBus:
    def __init__(self):
        self.shutdown_calls = 0

    def shutdown(self):
        self.shutdown_calls += 1


class FakeCANNetwork:
    instances = []

    def __init__(self, dbc_path=None, channel=None):
        self.bus = FakeBus()
        self.cycle_times = {}
        FakeCANNetwork.instances.append(self)


class FakeTkRoot:
    def winfo_screenwidth(self):
        return 800

    def winfo_screenheight(self):
        return 600

    def destroy(self):
        pass


@pytest.fixture
def vcm(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    spec = importlib.util.spec_from_file_location("vcm_under_test", str(VCM_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    FakeCANNetwork.instances = []
    monkeypatch.setattr(module.can_network, "CAN_Network", FakeCANNetwork)
    if hasattr(module, "tk"):  # versões antigas mediam a tela com o tk
        monkeypatch.setattr(module.tk, "Tk", FakeTkRoot)
    return module


def _sigterm(*_args):
    # O handler de SIGTERM do módulo faz sys.exit(0), que vira SystemExit no laço.
    raise SystemExit(0)


def _erro(*_args):
    raise RuntimeError("falha simulada no laço")


@pytest.mark.parametrize(
    "parse_events, excecao",
    [
        (lambda *_args: True, SystemExit),  # ESC: saída normal, termina com sys.exit(0)
        (_sigterm, SystemExit),              # SIGTERM vindo do 2_down_environment.sh
        (_erro, RuntimeError),               # erro qualquer dentro do laço
    ],
    ids=["esc", "sigterm", "excecao"],
)
def test_barramento_fechado_uma_vez(vcm, monkeypatch, parse_events, excecao):
    monkeypatch.setattr(vcm.KeyboardSenderControl, "parse_events", parse_events)

    with pytest.raises(excecao):
        vcm.keyboard_parser_loop(dbc_path="data/carla.dbc", vcan_channel="vcan_teste")

    assert len(FakeCANNetwork.instances) == 1, "o laço deveria criar exatamente um CAN_Network"
    assert FakeCANNetwork.instances[0].bus.shutdown_calls == 1, (
        "can_net.bus.shutdown() deveria ser chamado exatamente 1 vez"
    )
