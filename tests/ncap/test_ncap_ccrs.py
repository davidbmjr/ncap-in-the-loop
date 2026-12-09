"""ncap/ccrs.py (cenário CCRs, Etapa 3): avaliador puro e integração com o run.py num mundo falso.

CCRS_PATH / RUN_PATH apontam para outras versões (mutantes do validacao/etapa-3.sh).
"""
import json
import math
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from lote_falso import LoteFalso

ccrs = carregar("ccrs", "CCRS_PATH")
run = carregar("run", "RUN_PATH")
config = ccrs.config

V_TESTE = 50.0
FECHA = 50.5 / 3.6 * 0.01          # m por passo a 50,5 km/h


# --- avaliador (puro) -------------------------------------------------------------------------

def amostras(n=760, v=50.5, gap0=100.0, lateral=0.0, guinada=0.0, v_alvo=0.0):
    """Ego a v km/h (número ou função do passo) fechando sobre o alvo; frame = 1000 + passo.
    Com gap0=100: T0 (TTC 4 s) por volta do passo 312; contato (gap 0) no 713."""
    r, gap = [], gap0
    for i in range(n):
        vi = v(i) if callable(v) else v
        gap -= vi / 3.6 * 0.01
        r.append({"passo": i, "frame": 1000 + i, "v_kmh": vi, "v_alvo_kmh": v_alvo(i) if callable(v_alvo) else v_alvo,
                  "lateral_m": lateral(i) if callable(lateral) else lateral,
                  "guinada_graus_s": guinada(i) if callable(guinada) else guinada,
                  "gap_m": gap, "ttc_s": ccrs.ttc_s(gap, vi, 0.0)})
    return r


def contato(a):
    return next(x["frame"] for x in a if x["gap_m"] <= 0.0)


ALVO = 99


def test_impacto_com_o_alvo_reprova_em_velocidade_cheia():
    a = amostras()
    f = contato(a)
    r = ccrs.avaliar(a, [(f, ALVO, "vehicle.lincoln.mkz_2020")], ALVO, V_TESTE)
    assert r["veredito"] == "reprovado" and r["motivos"] == []
    assert r["impacto"]["frame"] == f and r["impacto"]["passo"] == f - 1000
    assert r["impacto"]["v_impacto_kmh"] == 50.5 and r["impacto_velocidade_cheia"] is True
    assert r["reducao_kmh"] == pytest.approx(-0.5)
    assert 300 < r["t0"]["passo"] < 320 and r["t0"]["ttc_s"] <= 4.0
    assert r["tolerancias"]["velocidade"]["limites"] == [50.0, 51.0]


def test_v_impacto_e_o_estado_antes_do_contato_e_o_passo_do_contato_fica_fora_da_janela():
    """No frame do evento, o ego já bateu (aqui, 20 km/h): V_impact vem do frame anterior,
    e o passo do contato não conta na janela das tolerâncias."""
    base = amostras()
    f = contato(base)
    a = amostras(v=lambda i: 20.0 if i >= f - 1000 else 50.5)
    r = ccrs.avaliar(a, [(f, ALVO, "x")], ALVO, V_TESTE)
    assert r["impacto"]["v_impacto_kmh"] == 50.5 and r["impacto"]["v_no_frame_do_evento_kmh"] == 20.0
    assert r["veredito"] == "reprovado" and r["fim_janela_passo"] == f - 1000


def test_fim_da_janela_antes_do_impacto():
    """Etapa 6: a janela termina no 1º pedido de freio. Depois dele a velocidade cai
    (frenagem), o que não invalida; e o impacto com redução NÃO é "velocidade cheia"."""
    a = amostras(v=lambda i: 50.5 if i < 600 else 40.0)
    f = next(x["frame"] for x in a if x["gap_m"] <= 0.0)
    r = ccrs.avaliar(a, [(f, ALVO, "x")], ALVO, V_TESTE, fim_janela=600)
    assert r["veredito"] == "reprovado" and r["fim_janela_passo"] == 600
    assert r["impacto"]["v_impacto_kmh"] == 40.0
    assert r["impacto_velocidade_cheia"] is False and r["reducao_kmh"] == pytest.approx(10.0)
    sem_fim = ccrs.avaliar(a, [(f, ALVO, "x")], ALVO, V_TESTE)          # a janela vai até o impacto
    assert sem_fim["veredito"] == "inválido"


