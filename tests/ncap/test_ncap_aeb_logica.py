"""ncap/dut/aeb_logica.py (Etapa 5): a decisão da ECU de AEB, função pura, sem CAN.

A "verdade" destes testes é cinemática e calculada aqui (TTC = d / v), nunca pela própria
função de decisão. AEB_LOGICA_PATH carrega um mutante (validacao/etapa-5.sh).
"""
import ast
import math

import pytest

from carregar_ncap import carregar
from ncap import config
from ncap.ponte import agenda

L = carregar("dut.aeb_logica", "AEB_LOGICA_PATH")

PASSO = 0.01
LIM = L.limiares(config, PASSO, 32.767, 80.0, 65536)
LSB_DIST, LSB_VREL = 0.2, 0.25          # Obj_DistLong e Obj_VrelLong no radar.dbc


def lista(meas, *objetos):
    return L.Lista(meas, tuple(L.Objeto(*o) for o in objetos))


def rodar(entradas, estado=None):
    estado = estado or L.estado_inicial()
    saidas = []
    for e in entradas:
        estado, s = L.decidir(estado, e, LIM)
        saidas.append(s)
    return saidas, estado


def aproximacao(v_m_s, d0, n, lateral=0.0, vrel=None, alvo_ate=None, alvo_desde=0, obj_id=0, accels=None,
                v_ego_kmh=None, quantizar=False):
    """Entradas de um ego a v constante na direção de um alvo parado; lista a cada 72 ms
    (agenda da ponte). O alvo está na lista se alvo_desde <= passo e d > alvo_ate."""
    vrel = -v_m_s if vrel is None else vrel
    entradas, meas = [], 0
    for j in range(n):
        d = d0 - v_m_s * j * PASSO
        lst = None
        if agenda(j, PASSO, config.RADAR_CICLO_OBJETOS_MS):
            presente = j >= alvo_desde and d > 0 and (alvo_ate is None or d > alvo_ate)
            dd, vv = (round(d / LSB_DIST) * LSB_DIST, round(vrel / LSB_VREL) * LSB_VREL) if quantizar else (d, vrel)
            lst = lista(meas, (obj_id, dd, lateral, vv)) if presente else lista(meas)
            meas += 1
        entradas.append(L.Entrada(v_kmh=v_ego_kmh if v_ego_kmh is not None else v_m_s * 3.6, lista=lst,
                                  lista_incompleta=False, accels=tuple((accels or {}).get(j, ()))))
    return entradas


# --- 1. tabela TTC -> decisão ---------------------------------------------------------------
# alvo confirmado (2 listas), medido no passo da decisão (sem extrapolação): TTC = d / 10 m/s
@pytest.mark.parametrize("d,lateral,vrel,v_kmh,estagio", [
    (40.0, 0.0, -10.0, 36.0, L.INATIVO),     # TTC 4,0 s
    (26.1, 0.0, -10.0, 36.0, L.INATIVO),     # 2,61 s: logo acima do alerta
    (26.0, 0.0, -10.0, 36.0, L.ALERTA),      # 2,6 s: alerta
    (20.1, 0.0, -10.0, 36.0, L.ALERTA),      # 2,01 s
    (20.0, 0.0, -10.0, 36.0, L.PARCIAL),     # 2,0 s: frenagem parcial
    (14.1, 0.0, -10.0, 36.0, L.PARCIAL),     # 1,41 s
    (14.0, 0.0, -10.0, 36.0, L.TOTAL),       # 1,4 s: frenagem total
    (3.0, 0.0, -10.0, 36.0, L.TOTAL),        # 0,3 s
    (10.0, 0.0, +1.0, 36.0, L.INATIVO),      # alvo se afastando
    (10.0, 0.0, -0.1, 36.0, L.INATIVO),      # |VrelLong| abaixo de 1 LSB: não se aproxima
    (10.0, 3.5, -10.0, 36.0, L.INATIVO),     # faixa vizinha (3,5 m)
    (10.0, -3.5, -10.0, 36.0, L.INATIVO),
    (10.0, 1.5, -10.0, 36.0, L.TOTAL),       # na borda do corredor (sobreposição parcial)
    (10.0, 1.51, -10.0, 36.0, L.INATIVO),
    (10.0, 0.0, -10.0, 4.9, L.INATIVO),      # ego abaixo de 5 km/h: não inicia
    (10.0, 0.0, -10.0, 5.0, L.TOTAL),
    (-0.2, 0.0, -10.0, 36.0, L.INATIVO),     # atrás do plano do radar (x <= 0)
])
def test_tabela_ttc_decisao(d, lateral, vrel, v_kmh, estagio):
    obj = (0, d, lateral, vrel)
    entradas = [L.Entrada(v_kmh, lista(0, obj), False, ()), L.Entrada(v_kmh, lista(1, obj), False, ())]
    saidas, _ = rodar(entradas)
    s = saidas[-1]
    assert s.estagio == estagio
    assert s.freio == (estagio in (L.PARCIAL, L.TOTAL))
    assert s.alerta == (estagio != L.INATIVO)
    assert s.decel == {L.PARCIAL: config.AEB_DECEL_PARCIAL, L.TOTAL: config.AEB_DECEL_TOTAL}.get(estagio, 0.0)


