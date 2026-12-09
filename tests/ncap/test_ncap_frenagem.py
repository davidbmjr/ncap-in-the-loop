"""Cenário de frenagem (Etapa 6, ncap/frenagem.py) e a integração com o run.py, sem CARLA.

O ego falso é uma massa pontual que obedece ao controle: acelera 3 m/s² x acelerador e freia
DECEL x pedal, com a desaceleração subindo em 0,1 s (1ª ordem discreta). FRENAGEM_PATH aponta
para mutantes (validacao/etapa-6.sh).
"""
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from test_ncap_run import Ator, Cliente, Mundo, Vetor, run

frenagem = carregar("frenagem", "FRENAGEM_PATH")
DECEL = 8.0
PASSO = 0.01


@pytest.fixture(autouse=True)
def modulos(monkeypatch):
    monkeypatch.setattr(run, "frenagem_mod", frenagem)
    monkeypatch.setattr(run.carla, "VehicleControl", lambda **kw: SimpleNamespace(**kw), raising=False)


class Massa:
    def __init__(self, v=0.0, subida_s=0.1):
        self.v, self.x, self.a_freio, self.subida = v, 0.0, 0.0, subida_s
        self.controle = (0.0, 0.0)

    def tick(self, dt=PASSO):
        acel, freio = self.controle
        alvo = DECEL * freio
        self.a_freio += (alvo - self.a_freio) * min(1.0, dt / self.subida)
        self.v = max(0.0, self.v + (3.0 * acel - self.a_freio) * dt)
        self.x += self.v * dt


def simular(v_kmh, pedal):
    c = frenagem.CenarioFrenagem(v_kmh, pedal, PASSO)
    m = Massa()
    m.controle = c.passo(0.0)
    for i in range(frenagem.teto_passos(v_kmh, pedal, PASSO)):
        m.tick()
        m.controle = c.passo(m.v * 3.6)
        if c.registrar(i, m.v * 3.6, SimpleNamespace(x=m.x, y=0.0, z=0.0)):
            break
    return c.avaliar(), m


@pytest.mark.parametrize("v_kmh,pedal", [(50.0, 1.0), (50.0, 0.5), (20.0, 1.0), (80.0, 1.0)])
def test_mede_a_desaceleracao_da_massa_pontual(v_kmh, pedal):
    r, m = simular(v_kmh, pedal)
    assert r["ok"] and r["fim"] == "parou"
    assert r["v_inicio_kmh"] == pytest.approx(v_kmh, abs=3.0)      # o PI passa um pouco na massa falsa
    assert r["mfdd_m_s2"] == pytest.approx(DECEL * pedal, rel=0.02)
    # faixa crível (0,8 v0 até 25 km/h): só existe se 0,8 v0 > 25 km/h
    if 0.8 * r["v_inicio_kmh"] > run.config.FRENAGEM_FAIXA_FIM_KMH:
        assert r["decel_faixa_m_s2"] == pytest.approx(DECEL * pedal, rel=0.02)
    else:
        assert r["decel_faixa_m_s2"] is None
    # a média 90-10 % pelo tempo inclui parte da subida: fica abaixo, mais ainda a 20 km/h
    assert DECEL * pedal * 0.9 < r["decel_media_90_10_m_s2"] <= r["mfdd_m_s2"] + 0.01
    assert r["decel_pico_100ms_m_s2"] == pytest.approx(DECEL * pedal, rel=0.03)
    v0 = r["v_inicio_kmh"] / 3.6
    # a subida de 0,1 s acrescenta ~v0·0,1 m à distância ideal v0²/2a
    assert r["distancia_parada_m"] == pytest.approx(v0 ** 2 / (2 * DECEL * pedal) + v0 * 0.1, rel=0.05)
    assert 0.0 < r["subida_ate_metade_s"] <= 0.12
    assert r["tempo_parada_s"] == pytest.approx(v0 / (DECEL * pedal) + 0.1, abs=0.05)


