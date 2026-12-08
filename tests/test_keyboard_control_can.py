"""O KeyboardControl não pode abrir um barramento CAN próprio.

gui/keyboard_control.py fazia "self._can = CAN_Network()": um terceiro barramento
no processo do cliente, nunca usado (os comandos usam o can_bus passado ao
parse_events) e nunca fechado. Na descida, o python-can avisava
"SocketcanBus was not properly shut down" no logs/carla_client.log.

Roda sem CARLA e sem vcan. KCTRL_PATH aponta para outra versão do
keyboard_control.py (o validacao/etapa-0.sh usa isso no teste negativo).
"""
import importlib.util
import os
import pathlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import can_network.network

REPO = pathlib.Path(__file__).resolve().parents[1]
KCTRL_PATH = pathlib.Path(os.environ.get("KCTRL_PATH", REPO / "gui" / "keyboard_control.py"))


class FakeCANNetwork:
    instances = 0

    def __init__(self, *args, **kwargs):
        FakeCANNetwork.instances += 1
        self.bus = MagicMock()


class FakeVehicle:
    def set_autopilot(self, enabled):
        pass

    def set_light_state(self, lights):
        pass


def test_keyboard_control_nao_abre_barramento(monkeypatch):
    FakeCANNetwork.instances = 0
    # trocado antes de carregar o módulo: um "from ... import CAN_Network" pega o falso
    monkeypatch.setattr(can_network.network, "CAN_Network", FakeCANNetwork)
    monkeypatch.setattr(sys.modules["carla"], "Vehicle", FakeVehicle, raising=False)

    spec = importlib.util.spec_from_file_location("kctrl_under_test", str(KCTRL_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    world = SimpleNamespace(player=FakeVehicle(), hud=MagicMock())
    module.KeyboardControl(world, False)

    assert FakeCANNetwork.instances == 0, (
        f"KeyboardControl criou {FakeCANNetwork.instances} CAN_Network: "
        "um barramento que nunca é usado nem fechado"
    )
