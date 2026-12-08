"""Tamanho das janelas e ciclos de F1/F2/F3/F4, sem CARLA nem tela.

LAYOUT_PATH aponta para outra versão de gui/layout.py (o
validacao/visualizacao.sh usa cópias com mutação nos testes negativos).
"""
import importlib.util
import os
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
LAYOUT_PATH = pathlib.Path(os.environ.get("LAYOUT_PATH", REPO / "gui" / "layout.py"))

_spec = importlib.util.spec_from_file_location("layout_under_test", str(LAYOUT_PATH))
layout = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(layout)

UM_MONITOR = [(1920, 1200)]
DOIS_MONITORES = [(1920, 1200), (1920, 1080)]  # eDP-1 (principal) + HDMI-1


# --- tamanho das janelas --------------------------------------------------------

def test_um_monitor_escala_padrao_do_carla():
    assert layout.tamanho_janela(UM_MONITOR, 0.85) == (1632, 1020)


def test_dois_monitores_usa_so_o_principal():
    # a fórmula antiga (área total / 2) dava 1920x600
    w, h = layout.tamanho_janela(DOIS_MONITORES, 0.85)
    assert (w, h) == (1632, 1020)
    assert w <= 1920, "a janela não pode ser mais larga que o monitor principal"


def test_janela_mantem_a_proporcao_do_monitor():
    for escala in (0.35, 0.5, 0.85, 1.0):
        w, h = layout.tamanho_janela(DOIS_MONITORES, escala)
        assert w / h == pytest.approx(1920 / 1200, rel=0.01)


def test_janela_de_controles_escala_padrao():
    assert layout.tamanho_janela(DOIS_MONITORES, 0.35) == (672, 420)


def test_monitor_escolhido():
    assert layout.tamanho_janela(DOIS_MONITORES, 0.5, monitor=1) == (960, 540)
    assert layout.tamanho_janela(DOIS_MONITORES, 0.5, monitor=7) == (960, 600)  # inexistente -> principal


def test_escala_env():
    assert layout.escala_env("X", 0.85, environ={}) == 0.85
    assert layout.escala_env("X", 0.85, environ={"X": "0.6"}) == 0.6
    assert layout.escala_env("X", 0.85, environ={"X": "0,6"}) == 0.6
    for invalido in ("0", "-1", "1.5", "abc"):
        assert layout.escala_env("X", 0.85, environ={"X": invalido}) == 0.85


def test_monitor_env():
    assert layout.monitor_env("D", 2, environ={}) == 0
    assert layout.monitor_env("D", 2, environ={"D": "1"}) == 1
    for invalido in ("2", "-1", "x"):
        assert layout.monitor_env("D", 2, environ={"D": invalido}) == 0


# --- ciclos -------------------------------------------------------------------

def test_ciclo_painel_completo():
    p = layout.CicloPainel("Tráfego CAN")
    vistos = [(p.escala, p.visivel, p.rotulo)]
    for _ in range(4):
        p.avancar()
        vistos.append((p.escala, p.visivel, p.rotulo))
    assert vistos == [
        (1.0, True, "100%"),
        (0.75, True, "75%"),
        (0.5, True, "50%"),
        (0.0, False, "oculto"),
        (1.0, True, "100%"),  # volta ao início
    ]


def test_ciclo_painel_notificacao():
    p = layout.CicloPainel("Informações")
    p.avancar()
    assert p.notificacao() == "Informações: 75%"
    p.avancar()
    p.avancar()
    assert p.notificacao() == "Informações: oculto"


def test_ciclo_fov():
    c = layout.CicloFOV()
    vistos = [c.fov] + [c.avancar() for _ in range(3)]
    assert vistos == [90, 110, 130, 90]
    assert c.notificacao() == "FOV da câmera: 90°"
