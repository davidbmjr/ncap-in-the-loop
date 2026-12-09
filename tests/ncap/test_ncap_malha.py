"""A ECU no laço do run.py (Etapa 6), sem CARLA e sem vcan: uma ECU FALSA responde o 0x0A0.

Testa a bancada (espera, eco, timeout, duplicados, arbitragem antes do tick, silêncio antes de
começar, ECU filha), não a ECU. RUN_PATH, MALHA_PATH e ELO_ECU_PATH apontam para mutantes
(validacao/etapa-6.sh).
"""
import json
import time
from types import SimpleNamespace

import can
import pytest

from carregar_ncap import carregar
from test_ncap_ccrs import Cliente as ClienteCCRs, MundoCCRs, transform_falso  # noqa: F401 (fixture)
from test_ncap_run import Cliente, FakeBus, Mundo, run

malha_mod = carregar("malha", "MALHA_PATH")
elo_ecu = carregar("elo_ecu", "ELO_ECU_PATH")


@pytest.fixture(autouse=True)
def modulos_do_run(monkeypatch):
    monkeypatch.setattr(run, "malha_mod", malha_mod)
    monkeypatch.setattr(run, "elo_ecu", elo_ecu)
    monkeypatch.setattr(run.carla, "VehicleControl", lambda **kw: SimpleNamespace(**kw), raising=False)


@pytest.fixture(scope="module")
def m_pedido():
    from ncap.dut.aeb_ecu import carregar_dbc
    return carregar_dbc().get_message_by_frame_id(0x0A0)


@pytest.fixture(scope="module")
def m_vel():
    from ncap.ponte import carregar_dbc
    return carregar_dbc().get_message_by_frame_id(0x110)


class EcuFalsa:
    """O socket do 0x0A0: a cada 0x110 novo no barramento do veículo, responde conforme o roteiro.

    roteiro(passo, eco) -> lista de (eco, freio, estagio, decel); [] = não responde (timeout).
    O padrão é uma resposta sem pedido, com o eco certo.
    """

    def __init__(self, m_pedido, m_vel, roteiro=None, mundo=None):
        self.m, self.m_vel = m_pedido, m_vel
        self.roteiro = roteiro or (lambda passo, eco: [(eco, False, 0, 0.0)])
        self.veiculo = None          # o FakeBus do veículo (o main abre os dois pelo mesmo canal)
        self.mundo = mundo
        self.vistos = 0
        self.fila = []
        self.filtros = None
        self.fechado = False
        self.respostas_ticks = []    # ticks do mundo quando cada 0x110 foi respondido
        self.contador = 0

    def set_filters(self, f):
        self.filtros = f

    def _quadro(self, eco, freio, estagio, decel):
        dados = self.m.encode({"AEB_Request_CRC": 0, "AEB_Request_Counter": self.contador, "AEB_Echo": eco,
                               "AEB_BrakeRequest": int(freio), "AEB_WarningRequest": int(freio),
                               "AEB_Stage": estagio, "AEB_DecelRequest": decel})
        self.contador = (self.contador + 1) % 15
        return can.Message(arbitration_id=0x0A0, data=dados, is_extended_id=False)

    def recv(self, timeout=None):
        novos = [q for _, q in self.veiculo.enviados if q.arbitration_id == 0x110][self.vistos:] if self.veiculo else []
        for q in novos:
            eco = self.m_vel.decode(q.data)["VehicleSpeed_Counter"]
            passo = self.vistos
            self.vistos += 1
            if self.mundo is not None:
                self.respostas_ticks.append(self.mundo.ticks)
            self.fila.extend(self._quadro(*r) for r in self.roteiro(passo, eco))
        if self.fila:
            return self.fila.pop(0)
        if timeout:
            time.sleep(min(timeout, 0.001))
        return None

    def shutdown(self):
        self.fechado = True


