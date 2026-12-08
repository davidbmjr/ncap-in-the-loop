"""Seleção do barramento CAN: --bus vcan|valuecan.

vcan: socketcan no vcan0 (veículo) e no vcan2 (radar).
valuecan: ainda não implementado (Etapa 11: ver o branch add-physical-can-bus do
upstream antes de implementar).
"""
import can

from ncap import config


class NaoImplementado(RuntimeError):
    """Opção válida, mas ainda sem implementação."""


def opcoes():
    return tuple(config.BARRAMENTOS)


def abrir(bus, fabrica=can.Bus):
    """Abre os dois barramentos e devolve {"veiculo": Bus, "radar": Bus}."""
    if bus not in config.BARRAMENTOS:
        raise ValueError("barramento desconhecido: %r (opções: %s)" % (bus, ", ".join(opcoes())))
    if bus == "valuecan":
        raise NaoImplementado(
            "valuecan (neoVI, HSCAN/HSCAN2) ainda não implementado; ver Etapa 11 no ROADMAP")
    abertos = {}
    try:
        for papel, canal in config.BARRAMENTOS[bus].items():
            abertos[papel] = fabrica(interface="socketcan", channel=canal)
    except Exception:
        fechar(abertos)
        raise
    return abertos


def fechar(barramentos):
    """Fecha todos; um shutdown que falha não impede os outros."""
    erros = []
    for papel, bus in list((barramentos or {}).items()):
        try:
            bus.shutdown()
        except Exception as erro:  # noqa: BLE001
            erros.append("%s: %s" % (papel, erro))
    return erros
