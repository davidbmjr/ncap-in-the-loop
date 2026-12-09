"""ncap/run.py com cliente, mundo e atores falsos (sem CARLA).

O ponto central: as configurações originais do mundo SEMPRE voltam no fim,
também no Ctrl+C, no SIGTERM e quando destruir o ego falha. RUN_PATH aponta
para outra versão do run.py (o validacao/etapa-1.sh usa mutantes).
"""
import copy
import json
import signal
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from lote_falso import LoteFalso
from ncap import barramento

run = carregar("run", "RUN_PATH")


# --- falsos ---------------------------------------------------------------------------

class Settings:
    def __init__(self, synchronous_mode=False, fixed_delta_seconds=None, no_rendering_mode=False):
        self.synchronous_mode = synchronous_mode
        self.fixed_delta_seconds = fixed_delta_seconds
        self.no_rendering_mode = no_rendering_mode

    def tupla(self):
        return (self.synchronous_mode, self.fixed_delta_seconds, self.no_rendering_mode)


class Vetor:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z

    def distance(self, outro):
        return ((self.x - outro.x) ** 2 + (self.y - outro.y) ** 2 + (self.z - outro.z) ** 2) ** 0.5


class Waypoint:
    def __init__(self, yaw, curva=0.0):
        self.transform = SimpleNamespace(rotation=SimpleNamespace(yaw=yaw))
        self.curva = curva          # graus de guinada por metro (0 = reta infinita)

    def next(self, d):
        return [Waypoint(self.transform.rotation.yaw + self.curva * d, self.curva)]


class Sensor:
    """sensor.other.collision falso: o Mundo chama o callback no tick da colisão."""
    def __init__(self, mundo, bp, pai):
        self.mundo, self.bp, self.pai = mundo, bp, pai
        self.callback, self.is_listening, self.destruido, self.parado = None, False, False, False

    def listen(self, cb):
        self.callback, self.is_listening = cb, True

    def stop(self):
        self.parado, self.is_listening = True, False

    def destroy(self):
        self.destruido = True


class Ator:
    def __init__(self, mundo, bp, ponto):
        self.mundo, self.bp, self.ponto = mundo, bp, ponto
        self.id = 42
        self.controles = []
        self.destruido = False

    def apply_control(self, c):
        self.controles.append(c)

    def get_location(self):
        return Vetor(x=float(self.mundo.ticks))

    def get_velocity(self):
        # cresce com os ticks: o teste da ordem do laço vê de qual tick veio o estado enviado
        return Vetor(x=float(self.mundo.ticks), y=0.0)

    # o que a ponte (Etapa 2) lê
    def get_transform(self):
        return SimpleNamespace(get_forward_vector=lambda: Vetor(1.0, 0.0, 0.0),
                               get_right_vector=lambda: Vetor(0.0, 1.0, 0.0))

    def get_angular_velocity(self):
        return Vetor()

    def get_acceleration(self):
        return Vetor()

    def get_control(self):
        return SimpleNamespace(throttle=0.0, steer=0.0, brake=0.0, hand_brake=False, reverse=False,
                               manual_gear_shift=False, gear=1)

    def get_light_state(self):
        return 0

    def get_physics_control(self):
        roda = SimpleNamespace(position=Vetor(0.0, -80.0, 0.0), max_steer_angle=70.0)
        roda2 = SimpleNamespace(position=Vetor(0.0, 80.0, 0.0), max_steer_angle=70.0)
        return SimpleNamespace(wheels=[roda, roda2, roda, roda2])

    def destroy(self):
        if self.mundo.falha_no_destroy:
            raise RuntimeError("destroy falhou")
        self.destruido = True


