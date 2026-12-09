"""Pytest session configuration — installs a carla stub so tests run without a live CARLA server.

Marcador "vcan" (Etapa 5): precisa só do vcan0/vcan2 (canplayer, sem o CARLA); roda só com
"pytest -m vcan".

Marcador "carla" (Etapa 1): testes de integração que precisam do servidor do
CARLA em localhost:2000 e do vcan. Rodam só com "pytest -m carla"; nesse caso
o carla real é importado e o stub não é instalado. Sem o -m carla, esses
testes são pulados e o resto usa o stub.
"""
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def _pede_carla(config):
    expr = config.getoption("markexpr") or ""
    return re.search(r"(?<!not )\bcarla\b", expr) is not None


def _pede_vcan(config):
    expr = config.getoption("markexpr") or ""
    return re.search(r"(?<!not )\bvcan\b", expr) is not None


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "carla: precisa do servidor do CARLA (localhost:2000) e do vcan; rode com pytest -m carla")
    config.addinivalue_line(
        "markers", "vcan: precisa do vcan0/vcan2 (sem o CARLA; Etapa 5, canplayer); rode com pytest -m vcan")
    if _pede_carla(config):
        import carla  # noqa: F401  (o real: falha aqui se o pacote não existir)
    else:
        _instalar_stub()


def pytest_collection_modifyitems(config, items):
    pular_vcan = pytest.mark.skip(reason="precisa do vcan0/vcan2: rode com pytest -m vcan")
    if not _pede_vcan(config):
        for item in items:
            if item.get_closest_marker("vcan") is not None:
                item.add_marker(pular_vcan)
    if _pede_carla(config):
        return
    pular = pytest.mark.skip(reason="precisa do CARLA: rode com pytest -m carla")
    for item in items:
        if "carla" in item.keywords:
            item.add_marker(pular)


def _instalar_stub():
    """carla requires a live CARLA server; replace it with a stub for testing."""
    if "carla" in sys.modules:
        return
    _carla_stub = MagicMock(name="carla_stub")
    # VehicleLightState: callable returns the integer value; attributes are the flag constants.
    _carla_stub.VehicleLightState = MagicMock(side_effect=int)
    _carla_stub.VehicleLightState.NONE         = 0
    _carla_stub.VehicleLightState.Position     = 0x001
    _carla_stub.VehicleLightState.LowBeam      = 0x002
    _carla_stub.VehicleLightState.HighBeam     = 0x004
    _carla_stub.VehicleLightState.Brake        = 0x008
    _carla_stub.VehicleLightState.RightBlinker = 0x010
    _carla_stub.VehicleLightState.LeftBlinker  = 0x020
    _carla_stub.VehicleLightState.Reverse      = 0x040
    _carla_stub.VehicleLightState.Fog          = 0x080
    _carla_stub.VehicleLightState.Interior     = 0x100
    _carla_stub.VehicleLightState.Special1     = 0x200
    _carla_stub.VehicleLightState.Special2     = 0x400
    _carla_stub.VehicleLightState.All          = 0x7FF
    # Etapa 6: o controle do ego vai por client.apply_batch_sync; o comando guarda o id e o
    # controle para os clientes falsos repassarem ao ator (tests/ncap/lote_falso.py)
    _carla_stub.command.ApplyVehicleControl = lambda actor_id, controle: SimpleNamespace(
        tipo="ApplyVehicleControl", actor_id=actor_id, controle=controle)
    sys.modules["carla"] = _carla_stub