def test_sem_alvo_nao_freia():
    saidas, _ = rodar([L.Entrada(50.0, lista(i), False, ()) for i in range(20)])
    assert all(s.estagio == L.INATIVO and s.alvo_id is None for s in saidas)


@pytest.mark.parametrize("limiar,nome", [(config.AEB_TTC_ALERTA_S, "alerta"), (config.AEB_TTC_PARCIAL_S, "parcial"),
                                         (config.AEB_TTC_TOTAL_S, "total")])
def test_fronteira_com_extrapolacao_entre_as_listas_no_passo_exato(limiar, nome):
    """v = 10 m/s, d0 = 50,05 m: TTC no passo j = 5,005 - 0,01·j. O 1º passo com TTC <= limiar
    é ceil((5,005 - limiar) / 0,01), que cai ENTRE duas listas (a extrapolação conta)."""
    v, d0 = 10.0, 50.05
    j_esperado = math.ceil((d0 / v - limiar) / PASSO)
    saidas, _ = rodar(aproximacao(v, d0, 500))
    minimo = {"alerta": L.ALERTA, "parcial": L.PARCIAL, "total": L.TOTAL}[nome]
    j_ecu = next(j for j, s in enumerate(saidas) if s.estagio >= minimo)
    assert j_ecu == j_esperado, "1º passo com o estágio %s: %d (esperado %d)" % (nome, j_ecu, j_esperado)
    assert not agenda(j_esperado, PASSO, config.RADAR_CICLO_OBJETOS_MS), \
        "o caso tem que cair entre duas listas (senão não testa a extrapolação)"


# --- 2. casos da Etapa 4 ----------------------------------------------------------------------

def test_alvo_que_some_a_menos_de_1_m_nao_solta_o_freio():
    """Histórico real do CCRs a 50 km/h (Etapa 4): x = 1,96 m e 0,98 m nas duas últimas listas
    com o alvo, VrelLong -14,02 m/s, e depois a lista vazia. O pedido continua até o ego parar."""
    v = 14.0247
    d0 = 0.9812 + v * 1275 * PASSO                 # o alvo a 0,98 m no passo 1275 (a lista real)
    entradas = aproximacao(v, d0, 1283, alvo_ate=0.5)   # a lista do passo 1282 vem vazia
    assert entradas[1282].lista is not None and entradas[1282].lista.objetos == ()
    assert entradas[1275].lista.objetos[0].dist_long == pytest.approx(0.9812, abs=1e-6)
    # depois do contato o log segue: o ego desacelera até parar e fica parado
    entradas += [L.Entrada(max(0.0, 50.0 - 2.0 * k), None, False, ()) for k in range(40)]
    entradas += [L.Entrada(0.0, None, False, ()) for _ in range(LIM.segurar_passos + 5)]
    saidas, _ = rodar(entradas)
    primeiro = next(j for j, s in enumerate(saidas) if s.freio)
    parado = next(j for j, e in enumerate(entradas) if j > 1282 and e.v_kmh <= config.AEB_V_PARADO_KMH)
    assert all(s.freio for s in saidas[primeiro:parado]), \
        "o freio caiu antes de o ego parar (objeto sumiu != sem obstáculo)"
    assert saidas[1282].alvo_mantido and saidas[1282].estagio == L.TOTAL
    # parado: segura por AEB_SEGURAR_PARADO_S (contado em 0x110) e solta
    assert all(s.estagio == L.SEGURANDO and s.freio for s in saidas[parado:parado + LIM.segurar_passos])
    assert not saidas[parado + LIM.segurar_passos].freio


