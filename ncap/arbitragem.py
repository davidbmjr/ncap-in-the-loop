"""Arbitragem entre o piloto (o "motorista") e o pedido da ECU de AEB (Etapa 6).

Funções puras, sem CARLA:
  - freio_do_pedido: AEB_DecelRequest (m/s²) -> pedal de freio, pela interpolação inversa da
    tabela (pedal, m/s²) medida no CARLA (config.FREIO_DECEL_TABELA), saturada em 1;
  - arbitrar: freio = max(piloto, ECU); acelerador cortado (0) enquanto AEB_BrakeRequest = 1.

O piloto continua calculando a cada passo (é o motorista); só a saída de acelerador dele é
ignorada com o AEB ativo.
"""
from collections import namedtuple

# pedido decodificado do 0x0A0 (None = sem ECU)
Pedido = namedtuple("Pedido", "eco freio alerta estagio decel")
Controle = namedtuple("Controle", "acelerador freio freio_ecu aeb_ativo")


def validar_tabela(tabela):
    """Pontos (pedal, m/s²) com pedal e desaceleração estritamente crescentes, começando em (0, 0)."""
    if len(tabela) < 2 or tuple(tabela[0]) != (0.0, 0.0):
        raise ValueError("a tabela do freio começa em (0, 0) e tem pelo menos 2 pontos: %r" % (tabela,))
    for (b0, d0), (b1, d1) in zip(tabela, tabela[1:]):
        if not (b1 > b0 and d1 > d0):
            raise ValueError("a tabela do freio tem que crescer no pedal e na desaceleração: %r" % (tabela,))
    if tabela[-1][0] > 1.0:
        raise ValueError("pedal acima de 1 na tabela: %r" % (tabela,))
    return tabela


def freio_do_pedido(decel, tabela):
    """Pedal que dá a desaceleração pedida; >= a do último ponto -> 1 (saturado)."""
    if decel <= 0.0:
        return 0.0
    if decel >= tabela[-1][1]:
        return 1.0
    for (b0, d0), (b1, d1) in zip(tabela, tabela[1:]):
        if decel <= d1:
            return b0 + (b1 - b0) * (decel - d0) / (d1 - d0)
    return 1.0      # inalcançável com a tabela validada


def arbitrar(piloto, pedido, tabela):
    """piloto: (acelerador, freio) do PI; pedido: Pedido do 0x0A0 ou None (sem ECU)."""
    acel, freio = piloto
    if pedido is None or not pedido.freio:
        return Controle(acel, freio, 0.0, False)
    freio_ecu = freio_do_pedido(pedido.decel, tabela)
    return Controle(0.0, max(freio, freio_ecu), freio_ecu, True)