class Mundo:
    def __init__(self, settings=None, mapa="Carla/Maps/Town04", falha_no_tick=None, falha_no_destroy=False,
                 curva=0.0, colisao_no_tick=None):
        self.curva = curva
        self.colisao_no_tick = colisao_no_tick
        self.sensores = []
        self.settings = settings or Settings()
        self.aplicadas = []
        self.ticks = 0
        self.falha_no_tick = falha_no_tick      # (número do tick, exceção)
        self.falha_no_destroy = falha_no_destroy
        self.atores = []
        self.nome_mapa = mapa

    def get_settings(self):
        return copy.copy(self.settings)

    def apply_settings(self, s):
        self.settings = copy.copy(s)
        self.aplicadas.append(s.tupla())

    def tick(self):
        self.ticks += 1
        if self.falha_no_tick and self.ticks == self.falha_no_tick[0]:
            raise self.falha_no_tick[1]
        if self.colisao_no_tick and self.ticks == self.colisao_no_tick:
            for s in self.sensores:
                if s.callback:
                    s.callback(SimpleNamespace(frame=self.ticks, other_actor=SimpleNamespace(id=7, type_id="static.guardrail")))
        return self.ticks

    def get_map(self):
        pontos = [SimpleNamespace(location="p0"), SimpleNamespace(location="p1")]
        return SimpleNamespace(name=self.nome_mapa, get_spawn_points=lambda: pontos,
                               get_waypoint=lambda loc: Waypoint(0.0, self.curva))

    def get_blueprint_library(self):
        def find(nome):
            bp = SimpleNamespace(nome=nome, atributos={})
            bp.set_attribute = lambda k, v: bp.atributos.__setitem__(k, v)
            return bp
        return SimpleNamespace(find=find)

    def spawn_actor(self, bp, transform, attach_to=None):
        s = Sensor(self, bp, attach_to)
        self.sensores.append(s)
        return s

    def try_spawn_actor(self, bp, ponto):
        a = Ator(self, bp, ponto)
        self.atores.append(a)
        return a


class Cliente(LoteFalso):
    def veiculos(self):
        return self.mundo.atores

    def __init__(self, mundo):
        self.mundo = mundo
        self.mapas_carregados = []

    def get_world(self):
        return self.mundo

    def load_world(self, nome):
        self.mapas_carregados.append(nome)
        self.mundo.nome_mapa = "Carla/Maps/" + nome
        return self.mundo

    def set_timeout(self, t):
        pass

    def get_server_version(self):
        return "0.9.15"

    def get_client_version(self):
        return "0.9.15"


ORIGINAL = Settings(False, None, False)


def opcoes(*extra):
    return run.argumentos(["--passos", "30", "--aquecimento", "5"] + list(extra))


def executar(mundo, *extra, **kw):
    return run.executar(Cliente(mundo), opcoes(*extra), log=lambda *a: None, **kw)


@pytest.fixture(autouse=True)
def sinais_intactos():
    antes = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield
    for s, h in antes.items():
        signal.signal(s, h)


# --- execução normal -------------------------------------------------------------------

def test_sincrono_com_o_passo_e_sem_renderizacao_e_restaura_no_fim():
    m = Mundo(Settings(False, None, False))
    r = executar(m)
    assert m.aplicadas[0] == (True, 0.010, True)
    assert m.aplicadas[-1] == ORIGINAL.tupla(), "as configurações originais não voltaram"
    assert m.settings.synchronous_mode is False
    assert m.ticks == 31                       # 1 tick para o ego existir + 30 medidos
    assert r["tick"]["n"] == 25                # 30 - 5 de aquecimento
    assert len(r["amostras_ms"]) == 30
    assert r["passo_s"] == 0.010 and r["mapa"] == "Town04"


def test_renderizacao_manter_nao_mexe_no_no_rendering_mode():
    """Etapa 3 (item 8): --renderizacao manter deixa o no_rendering_mode como estava; o
    padrão continua desligando a renderização. O relatório registra o modo."""
    m = Mundo(Settings(False, None, False))
    r = executar(m, "--renderizacao", "manter")
    assert m.aplicadas[0] == (True, 0.010, False) and r["renderizacao"] == "manter"
    m = Mundo(Settings(False, None, True))
    executar(m, "--renderizacao", "manter")
    assert m.aplicadas[0] == (True, 0.010, True)
    assert executar(Mundo())["renderizacao"] == "desligar"