def test_velocidade_fora_da_faixa_depois_do_t0_invalida():
    a = amostras(v=lambda i: 49.8 if i == 500 else 50.5)
    r = ccrs.avaliar(a, [(contato(a), ALVO, "x")], ALVO, V_TESTE)
    assert r["veredito"] == "inválido" and r["tolerancias"]["velocidade"]["ok"] is False
    assert any(m.startswith("velocidade fora") for m in r["motivos"])


def test_acima_de_v_mais_1_tambem_invalida():
    a = amostras(v=lambda i: 51.2 if i == 500 else 50.5)
    assert ccrs.avaliar(a, [(contato(a), ALVO, "x")], ALVO, V_TESTE)["veredito"] == "inválido"


def test_velocidade_fora_antes_do_t0_nao_conta():
    a = amostras(v=lambda i: 30.0 if i < 100 else 50.5)
    r = ccrs.avaliar(a, [(contato(a), ALVO, "x")], ALVO, V_TESTE)
    assert r["veredito"] == "reprovado"


@pytest.mark.parametrize("campo,valor,tol", [
    ("lateral", 0.06, "lateral"), ("guinada", 1.2, "guinada"), ("v_alvo", 1.5, "velocidade_alvo")])
def test_lateral_guinada_e_alvo_andando_invalidam(campo, valor, tol):
    f = lambda i: valor if i == 500 else 0.0          # noqa: E731
    a = amostras(**{campo: f})
    r = ccrs.avaliar(a, [(contato(a), ALVO, "x")], ALVO, V_TESTE)
    assert r["veredito"] == "inválido" and r["tolerancias"][tol]["ok"] is False


def test_colisao_com_outro_ator_antes_do_alvo_invalida():
    a = amostras()
    r = ccrs.avaliar(a, [(1400, 7, "static.guardrail"), (contato(a), ALVO, "x")], ALVO, V_TESTE)
    assert r["veredito"] == "inválido" and "static.guardrail" in r["motivos"][0]
    assert r["impacto"]["outro"] == "x"


def test_colisao_com_outro_ator_sozinha_nao_e_impacto():
    a = amostras()
    r = ccrs.avaliar(a, [(1400, 7, "static.guardrail")], ALVO, V_TESTE, fim="teto")
    assert r["impacto"] is None and r["veredito"] == "inválido"


def test_t0_nao_alcancado_invalida():
    a = amostras(n=200, gap0=500.0)
    r = ccrs.avaliar(a, [], ALVO, V_TESTE, fim="teto")
    assert r["t0"] is None and r["veredito"] == "inválido"


def test_parou_sem_contato_aprova():
    a = amostras(n=400)          # sem contato, a avaliação termina no fim das amostras
    r = ccrs.avaliar(a, [], ALVO, V_TESTE, fim="parou")
    assert r["veredito"] == "aprovado" and r["impacto"] is None


def test_passou_sem_contato_invalida():
    r = ccrs.avaliar(amostras(n=400), [], ALVO, V_TESTE, fim="passou")
    assert r["veredito"] == "inválido" and "passou" in r["motivos"][-1]


def test_ttc_e_coordenadas():
    assert ccrs.ttc_s(55.0, 50.0, 0.0) == pytest.approx(55.0 / (50.0 / 3.6))
    assert ccrs.ttc_s(10.0, 30.0, 30.0) == math.inf
    p = SimpleNamespace(x=10.0, y=2.0)
    s, y = ccrs.coordenadas(p, SimpleNamespace(x=0.0, y=0.0), (1.0, 0.0))
    assert s == 10.0 and y == -2.0        # y do CARLA (direita) +2 -> ISO (esquerda) -2


def test_distancias_do_cenario():
    v = 50.0 / 3.6
    assert ccrs.distancia_aceleracao_m(50.0) == pytest.approx(v * v / (2 * config.CCRS_A_ACEL) + v * config.CCRS_T_ESTAB_S)
    assert ccrs.distancia_ate_t0_m(50.0) == pytest.approx(ccrs.distancia_aceleracao_m(50.0) + v * 4.0 + config.CCRS_FOLGA_M)
    assert ccrs.reta_exigida_m(50.0) == pytest.approx(
        ccrs.distancia_ate_t0_m(50.0) + config.CCRS_COMPRIMENTOS_M + config.RETA_MARGEM_M)


def test_protocolo_citado():
    assert config.PROTOCOLO["versao"] == "4.3.1" and config.CCRS_TTC_T0_S == 4.0
    assert config.CCRS_TOL_VUT_KMH == (0.0, 1.0) and config.CCRS_TOL_LATERAL_M == 0.05


