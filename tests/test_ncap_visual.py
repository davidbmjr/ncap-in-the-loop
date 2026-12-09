"""--visual e --gravar do ncap.run e o painel (ncap/visual.py), sem CARLA nem vcan.

O ponto central: o visual e a gravação NÃO mudam a simulação (mesma série do CCRs com e sem
eles), a gravação começa antes do ego e termina no limpar (também no Ctrl+C), o caminho é
absoluto, e o painel mostra o que a ECU vê no CAN (TTC = DistLong / -VrelLong).
VISUAL_PATH / RUN_PATH apontam para mutantes (validacao/visual.sh).
"""
import json
import os
import re
import warnings
from types import SimpleNamespace

import can
import pytest

from carregar_ncap import carregar
from test_ncap_ccrs import MundoCCRs, transform_falso  # noqa: F401
from test_ncap_radar import MundoRadar

visual = carregar("visual", "VISUAL_PATH")
run = carregar("run", "RUN_PATH")
config = visual.config


@pytest.fixture(autouse=True)
def visual_do_run(monkeypatch):
    monkeypatch.setattr(run, "visual_mod", visual)    # com VISUAL_PATH, o run.py usa o mutante
    # o aviso "sem janela" consulta o pgrep da máquina: aqui, um servidor com janela
    monkeypatch.setattr(run.servidor_local, "estado", lambda *a, **k: {
        "linha": "1 /x/CarlaUE4-Linux-Shipping CarlaUE4 -quality-level=Low", "avisos": [], "processos": [],
        "uso": None})


def radar_db():
    if not visual.radar_mod.dbc_existe():
        msg = "%s ausente (fora do git; copie à mão): teste pulado" % config.DBC_RADAR
        warnings.warn(msg)
        pytest.skip(msg)
    return visual.radar_mod.carregar_dbc()


# --- falsos ---------------------------------------------------------------------------------

class FilaBus:
    """Bus falso que só recebe: devolve as mensagens da fila, depois None."""
    def __init__(self, msgs=()):
        self.fila, self.filtros = list(msgs), None

    def recv(self, timeout=None):
        return self.fila.pop(0) if self.fila else None

    def set_filters(self, f):
        self.filtros = f


class Rede:
    """vcan falso com loopback: o que um socket envia chega aos OUTROS sockets do canal."""
    def __init__(self):
        self.sockets, self.fechados = [], []

    def fabrica(self, interface, channel):
        rede = self

        class Sock:
            def __init__(self):
                self.channel, self.fila, self.filtros = channel, [], None
                self.channel_info = "falso %s" % channel

            def send(self, msg):
                for s in rede.sockets:
                    if s is not self and s.channel == self.channel:
                        s.fila.append(msg)

            def recv(self, timeout=None):
                return self.fila.pop(0) if self.fila else None

            def set_filters(self, f):
                self.filtros = f

            def shutdown(self):
                rede.fechados.append(self.channel)
        s = Sock()
        self.sockets.append(s)
        return s


class Snap(list):
    frame = 0


class MundoVisual(MundoRadar):
    def __init__(self, *a, tick_interrompido=None, **k):
        super().__init__(*a, **k)
        self.eventos, self.desenhos, self.camera = [], [], []
        self.tick_interrompido = tick_interrompido
        mundo = self
        self.debug = SimpleNamespace(draw_string=lambda loc, texto, **kw: mundo.desenhos.append((texto, kw)))
        self.espectador = SimpleNamespace(set_transform=lambda t: mundo.camera.append(t))

    def get_spectator(self):
        return self.espectador

    def get_snapshot(self):
        s = Snap([None] * (len(self.carros) + len(self.sensores)))
        s.frame = self.frame
        return s

    def try_spawn_actor(self, bp, tr):
        self.eventos.append("spawn %s" % bp.nome)
        return super().try_spawn_actor(bp, tr)

    def tick(self):
        if self.tick_interrompido and self.frame + 1 == self.tick_interrompido:
            raise KeyboardInterrupt
        return super().tick()