def com_ecu(mundo, m_pedido, m_vel, *extra, roteiro=None, **kw):
    bus = FakeBus(mundo=mundo)
    ecu = EcuFalsa(m_pedido, m_vel, roteiro, mundo=mundo)
    ecu.veiculo = bus
    op = run.argumentos(["--passos", "30", "--aquecimento", "5", "--ecu", "externa", "--sem-radar"] + list(extra))
    r = run.executar(Cliente(mundo), op, log=lambda *a: None, bus=bus, bus_ecu=ecu, **kw)
    return r, ecu, bus


def freio_a_partir_de(k, decel=9.8):
    return lambda passo, eco: [(eco, passo >= k, 3 if passo >= k else 0, decel if passo >= k else 0.0)]


# --- espera e eco --------------------------------------------------------------------------

def test_o_laco_espera_o_0x0a0_de_cada_passo_antes_do_tick(m_pedido, m_vel):
    m = Mundo()
    r, ecu, _ = com_ecu(m, m_pedido, m_vel)
    # o 0x110 do passo i sai com i + 1 ticks (1 do ego) e é respondido antes do tick do passo
    assert ecu.respostas_ticks == list(range(1, 31))
    e = r["ecu"]
    assert e["modo"] == "externa" and e["respondidos"] == 30 and e["ecos_duplicados"] == 0
    assert e["sem_resposta"] is None and e["espera"]["n"] == 25
    assert ecu.filtros == [{"can_id": 0x0A0, "can_mask": 0x7FF, "extended": False}]
    assert r["veredito"] == "ok" and run.codigo_de_saida(r) == 0
    assert "ECU externa: 30 respostas" in run.descrever(r)


def test_sem_ecu_o_relatorio_nao_muda():
    r = run.executar(Cliente(Mundo()), run.argumentos(["--passos", "30", "--aquecimento", "5"]),
                     log=lambda *a: None, bus=FakeBus())
    assert "ecu" not in r
    assert r["parcelas"]["series"]["espera_ecu"]["max_ms"] == pytest.approx(0.0, abs=0.05)


# --- arbitragem e "freio no máximo um passo depois" ----------------------------------------

def test_pedido_vale_no_tick_do_mesmo_passo_com_o_acelerador_cortado(m_pedido, m_vel):
    m = Mundo()
    r, _, _ = com_ecu(m, m_pedido, m_vel, "--cenario", "andando", "--velocidade-max", "0",
                      roteiro=freio_a_partir_de(10))
    s = r["ecu"]["serie"]
    assert s["freio_pedido"][9:11] == [0, 1]
    assert s["acelerador"][:10] == [0.5] * 10 and s["freio"][:10] == [0.0] * 10
    assert s["acelerador"][10:] == [0.0] * 20 and s["freio"][10:] == [1.0] * 20
    f = r["ecu"]["freio"]
    assert f["primeiro_pedido_passo"] == 10 and f["atraso_passos"] == 0
    ego = m.atores[0]
    ultimo = ego.controles[-1]
    assert (ultimo.throttle, ultimo.brake) == (0.0, 1.0)
    assert "atraso 0 passo" in run.descrever(r)


def test_freio_e_o_maior_entre_piloto_e_ecu(m_pedido, m_vel):
    """O PI (andando, limite 30 km/h) freia no máximo quando o falso passa do limite; a ECU pede
    pouco (1 m/s² -> pedal 0,125 na tabela provisória): vale o freio do piloto."""
    m = Mundo()
    r, _, _ = com_ecu(m, m_pedido, m_vel, "--cenario", "andando", roteiro=freio_a_partir_de(20, decel=1.0))
    s = r["ecu"]["serie"]
    freio_ecu = s["freio_ecu"][20]
    assert 0.0 < freio_ecu < 0.2
    assert all(f >= freio_ecu for f in s["freio"][20:]) and max(s["freio"][20:]) > freio_ecu
    assert s["acelerador"][20:] == [0.0] * 10


