"""ncap/dut/aeb_ecu.py, log_ccrs.py e latencia.py (Etapa 5), com barramentos falsos (sem vcan).

Precisam do ncap/dbc/radar.dbc (fora do git): sem ele, pulam com aviso.
AEB_ECU_PATH carrega um mutante da ECU (validacao/etapa-5.sh).
"""
import os
import signal

import can
import pytest

from carregar_ncap import carregar
from ncap import config
from ncap import ponte as ponte_mod
from ncap import radar as radar_mod

pytestmark = pytest.mark.skipif(not radar_mod.dbc_existe(), reason=radar_mod.mensagem_dbc_ausente())

ecu_mod = carregar("dut.aeb_ecu", "AEB_ECU_PATH")
from ncap.dut import aeb_logica as L  # noqa: E402
from ncap.dut import latencia, log_ccrs  # noqa: E402


class FakeBus:
    def __init__(self, fila=(), ao_receber=None):
        self.fila = list(fila)
        self.enviados = []
        self.filtros = None
        self.fechado = False
        self.ao_receber = ao_receber
        self.channel_info = "falso"

    def recv(self, timeout=None):
        if self.ao_receber:
            return self.ao_receber(self)
        return self.fila.pop(0) if self.fila else None

    def send(self, m):
        self.enviados.append(m)

    def set_filters(self, f):
        self.filtros = f

    def shutdown(self):
        self.fechado = True


@pytest.fixture(scope="module")
def dbs():
    return ponte_mod.carregar_dbc(), radar_mod.carregar_dbc(), ecu_mod.carregar_dbc()


def ecu_com(dbs, bus_v=None, bus_r=None):
    db_v, db_r, db_d = dbs
    return ecu_mod.Ecu(bus_v or FakeBus(), bus_r or FakeBus(), db_veiculo=db_v, db_radar=db_r, db_dut=db_d)


def reproduzir_em_processo(ecu, g):
    """Os quadros do log, na ordem, como o canplayer: o radar entra na fila do barramento do
    radar; cada quadro do veículo é entregue à ECU na hora."""
    for _, canal, m, _ in g.quadros:
        if canal == config.BARRAMENTOS["vcan"]["radar"]:
            ecu.bus_radar.fila.append(m)
        else:
            ecu.ao_quadro_veiculo(m)


def decodificar(db_d, msgs, fid):
    m = db_d.get_message_by_frame_id(fid)
    return [m.decode(x.data, decode_choices=False) for x in msgs if x.arbitration_id == fid]


# --- limiares e filtros ---------------------------------------------------------------------

def test_limiares_vem_dos_dbcs_e_do_config(dbs):
    lim = ecu_mod.limiares_dos_dbcs(dbs[0])
    assert lim.passo_s == pytest.approx(0.010)
    assert lim.accel_sat == pytest.approx(32.767)
    assert lim.ciclo_max_passos == 8                  # 80 ms (o pior intervalo da lista) / 10 ms
    assert lim.coast_passos == config.AEB_COAST_CICLOS * 8
    assert lim.ausente_passos == config.AEB_RADAR_AUSENTE_CICLOS * 8
    assert lim.segurar_passos == 200
    assert (lim.ttc_alerta, lim.ttc_parcial, lim.ttc_total) == (
        config.AEB_TTC_ALERTA_S, config.AEB_TTC_PARCIAL_S, config.AEB_TTC_TOTAL_S)


def test_filtros_no_kernel_so_com_o_que_a_ecu_usa(dbs):
    ecu = ecu_com(dbs)
    assert sorted(f["can_id"] for f in ecu.bus_veiculo.filtros) == [0x110, 0x121]
    assert sorted(f["can_id"] for f in ecu.bus_radar.filtros) == [0x60A, 0x60B]


# --- eco, ciclo e dreno ------------------------------------------------------------------------

def test_um_0x0a0_por_0x110_com_o_eco_do_contador_mesmo_sem_pedido(dbs):
    ecu = ecu_com(dbs)
    g, _ = log_ccrs.sintetico(30.0, d0=60.0, passos=40)       # alvo parado relativo: nenhum pedido
    reproduzir_em_processo(ecu, g)
    db_v, _, db_d = dbs
    pedidos = decodificar(db_d, ecu.bus_veiculo.enviados, 0x0A0)
    contadores = [db_v.get_message_by_frame_id(0x110).decode(m.data)["VehicleSpeed_Counter"]
                  for _, c, m, _ in g.quadros if m.arbitration_id == 0x110]
    assert len(pedidos) == len(contadores) == 40
    assert [p["AEB_Echo"] for p in pedidos] == contadores
    assert [p["AEB_Request_Counter"] for p in pedidos] == [i % 15 for i in range(40)]
    assert all(p["AEB_Request_CRC"] == 0 and p["AEB_BrakeRequest"] == 0 for p in pedidos)
    # cada 0x0A0 sai logo depois do seu 0x110: na ordem, um a um
    ids = [m.arbitration_id for m in ecu.bus_veiculo.enviados]
    assert ids.count(0x0A1) == 40 // config.AEB_STATUS_A_CADA
    assert ids[:config.AEB_STATUS_A_CADA + 1] == [0x0A0] * config.AEB_STATUS_A_CADA + [0x0A1]


