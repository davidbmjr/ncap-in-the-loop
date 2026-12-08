"""Constantes do ncap-in-the-loop.

Convenção: toda constante que é escolha nossa (e não vem de norma, do DBC ou
do CARLA) tem a palavra PROPOSTA no comentário da mesma linha ou da linha de
cima. As de origem conhecida dizem a origem.
"""

# --- Servidor do CARLA -------------------------------------------------------------
HOST = "localhost"            # servidor local (CLAUDE.md, Etapa 1 em diante)
PORTA = 2000                  # porta RPC padrão do CARLA
TIMEOUT_S = 20.0              # PROPOSTA: o load_world do Town04 leva ~10 s nesta máquina
MAPA = "Town04"               # CLAUDE.md: Town04 para os testes (rodovia longa e reta)

# --- Passo da simulação ------------------------------------------------------------
# PROPOSTA: 10 ms ou 20 ms, conforme a medição da Etapa 1 (REGRA_PASSO abaixo).
PASSO_S = 0.010
# PROPOSTA: 5000 passos (50 s simulados a 10 ms). O p99 sai de 4980 amostras
# (~50 acima dele; com 1000 passos eram ~10 e o p99 variou de 1,37 a 2,52 ms).
# A medição completa (4 execuções, 2 em tempo real) leva ~2 min.
PASSOS_MEDICAO = 5000
# PROPOSTA: os primeiros passos depois de criar o ego (física acomodando, caches)
# ficam fora das estatísticas; aparecem à parte no relatório.
AQUECIMENTO_PASSOS = 20

# Estabilização depois de carregar o mapa (ncap/estabilizacao.py): ticks
# descartados até cumprir as DUAS condições (não se sabe se o servidor estabiliza
# por ticks ou por relógio).
# PROPOSTA: 300 ticks; na bateria os picos foram até o passo 131 após o load_world.
ESTABILIZACAO_APOS_MAPA_PASSOS = 300
# PROPOSTA: 3 s de relógio; os 131 passos foram ~0,16 s de relógio no modo livre.
ESTABILIZACAO_APOS_MAPA_S = 3.0
# PROPOSTA: teto, para nunca ficar preso (a ~1 ms por tick, 3 s dão ~3000 ticks).
ESTABILIZACAO_TETO_PASSOS = 20000

# PROPOSTA: regra do passo. Deixa folga para a ponte CAN e a ECU das próximas
# etapas: (limite do p99 do tick em s, passo em s), em ordem. p99 < 7 ms -> 10 ms;
# p99 < 14 ms -> 20 ms; acima disso, nenhum passo (parar e decidir com o grupo).
REGRA_PASSO = ((0.007, 0.010), (0.014, 0.020))

# --- Ego -----------------------------------------------------------------------------
EGO_BLUEPRINT = "vehicle.lincoln.mkz_2020"  # PROPOSTA: sedã com física completa no 0.9.15
EGO_ROLE_NAME = "hero"        # convenção do CARLA/ScenarioRunner para o ego
ACELERADOR_ANDANDO = 0.5      # PROPOSTA: acelerador constante do cenário "andando"
# PROPOSTA: None = automático: o ponto de spawn com a estrada mais reta à frente.
SPAWN_INDICE = None
RETA_DISTANCIA_M = 200.0      # PROPOSTA: trecho à frente que tem que ser reto
RETA_PASSO_M = 5.0            # PROPOSTA: espaçamento dos waypoints nessa busca

# --- Barramentos (--bus) -------------------------------------------------------------
# CLAUDE.md: vcan0 = veículo, vcan2 = radar ARS408 emulado; na ValueCAN 4-2,
# HSCAN = veículo e HSCAN2 = radar (python-can interface="neovi").
BARRAMENTOS = {
    "vcan": {"veiculo": "vcan0", "radar": "vcan2"},
    "valuecan": {"veiculo": "HSCAN", "radar": "HSCAN2"},
}
BUS_PADRAO = "vcan"

# --- Saída ---------------------------------------------------------------------------
EVIDENCIAS_ETAPA_1 = "validacao/evidencias/etapa-1"
