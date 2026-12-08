"""SIGTERM repetido não pode interromper a limpeza dos módulos.

Com o sudo-rs, o 2_down_environment.sh via dois processos "sudo ... python" além
do python, e o SIGTERM chegava mais de uma vez. O handler antigo
(lambda: sys.exit(0)) levantava outro SystemExit no meio do finally do cliente
(durante o world.destroy(), que é lento) e pulava o can_bus.bus.shutdown().

Roda sem CARLA, sem vcan e sem tela. CCM_PATH e VCM_PATH apontam para outras
versões dos módulos (o validacao/etapa-0.sh usa isso nos testes negativos).
"""
import argparse
import importlib.util
import os
import pathlib
import signal
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
CCM_PATH = pathlib.Path(os.environ.get("CCM_PATH", REPO / "CARLA_client_module.py"))
VCM_PATH = pathlib.Path(os.environ.get("VCM_PATH", REPO / "vehicle_controls_module.py"))


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def restaura_sigterm():
    original = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, original)


@pytest.fixture(autouse=True)
def sem_tela(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")


@pytest.mark.parametrize(
    "path, laco",
    [(CCM_PATH, "game_loop"), (VCM_PATH, "keyboard_parser_loop")],
    ids=["CARLA_client_module", "vehicle_controls_module"],
)
def test_segundo_sigterm_nao_levanta_excecao(path, laco, monkeypatch, restaura_sigterm):
    module = _load(path, f"sigterm_{laco}")
    monkeypatch.setattr(module, laco, lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", [str(path)])
    module.main()  # instala o handler de SIGTERM real do módulo

    handler = signal.getsignal(signal.SIGTERM)
    assert callable(handler), "main() deveria instalar um handler de SIGTERM"

    # 1º SIGTERM: o módulo sai (SystemExit), como antes
    with pytest.raises(SystemExit):
        signal.raise_signal(signal.SIGTERM)

    # 2º SIGTERM (o outro sudo repassando o mesmo sinal): não pode interromper a limpeza
    try:
        signal.raise_signal(signal.SIGTERM)
    except SystemExit:
        pytest.fail("o 2º SIGTERM levantou SystemExit: interromperia a limpeza no finally")


class FakeBus:
    def __init__(self):
        self.shutdown_calls = 0

    def shutdown(self):
        self.shutdown_calls += 1


class FakeCANNetwork:
    instances = []

    def __init__(self, *args, **kwargs):
        self.bus = FakeBus()
        FakeCANNetwork.instances.append(self)


class FakeDisplayQueFalha:
    def __init__(self, *args, **kwargs):
        pass

    def stop(self):
        raise RuntimeError("falha simulada no can_display.stop()")


class FakeTkRoot:
    def winfo_screenwidth(self):
        return 800

    def winfo_screenheight(self):
        return 600

    def destroy(self):
        pass


def test_limpeza_do_cliente_fecha_o_barramento_mesmo_com_falha(monkeypatch):
    module = _load(CCM_PATH, "cleanup_ccm")
    FakeCANNetwork.instances = []
    monkeypatch.setattr(module, "CAN_Network", FakeCANNetwork)
    monkeypatch.setattr(module, "CANTrafficDisplay", FakeDisplayQueFalha)
    if hasattr(module, "tk"):  # versões antigas mediam a tela com o tk
        monkeypatch.setattr(module.tk, "Tk", FakeTkRoot)

    def client_sem_servidor(*args, **kwargs):
        raise RuntimeError("sem servidor do CARLA")

    monkeypatch.setattr(module.carla, "Client", client_sem_servidor)
    args = argparse.Namespace(host="127.0.0.1", port=2000, map=None, sync=False,
                              autopilot=False, vcan="vcan_teste")

    with pytest.raises(RuntimeError, match="sem servidor"):
        module.game_loop(args)

    assert len(FakeCANNetwork.instances) == 1
    assert FakeCANNetwork.instances[0].bus.shutdown_calls == 1, (
        "uma falha no can_display.stop() não pode pular o can_bus.bus.shutdown()"
    )
