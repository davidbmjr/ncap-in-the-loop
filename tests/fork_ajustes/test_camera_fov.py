"""F4: FOV da câmera principal 90 -> 110 -> 130 -> 90, sem CARLA.

Usa o CameraManager real com o stub do carla (conftest) e um veículo/mundo
falsos que gravam o FOV do blueprint no momento em que o sensor é criado.
CAMMGR_PATH aponta para outra versão de gui/camera_manager.py (o
validacao/visualizacao.sh usa isso nos negativos).
"""
import importlib.util
import os
import pathlib
from types import SimpleNamespace

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
CAMMGR_PATH = pathlib.Path(os.environ.get("CAMMGR_PATH", REPO / "gui" / "camera_manager.py"))


class FakeBlueprint:
    def __init__(self, nome):
        self.nome = nome
        self.atributos = {}
        if nome.startswith("sensor.camera"):
            self.atributos.update(fov="90", gamma="2.2")

    def has_attribute(self, nome):
        return nome in self.atributos

    def set_attribute(self, nome, valor):
        self.atributos[nome] = valor


class FakeSensor:
    def __init__(self, fov, transform):
        self.fov = fov
        self.transform = transform
        self.destruido = False

    def listen(self, callback):
        pass

    def destroy(self):
        self.destruido = True


class FakeWorld:
    def __init__(self):
        self.criados = []

    def get_blueprint_library(self):
        return SimpleNamespace(find=FakeBlueprint)

    def spawn_actor(self, bp, transform, attach_to=None, attachment_type=None):
        sensor = FakeSensor(bp.atributos.get("fov"), transform)
        self.criados.append(sensor)
        return sensor


@pytest.fixture
def camera():
    spec = importlib.util.spec_from_file_location("cammgr_fov", str(CAMMGR_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    world = FakeWorld()
    extent = SimpleNamespace(x=2.0, y=1.0, z=0.8)
    veiculo = SimpleNamespace(type_id="vehicle.tesla.model3",
                              bounding_box=SimpleNamespace(extent=extent),
                              get_world=lambda: world)
    notificacoes = []
    hud = SimpleNamespace(dim=(320, 200), notification=lambda t, seconds=2.0: notificacoes.append(t))
    cm = mod.CameraManager(veiculo, hud, 2.2)
    cm.transform_index = 2
    cm.set_sensor(0, notify=False)
    return SimpleNamespace(cm=cm, world=world, notificacoes=notificacoes)


def test_fov_inicial_e_90(camera):
    assert camera.world.criados[-1].fov == "90"


def test_f4_percorre_o_fov_e_recria_o_sensor_na_mesma_posicao(camera):
    cm, world = camera.cm, camera.world
    posicao = cm._camera_transforms[2][0]
    for esperado in ("110", "130", "90"):
        anterior = world.criados[-1]
        cm.proximo_fov()
        novo = world.criados[-1]
        assert novo is not anterior, "o sensor não foi recriado"
        assert anterior.destruido
        assert novo.fov == esperado
        assert novo.transform is posicao, "o sensor mudou de posição"
        assert cm.transform_index == 2 and cm.index == 0
        assert camera.notificacoes[-1] == f"FOV da câmera: {esperado}°"


def test_tab_percorre_as_seis_posicoes_do_veiculo(camera):
    # perseguição, perseguição afastada e alta, capô, lateral, alta, roda
    assert len(camera.cm._camera_transforms) == 6
    for _ in range(6):
        camera.cm.toggle_camera()
    assert camera.cm.transform_index == 2


def test_fov_sobrevive_a_troca_de_posicao(camera):
    camera.cm.proximo_fov()
    camera.cm.toggle_camera()  # TAB
    assert camera.world.criados[-1].fov == "110"