class ClienteVisual:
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

    def start_recorder(self, arq, *a):
        self.mundo.eventos.append(("start_recorder", arq))
        open(arq, "wb").write(b"gravacao")

    def stop_recorder(self):
        self.mundo.eventos.append(("stop_recorder", any(c.destruido for c in self.mundo.carros)))

    def apply_batch_sync(self, cmds):
        return []


def rodar(mundo, *extra, **kw):
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50"] + list(extra))
    return run.executar(ClienteVisual(mundo), op, log=kw.pop("log", lambda *a: None), **kw)


# --- painel (o que a ECU vê no CAN) ------------------------------------------------------------

def msg_veiculo(db, v_kmh):
    m = db.get_message_by_frame_id(0x110)
    dados = {s.name: 0 for s in m.signals}
    dados["VehicleSpeed"] = v_kmh
    return can.Message(arbitration_id=0x110, data=m.encode(dados), is_extended_id=False)


def msgs_radar(db, objetos):
    st = db.get_message_by_frame_id(0x60A)
    d = {s.name: 0 for s in st.signals}
    d["Obj_NofObjects"] = len(objetos)
    saida = [can.Message(arbitration_id=0x60A, data=st.encode(d, strict=False), is_extended_id=False)]
    ge = db.get_message_by_frame_id(0x60B)
    for k, (dl, dlat, vrel) in enumerate(objetos):
        d = {s.name: 0 for s in ge.signals}
        d.update(Obj_ID=k, Obj_DistLong=dl, Obj_DistLat=dlat, Obj_VrelLong=vrel)
        saida.append(can.Message(arbitration_id=0x60B, data=ge.encode(d, strict=False), is_extended_id=False))
    return saida


@pytest.mark.parametrize("dist, vrel, esperado", [
    (40.0, -10.0, 4.0),        # aproximando: TTC = 40 / 10
    (40.0, 0.0, None),         # parado em relação ao ego
    (40.0, 5.0, None),         # afastando
    (40.0, -0.2, None),        # abaixo de 1 LSB do VrelLong
    (None, -10.0, None),       # sem objeto
])
def test_ttc(dist, vrel, esperado):
    assert visual.ttc_s(dist, vrel) == (pytest.approx(esperado) if esperado else None)


def test_painel_le_a_velocidade_e_o_objeto_mais_perto_do_can():
    db = radar_db()
    painel = visual.Painel(None, None, db_radar=db)
    painel.buses = [FilaBus([msg_veiculo(painel.db_veiculo, 50.49)]),
                    FilaBus(msgs_radar(db, [(80.0, 3.0, -2.0), (40.0, 0.2, -10.0)]))]
    painel.drenar()
    l = painel.leitura()
    assert l["v_kmh"] == pytest.approx(50.49) and l["dist_long_m"] == pytest.approx(40.0, abs=0.2)
    assert l["ttc_s"] == pytest.approx(4.0, abs=0.03)
    assert painel.texto() == "ego 50,5 km/h | DistLong 40,0 m | TTC 4,00 s"


def test_lista_incompleta_nao_substitui_a_anterior_e_lista_vazia_limpa():
    db = radar_db()
    painel = visual.Painel(None, None, db_radar=db)
    painel.buses = [FilaBus(msgs_radar(db, [(40.0, 0.0, -10.0)]) + msgs_radar(db, [(30.0, 0.0, -10.0),
                                                                                  (60.0, 0.0, -10.0)])[:2])]
    painel.drenar()
    assert painel.mais_perto()[0] == pytest.approx(40.0, abs=0.2) and painel.listas == 1
    painel.buses = [FilaBus(msgs_radar(db, []))]
    painel.drenar()
    assert painel.mais_perto() is None and painel.leitura()["ttc_s"] is None
    assert painel.texto() == "ego — km/h | DistLong — m | TTC — s"


def test_no_contato_a_distancia_negativa_ainda_aparece():
    db = radar_db()
    painel = visual.Painel(None, None, db_radar=db)
    painel.buses = [FilaBus(msgs_radar(db, [(-0.2, 0.0, -14.0)]))]
    painel.drenar()
    assert painel.mais_perto()[0] == pytest.approx(-0.2, abs=0.2)


