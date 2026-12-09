"""ncap/radar.py (emulador do ARS408, Etapa 4) sem CARLA nem vcan.

Geometria e sinais (§5, Fig. 1: y positivo à esquerda), DynProp (Tab. 41), IDs estáveis, agenda
(70-80 ms, Fig. 25), ordem 0x60A -> 0x60B (§10), 0x201/0x700 a cada 1000 ms (§7), leitura só nos
passos em que o radar publica, e a integração com o run.py (CCRs num mundo falso).
Os testes que codificam precisam do ncap/dbc/radar.dbc (fora do git): sem ele, pulam com aviso.
RADAR_PATH / RUN_PATH apontam para mutantes (validacao/etapa-4.sh).
"""
import math
import warnings
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from test_ncap_ccrs import ALVO, CAIXA, Cliente, MundoCCRs, Tr, Vec, transform_falso  # noqa: F401

radar = carregar("radar", "RADAR_PATH")
run = carregar("run", "RUN_PATH")
config = radar.config
PASSO = 0.01


@pytest.fixture(autouse=True)
def radar_do_run(monkeypatch):
    monkeypatch.setattr(run, "radar_mod", radar)      # com RADAR_PATH, o run.py usa o mutante


@pytest.fixture(scope="module")
def db():
    if not radar.dbc_existe():
        msg = "%s ausente (fora do git; copie à mão): teste pulado" % config.DBC_RADAR
        warnings.warn(msg)
        pytest.skip(msg)
    return radar.carregar_dbc()


# --- falsos ---------------------------------------------------------------------------------

class Obj:
    """Ator com caixa CAIXA (meio comprimento 2,45 m), pose e velocidade fixas (m/s, mundo)."""

    def __init__(self, ident, x, y=0.0, yaw=0.0, vx=0.0, vy=0.0, tipo="vehicle.lincoln.mkz_2020"):
        self.id, self.type_id, self.bounding_box = ident, tipo, CAIXA
        self.x, self.y, self.yaw, self.vx, self.vy = x, y, yaw, vx, vy
        self.leituras = 0

    def get_transform(self):
        self.leituras += 1
        return Tr(self.x, self.y, 0.0, self.yaw)

    def get_velocity(self):
        return Vec(self.vx, self.vy, 0.0)


class Mundo:
    def __init__(self, ego, outros):
        self.ego, self.outros = ego, list(outros)
        self.sensor = SimpleNamespace(id=999, type_id="sensor.other.collision")
        self.recargas = 0

    def get_actors(self):
        self.recargas += 1
        return [self.ego, self.sensor] + self.outros

    def get_snapshot(self):
        return [None] * (2 + len(self.outros))

    def andar(self, dt=PASSO):
        for a in [self.ego] + self.outros:
            a.x += a.vx * dt
            a.y += a.vy * dt


class Bus:
    def __init__(self):
        self.enviados = []

    def send(self, msg):
        self.enviados.append(msg)


def simular(db, mundo, passos, ao_gerar=None):
    """O laço do run.py: atualizar (j=0); a cada passo: enviar -> tick -> atualizar.
    Devolve o radar e as transmissões [(j, [quadros])]."""
    bus = Bus()
    r = radar.Radar(bus, PASSO, db=db)
    r.preparar(mundo, mundo.ego)
    r.atualizar()
    if ao_gerar:
        ao_gerar(0)
    transmissoes = []
    for i in range(passos):
        antes = len(bus.enviados)
        r.enviar()
        transmissoes.append((i, bus.enviados[antes:]))
        mundo.andar()
        r.atualizar()
        if ao_gerar:
            ao_gerar(i + 1)
    return r, transmissoes


def decodificar(db, quadros, fid):
    return [db.decode_message(fid, q.data, decode_choices=False) for q in quadros if q.arbitration_id == fid]


# --- geometria (pura) ------------------------------------------------------------------------

def test_alvo_a_esquerda_tem_y_positivo_nos_dois_rumos():
    # CARLA (mão esquerda): rumo 0 -> frente (1, 0), direita (0, 1); y do mundo NEGATIVO = esquerda
    x, y = radar.no_referencial((10.0, -2.0), (0.0, 0.0), (1.0, 0.0), (0.0, 1.0))
    assert (x, y) == pytest.approx((10.0, 2.0))
    # rumo 90°: frente (0, 1), direita (-1, 0); x do mundo POSITIVO = esquerda
    x, y = radar.no_referencial((2.0, 10.0), (0.0, 0.0), (0.0, 1.0), (-1.0, 0.0))
    assert (x, y) == pytest.approx((10.0, 2.0))


