"""Piloto PI de velocidade do ego (Etapa 3; ROADMAP: "piloto em script").

É o ÚNICO controlador de velocidade do projeto: o "andando" (limite de velocidade)
e o CCRs (velocidade de teste) usam este mesmo PI. Não criar outro em paralelo.

    e = alvo − v (km/h);  u = kp·e + ki·∫e dt
    u > 0 → acelerador (até acel_max); u < 0 → freio (até freio_max)

Anti-windup: o integrador não acumula quando a saída está saturada no sentido do
erro (integração condicional) e fica limitado a ±integral_max. Ganhos e limites:
PROPOSTA, em ncap/config.py.
"""
from ncap import config


class PilotoPI:
    def __init__(self, alvo_kmh, passo_s, kp=None, ki=None, acel_max=None, freio_max=None, integral_max=None):
        self.alvo = float(alvo_kmh)
        self.dt = float(passo_s)
        self.kp = config.PILOTO_KP if kp is None else kp
        self.ki = config.PILOTO_KI if ki is None else ki
        self.acel_max = config.PILOTO_ACEL_MAX if acel_max is None else acel_max
        self.freio_max = config.PILOTO_FREIO_MAX if freio_max is None else freio_max
        self.integral_max = config.PILOTO_INTEGRAL_MAX if integral_max is None else integral_max
        self.integral = 0.0

    def passo(self, v_kmh):
        """(acelerador, freio) para a velocidade medida v_kmh; nunca os dois ao mesmo tempo."""
        e = self.alvo - v_kmh
        candidata = self.integral + e * self.dt
        u = self.kp * e + self.ki * candidata
        saturado_alto = u > self.acel_max and e > 0
        saturado_baixo = u < -self.freio_max and e < 0
        if not (saturado_alto or saturado_baixo):
            self.integral = max(-self.integral_max, min(self.integral_max, candidata))
        u = self.kp * e + self.ki * self.integral
        if u >= 0:
            return min(u, self.acel_max), 0.0
        return 0.0, min(-u, self.freio_max)