# --- integração com o run.py (mundo falso) -----------------------------------------------------

class Vec:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z

    def distance(self, o):
        return math.sqrt((self.x - o.x) ** 2 + (self.y - o.y) ** 2 + (self.z - o.z) ** 2)


class Tr:
    def __init__(self, x, y, z=0.0, yaw=0.0):
        self.location = Vec(x, y, z)
        self.rotation = SimpleNamespace(yaw=yaw)

    def get_forward_vector(self):
        r = math.radians(self.rotation.yaw)
        return Vec(math.cos(r), math.sin(r), 0.0)

    def get_right_vector(self):
        r = math.radians(self.rotation.yaw)
        return Vec(-math.sin(r), math.cos(r), 0.0)


class Wp:
    def __init__(self, x, y, yaw, curva, z=0.0):
        self.transform, self.curva = Tr(x, y, z, yaw), curva   # curva em °/m

    def next(self, d):
        x, y, yaw = self.transform.location.x, self.transform.location.y, self.transform.rotation.yaw
        passos = max(1, int(round(d / 0.5)))
        h = d / passos
        for _ in range(passos):
            yaw += self.curva * h
            x += math.cos(math.radians(yaw)) * h
            y += math.sin(math.radians(yaw)) * h
        return [Wp(x, y, yaw, self.curva, self.transform.location.z)]


CAIXA = SimpleNamespace(extent=Vec(2.45, 1.0, 0.75), location=Vec(0.0, 0.0, 0.75))


class Carro:
    def __init__(self, mundo, ident, tr, perfil=None):
        self.mundo, self.id, self.tr, self.perfil = mundo, ident, tr, perfil
        self.type_id = "vehicle.lincoln.mkz_2020"
        self.bounding_box = CAIXA
        self.controles, self.destruido, self.parado = [], False, False

    def v(self):
        if self.perfil is None or self.parado:
            return 0.0
        return self.perfil(self.mundo.frame) / 3.6

    def get_transform(self):
        if self.mundo.zero_antes_do_tick and self.mundo.frame == 0:
            return Tr(0.0, 0.0, 0.0)          # como o CARLA: sem posição antes do 1º tick
        return self.tr

    def get_location(self):
        return self.tr.location

    def get_velocity(self):
        f = self.tr.get_forward_vector()
        return Vec(f.x * self.v(), f.y * self.v(), 0.0)

    def get_angular_velocity(self):
        return Vec()

    def get_acceleration(self):
        return Vec()

    def get_control(self):
        return SimpleNamespace(throttle=0.0, steer=0.0, brake=0.0, hand_brake=False, reverse=False,
                               manual_gear_shift=False, gear=1)

    def get_light_state(self):
        return 0

    def get_physics_control(self):
        x, y = self.tr.location.x, self.tr.location.y
        rodas = [SimpleNamespace(position=Vec((x + 1.4) * 100, (y + dy) * 100, 30.0), max_steer_angle=70.0)
                 for dy in (-0.8, 0.8)]
        return SimpleNamespace(wheels=rodas + rodas)

    def apply_control(self, c):
        self.controles.append(c)

    def destroy(self):
        self.destruido = True


class Sensor:
    def __init__(self):
        self.cb, self.is_listening, self.destruido = None, False, False

    def listen(self, cb):
        self.cb, self.is_listening = cb, True

    def stop(self):
        self.is_listening = False

    def destroy(self):
        self.destruido = True