def test_o_freio_comeca_depois_de_segurar_a_velocidade():
    c = frenagem.CenarioFrenagem(30.0, 1.0, PASSO)
    controles = [c.passo(v) for v in [10.0] * 5 + [30.5] * 150]
    primeiro = next(k for k, ctl in enumerate(controles) if ctl == (0.0, 1.0))
    assert primeiro - 5 == int(round(run.config.FRENAGEM_SEGURAR_S / PASSO)) - 1
    assert all(ctl[1] == 1.0 and ctl[0] == 0.0 for ctl in controles[primeiro:])


def test_faixa_crivel_ignora_o_artefato_abaixo_de_25_kmh():
    """Massa que freia 8 m/s² acima de 20 km/h e 25 m/s² abaixo (o artefato do CARLA): o MFDD
    sobe, a faixa crível continua 8."""
    c = frenagem.CenarioFrenagem(50.0, 1.0, PASSO)
    v, x = 0.0, 0.0
    ctl = c.passo(0.0)
    for i in range(frenagem.teto_passos(50.0, 1.0, PASSO)):
        acel, freio = ctl
        a = -(25.0 if v * 3.6 < 20.0 else 8.0) * freio + 3.0 * acel
        v = max(0.0, v + a * PASSO)
        x += v * PASSO
        ctl = c.passo(v * 3.6)
        if c.registrar(i, v * 3.6, SimpleNamespace(x=x, y=0.0, z=0.0)):
            break
    r = c.avaliar()
    assert r["decel_faixa_m_s2"] == pytest.approx(8.0, rel=0.03)
    assert r["mfdd_m_s2"] > 9.0


def test_sem_parar_nao_ha_medida():
    c = frenagem.CenarioFrenagem(50.0, 1.0, PASSO)
    for i in range(10):
        c.passo(10.0)
        c.registrar(i, 10.0, SimpleNamespace(x=0.0, y=0.0, z=0.0))
    r = c.avaliar(teto_atingido=True)
    assert r["ok"] is False and r["fim"] == "teto"


# --- no run.py ------------------------------------------------------------------------------

class EgoFisico(Ator):
    def __init__(self, mundo, bp, ponto):
        super().__init__(mundo, bp, ponto)
        self.massa = Massa()

    def apply_control(self, c):
        super().apply_control(c)
        self.massa.controle = (c.throttle, c.brake)

    def get_velocity(self):
        return Vetor(x=self.massa.v)

    def get_location(self):
        return Vetor(x=self.massa.x)

    def get_control(self):
        acel, freio = self.massa.controle
        return SimpleNamespace(throttle=acel, steer=0.0, brake=freio, hand_brake=False, reverse=False,
                               manual_gear_shift=False, gear=1)


class MundoFisico(Mundo):
    def tick(self):
        f = super().tick()
        for a in self.atores:
            a.massa.tick(PASSO)
        return f

    def try_spawn_actor(self, bp, ponto):
        a = EgoFisico(self, bp, ponto)
        self.atores.append(a)
        return a


def test_run_frenagem_mede_e_descreve():
    m = MundoFisico()
    op = run.argumentos(["--cenario", "frenagem", "--velocidade", "50", "--freio", "0.75"])
    r = run.executar(Cliente(m), op, log=lambda *a: None)
    f = r["frenagem"]
    assert f["ok"] and r["veredito"] == "ok" and run.codigo_de_saida(r) == 0
    assert f["mfdd_m_s2"] == pytest.approx(DECEL * 0.75, rel=0.02)
    assert f["decel_faixa_m_s2"] == pytest.approx(DECEL * 0.75, rel=0.02)
    assert r["passos"] == len(f["serie_v_kmh"])
    assert "frenagem 50 km/h, pedal 0.75: faixa crível" in run.descrever(r)
    assert m.aplicadas[-1] == (False, None, False)


def test_run_frenagem_reta_exigida_e_opcoes():
    op = run.argumentos(["--cenario", "frenagem", "--velocidade", "80", "--freio", "1"])
    assert run.reta_exigida_m(op) == pytest.approx(frenagem.reta_exigida_m(80.0, 1.0))
    for ruim in (["--freio", "0"], ["--freio", "1.5"], ["--velocidade", "90"], ["--ecu", "externa"]):
        with pytest.raises(SystemExit):
            run.argumentos(["--cenario", "frenagem"] + ruim)
