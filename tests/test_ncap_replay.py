"""ncap/replay.py com cliente e mundo falsos (sem CARLA).

O ponto central: o replay nunca deixa o servidor síncrono nem com atores sobrando (também no
Ctrl+C), recusa um mapa diferente do da gravação (código 12, sem replay_file: seria um
load_world) e marca o T0 e o impacto no tempo certo. REPLAY_PATH aponta para mutantes.
"""
import json
import signal
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar

replay = carregar("replay", "REPLAY_PATH")

# cabeçalho real do show_recorder_file_info (gravação de 2026-12-08, CCRs 50 km/h)
INFO = ("Version: 1\nMap: Town04\nDate: 12/08/26 18:04:44\n\nFrame 1 at 0 seconds\n"
        " Create 1: spectator (0) at (13884.9, -17174.8, 290.096)\n...\n"
        "Frame 1285 at 12.84 seconds\n Collision id 0 between 124 (hero)  with 126\n\n"
        "Frames: 1285\nDuration: 12.84 seconds\n")
GRAVACAO = {"arquivo": None, "mapa": "Town04", "passo_s": 0.01, "frame_inicio": 90961, "frame0": 90963,
            "ego_id": 124, "alvo_id": 126, "t0_passo": 882, "impacto_passo": 1283,
            "impacto_v_kmh": 50.4897519399514, "veredito": "reprovado"}


@pytest.fixture(autouse=True)
def carla_falso(monkeypatch):
    monkeypatch.setattr(replay, "carla", SimpleNamespace(
        command=SimpleNamespace(DestroyActor=lambda i: ("destroy", i)),
        Location=lambda **k: k, Color=lambda *a: a))


@pytest.fixture(autouse=True)
def sinais_intactos():
    antes = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield
    for s, h in antes.items():
        signal.signal(s, h)


class Ator:
    def __init__(self, ident, type_id, role=""):
        self.id, self.type_id, self.attributes = ident, type_id, {"role_name": role}

    def get_transform(self):
        return SimpleNamespace(location=SimpleNamespace(x=0.0, y=0.0, z=0.0))


class Mundo:
    def __init__(self, sincrono=False, mapa="Carla/Maps/Town04", sobras=(), interromper_no_tick=None):
        self.sincrono, self.mapa, self.atores = sincrono, mapa, list(sobras)
        self.elapsed, self.ticks, self.desenhos = 0.0, 0, []
        self.interromper_no_tick = interromper_no_tick
        self.debug = SimpleNamespace(draw_string=lambda loc, texto, **k: self.desenhos.append(texto))

    def get_settings(self):
        return SimpleNamespace(synchronous_mode=self.sincrono)

    def get_map(self):
        return SimpleNamespace(name=self.mapa)

    def get_actors(self):
        return list(self.atores)

    def wait_for_tick(self, timeout=None):
        self.ticks += 1
        if self.interromper_no_tick == self.ticks:
            raise KeyboardInterrupt
        self.elapsed += 0.05
        return SimpleNamespace(timestamp=SimpleNamespace(elapsed_seconds=self.elapsed))


class Cliente:
    """Como o 0.9.15 medido: o replay cria o ego e o alvo; o stop_replayer(False) depois do fim
    natural NÃO os remove (destruir_no_stop=False); só o DestroyActor pelo id remove."""
    def __init__(self, mundo, info=INFO, destruir_no_stop=False, destroy_falha=False):
        self.mundo, self.info, self.chamadas = mundo, info, []
        self.destruir_no_stop, self.destroy_falha = destruir_no_stop, destroy_falha

    def set_timeout(self, t):
        pass

    def get_world(self):
        return self.mundo

    def show_recorder_file_info(self, arq, tudo):
        self.chamadas.append(("info", arq))
        return self.info

    def set_replayer_time_factor(self, f):
        self.chamadas.append(("fator", f))

    def replay_file(self, arq, inicio, duracao, follow_id, *a):
        self.chamadas.append(("replay_file", arq, inicio, duracao, follow_id))
        self.mundo.atores += [Ator(124, "vehicle.lincoln.mkz_2020", "hero"), Ator(126, "vehicle.lincoln.mkz_2020", "alvo")]
        return "Replaying File: %s" % arq

    def stop_replayer(self, keep_actors):
        self.chamadas.append(("stop_replayer", keep_actors))
        if self.destruir_no_stop and not keep_actors:
            self.mundo.atores = []

    def apply_batch_sync(self, cmds):
        self.chamadas.append(("batch", cmds))
        if not self.destroy_falha:
            ids = {i for _, i in cmds}
            self.mundo.atores = [a for a in self.mundo.atores if a.id not in ids]
        return [SimpleNamespace(error="" if not self.destroy_falha else "falhou") for _ in cmds]


