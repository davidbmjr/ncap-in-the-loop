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


def abrir_papel(bus, papel, fabrica=can.Bus):
    """Mais um socket num dos canais (Etapa 6: o 0x0A0 da ECU, com filtro próprio no kernel).
    Só o vcan (socketcan) por enquanto, como o abrir."""
    canais = config.BARRAMENTOS.get(bus)
    if canais is None:
        raise ValueError("barramento desconhecido: %r (opções: %s)" % (bus, ", ".join(opcoes())))
    if bus != "vcan":
        raise NaoImplementado("%s: socket extra ainda não implementado; ver Etapa 11 no ROADMAP" % bus)
    return fabrica(interface="socketcan", channel=canais[papel])


def fechar(barramentos):
    """Fecha todos; um shutdown que falha não impede os outros."""
    erros = []
    for papel, bus in list((barramentos or {}).items()):
        try:
            bus.shutdown()
        except Exception as erro:  # noqa: BLE001
            erros.append("%s: %s" % (papel, erro))
    return erros
