"""Piloto do ego: por enquanto, só o limite de velocidade do cenário "andando" (Etapa 2).

Controle mínimo e provisório: proporcional no acelerador, sem freio e sem integral
(fica um pouco abaixo do alvo). A Etapa 3 SUBSTITUI este módulo pelo piloto PI de
velocidade do ROADMAP; não criar outro controlador em paralelo.
"""


def acelerador(v_kmh, alvo_kmh, maximo, kp):
    """Acelerador em [0, maximo]: kp x (alvo - v), saturado. alvo <= 0: sem limite (maximo)."""
    if alvo_kmh <= 0:
        return maximo
    return min(maximo, max(0.0, kp * (alvo_kmh - v_kmh)))