def test_cria_so_o_ego_hero_e_destroi_no_fim():
    m = Mundo()
    executar(m)
    assert len(m.atores) == 1
    ego = m.atores[0]
    assert ego.bp.atributos == {"role_name": "hero"}
    assert ego.destruido


def test_passo_vem_do_config_ou_da_opcao():
    m = Mundo()
    executar(m, "--passo", "0.02")
    assert m.aplicadas[0] == (True, 0.02, True)


def test_parado_nao_acelera_e_andando_acelera_em_linha_reta():
    m = Mundo()
    executar(m)
    assert m.atores[0].controles == []
    m = Mundo()
    executar(m, "--cenario", "andando", "--velocidade-max", "0")   # sem limite: acelerador constante
    assert len(m.atores[0].controles) == 1


# --- Etapa 2 (revisão): limite de velocidade, reta suficiente e colisão --------------------

def test_andando_limita_a_velocidade(monkeypatch):
    """O falso acelera 3,6 km/h por tick, sem obedecer: o piloto PI começa no máximo (0,5,
    o --acelerador) e, acima de 30 km/h, corta o acelerador e freia; sem esterço, nunca
    acelerador e freio juntos. Só manda controle quando ele muda."""
    monkeypatch.setattr(run.carla, "VehicleControl", lambda **kw: SimpleNamespace(**kw))
    m = Mundo()
    r = executar(m, "--cenario", "andando")
    c = m.atores[0].controles
    assert c[0].throttle == 0.5 and c[0].brake == 0.0
    assert c[-1].throttle == 0.0 and c[-1].brake > 0.0
    assert all(x.steer == 0.0 and (x.throttle == 0.0 or x.brake == 0.0) for x in c)
    assert all((a.throttle, a.brake) != (b.throttle, b.brake) for a, b in zip(c, c[1:]))
    assert r["ego"]["velocidade_max_kmh"] == run.config.VELOCIDADE_ANDANDO_KMH


def test_sem_limite_o_relatorio_diz_none():
    r = executar(Mundo(), "--cenario", "andando", "--velocidade-max", "0")
    assert r["ego"]["velocidade_max_kmh"] is None


def test_reta_exigida_cobre_a_execucao():
    op = run.argumentos(["--cenario", "andando", "--passos", "5000"])
    assert run.reta_exigida_m(op) == pytest.approx(30.0 / 3.6 * 50.0 + run.config.RETA_MARGEM_M)
    assert run.reta_exigida_m(run.argumentos(["--cenario", "andando", "--passos", "30"])) == \
        run.config.RETA_DISTANCIA_M
    assert run.reta_exigida_m(run.argumentos(["--passos", "5000"])) == run.config.RETA_DISTANCIA_M


def test_reta_insuficiente_recusa_antes_de_criar_o_ego():
    """Curva de 0,004°/m: 200 m (0,8°) servem; os ~447 m de 5000 passos a 30 km/h (1,8°) não."""
    m = Mundo(curva=0.004)
    with pytest.raises(run.RetaInsuficiente, match="reta"):
        executar(m, "--cenario", "andando", "--passos", "5000")
    assert m.atores == [] and m.ticks == 0
    assert m.aplicadas[-1] == ORIGINAL.tupla()
    executar(Mundo(curva=0.004), "--cenario", "andando", "--passos", "30")      # 200 m bastam


def test_reta_insuficiente_vale_tambem_com_spawn_explicito():
    with pytest.raises(run.RetaInsuficiente):
        executar(Mundo(curva=0.004), "--cenario", "andando", "--passos", "5000", "--spawn", "1")


def test_main_reta_insuficiente_sai_com_5(capsys):
    rc = run.main(["--cenario", "andando", "--passos", "5000", "--sem-radar"],
                  fabrica_cliente=lambda h, p: Cliente(Mundo(curva=0.004)), fabrica_bus=FakeBus)
    assert rc == 5
    assert "--velocidade-max" in capsys.readouterr().err