def test_alvo_longe_que_some_e_solto_depois_do_coast_sem_frenagem():
    v = 10.0
    entradas = aproximacao(v, 70.0, 200, alvo_ate=60.0)     # some a 60 m (TTC 6 s), no passo 100
    saidas, _ = rodar(entradas)
    ultimo_com = max(j for j, e in enumerate(entradas) if e.lista is not None and e.lista.objetos)
    assert all(not s.freio for s in saidas)
    mantido = [j for j, s in enumerate(saidas) if s.alvo_mantido]
    assert mantido, "o alvo tem que ser mantido (extrapolado) por um tempo"
    solto = next(j for j, s in enumerate(saidas) if j > ultimo_com and s.alvo_id is None)
    assert solto - ultimo_com == LIM.coast_passos + 1


def test_alvo_longe_que_some_durante_a_frenagem_e_solto_depois_do_coast():
    v = 10.0
    entradas = aproximacao(v, 25.0, 300, alvo_ate=18.0)     # freia (TTC 2,0 a 20 m) e some a 18 m
    saidas, _ = rodar(entradas)
    ultimo_com = max(j for j, e in enumerate(entradas) if e.lista is not None and e.lista.objetos)
    assert saidas[ultimo_com].freio
    assert all(s.freio for s in saidas[ultimo_com:ultimo_com + LIM.coast_passos + 1])
    assert not saidas[ultimo_com + LIM.coast_passos + 1].freio


def test_objeto_novo_perto_do_t0_freia_so_depois_da_confirmacao():
    """80 km/h, o objeto aparece já a TTC 1,2 s: na 1ª lista não freia; na 2ª, frenagem total."""
    v = 80 / 3.6
    entradas = aproximacao(v, 1.2 * v + 0.0001, 60, alvo_desde=0)
    listas = [j for j, e in enumerate(entradas) if e.lista is not None]
    saidas, _ = rodar(entradas)
    assert all(not s.alerta for s in saidas[:listas[1]]), "freou com o objeto visto numa lista só"
    assert saidas[listas[1]].estagio == L.TOTAL


def test_fantasma_de_uma_lista_so_nunca_freia():
    entradas = [L.Entrada(50.0, lista(0, (5, 5.0, 0.0, -14.0)), False, ())]
    entradas += [L.Entrada(50.0, lista(i) if i % 8 == 0 else None, False, ()) for i in range(1, 100)]
    saidas, _ = rodar(entradas)
    assert all(not s.alerta for s in saidas)


def test_troca_de_id_durante_a_frenagem_nao_solta():
    v = 10.0
    entradas = aproximacao(v, 19.0, 40)                     # TTC 1,9 s: frenagem parcial
    estado = None
    saidas, estado = rodar(entradas)
    assert saidas[-1].freio
    d = 19.0 - v * 40 * PASSO
    # o mesmo objeto físico volta com outro Obj_ID
    resto = []
    for k in range(40):
        lst = lista(100 + k, (7, d - v * k * PASSO, 0.0, -v)) if k % 8 == 0 else None
        resto.append(L.Entrada(36.0, lst, False, ()))
    s2, _ = rodar(resto, estado)
    assert all(s.freio for s in s2), "soltou o freio na troca de Obj_ID"
    assert s2[-1].alvo_id == 7