def test_ponto_de_referencia_e_a_face_mais_perto_do_radar():
    radar_pos = (2.45, 0.0)
    de_costas = radar.ponto_referencia(Tr(100.0, 0.0, 0.0, 0.0), CAIXA, radar_pos)
    de_frente = radar.ponto_referencia(Tr(100.0, 0.0, 0.0, 180.0), CAIXA, radar_pos)
    assert de_costas == pytest.approx((97.55, 0.0))        # centro da traseira
    assert de_frente == pytest.approx((97.55, 0.0))        # alvo vindo: a dianteira


@pytest.mark.parametrize("x,y,dentro", [
    (100.0, 0.0, True), (-5.0, 0.0, False), (config.RADAR_ALCANCE_M + 1.0, 0.0, False),
    (10.0, 10.0 * math.tan(math.radians(config.RADAR_AZIMUTE_GRAUS + 1.0)), False),
    (10.0, 10.0 * math.tan(math.radians(config.RADAR_AZIMUTE_GRAUS - 1.0)), True)])
def test_campo_de_visao(x, y, dentro):
    assert radar.no_campo(x, y) is dentro


@pytest.mark.parametrize("v_long,v_lat,andou,esperado", [
    (0.0, 0.0, False, radar.STATIONARY),       # o alvo parado do CCRs: 0x1, não 0x6
    (0.1, 0.0, True, radar.STOPPED),
    (10.0, 1.0, False, radar.MOVING),
    (-10.0, 1.0, False, radar.ONCOMING),
    (1.0, 5.0, False, radar.CROSSING_LEFT),
    (1.0, -5.0, False, radar.CROSSING_RIGHT)])
def test_dyn_prop(v_long, v_lat, andou, esperado):
    assert radar.dyn_prop(v_long, v_lat, andou) == esperado
    assert (radar.STATIONARY, radar.STOPPED) == (1, 6)


def test_ids_estaveis_e_o_menor_livre():
    ids = radar.IdsDeObjeto()
    assert ids.atribuir([10, 11]) == {10: 0, 11: 1}
    assert ids.atribuir([11, 10]) == {11: 1, 10: 0}     # a ordem muda, o ID não
    assert ids.atribuir([11, 12]) == {11: 1, 12: 0}     # o 10 saiu: o 12 pega o 0
    assert ids.atribuir([12, 11, 13]) == {12: 0, 11: 1, 13: 2}


def test_dbc_ausente_diz_onde_colocar(tmp_path):
    caminho = str(tmp_path / "radar.dbc")
    with pytest.raises(radar.RadarDbcAusente, match="coloque o arquivo em .*radar.dbc.*FORA do git"):
        radar.carregar_dbc(caminho)


# --- o radar (com o DBC) ------------------------------------------------------------------------

def ccrs_falso(v=13.9, gap=150.0):
    ego = Obj(1, 0.0, vx=v)
    return Mundo(ego, [Obj(ALVO, 2.45 + gap + 2.45 + 2.45)])   # gap livre entre para-choques


def test_agenda_sem_ciclo_perdido_intervalos_nominais_70_80_e_meas_counter(db):
    r, _ = simular(db, ccrs_falso(), 1000)
    js = [h["j"] for h in r.historico]
    esperados = [j for j in range(1001) if radar.agenda(j, PASSO, config.RADAR_CICLO_OBJETOS_MS)]
    assert js == esperados
    intervalos = {round((b - a) * PASSO * 1000) for a, b in zip(js, js[1:])}
    lo, hi = config.RADAR_CICLO_OBJETOS_FAIXA_MS
    assert intervalos <= {70, 80} and all(lo <= i <= hi for i in intervalos)
    assert (js[-1] - js[0]) * PASSO * 1000 / (len(js) - 1) == pytest.approx(config.RADAR_CICLO_OBJETOS_MS, rel=0.01)
    assert [h["meas"] for h in r.historico] == list(range(len(js)))


def test_ordem_0x201_0x700_0x60a_e_os_0x60b(db):
    mundo = ccrs_falso()
    mundo.outros.append(Obj(77, 60.0, y=-3.5))
    _, trans = simular(db, mundo, 300)
    com_estado = [i for i, qs in trans if qs and qs[0].arbitration_id == 0x201]
    assert com_estado == [0, 100, 200]
    for i, qs in trans:
        ids = [q.arbitration_id for q in qs]
        if not ids:
            continue
        if ids[0] == 0x201:
            assert ids[1] == 0x700
            ids = ids[2:]
        if ids:
            assert ids[0] == 0x60A and set(ids[1:]) == {0x60B}
            n = decodificar(db, qs, 0x60A)[0]["Obj_NofObjects"]
            assert n == len(ids) - 1 == 2


