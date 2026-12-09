"""Cenário de frenagem (Etapa 6): mede a desaceleração do ego no CARLA para um pedal de freio fixo.

python -m ncap.run --cenario frenagem --velocidade V --freio B

Fases, todas pelo piloto (o run.py continua sendo o único cliente que avança a simulação):
  1. "acelerando": o PI (ncap/piloto.py) leva o ego a V;
  2. "segurando": FRENAGEM_SEGURAR_S na velocidade (o PI segura);
  3. "freando": acelerador 0 e freio B até o ego parar (v < FRENAGEM_PARADO_KMH).
Velocidade = a do 0x110 (projeção de get_velocity no eixo x do ego).

Resultado (avaliar):
  - MFDD (UNECE R13-H, "mean fully developed deceleration"): (vb² - ve²) / (2 (se - sb)), com
    vb = 0,8 v0 e ve = 0,1 v0 e as distâncias percorridas até esses pontos. É a que vira a
    DECEL_MAX_CARLA com o pedal 1: fica fora a subida do freio, que entra à parte;
  - a desaceleração na faixa crível (decel_faixa_m_s2): a mesma conta, de 0,8 v0 até
    FRENAGEM_FAIXA_FIM_KMH (25 km/h). É ela que vira a FREIO_DECEL_TABELA e a DECEL_MAX_CARLA:
    abaixo de ~20 km/h o CARLA freia a 20-26 m/s² (artefato), e o MFDD (até 0,1 v0) inclui
    essa cauda. None se 0,8 v0 não passar de 25 km/h;
  - a média entre 90 % e 10 % de v0 (pelo tempo; informativa, inclui parte da subida);
  - o pico (média móvel de 100 ms), a distância e o tempo de parada;
  - a subida: o tempo até a desaceleração passar de metade da MFDD (a malha da Etapa 5
    supôs 0,2 s).
"""
import math

from ncap import config, piloto

KMH_POR_M_S = 3.6


def reta_exigida_m(v_kmh, freio):
    """Aceleração (CCRS_A_ACEL) + segurar + frenagem com uma desaceleração conservadora."""
    v = v_kmh / KMH_POR_M_S
    decel_min = max(config.FRENAGEM_DECEL_ESTIMADA_MIN, config.FRENAGEM_DECEL_ESTIMADA_POR_PEDAL * freio)
    return (v * v / (2 * config.CCRS_A_ACEL) + v * config.FRENAGEM_SEGURAR_S + v * v / (2 * decel_min)
            + config.RETA_MARGEM_M)


def teto_passos(v_kmh, freio, passo_s):
    return int(math.ceil(config.FRENAGEM_TETO_S / passo_s))


class CenarioFrenagem:
    """Tem a interface do PilotoPI (passo(v) -> (acelerador, freio)) para o laço do run.py."""

    def __init__(self, v_kmh, freio, passo_s):
        self.v_alvo, self.freio, self.dt = float(v_kmh), float(freio), float(passo_s)
        self.pi = piloto.PilotoPI(self.v_alvo + config.CCRS_SETPOINT_ACIMA_KMH, passo_s)
        self.fase = "acelerando"
        self.passos_segurando = 0
        # índice da amostra de ANTES do 1º tick com o freio: o passo() roda depois do tick i e antes
        # do registrar(i), então a amostra do tick i (o estado na hora de frear) é a próxima
        self.inicio = None
        self.amostras = []            # (passo, v_kmh, (x, y, z)) depois de cada tick
        self.fim = None

    def passo(self, v_kmh):
        if self.fase == "acelerando" and v_kmh >= self.v_alvo:
            self.fase = "segurando"
        if self.fase == "segurando":
            self.passos_segurando += 1
            if self.passos_segurando * self.dt >= config.FRENAGEM_SEGURAR_S:
                self.fase = "freando"
        if self.fase == "freando":
            if self.inicio is None:
                self.inicio = len(self.amostras)
            return 0.0, self.freio
        return self.pi.passo(v_kmh)

    def registrar(self, passo, v_kmh, local):
        self.amostras.append((passo, v_kmh, (local.x, local.y, local.z)))
        if self.inicio is not None and len(self.amostras) > self.inicio + 1 and v_kmh < config.FRENAGEM_PARADO_KMH:
            self.fim = "parou"
        return self.fim is not None

    def avaliar(self, teto_atingido=False):
        r = {"velocidade_kmh": self.v_alvo, "freio": self.freio, "passo_s": self.dt,
             "fim": self.fim or ("teto" if teto_atingido else None),
             "serie_v_kmh": [round(v, 4) for _, v, _ in self.amostras]}
        if self.inicio is None or self.fim is None:
            r.update(ok=False, motivo="o ego não chegou a frear e parar (fim: %s)" % r["fim"])
            return r
        k0 = self.inicio              # o estado antes do 1º tick com o freio
        v = [a[1] / KMH_POR_M_S for a in self.amostras]
        v0 = v[k0]
        p0 = self.amostras[k0][2]
        s = [math.dist(p0, a[2]) for a in self.amostras]
        k90 = next(k for k in range(k0, len(v)) if v[k] <= 0.9 * v0)
        k80 = next(k for k in range(k0, len(v)) if v[k] <= 0.8 * v0)
        k10 = next(k for k in range(k0, len(v)) if v[k] <= 0.1 * v0)
        media = 0.8 * v0 / ((k10 - k90) * self.dt) if k10 > k90 else float("nan")
        mfdd = (v[k80] ** 2 - v[k10] ** 2) / (2 * (s[k10] - s[k80])) if s[k10] > s[k80] else float("nan")
        faixa = None
        v_fim_faixa = config.FRENAGEM_FAIXA_FIM_KMH / KMH_POR_M_S
        if 0.8 * v0 > v_fim_faixa:
            kf = next(k for k in range(k80, len(v)) if v[k] <= v_fim_faixa)
            if s[kf] > s[k80]:
                faixa = (v[k80] ** 2 - v[kf] ** 2) / (2 * (s[kf] - s[k80]))
        janela = max(1, int(round(0.1 / self.dt)))
        inst = [(v[k - janela] - v[k]) / (janela * self.dt) for k in range(k0 + janela, len(v))]
        subida = next((k * self.dt for k, a in enumerate(
            (v[k - 1] - v[k]) / self.dt for k in range(k0 + 1, len(v))) if a >= 0.5 * mfdd), None)
        r.update(ok=True, motivo=None, passo_inicio_freio=self.amostras[k0][0] + 1, v_inicio_kmh=v0 * KMH_POR_M_S,
                 mfdd_m_s2=mfdd, decel_faixa_m_s2=faixa, decel_media_90_10_m_s2=media, decel_pico_100ms_m_s2=max(inst) if inst else None,
                 distancia_parada_m=s[-1], tempo_parada_s=(len(v) - 1 - k0) * self.dt,
                 subida_ate_metade_s=None if subida is None else subida + self.dt)
        return r