def test_alerta_sem_pedido_de_freio_nao_mexe_no_controle(m_pedido, m_vel):
    m = Mundo()
    r, _, _ = com_ecu(m, m_pedido, m_vel, "--cenario", "andando", "--velocidade-max", "0",
                      roteiro=lambda passo, eco: [(eco, False, 1, 0.0)])
    assert set(r["ecu"]["serie"]["acelerador"]) == {0.5}
    assert r["ecu"]["freio"]["atraso_passos"] is None


# --- timeout -------------------------------------------------------------------------------

def test_ecu_que_para_de_responder_reprova_com_13(m_pedido, m_vel):
    m = Mundo()
    t0 = time.monotonic()
    r, _, _ = com_ecu(m, m_pedido, m_vel,
                      roteiro=lambda passo, eco: [] if passo >= 7 else [(eco, False, 0, 0.0)])
    assert time.monotonic() - t0 < 2.0
    e = r["ecu"]
    assert e["sem_resposta"]["passo"] == 7 and e["respondidos"] == 7
    assert e["sem_resposta"]["espera_ms"] >= run.config.ECU_TIMEOUT_S * 1000.0
    assert r["veredito"].startswith("REPROVADO: ECU sem resposta no passo 7")
    assert run.codigo_de_saida(r) == run.ECU_SEM_RESPOSTA == 13
    assert m.aplicadas[-1] == (False, None, False), "a limpeza não rodou"


def test_ecu_que_responde_com_o_eco_errado_tambem_estoura_o_timeout(m_pedido, m_vel):
    m = Mundo()
    r, _, _ = com_ecu(m, m_pedido, m_vel,
                      roteiro=lambda passo, eco: [((eco + 1) % 15, False, 0, 0.0)] if passo == 3 else [(eco, False, 0, 0.0)])
    assert r["ecu"]["sem_resposta"]["passo"] == 3
    assert run.codigo_de_saida(r) == 13


# --- duplicados ----------------------------------------------------------------------------

def test_dois_0x0a0_no_mesmo_passo_invalida(m_pedido, m_vel):
    m = Mundo()
    r, _, _ = com_ecu(m, m_pedido, m_vel,
                      roteiro=lambda passo, eco: [(eco, False, 0, 0.0)] * (2 if passo == 12 else 1))
    e = r["ecu"]
    assert e["ecos_duplicados"] == 1 and e["duplicados_exemplos"][0]["passo"] == 12
    assert e["respondidos"] == 30
    assert r["veredito"].startswith("INVÁLIDO") and run.codigo_de_saida(r) == run.CCRS_INVALIDO == 8


def test_eco_de_passo_ja_respondido_na_espera_seguinte_invalida(m_pedido, m_vel):
    """O duplicado do passo 12 chega só na espera do 13, ANTES do eco certo: duplicado, não resposta."""
    m = Mundo()
    anterior = {}

    def roteiro(passo, eco):
        anterior[passo] = eco
        if passo == 13:
            return [(anterior[12], False, 0, 0.0), (eco, False, 0, 0.0)]
        return [(eco, False, 0, 0.0)]
    r, _, _ = com_ecu(m, m_pedido, m_vel, roteiro=roteiro)
    e = r["ecu"]
    assert e["ecos_duplicados"] == 1
    assert e["duplicados_exemplos"][0] == {"passo": 13, "eco": anterior[12], "esperado": anterior[13]}
    assert e["sem_resposta"] is None and e["respondidos"] == 30
    assert run.codigo_de_saida(r) == 8


def test_duplicado_no_ccrs_invalida_o_veredito(m_pedido, m_vel):
    mundo = MundoCCRs()
    bus = FakeBus(mundo=SimpleNamespace(ticks=0))
    ecu = EcuFalsa(m_pedido, m_vel, lambda passo, eco: [(eco, False, 0, 0.0)] * (2 if passo == 5 else 1))
    ecu.veiculo = bus
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50", "--ecu", "externa", "--sem-radar"])
    r = run.executar(ClienteCCRs(mundo), op, log=lambda *a: None, bus=bus, bus_ecu=ecu)
    assert r["ccrs"]["veredito"] == r["veredito"] == "inválido"
    assert any("mais de uma ECU" in m for m in r["ccrs"]["motivos"])
    assert run.codigo_de_saida(r) == 8