def test_sensor_de_colisao_preso_ao_ego_e_destruido_no_fim():
    m = Mundo()
    r = executar(m)
    s, = m.sensores
    assert s.bp.nome == "sensor.other.collision" and s.pai is m.atores[0]
    assert s.parado and s.destruido and m.atores[0].destruido
    assert r["colisoes"] == {"n": 0, "primeira": None, "outros": []} and r["veredito"] == "ok"


@pytest.mark.parametrize("cenario", ["parado", "andando"])
def test_colisao_reprova_a_execucao(cenario):
    m = Mundo(colisao_no_tick=12)
    r = executar(m, "--cenario", cenario)
    assert r["colisoes"]["n"] == 1 and r["colisoes"]["outros"] == ["static.guardrail"]
    assert r["colisoes"]["primeira"]["passo"] == 10      # tick 12 = ego (1) + passo 1 no tick 2
    assert r["veredito"].startswith("REPROVADA")
    assert "COLISÃO" in run.descrever(r)


def test_main_colisao_sai_com_6_e_grava_o_json(tmp_path):
    saida = tmp_path / "r.json"
    rc = run.main(["--passos", "30", "--json", str(saida), "--sem-radar"],
                  fabrica_cliente=lambda h, p: Cliente(Mundo(colisao_no_tick=5)), fabrica_bus=FakeBus)
    assert rc == 6
    assert json.loads(saida.read_text(encoding="utf-8"))["colisoes"]["n"] == 1


def test_carrega_o_town04_so_se_for_outro_mapa(monkeypatch):
    monkeypatch.setattr(run.config, "ESTABILIZACAO_APOS_MAPA_S", 0.0)
    m = Mundo(mapa="Carla/Maps/Town10HD_Opt")
    c = Cliente(m)
    run.executar(c, opcoes("--carregar-mapa"), log=lambda *a: None)   # Etapa 3: só com a opção
    assert c.mapas_carregados == ["Town04"]
    c2 = Cliente(Mundo())
    run.executar(c2, opcoes(), log=lambda *a: None)
    assert c2.mapas_carregados == []


def test_mapa_errado_e_recusado_sem_load_world():
    """Etapa 3: o run.py só CONFERE o mapa (o up_ncap já sobe no Town04); outro mapa é
    recusado antes de mexer nas configurações, sem load_world."""
    m = Mundo(mapa="Carla/Maps/Town10HD_Opt")
    c = Cliente(m)
    with pytest.raises(run.MapaErrado, match="up_ncap"):
        run.executar(c, opcoes(), log=lambda *a: None)
    assert c.mapas_carregados == [] and m.aplicadas == [] and m.atores == []


def test_main_mapa_errado_sai_com_9(capsys):
    rc = run.main(["--passos", "30", "--sem-radar"], fabrica_cliente=lambda h, p: Cliente(Mundo(mapa="Carla/Maps/Town01")),
                  fabrica_bus=FakeBus)
    assert rc == 9
    err = capsys.readouterr().err
    assert "Town01" in err and "./ncap/down_ncap.sh" in err


def test_estabiliza_depois_de_carregar_o_mapa(monkeypatch):
    monkeypatch.setattr(run.config, "ESTABILIZACAO_APOS_MAPA_PASSOS", 300)
    monkeypatch.setattr(run.config, "ESTABILIZACAO_APOS_MAPA_S", 0.0)
    m = Mundo(mapa="Carla/Maps/Town10HD_Opt")
    r = run.executar(Cliente(m), opcoes("--carregar-mapa"), log=lambda *a: None)
    assert m.ticks == 1 + 300 + 30         # ego + estabilização + medidos
    assert r["mapa_carregado"] is True and r["estabilizacao_mapa"]["n"] == 300
    assert r["tick"]["n"] == 25            # a estabilização não entra nas amostras
    m2 = Mundo()
    r2 = run.executar(Cliente(m2), opcoes(), log=lambda *a: None)
    assert m2.ticks == 31 and r2["mapa_carregado"] is False and r2["estabilizacao_mapa"] is None


