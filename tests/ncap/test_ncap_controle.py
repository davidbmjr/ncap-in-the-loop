"""Controle do ego em lote síncrono (ncap/controle.py, Etapa 6), sem CARLA.

Achado da rodada completa de 2026-12-09: o ego.apply_control() assíncrono, enviado logo antes do
world.tick(), às vezes entrava um tick depois (7 séries distintas em 10 CCRs com a ECU). Todo
controle do ego passa a ir por client.apply_batch_sync, com a resposta conferida.
CONTROLE_PATH aponta para mutantes (validacao/etapa-6.sh).
"""
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar
from test_ncap_malha import com_ecu, freio_a_partir_de, m_pedido, m_vel, modulos_do_run  # noqa: F401 (fixtures)
from test_ncap_run import ORIGINAL, Cliente, FakeBus, Mundo, run

controle = carregar("controle", "CONTROLE_PATH")


@pytest.fixture(autouse=True)
def controle_do_run(monkeypatch):
    monkeypatch.setattr(run, "controle_mod", controle)


class ClienteRegistro:
    def __init__(self, respostas):
        self.respostas, self.chamadas = respostas, []

    def apply_batch_sync(self, cmds, do_tick=False):
        self.chamadas.append((cmds, do_tick))
        return self.respostas


class EgoRegistro:
    id = 42

    def __init__(self):
        self.diretos = []

    def apply_control(self, c):          # o RPC assíncrono: não pode ser usado
        self.diretos.append(c)

    def get_velocity(self):
        return "v"


def test_aplica_por_lote_sincrono_sem_tick_e_repassa_o_resto_ao_ego():
    cli, ego = ClienteRegistro([SimpleNamespace(error="")]), EgoRegistro()
    c = controle.ControleSincrono(cli, ego)
    c.apply_control("ctl")
    [(cmds, do_tick)] = cli.chamadas
    assert do_tick is False and len(cmds) == 1
    assert cmds[0].tipo == "ApplyVehicleControl" and cmds[0].actor_id == 42 and cmds[0].controle == "ctl"
    assert ego.diretos == [] and c.aplicados == 1
    assert c.get_velocity() == "v" and c.id == 42
    assert c.resumo()["aplicados"] == 1 and "apply_batch_sync" in c.resumo()["modo"]


@pytest.mark.parametrize("respostas", [[SimpleNamespace(error="actor not found")], [], None,
                                       [SimpleNamespace(error=""), SimpleNamespace(error="")]])
def test_resposta_com_erro_ou_sem_resposta_e_falha(respostas):
    c = controle.ControleSincrono(ClienteRegistro(respostas), EgoRegistro())
    with pytest.raises(controle.FalhaControle) as e:
        c.apply_control("ctl")
    assert "id 42" in str(e.value)


# --- os três caminhos do run.py ----------------------------------------------------------------

def _so_por_lote(mundo, r):
    ego, lotes = mundo.atores[0], getattr(mundo, "lotes", [])
    assert lotes, "nenhum controle foi pelo apply_batch_sync"
    assert len(ego.controles) == len(lotes), "controle aplicado fora do lote (apply_control assíncrono)"
    assert r["controle"]["aplicados"] == len(lotes)


def test_acelerador_constante_do_andando_vai_por_lote():
    m = Mundo()
    r = run.executar(Cliente(m), run.argumentos(["--cenario", "andando", "--velocidade-max", "0", "--passos", "30",
                                          "--aquecimento", "5"]), log=lambda *a: None, bus=FakeBus())
    _so_por_lote(m, r)
    assert m.lotes == [(1, 42)], "o acelerador constante é aplicado uma vez, depois do 1º tick do ego"


def test_piloto_pi_sem_a_ecu_vai_por_lote():
    m = Mundo()
    r = run.executar(Cliente(m), run.argumentos(["--cenario", "andando", "--passos", "30", "--aquecimento", "5"]),
                     log=lambda *a: None, bus=FakeBus())
    _so_por_lote(m, r)
    assert len(m.lotes) > 1


def test_malha_com_a_ecu_vai_por_lote_antes_do_tick_do_passo(m_pedido, m_vel):
    m = Mundo()
    r, ecu, _ = com_ecu(m, m_pedido, m_vel, "--cenario", "andando", "--velocidade-max", "0",
                        roteiro=freio_a_partir_de(10))
    _so_por_lote(m, r)
    # o freio pedido na resposta ao 0x110 do passo 10 vai no lote do mesmo tick (antes do tick 10)
    freio = [k for k, c in enumerate(m.atores[0].controles) if c.brake > 0]
    assert freio and m.lotes[freio[0]][0] == ecu.respostas_ticks[10]


def test_servidor_que_nao_aplica_o_controle_sai_com_16(capsys):
    m = Mundo()

    class ClienteRecusa(Cliente):
        erro = "actor 42 not found"

    rc = run.main(["--cenario", "andando", "--velocidade-max", "0", "--passos", "30", "--sem-radar"],
                  fabrica_cliente=lambda h, p: ClienteRecusa(m), fabrica_bus=FakeBus)
    assert rc == run.FALHA_CONTROLE == 16
    err = capsys.readouterr().err
    assert "actor 42 not found" in err and "o teste não vale" in err
    assert m.aplicadas[-1] == ORIGINAL.tupla(), "as configurações originais não voltaram"