# --- CCRs: fim da janela no 1º pedido de freio ----------------------------------------------

def test_ccrs_janela_termina_no_primeiro_pedido_de_freio(m_pedido, m_vel):
    mundo = MundoCCRs()
    bus = FakeBus(mundo=SimpleNamespace(ticks=0))
    ecu = EcuFalsa(m_pedido, m_vel, freio_a_partir_de(900))
    ecu.veiculo = bus
    op = run.argumentos(["--cenario", "ccrs", "--velocidade", "50", "--ecu", "externa", "--sem-radar"])
    r = run.executar(ClienteCCRs(mundo), op, log=lambda *a: None, bus=bus, bus_ecu=ecu)
    assert r["ecu"]["freio"]["primeiro_pedido_passo"] == 900
    assert r["ccrs"]["fim_janela_passo"] == 900
    # o falso ignora o controle: bate em velocidade cheia, mas o freio da ECU estava em vigor
    assert r["ccrs"]["veredito"] == "reprovado" and r["ecu"]["freio"]["atraso_passos"] == 0


# --- main: silêncio antes de começar, ECU filha, códigos -----------------------------------

class FabricaBus:
    """Veículo, radar e o socket do 0x0A0 (o 2º aberto no vcan0)."""

    def __init__(self, m_pedido, m_vel, roteiro=None, ecu_antes=False):
        self.mundo = None
        self.criados = []
        self.ecu = EcuFalsa(m_pedido, m_vel, roteiro)
        self.ecu_antes = ecu_antes
        self.veiculo = None

    def __call__(self, interface, channel):
        if channel == "vcan0" and self.veiculo is not None:
            b = self.ecu
            if self.ecu_antes:      # outra ECU já respondendo: um 0x0A0 sem 0x110 nenhum
                b.fila.append(b._quadro(3, False, 0, 0.0))
            b.veiculo = self.veiculo
        else:
            b = FakeBus(interface, channel, mundo=self.mundo)
            if channel == "vcan0":
                self.veiculo = b
        self.criados.append(b)
        return b


def test_main_outra_ecu_respondendo_recusa_com_15_sem_tocar_no_servidor(m_pedido, m_vel, capsys):
    fab = FabricaBus(m_pedido, m_vel, ecu_antes=True)
    chamado = []
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "externa"],
                  fabrica_cliente=lambda *a: chamado.append(a), fabrica_bus=fab)
    assert rc == run.OUTRA_ECU == 15 and chamado == []
    assert "outra ECU respondendo no vcan0" in capsys.readouterr().err
    assert all(getattr(b, "fechado", False) for b in fab.criados)


def test_main_externa_grava_o_json_e_fecha_o_socket_da_ecu(m_pedido, m_vel, tmp_path):
    mundo = Mundo()
    fab = FabricaBus(m_pedido, m_vel)
    fab.mundo = mundo
    saida = tmp_path / "r.json"
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "externa", "--json", str(saida)],
                  fabrica_cliente=lambda h, p: Cliente(mundo), fabrica_bus=fab)
    assert rc == 0
    r = json.loads(saida.read_text(encoding="utf-8"))
    assert r["ecu"]["respondidos"] == 30 and "processo" not in r["ecu"]
    assert fab.ecu.fechado and all(b.fechado for b in fab.criados)


def test_main_timeout_sai_com_13_e_grava_o_json(m_pedido, m_vel, tmp_path):
    mundo = Mundo()
    fab = FabricaBus(m_pedido, m_vel, roteiro=lambda passo, eco: [])
    fab.mundo = mundo
    saida = tmp_path / "r.json"
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "externa", "--json", str(saida)],
                  fabrica_cliente=lambda h, p: Cliente(mundo), fabrica_bus=fab)
    assert rc == 13
    assert json.loads(saida.read_text(encoding="utf-8"))["ecu"]["sem_resposta"]["passo"] == 0