def test_filtros_so_do_que_o_painel_decodifica():
    db = radar_db()
    bv, br = FilaBus(), FilaBus()
    visual.Painel(bv, br, db_radar=db)
    assert [f["can_id"] for f in bv.filtros] == [0x110]
    assert sorted(f["can_id"] for f in br.filtros) == [0x60A, 0x60B]


def test_sem_radar_nao_carrega_o_radar_dbc(monkeypatch):
    def nao(*a):
        raise AssertionError("carregou o radar.dbc sem o barramento do radar")
    monkeypatch.setattr(visual.radar_mod, "carregar_dbc", nao)
    assert visual.Painel(FilaBus(), None).db_radar is None


@pytest.mark.parametrize("yaw, dx, dy", [(0.0, -8.0, 0.0), (90.0, 0.0, -8.0), (180.0, 8.0, 0.0)])
def test_camera_atras_do_ego_no_rumo_dele(yaw, dx, dy):
    x, y, z, pitch, yaw_c = visual.camera_atras(100.0, 50.0, 1.0, yaw)
    assert (x - 100.0, y - 50.0) == (pytest.approx(dx, abs=1e-9), pytest.approx(dy, abs=1e-9))
    assert z == pytest.approx(1.0 + config.VISUAL_CAMERA[1]) and pitch == config.VISUAL_CAMERA[2] and yaw_c == yaw


# --- opções ---------------------------------------------------------------------------------

def test_visual_forca_renderizacao_e_recusa_realtime_e_desligar():
    assert run.argumentos(["--visual"]).renderizacao == "manter"
    assert run.argumentos([]).renderizacao == "desligar"
    assert run.argumentos(["--renderizacao", "manter"]).renderizacao == "manter"
    for extra in (["--realtime"], ["--renderizacao", "desligar"]):
        with pytest.raises(SystemExit):
            run.argumentos(["--visual"] + extra)