@pytest.mark.parametrize("picos", [
    {150: (16.5,), 151: (11.0,), 152: (10.5,)},                    # troca de marcha (Etapa 2)
    {j: (-32.767,) for j in range(200, 400)},                      # saturado (batida, Etapa 4)
    {j: ((-1) ** j * 30.0,) for j in range(0, 600)},               # ruído grande alternado
])
def test_picos_e_saturacao_do_0x121_nao_mudam_a_decisao(picos):
    base = aproximacao(10.0, 50.05, 600)
    com = aproximacao(10.0, 50.05, 600, accels=picos)
    a, _ = rodar(base)
    b, _ = rodar(com)
    campos = ("estagio", "freio", "alerta", "decel", "ttc", "alvo_id", "distancia", "estado", "alvo_mantido")
    for sa, sb in zip(a, b):
        assert tuple(getattr(sa, c) for c in campos) == tuple(getattr(sb, c) for c in campos)


def test_aceleracao_saturada_e_descartada_e_a_mediana_ignora_um_pico():
    accels = {1: (-1.0,), 2: (-1.0,), 3: (16.5,), 4: (-1.0,), 5: (-1.0,), 6: (32.767,)}
    saidas, _ = rodar(aproximacao(10.0, 80.0, 8, accels=accels))
    assert saidas[3].accel_filt == pytest.approx(-1.0)
    assert saidas[5].accel_filt == pytest.approx(-1.0), "a mediana de 5 não pode seguir o pico"
    assert saidas[6].accel_descartada and saidas[6].accel_filt == pytest.approx(-1.0)
    assert not saidas[5].accel_descartada


def test_sem_lista_do_radar_degradado_e_nao_inicia_frenagem():
    saidas, _ = rodar([L.Entrada(50.0, None, False, ()) for _ in range(30)])
    assert all(s.estado == L.DEGRADADO and not s.freio for s in saidas)
    # o radar some depois de ter visto um alvo longe: degrada depois de AEB_RADAR_AUSENTE_CICLOS
    entradas = aproximacao(10.0, 80.0, 40) + [L.Entrada(36.0, None, False, ()) for _ in range(60)]
    saidas, _ = rodar(entradas)
    ultima = max(j for j, e in enumerate(entradas) if e.lista is not None)
    assert saidas[ultima + LIM.ausente_passos].estado != L.DEGRADADO
    assert saidas[ultima + LIM.ausente_passos + 1].estado == L.DEGRADADO
    assert all(not s.freio for s in saidas)


def test_salto_de_meas_counter_e_lista_incompleta_so_viram_flag():
    e = [L.Entrada(36.0, lista(0, (0, 30.0, 0.0, -10.0)), False, ()),
         L.Entrada(36.0, lista(1, (0, 29.9, 0.0, -10.0)), True, ()),
         L.Entrada(36.0, lista(5, (0, 29.8, 0.0, -10.0)), False, ())]
    saidas, _ = rodar(e)
    assert not saidas[1].meas_salto and saidas[1].lista_incompleta
    assert saidas[2].meas_salto
    assert [s.estagio for s in saidas] == [L.INATIVO, L.INATIVO, L.INATIVO]
    assert saidas[2].meas_usada == 5


# --- 3. liberação -----------------------------------------------------------------------------

def test_alvo_se_afastando_solta_o_freio():
    e = aproximacao(10.0, 15.0, 20)
    saidas, estado = rodar(e)
    assert saidas[-1].freio
    s2, _ = rodar([L.Entrada(36.0, lista(50, (0, 12.0, 0.0, +0.5)), False, ())], estado)
    assert not s2[0].freio and s2[0].estagio == L.INATIVO


@pytest.mark.parametrize("vrel", [0.0, -0.25, -0.5])
def test_freando_com_o_alvo_quase_parado_relativamente_nao_solta(vrel):
    """Perto da parada o TTC = d/v explode e o VrelLong quantizado chega a 0: nada disso solta."""
    e = aproximacao(10.0, 15.0, 20)
    saidas, estado = rodar(e)
    assert saidas[-1].freio
    s2, _ = rodar([L.Entrada(3.0, lista(50 + k, (0, 3.0, 0.0, vrel)), False, ()) for k in range(20)], estado)
    assert all(s.freio for s in s2)