class EcuFilhaFalsa:
    eventos = []

    def __init__(self, falha=None, **kw):
        self.kw, self.falha = kw, falha
        self.saida = "ECU: 30 quadros 0x110\n"

    def subir(self):
        EcuFilhaFalsa.eventos.append("subir")
        if self.falha:
            raise run.processo_ecu.EcuNaoPronta(self.falha)
        return self

    def parar(self):
        EcuFilhaFalsa.eventos.append("parar")
        return 0


def test_main_software_sobe_a_ecu_antes_do_servidor_e_para_no_fim(m_pedido, m_vel, tmp_path):
    EcuFilhaFalsa.eventos = []
    mundo = Mundo()
    fab = FabricaBus(m_pedido, m_vel)
    fab.mundo = mundo

    def cliente(h, p):
        EcuFilhaFalsa.eventos.append("cliente")
        return Cliente(mundo)
    (tmp_path / "ecu").mkdir()
    (tmp_path / "ecu" / "ecu_resumo.json").write_text('{"quadros_0x110": 30}')
    saida = tmp_path / "r.json"
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "software", "--ecu-saida", str(tmp_path / "ecu"),
                   "--json", str(saida)], fabrica_cliente=cliente, fabrica_bus=fab, fabrica_ecu=EcuFilhaFalsa)
    assert rc == 0 and EcuFilhaFalsa.eventos == ["subir", "cliente", "parar"]
    p = json.loads(saida.read_text(encoding="utf-8"))["ecu"]["processo"]
    assert p["rc"] == 0 and p["resumo"] == {"quadros_0x110": 30}


def test_main_ecu_que_nao_fica_pronta_sai_com_14_sem_tocar_no_servidor(m_pedido, m_vel):
    EcuFilhaFalsa.eventos = []
    chamado = []
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "software"],
                  fabrica_cliente=lambda *a: chamado.append(a), fabrica_bus=FabricaBus(m_pedido, m_vel),
                  fabrica_ecu=lambda **kw: EcuFilhaFalsa(falha="não ficou pronta", **kw))
    assert rc == run.ECU_NAO_PRONTA == 14 and chamado == []


def test_main_ecu_e_parada_mesmo_quando_o_servidor_recusa(m_pedido, m_vel):
    from test_ncap_run import Settings
    EcuFilhaFalsa.eventos = []
    fab = FabricaBus(m_pedido, m_vel)
    rc = run.main(["--passos", "30", "--sem-radar", "--ecu", "software"],
                  fabrica_cliente=lambda h, p: Cliente(Mundo(Settings(True, 0.05))), fabrica_bus=fab,
                  fabrica_ecu=EcuFilhaFalsa)
    assert rc == 3 and EcuFilhaFalsa.eventos == ["subir", "parar"]


def test_ecu_precisa_da_ponte():
    with pytest.raises(SystemExit):
        run.argumentos(["--ecu", "externa", "--sem-ponte"])


# --- silêncio e dreno (elo_ecu direto) ------------------------------------------------------

def test_silencio_conta_os_0x0a0_vistos(m_pedido, m_vel):
    e = EcuFalsa(m_pedido, m_vel)
    assert elo_ecu.silencio(e, 0.02) == 0
    e.fila = [e._quadro(1, False, 0, 0.0), e._quadro(2, False, 0, 0.0)]
    assert elo_ecu.silencio(e, 0.02) == 2


def test_dreno_final_pega_o_duplicado_atrasado(m_pedido, m_vel):
    e = EcuFalsa(m_pedido, m_vel)
    espera = elo_ecu.EsperaEcu(e, 0.03, db_dut=SimpleNamespace(get_message_by_frame_id=lambda i: m_pedido))
    e.fila = [e._quadro(4, False, 0, 0.0)]
    espera.drenar(30, segundos=0.01)
    assert espera.ecos_duplicados == 1
