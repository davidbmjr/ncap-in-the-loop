"""Escolha do ponto de spawn com a estrada mais reta à frente (cenário "andando")."""
import math


def diferenca_angulo(a, b):
    """Diferença entre dois ângulos em graus, em [-180, 180)."""
    return (a - b + 180.0) % 360.0 - 180.0


def desvio_max(waypoint, distancia_m, passo_m):
    """Maior desvio de guinada (graus) ao seguir a faixa por distancia_m; inf se a via acaba."""
    yaw0 = waypoint.transform.rotation.yaw
    atual, percorrido, maior = waypoint, 0.0, 0.0
    while percorrido < distancia_m:
        seguintes = atual.next(passo_m)
        if not seguintes:
            return math.inf
        atual = seguintes[0]
        percorrido += passo_m
        maior = max(maior, abs(diferenca_angulo(atual.transform.rotation.yaw, yaw0)))
    return maior


def escolher_ponto_reto(pontos, waypoint_de, distancia_m, passo_m):
    """Índice do ponto com o menor desvio; no empate, o menor índice."""
    if not pontos:
        raise ValueError("o mapa não tem pontos de spawn")
    desvios = [desvio_max(waypoint_de(p), distancia_m, passo_m) for p in pontos]
    return min(range(len(pontos)), key=lambda i: (desvios[i], i)), desvios