def test_0x0a1_traz_estado_alvo_e_flags(dbs):
    ecu = ecu_com(dbs)
    g, _ = log_ccrs.sintetico(50.0, d0=60.0, picos=True, passos=20)
    reproduzir_em_processo(ecu, g)
    st = decodificar(dbs[2], ecu.bus_veiculo.enviados, 0x0A1)
    assert len(st) == 2
    assert st[-1]["AEB_State"] == L.ESPERA and st[-1]["AEB_TargetID"] == 255   # vrel 0: não é alvo
    assert st[-1]["AEB_TTC"] == pytest.approx(65.535)


def test_drena_o_radar_antes_de_decidir(dbs):
    """A lista do passo está na fila do radar quando o 0x110 chega: tem que ser usada NESTE passo."""
    g, verdade = log_ccrs.sintetico(50.0, d0=40.0)
    por_j = sorted((j, m) for m, j in verdade["listas"].items())
    ecu = ecu_com(dbs)
    usadas = []
    for _, canal, m, _ in g.quadros:
        if canal == config.BARRAMENTOS["vcan"]["radar"]:
            ecu.bus_radar.fila.append(m)
        else:
            s = ecu.ao_quadro_veiculo(m)
            if s is not None:
                usadas.append(s.meas_usada)
    for n, j in enumerate(verdade["j_0x110"]):
        anteriores = [m for jl, m in por_j if jl <= j]
        assert usadas[n] == anteriores[-1], "0x110 do passo %d usou a lista %s" % (j, usadas[n])


def test_pipeline_em_processo_freia_no_instante_esperado(dbs):
    """O mesmo critério do canplayer (latencia.tolerancia_passos), sem o vcan."""
    ecu = ecu_com(dbs)
    g, verdade = log_ccrs.sintetico(80.0, perder_a=1.0, picos=True)
    reproduzir_em_processo(ecu, g)
    db_v, db_r, db_d = dbs
    pedidos = decodificar(db_d, ecu.bus_veiculo.enviados, 0x0A0)
    j_freio = next(verdade["j_0x110"][i] for i, p in enumerate(pedidos) if p["AEB_BrakeRequest"] == 1)
    j_esp, v = latencia.esperado(verdade, config.AEB_TTC_PARCIAL_S)
    tol = latencia.tolerancia_passos(config.AEB_TTC_PARCIAL_S, v, 0.01, 0.2, 0.25)
    assert abs(j_freio - j_esp) <= tol
    i0 = next(i for i, p in enumerate(pedidos) if p["AEB_BrakeRequest"] == 1)
    assert all(p["AEB_BrakeRequest"] == 1 for p in pedidos[i0:]), "o alvo some a 1 m: o pedido não pode cair"


def test_lista_incompleta_e_descartada(dbs):
    ecu = ecu_com(dbs)
    r = radar_mod.Radar(None, 0.01, db=dbs[1])
    obj = {"id": 0, "x": 30.0, "y": 0.0, "vx": -10.0, "vy": 0.0, "dyn": 1, "tipo": "vehicle"}
    q1 = r.quadros_objetos([obj, dict(obj, id=1, x=40.0)])
    r.meas = 1
    q2 = r.quadros_objetos([obj])
    for m in [q1[0], q1[1]] + q2:          # a 1ª lista perde o 2º 0x60B
        ecu.listas.processar(m)
    lista, incompleta = ecu.listas.tomar()
    assert incompleta and lista.meas == 1 and len(lista.objetos) == 1


# --- o processo: main, sinais, códigos -------------------------------------------------------

@pytest.fixture
def sinais_restaurados():
    antes = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    yield
    for s, h in antes.items():
        signal.signal(s, h)


def test_sigterm_repetido_para_e_fecha_os_barramentos(sinais_restaurados, tmp_path):
    chamadas = {"n": 0}

    def recebe(bus):
        chamadas["n"] += 1
        if chamadas["n"] == 3:
            os.kill(os.getpid(), signal.SIGTERM)
            os.kill(os.getpid(), signal.SIGTERM)     # o 2º tem que ser ignorado
        return None
    criados = []

    def fabrica(interface, channel):
        b = FakeBus(ao_receber=recebe if channel == "vcan0" else None)
        criados.append(b)
        return b
    rc = ecu_mod.main(["--log", str(tmp_path / "ecu.jsonl"), "--json", str(tmp_path / "r.json")], fabrica_bus=fabrica)
    assert rc == 0
    assert len(criados) == 2 and all(b.fechado for b in criados)
    assert (tmp_path / "r.json").exists()


