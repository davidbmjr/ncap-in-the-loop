"""Teclas de visualização do cliente CARLA, sem CARLA e sem tela.

- F1/F2/F3 percorrem 100% -> 75% -> 50% -> oculto -> 100% (informações, tráfego
  CAN, miniatura da câmera) e o estado aparece como notificação no HUD.
- F4 chama camera_manager.proximo_fov() (o ciclo do FOV é testado em
  tests/fork_ajustes/test_camera_fov.py).
- A notificação não pode ser apagada no quadro seguinte: o código original
  enviava "Automatic Transmission"/"Position lights" a cada quadro.

Usa o KeyboardControl e o HUD reais com o driver de vídeo "dummy"; o mundo, o
veículo e o barramento são falsos. KCTRL_PATH aponta para outra versão do
gui/keyboard_control.py (o validacao/visualizacao.sh usa isso nos negativos).
"""
import importlib.util
import os
import pathlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
KCTRL_PATH = pathlib.Path(os.environ.get("KCTRL_PATH", REPO / "gui" / "keyboard_control.py"))


class FakeVehicle:
    def __init__(self):
        self.controles = []

    def set_autopilot(self, enabled):
        pass

    def set_light_state(self, lights):
        pass

    def apply_control(self, control):
        self.controles.append(control)


class FakeVehicleControl:
    def __init__(self):
        self.manual_gear_shift = False
        self.gear = 1
        self.reverse = False


class FakeWalker:
    pass


class FakeWalkerControl:
    pass


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    carla = sys.modules["carla"]
    monkeypatch.setattr(carla, "Vehicle", FakeVehicle, raising=False)
    monkeypatch.setattr(carla, "VehicleControl", FakeVehicleControl, raising=False)
    monkeypatch.setattr(carla, "Walker", FakeWalker, raising=False)
    monkeypatch.setattr(carla, "WalkerControl", FakeWalkerControl, raising=False)

    import pygame
    pygame.init()
    pygame.display.set_mode((320, 200))
    from gui.hud import HUD

    hud = HUD(320, 200)
    notificacoes = []
    original = hud.notification

    def gravar(text, seconds=2.0):
        notificacoes.append(text)
        original(text, seconds=seconds)

    hud.notification = gravar

    spec = importlib.util.spec_from_file_location("kctrl_teclas", str(KCTRL_PATH))
    kctrl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kctrl)

    world = SimpleNamespace(player=FakeVehicle(), hud=hud, camera_manager=MagicMock())
    controle = kctrl.KeyboardControl(world, False)
    can = SimpleNamespace(door_change_state=False, current_lights=0, recv_msg=lambda: None)
    clock = pygame.time.Clock()

    def quadro(*teclas):
        for tecla in teclas:
            pygame.event.post(pygame.event.Event(pygame.KEYUP, key=tecla, mod=0))
        controle.parse_events(None, world, clock, False, can)

    quadro()  # 1º quadro: notificações iniciais (câmbio, luzes)
    yield SimpleNamespace(hud=hud, quadro=quadro, notificacoes=notificacoes, pygame=pygame, world=world)
    pygame.quit()


@pytest.mark.parametrize(
    "tecla, painel, nome",
    [("K_F1", "painel_info", "Informações"),
     ("K_F2", "painel_can", "Tráfego CAN"),
     ("K_F3", "painel_camera", "Câmera AVTP (miniatura)")],
)
def test_tecla_percorre_os_estados_e_notifica(ambiente, tecla, painel, nome):
    p = getattr(ambiente.hud, painel)
    esperado = ["75%", "50%", "oculto", "100%"]
    for rotulo in esperado:
        ambiente.quadro(getattr(ambiente.pygame, tecla))
        assert p.rotulo == rotulo
        assert ambiente.notificacoes[-1] == f"{nome}: {rotulo}"


def test_f4_troca_o_fov_da_camera(ambiente, monkeypatch):
    chamadas = []
    monkeypatch.setattr(ambiente.world.camera_manager, "proximo_fov",
                        lambda: chamadas.append("F4"), raising=False)
    ambiente.quadro(ambiente.pygame.K_F4)
    assert chamadas == ["F4"], "F4 não chamou camera_manager.proximo_fov()"


def test_notificacao_nao_e_apagada_no_quadro_seguinte(ambiente):
    ambiente.quadro(ambiente.pygame.K_F2)
    assert ambiente.notificacoes[-1] == "Tráfego CAN: 75%"
    for _ in range(3):
        ambiente.quadro()  # quadros sem tecla
    assert ambiente.notificacoes[-1] == "Tráfego CAN: 75%", (
        "uma notificação repetida a cada quadro apagou a do F2"
    )