class MundoCCRs:
    """O ego segue um perfil de velocidade (km/h por frame) em linha reta (yaw 0), ignorando
    os controles; no contato com o alvo (caixas sobrepostas), o sensor recebe o evento e o
    ego para. outro_no_frame: um evento com outro ator nesse frame."""

    def __init__(self, perfil=lambda f: 50.5, curva=0.0, outro_no_frame=None, mapa="Carla/Maps/Town04",
                 zero_antes_do_tick=False, z_via=0.0):
        self.perfil, self.curva, self.outro_no_frame, self.nome_mapa = perfil, curva, outro_no_frame, mapa
        self.zero_antes_do_tick, self.z_via = zero_antes_do_tick, z_via
        self.frame, self.settings, self.aplicadas = 0, SimpleNamespace(
            synchronous_mode=False, fixed_delta_seconds=None, no_rendering_mode=False), []
        self.carros, self.sensores = [], []

    def get_settings(self):
        return SimpleNamespace(**vars(self.settings))

    def apply_settings(self, s):
        self.settings = s
        self.aplicadas.append((s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode))

    def get_map(self):
        pontos = [Tr(0.0, 0.0, self.z_via + 0.3, 0.0)]
        return SimpleNamespace(name=self.nome_mapa, get_spawn_points=lambda: pontos,
                               get_waypoint=lambda loc: Wp(loc.x, loc.y, 0.0, self.curva, self.z_via))

    def get_blueprint_library(self):
        def find(nome):
            bp = SimpleNamespace(nome=nome, atributos={})
            bp.set_attribute = lambda k, v: bp.atributos.__setitem__(k, v)
            return bp
        return SimpleNamespace(find=find)

    def try_spawn_actor(self, bp, tr):
        c = Carro(self, 1 if not self.carros else ALVO, tr, self.perfil if not self.carros else None)
        self.carros.append(c)
        return c

    def spawn_actor(self, bp, tr, attach_to=None):
        s = Sensor()
        self.sensores.append(s)
        return s

    def _evento(self, outro):
        for s in self.sensores:
            if s.cb:
                s.cb(SimpleNamespace(frame=self.frame, other_actor=outro))

    def tick(self):
        self.frame += 1
        ego = self.carros[0]
        ego.tr = Tr(ego.tr.location.x + ego.v() * 0.01, ego.tr.location.y, ego.tr.location.z, 0.0)
        if len(self.carros) > 1:
            alvo = self.carros[1]
            frente = ego.tr.location.x + 2.45
            tras = alvo.tr.location.x - 2.45
            if frente >= tras and abs(ego.tr.location.y - alvo.tr.location.y) < 2.0 and not ego.parado:
                self._evento(alvo)
                ego.parado = True
        if self.outro_no_frame == self.frame:
            self._evento(SimpleNamespace(id=7, type_id="static.guardrail"))
        return self.frame


class Cliente(LoteFalso):
    def veiculos(self):
        return self.mundo.carros

    def __init__(self, mundo):
        self.mundo = mundo

    def get_world(self):
        return self.mundo

    def set_timeout(self, t):
        pass

    def get_server_version(self):
        return "0.9.15"

    def get_client_version(self):
        return "0.9.15"


@pytest.fixture(autouse=True)
def transform_falso(monkeypatch):
    monkeypatch.setattr(ccrs, "_carla_transform", lambda x, y, z, rot: Tr(x, y, z, rot.yaw))
    monkeypatch.setattr(ccrs, "_carla_controle_freio_de_mao", lambda: "freio de mão")
    # o run.py usa o ncap.ccrs dele; com CCRS_PATH, o mutante
    monkeypatch.setattr(run, "ccrs", ccrs)


def rodar(mundo, *extra):
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50"] + list(extra))
    return run.executar(Cliente(mundo), op, log=lambda *a: None)


def test_ccrs_bate_no_alvo_e_reprova():
    m = MundoCCRs()
    r = rodar(m)
    c = r["ccrs"]
    assert c["veredito"] == "reprovado" and r["veredito"] == "reprovado"
    assert c["impacto"]["outro"] == "vehicle.lincoln.mkz_2020" and c["impacto_velocidade_cheia"]
    assert c["protocolo"]["versao"] == "4.3.1" and c["velocidade_fonte"].startswith("0x110")
    assert c["fim"] == "impacto" and r["passos"] == c["impacto"]["passo"] + 1
    assert all(x.destruido for x in m.carros) and all(s.destruido for s in m.sensores)
    assert m.aplicadas[-1] == (False, None, False)
    assert m.carros[1].controles == ["freio de mão"]
    assert "criterio_laco" in r and r["veredito"] == "reprovado"


def test_alvo_na_mesma_faixa_pelos_waypoints_e_nao_em_linha_reta():
    """Faixa com curva suave (0,004 °/m): o alvo fica na faixa (y ~ 0,9 m em ~160 m),
    não na reta do spawn (y = 0)."""
    m = MundoCCRs(curva=0.004)
    rodar(m)
    alvo = m.carros[1].tr.location
    wp = Wp(0.0, 0.0, 0.0, 0.004).next(ccrs_distancia(m))[0].transform.location
    assert alvo.y == pytest.approx(wp.y, abs=1e-6) and alvo.y > 0.5


def ccrs_distancia(m):
    return ccrs.distancia_ate_t0_m(50.0) + 2.45 + 2.45