def test_erro_no_laco_ainda_fecha_os_barramentos(sinais_restaurados):
    criados = []

    def falha(bus):
        raise RuntimeError("falha no recv")

    def fabrica(interface, channel):
        b = FakeBus(ao_receber=falha if channel == "vcan0" else None)
        criados.append(b)
        return b
    assert ecu_mod.main([], fabrica_bus=fabrica) == ecu_mod.ERRO
    assert all(b.fechado for b in criados)


def test_pai_que_morre_no_meio_para_a_ecu_e_fecha_os_barramentos(sinais_restaurados, monkeypatch, tmp_path):
    """Etapa 6 (ECU órfã): com --pai-pid, a ECU confere o getppid() a cada volta do laço; se o
    pai morreu (a ECU foi adotada), ela sai pelo mesmo caminho do SIGTERM e diz o motivo."""
    pais = iter([4242] * 5 + [1] * 100)      # 1 = adotada pelo init depois do 5º recv
    monkeypatch.setattr(ecu_mod, "_getppid", lambda: next(pais))
    monkeypatch.setattr(ecu_mod, "avisar_quando_o_pai_morrer", lambda sinal=None: True)
    voltas = {"n": 0}

    def conta(bus):
        voltas["n"] += 1
        assert voltas["n"] < 50, "a ECU não percebeu o pai morto"
        return None
    criados = []

    def fabrica(interface, channel):
        b = FakeBus(ao_receber=conta if channel == "vcan0" else None)
        criados.append(b)
        return b
    rc = ecu_mod.main(["--pai-pid", "4242", "--json", str(tmp_path / "r.json")], fabrica_bus=fabrica)
    assert rc == 0 and all(b.fechado for b in criados)
    import json
    assert json.loads((tmp_path / "r.json").read_text())["parada"] == "pai morreu (pid 4242)"


def test_pai_ja_morto_antes_de_comecar_sai_sem_abrir_o_barramento(sinais_restaurados, monkeypatch):
    monkeypatch.setattr(ecu_mod, "_getppid", lambda: 1)
    monkeypatch.setattr(ecu_mod, "avisar_quando_o_pai_morrer", lambda sinal=None: True)

    def fabrica(interface, channel):
        raise AssertionError("abriu o barramento com o pai morto")
    assert ecu_mod.main(["--pai-pid", "4242"], fabrica_bus=fabrica) == ecu_mod.OK


def test_sem_pai_pid_nao_confere_o_pai(sinais_restaurados, monkeypatch):
    monkeypatch.setattr(ecu_mod, "_getppid", lambda: 1)
    monkeypatch.setitem(ecu_mod._parar, "pedido", False)
    assert ecu_mod.deve_parar(None) is False
    assert ecu_mod.deve_parar(4242) is True


def test_prctl_do_linux_liga():
    """O prctl de verdade (só no Linux): liga o PDEATHSIG neste processo e desliga de novo."""
    assert ecu_mod.avisar_quando_o_pai_morrer(signal.SIGTERM) is True
    assert ecu_mod.avisar_quando_o_pai_morrer(0) is True


def test_valuecan_nao_implementado(sinais_restaurados):
    assert ecu_mod.main(["--bus", "valuecan"]) == ecu_mod.BUS_NAO_IMPLEMENTADO


def test_sem_radar_dbc_sai_com_10_antes_de_abrir_o_barramento(sinais_restaurados, monkeypatch):
    monkeypatch.setattr(ecu_mod.radar_mod, "dbc_existe", lambda caminho=None: False)

    def fabrica(interface, channel):
        raise AssertionError("abriu o barramento sem o radar.dbc")
    assert ecu_mod.main([], fabrica_bus=fabrica) == ecu_mod.RADAR_DBC_AUSENTE


# --- log_ccrs ----------------------------------------------------------------------------------