def test_modo_tempo_real_conta_overruns():
    t = {"agora": 0.0}
    duracoes = iter([0.003] * 10 + [0.015] + [0.003] * 100)

    def relogio():
        return t["agora"]

    def dormir(d):
        t["agora"] += d

    m = Mundo()
    tick_original = m.tick

    def tick_que_demora():
        tick_original()
        t["agora"] += next(duracoes)

    m.tick = tick_que_demora
    r = executar(m, "--realtime", relogio=relogio, dormir=dormir)
    assert r["modo"] == "tempo_real"
    assert r["tempo_real"]["overruns"] == 1
    assert r["tempo_real"]["atraso_max_ms"] == pytest.approx(5.0)
    assert r["tick"]["max_ms"] == pytest.approx(15.0)


def test_conta_ticks_acima_do_passo():
    t = {"agora": 0.0}
    # 1º tick: o ego passa a existir (fora da medição); 5 de aquecimento (um de
    # 12 ms); depois um de 15 ms e um de 9,9 ms (abaixo do passo)
    duracoes = iter([0.001] + [0.001, 0.012, 0.001, 0.001, 0.001] + [0.015, 0.0099] + [0.001] * 100)
    m = Mundo()
    tick_original = m.tick

    def tick():
        tick_original()
        t["agora"] += next(duracoes)

    m.tick = tick
    r = executar(m, relogio=lambda: t["agora"])
    assert r["acima_do_passo"] == 1          # só o de 15 ms
    assert r["acima_do_passo_aquecimento"] == 1
    assert "> passo: 1" in run.descrever(r)


# --- o finally restaura sempre -----------------------------------------------------------