def test_0x201_e_0x700_conforme_o_plano(db):
    _, trans = simular(db, ccrs_falso(), 1)
    qs = trans[0][1]
    e = decodificar(db, qs, 0x201)[0]
    assert e["RadarState_OutputTypeCfg"] == 1 and e["RadarState_MotionRxState"] == 0
    assert e["RadarState_MaxDistanceCfg"] == config.RADAR_ALCANCE_M and e["RadarState_SensorID"] == 0
    assert all(e[n] == 0 for n in e if n.endswith(("_Error", "Interference")))
    assert (e["RadarState_SendQualityCfg"], e["RadarState_SendExtInfoCfg"]) == (0, 0)
    v = decodificar(db, qs, 0x700)[0]
    assert (v["Version_MajorRelease"], v["Version_MinorRelease"], v["Version_PatchLevel"]) == config.RADAR_VERSAO


def test_distancia_decodificada_segue_a_real_do_passo_em_que_foi_gerada(db):
    """A verdade é calculada aqui, sem o código do radar: da frente do ego à traseira do alvo."""
    mundo = ccrs_falso()
    verdade = {}

    def ao_gerar(j):
        verdade[j] = (mundo.outros[0].x - 2.45) - (mundo.ego.x + 2.45)

    r, trans = simular(db, mundo, 700, ao_gerar)
    por_meas = {h["meas"]: h["j"] for h in r.historico}
    status = [d for _, qs in trans for d in decodificar(db, qs, 0x60A)]
    gerais = [d for _, qs in trans for d in decodificar(db, qs, 0x60B)]
    enviadas = [h for h in r.historico if h["j"] < 700]          # a da transmissão 700 não sai
    assert len(status) == len(gerais) == len(enviadas) > 90
    for s, g in zip(status, gerais):
        j = por_meas[s["Obj_MeasCounter"]]
        assert abs(g["Obj_DistLong"] - verdade[j]) <= 0.2
        assert abs(g["Obj_DistLat"]) <= 0.2
        assert g["Obj_VrelLong"] == pytest.approx(-13.9, abs=0.25)
        assert g["Obj_DynProp"] == radar.STATIONARY
    assert {g["Obj_ID"] for g in gerais} == {0}


def test_alvo_a_esquerda_sai_com_dist_lat_positiva(db):
    mundo = Mundo(Obj(1, 0.0, vx=10.0), [Obj(ALVO, 50.0, y=-2.0)])   # CARLA: y negativo = esquerda
    _, trans = simular(db, mundo, 10)
    g = [d for _, qs in trans for d in decodificar(db, qs, 0x60B)]
    assert g and all(d["Obj_DistLat"] == pytest.approx(2.0, abs=0.2) for d in g)


def test_le_os_atores_so_nos_passos_em_que_publica(db):
    mundo = ccrs_falso()
    r, _ = simular(db, mundo, 500)
    assert mundo.outros[0].leituras == len(r.historico)
    assert mundo.recargas == 1                    # get_actors só no preparar (nada mudou)


def test_recarrega_os_atores_quando_o_mundo_muda(db):
    mundo = ccrs_falso()
    bus = Bus()
    r = radar.Radar(bus, PASSO, db=db)
    r.preparar(mundo, mundo.ego)
    mundo.outros.append(Obj(55, 30.0))
    objetos = r.atualizar()
    assert mundo.recargas == 2 and [o["ator"] for o in objetos] == [55, ALVO]


def test_corte_em_100_objetos_os_mais_perto(db):
    outros = [Obj(100 + k, 10.0 + 1.5 * k, y=0.0) for k in range(150)]
    _, trans = simular(db, Mundo(Obj(1, 0.0), outros), 1)
    qs = trans[0][1]
    assert decodificar(db, qs, 0x60A)[0]["Obj_NofObjects"] == config.RADAR_MAX_OBJETOS == 100
    dist = [d["Obj_DistLong"] for d in decodificar(db, qs, 0x60B)]
    assert len(dist) == 100 and dist == sorted(dist) and max(dist) < 10.0 + 1.5 * 100