def test_alvo_na_altura_do_spawn_mesmo_sem_posicao_do_ego_antes_do_tick():
    """No CARLA, ego.get_transform() antes do 1º tick devolve a origem: o alvo ia para
    baixo da via (z = 0 - z_via) e o try_spawn_actor falhava. A altura vem do spawn."""
    m = MundoCCRs(zero_antes_do_tick=True, z_via=12.0)
    rodar(m)
    assert m.carros[1].tr.location.z == pytest.approx(12.3)


def test_alvo_na_faixa_vizinha_nao_bate_e_e_invalido():
    m = MundoCCRs()
    r = rodar(m, "--alvo-lateral", "3.5")
    c = r["ccrs"]
    assert c["impacto"] is None and c["fim"] == "passou" and c["veredito"] == "inválido"
    assert c["tolerancias"]["lateral"]["ok"] is False


def test_colisao_com_outro_ator_antes_do_alvo_invalida_no_run():
    r = rodar(MundoCCRs(outro_no_frame=400))
    assert r["ccrs"]["veredito"] == "inválido" and r["ccrs"]["impacto"] is not None


def test_velocidade_fora_da_tolerancia_vira_invalido_no_run():
    r = rodar(MundoCCRs(perfil=lambda f: 48.0 if 900 <= f < 910 else 50.5))
    assert r["ccrs"]["veredito"] == "inválido" and r["ccrs"]["tolerancias"]["velocidade"]["ok"] is False


def test_reta_insuficiente_recusa_o_ccrs():
    with pytest.raises(run.RetaInsuficiente, match="velocidade"):
        run.executar(Cliente(MundoCCRs(curva=0.004)),
                     run.argumentos(["--cenario", "ccrs", "--velocidade", "80"]), log=lambda *a: None)


def test_sobreposicao_e_velocidade_fora_da_faixa_sao_recusadas():
    with pytest.raises(SystemExit):
        run.argumentos(["--cenario", "ccrs", "--sobreposicao", "50"])
    with pytest.raises(SystemExit):
        run.argumentos(["--cenario", "ccrs", "--velocidade", "90"])


@pytest.mark.parametrize("extra,codigo", [([], 7), (["--alvo-lateral", "3.5"], 8)])
def test_main_codigo_do_veredito(tmp_path, extra, codigo):
    saida = tmp_path / "r.json"

    class Bus:
        def __init__(self, interface, channel):
            self.channel = channel

        def send(self, m):
            pass

        def shutdown(self):
            pass

    rc = run.main(["--cenario", "ccrs", "--velocidade", "50", "--json", str(saida), "--sem-radar"] + extra,
                  fabrica_cliente=lambda h, p: Cliente(MundoCCRs()), fabrica_bus=Bus)
    assert rc == codigo
    assert json.loads(saida.read_text(encoding="utf-8"))["ccrs"]["veredito"] in ("reprovado", "inválido")


# --- robustez do "aprovado" ao artefato do freio do CARLA abaixo de 20 km/h (Etapa 6) --------

def _amostras_parada(v_kmh, gaps):
    return [{"passo": i, "v_kmh": v, "gap_m": g} for i, (v, g) in enumerate(zip(v_kmh, gaps))]


@pytest.mark.parametrize("gap_final,resiste", [(3.0, True), (0.5, False)])
def test_robustez_parada_compara_com_um_carro_real(gap_final, resiste):
    # a 18 km/h (5 m/s) o CARLA ainda percorre 0,5 m; um carro real a 8 m/s² precisaria de 25/16 m
    amostras = _amostras_parada([50.0, 30.0, 21.0, 18.0, 9.0, 0.0],
                                [20.0, 12.0, 8.0, gap_final + 0.5, gap_final + 0.1, gap_final])
    p = ccrs.robustez_parada(amostras)
    assert p["v_abaixo_kmh"] == 18.0 and p["passo_abaixo"] == 3
    assert p["distancia_carla_m"] == pytest.approx(0.5)
    assert p["distancia_carro_real_m"] == pytest.approx(25.0 / 16.0)
    assert p["extra_m"] == pytest.approx(25.0 / 16.0 - 0.5)
    assert p["resiste"] is resiste and p["gap_final_m"] == gap_final


def test_robustez_parada_sem_passar_do_limite():
    assert ccrs.robustez_parada(_amostras_parada([15.0, 10.0, 0.0], [5.0, 3.0, 2.0])) is None
    assert ccrs.robustez_parada(_amostras_parada([30.0, 25.0], [5.0, 3.0])) is None