def test_log_do_run_ordem_radar_antes_do_0x110_e_contador_pelo_passo(dbs):
    serie = {"v_kmh": [10.0, 20.0, 30.0, 40.0, 50.0], "gap_m": [50.0, 49.0, 48.0, 47.0, 46.0]}
    hist = [{"meas": 0, "j": 0, "objetos": [{"tipo": "vehicle", "x": 50.0, "y": 0.0, "vx": -3.0, "vy": 0.0,
                                             "dyn": 1, "id": 0}]},
            {"meas": 1, "j": 3, "objetos": []}]
    g, verdade = log_ccrs.do_run({"passo_s": 0.01, "ccrs": {"serie": serie}, "radar": {"historico": hist}},
                                 db_veiculo=dbs[0], db_radar=dbs[1])
    seq = [(j, m.arbitration_id) for _, _, m, j in g.quadros]
    assert seq[:4] == [(0, 0x201), (0, 0x700), (0, 0x60A), (0, 0x60B)]
    i_lista3 = seq.index((3, 0x60A))
    assert seq[i_lista3 + 1] == (3, 0x110), "a lista do passo vem ANTES do 0x110 dele"
    m110 = dbs[0].get_message_by_frame_id(0x110)
    vs = [m110.decode(m.data) for _, _, m, _ in g.quadros if m.arbitration_id == 0x110]
    assert [v["VehicleSpeed_Counter"] for v in vs] == [1, 2, 3, 4, 5]
    assert [v["VehicleSpeed"] for v in vs] == pytest.approx(serie["v_kmh"])
    assert verdade["j_0x110"] == [1, 2, 3, 4, 5] and verdade["listas"] == {0: 0, 1: 3}
    assert verdade["passos"][0]["ttc_s"] == pytest.approx(50.0 / (10.0 / 3.6))
    texto = g.texto().splitlines()
    assert texto[0].startswith("(1700000000.000000) vcan2 201#")


def test_sintetico_objeto_entra_no_alcance_e_some_perto():
    g, verdade = log_ccrs.sintetico(80.0, perder_a=1.0)
    assert verdade["info"]["d0_m"] > config.RADAR_ALCANCE_M
    db_r = radar_mod.carregar_dbc()
    m = db_r.get_message_by_frame_id(0x60A)
    nofs = [m.decode(x.data)["Obj_NofObjects"] for _, _, x, _ in g.quadros if x.arbitration_id == 0x60A]
    assert nofs[0] == 0 and 1 in nofs and nofs[-1] == 0


# --- latencia (análise da captura) -------------------------------------------------------------

def test_tolerancia_pelas_resolucoes_do_dbc():
    # 50 km/h, TTC 2,0 s: (2,0·0,125 + 0,1) / 13,89 = 25,2 ms -> 3 passos + 1
    assert latencia.tolerancia_passos(2.0, 50 / 3.6, 0.01, 0.2, 0.25) == 4
    assert latencia.tolerancia_passos(1.4, 50 / 3.6, 0.01, 0.2, 0.25) == 3


def _q(db, fid, valores, t, canal="vcan0"):
    m = db.get_message_by_frame_id(fid)
    v = {s.name: 0 for s in m.signals}
    v.update(valores)
    return (t, canal, fid, m.encode(v))


def test_parear_conta_sem_resposta_e_eco_errado(dbs):
    db_v, _, db_d = dbs
    q = [_q(db_v, 0x110, {"VehicleSpeed_Counter": 1}, 1.000), _q(db_d, 0x0A0, {"AEB_Echo": 1}, 1.0005),
         _q(db_v, 0x110, {"VehicleSpeed_Counter": 2}, 1.010),                                     # sem resposta
         _q(db_v, 0x110, {"VehicleSpeed_Counter": 3}, 1.020), _q(db_d, 0x0A0, {"AEB_Echo": 9}, 1.0203),  # eco errado
         _q(db_v, 0x110, {"VehicleSpeed_Counter": 4}, 1.030), _q(db_d, 0x0A0, {"AEB_Echo": 4}, 1.0302)]
    pares, eco_errado, sem_resposta, n = latencia.parear(
        q, db_v.get_message_by_frame_id(0x110), db_d.get_message_by_frame_id(0x0A0), "vcan0")
    assert n == 4 and eco_errado == 1 and sem_resposta == 2 and len(pares) == 2
    assert [round(t2 - t1, 6) for _, t1, t2, _ in pares] == [0.0005, 0.0002]


def test_ordem_pega_lista_que_chega_depois_do_0x110(dbs):
    db_v, db_r, _ = dbs
    verdade = {"j_0x110": [1, 2], "listas": {"0": 1, "1": 2}}
    q = [_q(db_r, 0x60A, {"Obj_MeasCounter": 0}, 1.000, "vcan2"), _q(db_v, 0x110, {}, 1.001),
         _q(db_v, 0x110, {}, 1.011), _q(db_r, 0x60A, {"Obj_MeasCounter": 1}, 1.0115, "vcan2")]
    o = latencia.ordem_das_listas(q, verdade, db_r.get_message_by_frame_id(0x60A), "vcan0", "vcan2")
    assert o["comparadas"] == 2 and o["depois_do_0x110"] == 1 and o["exemplos"][0]["meas"] == 1