# --- 4. pureza e determinismo ----------------------------------------------------------------

def test_modulo_nao_importa_relogio_nem_io():
    arvore = ast.parse(open(L.__file__, encoding="utf-8").read())
    proibidos = {"time", "datetime", "can", "socket", "os", "random", "threading", "select"}
    importados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            importados.add((no.module or "").split(".")[0])
    assert not (importados & proibidos), importados & proibidos


def test_mesma_sequencia_mesma_saida():
    e = aproximacao(80 / 3.6, 120.0, 600, quantizar=True, accels={100: (16.5,)})
    a, ea = rodar(e)
    b, eb = rodar(e)
    assert a == b and ea == eb


# --- 5. malha fechada cinemática (ajuste 1 da aprovação) ------------------------------------
# A pior desaceleração do pedal 1 medida no CARLA na faixa crível (Etapa 6: 7,45-7,47 m/s² a
# 80 km/h; a Etapa 5 supunha 8,0). O parcial é exatamente o pedido (AEB_DECEL_PARCIAL, 4 m/s²),
# sem o piso de ~4,7 m/s² do acelerador zero do CARLA: o veredito não depende do freio a mais.
A_MAX = config.DECEL_MAX_CARLA_PIOR
LATENCIA_PASSOS = 10  # 0,1 s entre o pedido e o atuador
SUBIDA_S = 0.2        # 0 -> A_MAX em 0,2 s


def malha_fechada(v_kmh):
    """Massa pontual freando pelo pedido da ECU, radar sintético a 72 ms quantizado (LSB do DBC).
    Devolve (d mínima, passos, soltou antes de parar?, freou?)."""
    v = v_kmh / 3.6
    d = v * 6.0 + 20.0
    estado, hist, a, meas = L.estado_inicial(), [], 0.0, 0
    freou = soltou = False
    d_min = d
    pedidos = set()
    for j in range(20000):
        lst = None
        if agenda(j, PASSO, config.RADAR_CICLO_OBJETOS_MS):
            lst = lista(meas, (0, round(d / LSB_DIST) * LSB_DIST, 0.0, round(-v / LSB_VREL) * LSB_VREL))
            meas += 1
        estado, s = L.decidir(estado, L.Entrada(v * 3.6, lst, False, ()), LIM)
        if s.freio:
            freou = True
        elif freou and v > 0:
            soltou = True
        hist.append(s.decel if s.freio else 0.0)
        pedido = min(A_MAX, hist[-LATENCIA_PASSOS - 1] if len(hist) > LATENCIA_PASSOS else 0.0)
        pedidos.add(pedido)
        a = min(pedido, a + A_MAX / SUBIDA_S * PASSO) if pedido > a else pedido
        v = max(0.0, v - a * PASSO)
        d -= v * PASSO
        d_min = min(d_min, d)
        if v == 0.0 or d <= 0:
            malha_fechada.pedidos = pedidos
            return d_min, j, soltou, freou, v
    raise AssertionError("não terminou")


@pytest.mark.parametrize("v_kmh", list(range(10, 85, 5)))
def test_malha_fechada_para_sem_contato_e_sem_soltar_antes_de_v_zero(v_kmh):
    d_min, _, soltou, freou, v_fim = malha_fechada(v_kmh)
    assert freou
    assert not soltou, "o pedido de freio caiu antes de v = 0"
    assert v_fim == 0.0 and d_min > 0, "contato a %d km/h (d mínima %.2f m)" % (v_kmh, d_min)


def test_malha_fechada_usa_o_parcial_pedido_e_o_maximo_medido():
    """O atuador da malha cinemática dá exatamente o parcial pedido (4 m/s²) e satura no máximo
    medido no CARLA (7,45 m/s²): nada do freio a mais do CARLA entra no argumento."""
    assert A_MAX == config.DECEL_MAX_CARLA_PIOR == 7.45
    malha_fechada(80)
    assert malha_fechada.pedidos == {0.0, config.AEB_DECEL_PARCIAL, A_MAX}
    assert config.AEB_DECEL_PARCIAL == 4.0 and config.AEB_DECEL_TOTAL > A_MAX