@pytest.fixture
def gravacao(tmp_path):
    arq = tmp_path / "ccrs.log"
    arq.write_bytes(b"gravacao")
    g = dict(GRAVACAO, arquivo=str(arq))
    (tmp_path / "ccrs.log.json").write_text(json.dumps({"gravacao": g}), encoding="utf-8")
    return str(arq)


def opcoes(arq, *extra):
    return replay.argumentos([arq] + list(extra))


def test_tempo_dos_passos_bate_com_a_gravacao_real():
    # medido: colisão no "Frame 1285 at 12.84 seconds" da gravação; impacto no passo 1283
    assert replay.tempo_do_passo(GRAVACAO, 1283) == pytest.approx(12.84)
    assert replay.tempo_do_passo(GRAVACAO, 882) == pytest.approx(8.83)
    assert [t for t, _ in replay.marcas(GRAVACAO)] == [pytest.approx(8.83), pytest.approx(12.84)]
    assert replay.inicio_do_replay(GRAVACAO, "t0") == pytest.approx(8.83 - 1.0)
    assert replay.inicio_do_replay(GRAVACAO, "inicio") == 0.0


def test_mapa_e_duracao_do_cabecalho():
    assert replay.mapa_da_gravacao(INFO) == "Town04" and replay.duracao_da_gravacao(INFO) == 12.84
    assert replay.mapa_da_gravacao("Map: /Game/Carla/Maps/Town01.Town01\n") == "Town01"
    assert replay.mapa_da_gravacao("File /x.log not found on server") is None


def test_replay_segue_o_ego_marca_t0_e_impacto_e_termina_limpo(gravacao):
    m = Mundo()
    c = Cliente(m)
    res = replay.reproduzir(c, opcoes(gravacao, "--fator", "2"), log=lambda *a: None)
    assert ("replay_file", gravacao, 0.0, 0.0, 124) in c.chamadas       # follow_id = o ego
    assert ("fator", 2.0) in c.chamadas
    assert [x["vista"] for x in res["marcas"]] == [True, True]
    assert m.desenhos == ["T0 (passo 882, TTC 4 s)", "IMPACTO (passo 1283, 50.49 km/h)"]
    assert ("stop_replayer", False) in c.chamadas
    assert res["fim"] == {"parado": True, "sincrono": False, "sobras": [], "destruidos_pelo_id": [124, 126]}


def test_stop_replayer_sem_manter_os_atores(gravacao):
    """Com um replayer que remove no stop_replayer(False), nada sobra para destruir pelo id."""
    m = Mundo()
    c = Cliente(m, destruir_no_stop=True)
    res = replay.reproduzir(c, opcoes(gravacao), log=lambda *a: None)
    assert [x for x in c.chamadas if x[0] == "stop_replayer"] == [("stop_replayer", False)]
    assert res["fim"]["sobras"] == [] and res["fim"]["destruidos_pelo_id"] == []


def test_a_partir_do_t0(gravacao):
    c = Cliente(Mundo())
    replay.reproduzir(c, opcoes(gravacao, "--a-partir", "t0"), log=lambda *a: None)
    chamada = next(x for x in c.chamadas if x[0] == "replay_file")
    assert chamada[2] == pytest.approx(7.83)