def test_ctrl_c_no_meio_restaura_e_destroi():
    m = Mundo(falha_no_tick=(5, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        executar(m)
    assert m.aplicadas[-1] == ORIGINAL.tupla()
    assert m.atores[0].destruido


def test_erro_no_tick_restaura():
    m = Mundo(falha_no_tick=(3, RuntimeError("time-out of 20000ms")))
    with pytest.raises(RuntimeError):
        executar(m)
    assert m.aplicadas[-1] == ORIGINAL.tupla()


def test_destroy_que_falha_nao_impede_a_restauracao():
    m = Mundo(falha_no_destroy=True)
    executar(m)
    assert m.aplicadas[-1] == ORIGINAL.tupla()


def test_sinais_ignorados_durante_a_limpeza_e_devolvidos_depois():
    vistos = []
    m = Mundo()
    aplicar = m.apply_settings

    def apply_settings(s):
        vistos.append((signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)))
        aplicar(s)

    m.apply_settings = apply_settings
    antes = signal.getsignal(signal.SIGINT)
    executar(m)
    assert vistos[-1] == (signal.SIG_IGN, signal.SIG_IGN), "um 2º Ctrl+C interromperia a restauração"
    assert signal.getsignal(signal.SIGINT) is antes


def test_servidor_ja_sincrono_e_recusado_sem_mexer_em_nada():
    m = Mundo(Settings(True, 0.05, False))
    with pytest.raises(run.ServidorSincrono):
        executar(m)
    assert m.aplicadas == [] and m.atores == [] and m.ticks == 0


def test_sigterm_repetido_nao_interrompe_a_limpeza():
    signal.signal(signal.SIGTERM, run._sigterm_handler)
    with pytest.raises(KeyboardInterrupt):
        signal.raise_signal(signal.SIGTERM)
    signal.raise_signal(signal.SIGTERM)   # o 2º é ignorado: não pode levantar


# --- main: códigos de saída e --bus ----------------------------------------------------------

class FakeBus:
    def __init__(self, interface=None, channel=None, mundo=None):
        self.channel = channel
        self.fechado = False
        self.mundo = mundo
        self.enviados = []           # (ticks do mundo no envio, quadro)

    def send(self, msg):
        self.enviados.append((self.mundo.ticks if self.mundo else None, msg))

    def shutdown(self):
        self.fechado = True


def test_bus_valuecan_sai_com_2_sem_chamar_o_cliente(capsys):
    chamado = []
    rc = run.main(["--bus", "valuecan"], fabrica_cliente=lambda *a: chamado.append(a))
    assert rc == run.BUS_NAO_IMPLEMENTADO == 2
    assert chamado == []
    assert "não implementado" in capsys.readouterr().err


def test_bus_indisponivel_sai_com_4():
    def fabrica(interface, channel):
        raise OSError("No such device")
    assert run.main(["--passos", "30", "--sem-radar"], fabrica_cliente=lambda *a: None, fabrica_bus=fabrica) == 4


def test_main_grava_o_json_e_fecha_os_barramentos(tmp_path):
    abertos = []

    def fabrica(interface, channel):
        b = FakeBus(interface, channel)
        abertos.append(b)
        return b

    saida = tmp_path / "r.json"
    rc = run.main(["--passos", "30", "--json", str(saida), "--sem-radar"],
                  fabrica_cliente=lambda h, p: Cliente(Mundo()), fabrica_bus=fabrica)
    assert rc == 0
    r = json.loads(saida.read_text(encoding="utf-8"))
    assert r["bus"] == "vcan" and r["tick"]["n"] == 10
    assert "fonte" in r["maquina"] and "governor" in r["maquina"]
    assert [b.channel for b in abertos] == ["vcan0", "vcan2"] and all(b.fechado for b in abertos)


def test_main_servidor_sincrono_sai_com_3():
    rc = run.main(["--passos", "30", "--sem-radar"], fabrica_cliente=lambda h, p: Cliente(Mundo(Settings(True, 0.05))),
                  fabrica_bus=FakeBus)
    assert rc == 3


def test_main_ctrl_c_sai_com_130():
    rc = run.main(["--passos", "30", "--sem-radar"],
                  fabrica_cliente=lambda h, p: Cliente(Mundo(falha_no_tick=(4, KeyboardInterrupt()))),
                  fabrica_bus=FakeBus)
    assert rc == 130


def test_help_lista_as_opcoes_do_bus(capsys):
    with pytest.raises(SystemExit):
        run.argumentos(["--help"])
    saida = capsys.readouterr().out
    assert "--bus {vcan,valuecan}" in saida and "--realtime" in saida


def test_passos_menor_que_o_aquecimento_e_recusado():
    with pytest.raises(SystemExit):
        run.argumentos(["--passos", "5", "--aquecimento", "20"])


# --- Etapa 2: a ponte no laço --------------------------------------------------------------

def test_ponte_envia_antes_do_tick_o_estado_do_tick_anterior():
    """Ordem do laço (D2): envia -> tick -> lê. O quadro do passo i sai antes do tick i e
    traz o estado lido depois do tick anterior (no 1º, o estado depois do tick do ego)."""
    from ncap.ponte import carregar_dbc
    db = carregar_dbc()
    m = Mundo()
    bus = FakeBus(mundo=m)
    r = executar(m, bus=bus)
    vel = [(t, q) for t, q in bus.enviados if q.arbitration_id == 0x110]
    assert len(vel) == 30
    assert [t for t, _ in vel] == list(range(1, 31)), "o envio tem que vir antes do tick do passo"
    # o fake devolve v_x = ticks (m/s): o quadro enviado com t ticks traz v = t m/s
    for t, q in vel:
        assert db.decode_message(0x110, q.data)["VehicleSpeed"] == pytest.approx(t * 3.6, abs=0.005)
    assert r["ponte"]["quadros"]["0x110"] == 30 and r["ponte"]["quadros"]["0x150"] == 3
    assert r["ponte"]["transmissoes"] == 30 and r["ponte"]["erros_envio"] == 0
    assert r["laco"]["n"] == 25 and len(r["amostras_laco_ms"]) == 30


def test_contador_do_0x110_sobe_1_por_passo():
    from ncap.ponte import carregar_dbc
    db = carregar_dbc()
    m = Mundo()
    bus = FakeBus(mundo=m)
    executar(m, bus=bus)
    cont = [db.decode_message(0x110, q.data)["VehicleSpeed_Counter"]
            for _, q in bus.enviados if q.arbitration_id == 0x110]
    assert cont == [k % 15 for k in range(30)]


def test_sem_ponte_nao_envia_nada():
    m = Mundo()
    bus = FakeBus(mundo=m)
    r = executar(m, "--sem-ponte", bus=bus)
    assert bus.enviados == [] and r["ponte"] is None
    assert r["laco"]["n"] == 25


def test_ao_passo_recebe_o_indice_da_transmissao():
    vistos = []
    m = Mundo()
    executar(m, bus=FakeBus(mundo=m), ao_passo=lambda j, ego: vistos.append((j, m.ticks)))
    assert vistos == [(j, 1 + j) for j in range(31)]


def test_laco_acima_do_passo_conta_o_trabalho_da_ponte():
    """Tick de 6 ms + envio de 5 ms = laço de 11 ms: o tick sozinho não passa do passo."""
    t = {"agora": 0.0}
    m = Mundo()
    tick_original = m.tick

    def tick():
        tick_original()
        t["agora"] += 0.006

    m.tick = tick

    class BusLento(FakeBus):
        def send(self, msg):
            if msg.arbitration_id == 0x110 and self.mundo.ticks == 10:
                t["agora"] += 0.005
            super().send(msg)

    r = executar(m, bus=BusLento(mundo=m), relogio=lambda: t["agora"])
    assert r["acima_do_passo"] == 0
    assert r["laco_acima_do_passo"] == 1
    assert r["laco"]["max_ms"] == pytest.approx(11.0)
    assert "laço: p99" in run.descrever(r)


def test_load_world_avisa_para_reiniciar(monkeypatch):
    monkeypatch.setattr(run.config, "ESTABILIZACAO_APOS_MAPA_S", 0.0)
    linhas = []
    run.executar(Cliente(Mundo(mapa="Carla/Maps/Town01")), opcoes("--carregar-mapa"), log=linhas.append)
    assert any(l.startswith("AVISO: troca de mapa (load_world)") and "down_ncap" in l for l in linhas)


def test_main_publica_no_vcan0_por_padrao():
    abertos = []
    mundo = Mundo()

    def fabrica(interface, channel):
        b = FakeBus(interface, channel, mundo=mundo)
        abertos.append(b)
        return b

    assert run.main(["--passos", "30", "--sem-radar"], fabrica_cliente=lambda h, p: Cliente(mundo), fabrica_bus=fabrica) == 0
    por_canal = {b.channel: len(b.enviados) for b in abertos}
    assert por_canal["vcan0"] == 30 * 6 + 3 and por_canal["vcan2"] == 0


def test_destroy_que_devolve_false_e_refeito_pelo_id(monkeypatch):
    """CARLA real (Etapa 3): ator criado no modo síncrono e ainda sem tick -> destroy()
    devolve False ("already dead") e o ator FICA no mundo. A limpeza refaz pelo id com
    client.apply_batch_sync([DestroyActor]), que vai direto ao servidor."""
    lotes = []

    class AtorTeimoso:
        id, is_listening = 77, False

        def destroy(self):
            return False

    class Comando:
        @staticmethod
        def DestroyActor(i):
            return ("destroy", i)

    class ClienteLote:
        def apply_batch_sync(self, cmds):
            lotes.append(cmds)
            return [SimpleNamespace(error="")]

    monkeypatch.setattr(run.carla, "command", Comando, raising=False)
    m = Mundo()
    run.limpar(m, ORIGINAL, [AtorTeimoso()], True, lambda *a: None, client=ClienteLote())
    assert lotes == [[("destroy", 77)]]
    assert m.aplicadas[-1] == ORIGINAL.tupla()


def test_descrever_mostra_o_tempo_no_ar_do_servidor():
    r = executar(Mundo())
    assert "uso" in r["servidor"]
    r["servidor"]["uso"] = {"pid": 1, "no_ar_s": 3420, "cpu_media_pct": 236.0, "cpu_s": 1}
    assert "servidor no ar há 3420 s (57,0 min), CPU média 236 %" in run.descrever(r)