def test_caminho_da_gravacao_e_sempre_absoluto(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run.caminho_gravacao("a.log") == str(tmp_path / config.GRAVACOES_DIR / "a.log")
    assert run.caminho_gravacao("x/a.log") == str(tmp_path / "x" / "a.log")
    assert run.caminho_gravacao("/abs/a.log") == "/abs/a.log"
    for arq in ("a.log", "x/a.log", "../a.log"):
        assert os.path.isabs(run.caminho_gravacao(arq))


# --- integração com o run.py (CCRs num mundo falso) ---------------------------------------------

CAMPOS = ("passo", "v_kmh", "gap_m", "lateral_m")


def test_visual_e_gravacao_nao_mudam_a_simulacao(tmp_path):
    base = rodar(MundoVisual())
    m = MundoVisual()
    r = rodar(m, "--visual", "--gravar", str(tmp_path / "g.log"))
    for k in CAMPOS:
        assert r["ccrs"]["serie"][k] == base["ccrs"]["serie"][k]
    assert r["ccrs"]["impacto"] == base["ccrs"]["impacto"] and r["ccrs"]["veredito"] == base["ccrs"]["veredito"]
    assert r["ccrs"]["t0"] == base["ccrs"]["t0"]
    assert m.aplicadas[0] == (True, 0.01, False), "o --visual tem que manter a renderização"
    assert m.camera and m.desenhos


def test_gravacao_comeca_antes_do_ego_e_termina_antes_de_destruir(tmp_path):
    m = MundoVisual()
    r = rodar(m, "--gravar", str(tmp_path / "g.log"))
    inicio = m.eventos.index(("start_recorder", str(tmp_path / "g.log")))
    assert inicio < m.eventos.index("spawn %s" % config.EGO_BLUEPRINT)
    assert m.eventos[-1] == ("stop_recorder", False), "stop_recorder depois de destruir os atores"
    g = r["gravacao"]
    assert g["arquivo"] == str(tmp_path / "g.log") and os.path.isabs(g["arquivo"])
    assert g["ego_id"] == m.carros[0].id and g["alvo_id"] == m.carros[1].id
    assert g["impacto_passo"] == r["ccrs"]["impacto"]["passo"] and g["t0_passo"] == r["ccrs"]["t0"]["passo"]
    assert g["frame0"] - g["frame_inicio"] == 2 and g["tamanho_bytes"] == len(b"gravacao")
    assert "criterio_laco" in r and r["criterio_laco"].get("aplica") is not False   # --gravar sozinho: D1 vale


def test_ctrl_c_encerra_a_gravacao_e_restaura(tmp_path):
    m = MundoVisual(tick_interrompido=300)
    with pytest.raises(KeyboardInterrupt):
        rodar(m, "--visual", "--gravar", str(tmp_path / "g.log"))
    assert ("stop_recorder", False) in m.eventos
    assert m.aplicadas[-1] == (False, None, False) and all(c.destruido for c in m.carros)


def test_visual_fica_fora_do_tempo_medido_e_d1_nao_se_aplica():
    relogio = SimpleNamespace(t=0.0)
    m = MundoVisual()

    def mover_camera(t):              # a câmera "custa" 1 s: não pode aparecer no laço
        relogio.t += 1.0
        m.camera.append(t)
    m.espectador.set_transform = mover_camera
    r = rodar(m, "--visual", relogio=lambda: relogio.t)
    assert r["laco"]["max_ms"] < 1000.0
    assert r["criterio_laco"] == {"aplica": False, "motivo": "--visual: renderização ligada (~20 ms/tick)"}
    assert "D1 não se aplica (--visual)" in run.descrever(r)
    n = r["visual"]["ticks_extras_no_fim"]
    assert n == round(config.VISUAL_SEGURAR_S / 0.01)
    assert m.desenhos[-1][0].startswith("REPROVADO")


def test_aviso_quando_o_servidor_nao_tem_janela(monkeypatch):
    msgs = []
    monkeypatch.setattr(run.servidor_local, "estado", lambda *a, **k: {
        "linha": "1 /x/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen", "avisos": [], "processos": [],
        "uso": None})
    rodar(MundoVisual(), "--visual", log=msgs.append)
    assert any("não haverá nada para ver" in x for x in msgs)
    msgs.clear()
    rodar(MundoVisual(), log=msgs.append)
    assert not any("não haverá nada para ver" in x for x in msgs)


def test_main_visual_mostra_o_que_a_ecu_ve_no_can_e_grava_o_json_ao_lado(tmp_path):
    """Pelo main, com um vcan falso com loopback: o painel lê do CAN os quadros que a ponte e
    o radar enviaram, e o TTC desenhado é DistLong / -VrelLong."""
    radar_db()
    rede, m = Rede(), MundoVisual()
    arq = str(tmp_path / "g.log")
    rc = run.main(["--cenario", "ccrs", "--velocidade", "50", "--visual", "--gravar", arq],
                  fabrica_cliente=lambda *a: ClienteVisual(m), fabrica_bus=rede.fabrica)
    assert rc == run.CCRS_REPROVADO
    assert sorted(rede.fechados) == ["vcan0", "vcan0", "vcan2", "vcan2"]
    r = json.load(open(arq + ".json", encoding="utf-8"))
    assert r["gravacao"]["arquivo"] == arq and r["visual"]["listas_radar"] > 100
    assert r["visual"]["quadros_lidos"]["0x110"] > 1000
    ttcs = 0
    for texto, _ in m.desenhos[:-1]:
        v = re.search(r"ego ([0-9,]+) km/h \| DistLong ([0-9,-]+) m \| TTC ([0-9,]+) s", texto)
        if v:
            vel, dist, ttc = (float(x.replace(",", ".")) for x in v.groups())
            assert vel == pytest.approx(50.5, abs=0.6)
            assert ttc == pytest.approx(dist / (vel / 3.6), rel=0.03, abs=0.02)
            ttcs += 1
    assert ttcs > 50, "o TTC não apareceu no texto"