def test_servidor_sincrono_recusa_sem_replay(gravacao):
    c = Cliente(Mundo(sincrono=True))
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.SERVIDOR_SINCRONO == 3
    assert not any(x[0] == "replay_file" for x in c.chamadas)


def test_mapa_diferente_recusa_com_12_sem_replay_file(gravacao, capsys):
    c = Cliente(Mundo(mapa="Carla/Maps/Town01"))
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.MAPA_DA_GRAVACAO == 12
    assert not any(x[0] in ("replay_file", "fator") for x in c.chamadas)
    assert "load_world" in capsys.readouterr().err


def test_codigo_12_nao_repete_os_outros():
    import ncap.run as run_real
    existentes = {run_real.OK, run_real.ERRO, run_real.BUS_NAO_IMPLEMENTADO, run_real.SERVIDOR_SINCRONO,
                  run_real.BUS_INDISPONIVEL, run_real.RETA_INSUFICIENTE, run_real.COLISAO, run_real.CCRS_REPROVADO,
                  run_real.CCRS_INVALIDO, run_real.MAPA_ERRADO, run_real.RADAR_DBC_AUSENTE,
                  run_real.SERVIDOR_COM_JANELA, run_real.INTERROMPIDO}
    assert replay.MAPA_DA_GRAVACAO == run_real.MAPA_DA_GRAVACAO == 12 and 12 not in existentes


def test_gravacao_ou_relatorio_ausente(tmp_path):
    c = Cliente(Mundo())
    assert replay.main([str(tmp_path / "nao.log")], fabrica_cliente=lambda *a: c) == replay.ERRO
    (tmp_path / "so.log").write_bytes(b"x")
    assert replay.main([str(tmp_path / "so.log")], fabrica_cliente=lambda *a: c) == replay.ERRO
    assert not any(x[0] == "replay_file" for x in c.chamadas)


def test_servidor_nao_le_a_gravacao(gravacao):
    c = Cliente(Mundo(), info="File %s not found on server" % gravacao)
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.ERRO


def test_sobras_antes_do_replay_recusam(gravacao):
    c = Cliente(Mundo(sobras=[Ator(9, "vehicle.audi.tt")]))
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.ERRO
    assert not any(x[0] == "replay_file" for x in c.chamadas)


def test_ctrl_c_no_meio_para_o_replay_e_limpa(gravacao):
    m = Mundo(interromper_no_tick=10)
    c = Cliente(m)
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.INTERROMPIDO
    assert ("stop_replayer", False) in c.chamadas and m.atores == []


def test_sobras_no_fim_dao_erro(gravacao, capsys):
    c = Cliente(Mundo(), destroy_falha=True)
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.ERRO
    assert "não ficou limpo" in capsys.readouterr().err


def test_main_ok_grava_o_resultado(gravacao, tmp_path):
    saida = tmp_path / "res.json"
    assert replay.main([gravacao, "--saida", str(saida)], fabrica_cliente=lambda *a: Cliente(Mundo())) == replay.OK
    res = json.loads(saida.read_text(encoding="utf-8"))
    assert res["fps_servidor"] > 0 and res["fim"]["sobras"] == []


def test_caminho_relativo_vai_para_as_gravacoes_e_fica_absoluto(tmp_path, monkeypatch):
    import os
    monkeypatch.chdir(tmp_path)
    assert replay.argumentos(["a.log"]).arq == str(tmp_path / replay.config.GRAVACOES_DIR / "a.log")
    assert os.path.isabs(replay.argumentos(["x/a.log"]).arq)


def test_stop_replayer_false_remove_os_atores_quando_a_limpeza_pelo_id_falha(gravacao):
    """Pelo EFEITO: se o DestroyActor pelo id falhar, só o stop_replayer(False) remove os carros
    do replay. Com keep_actors=True, eles sobrariam e o replay sairia com 1."""
    m = Mundo()
    c = Cliente(m, destruir_no_stop=True, destroy_falha=True)
    assert replay.main([gravacao], fabrica_cliente=lambda *a: c) == replay.OK
    assert m.atores == [] and not any(x[0] == "batch" for x in c.chamadas)