def test_meas_counter_volta_a_zero(db):
    bus = Bus()
    mundo = ccrs_falso()
    r = radar.Radar(bus, PASSO, db=db)
    r.preparar(mundo, mundo.ego)
    r.meas = 65535
    r.atualizar()
    assert r.meas == 0 and r.historico[-1]["meas"] == 65535


def test_fora_do_alcance_lista_vazia(db):
    mundo = Mundo(Obj(1, 0.0), [Obj(ALVO, config.RADAR_ALCANCE_M + 20.0)])
    _, trans = simular(db, mundo, 1)
    qs = trans[0][1]
    assert decodificar(db, qs, 0x60A)[0]["Obj_NofObjects"] == 0
    assert decodificar(db, qs, 0x60B) == []


# --- integração com o run.py (CCRs num mundo falso) --------------------------------------------

class MundoRadar(MundoCCRs):
    def get_actors(self):
        return list(self.carros) + [SimpleNamespace(id=900 + k, type_id="sensor.other.collision")
                                    for k in range(len(self.sensores))]

    def get_snapshot(self):
        return [None] * (len(self.carros) + len(self.sensores))


def test_run_ccrs_publica_o_radar_e_ao_passo_ve_o_estado_gerado(db):
    mundo, bus, gerado = MundoRadar(), Bus(), {}

    def ao_passo(j, ego):
        alvo = mundo.carros[1]
        gerado[j] = (alvo.tr.location.x - 2.45) - (ego.get_transform().location.x + 2.45)

    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50"])
    r = run.executar(Cliente(mundo), op, log=lambda *a: None, bus_radar=bus, ao_passo=ao_passo)
    assert r["ccrs"]["veredito"] == "reprovado"
    rd = r["radar"]
    assert rd["ciclos_objetos"] > 100 and rd["erros_envio"] == 0 and rd["objetos_max"] == 1
    por_meas = {h["meas"]: h["j"] for h in rd["historico"]}
    status = decodificar(db, bus.enviados, 0x60A)
    gerais = decodificar(db, bus.enviados, 0x60B)
    assert len(status) == len(gerais) >= rd["ciclos_objetos"] - 1 > 100     # a última lista pode não sair
    for s, g in zip(status, gerais):
        assert abs(g["Obj_DistLong"] - gerado[por_meas[s["Obj_MeasCounter"]]]) <= 0.2
    assert "radar:" in run.descrever(r)


def test_run_lista_do_radar_sai_antes_do_0x110_do_mesmo_passo(db):
    """Etapa 6 (A2): o 0x110 fecha o passo. Em cada passo, todo quadro do radar sai antes do
    0x110 (a ECU drena o radar ao receber o 0x110; a ordem inversa só é vista pelo timestamp)."""
    mundo, seq = MundoRadar(), []

    class BusSeq:
        def __init__(self, nome):
            self.nome = nome

        def send(self, msg):
            seq.append((mundo.frame, self.nome, msg.arbitration_id))

    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50"])
    run.executar(Cliente(mundo), op, log=lambda *a: None, bus=BusSeq("veiculo"), bus_radar=BusSeq("radar"))
    passos_com_lista = 0
    for frame in sorted({f for f, _, _ in seq}):
        do_passo = [(n, i) for f, n, i in seq if f == frame]
        pos_0x110 = do_passo.index(("veiculo", 0x110))
        depois = [i for n, i in do_passo[pos_0x110:] if n == "radar"]
        assert depois == [], "passo do frame %d: quadros do radar depois do 0x110: %s" % (
            frame, [hex(i) for i in depois])
        passos_com_lista += ("radar", 0x60A) in do_passo
    assert passos_com_lista > 100


def test_run_sem_radar_nao_publica(db):
    bus = Bus()
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50", "--sem-radar"])
    r = run.executar(Cliente(MundoRadar()), op, log=lambda *a: None, bus_radar=bus)
    assert r["radar"] is None and bus.enviados == []


def test_main_sem_radar_dbc_sai_com_10_sem_tocar_no_servidor(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "DBC_RADAR", str(tmp_path / "radar.dbc"))
    chamado = []
    fechados = []

    class B:
        def __init__(self, interface, channel):
            self.channel = channel

        def shutdown(self):
            fechados.append(self.channel)

    rc = run.main(["--passos", "30"], fabrica_cliente=lambda *a: chamado.append(a), fabrica_bus=B)
    assert rc == run.RADAR_DBC_AUSENTE == 10 and chamado == []
    assert sorted(fechados) == ["vcan0", "vcan2"]
    err = capsys.readouterr().err
    assert "radar.dbc" in err and "FORA do git" in err and "--sem-radar" in err
