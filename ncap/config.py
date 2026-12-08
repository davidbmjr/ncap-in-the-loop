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
# Etapa 2 (revisão): o "andando" de 5000 passos a 0,5 de acelerador chegava a 64 km/h,
# saía da reta (~440 m) e batia no guard-rail. Agora ele tem um limite de velocidade
# (o piloto PI do ncap/piloto.py) e a reta exigida no spawn cobre a execução inteira:
# max(RETA_DISTANCIA_M, v_max x passos x passo + RETA_MARGEM_M).
VELOCIDADE_ANDANDO_KMH = 30.0  # PROPOSTA: limite do "andando" (0 = sem limite, acelerador constante)
RETA_MARGEM_M = 30.0          # PROPOSTA: reta além da distância máxima da execução

# --- Piloto PI de velocidade (Etapa 3; ncap/piloto.py) -------------------------------
# PROPOSTA: ganhos sobre o erro em km/h; saída u > 0 = acelerador, u < 0 = freio.
# Anti-windup: integração condicional (congela saturado no sentido do erro) e o
# integrador limitado a PILOTO_INTEGRAL_MAX (km/h·s).
PILOTO_KP = 0.1               # PROPOSTA: acelerador por km/h de erro
PILOTO_KI = 0.05              # PROPOSTA: acelerador por km/h·s de erro acumulado
PILOTO_ACEL_MAX = 1.0         # PROPOSTA: acelerador máximo (medido: ~4,3 m/s² médios de 0 a 80 km/h)
PILOTO_FREIO_MAX = 0.3        # PROPOSTA: freio máximo do piloto (só para segurar a velocidade)
PILOTO_INTEGRAL_MAX = 20.0    # PROPOSTA: |integral| máximo, em km/h·s (= acel_max / ki)
RETA_DESVIO_MAX_GRAUS = 1.0   # PROPOSTA: desvio de guinada máximo para a reta valer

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
EVIDENCIAS_ETAPA_2 = "validacao/evidencias/etapa-2"

# --- Ponte: estado do veículo no CAN (Etapa 2) -------------------------------------
# Layout, ciclos (GenMsgCycleTime) e faixas no DBC; a ponte (ncap/ponte.py) lê daqui.
DBC_VEICULO = "ncap/dbc/veiculo.dbc"
# Contador de 0 a 14, como no perfil P01 do AUTOSAR E2E (15 reservado).
# PROPOSTA: a escolha do perfil P01 (o DBC traz [0|14]).
CONTADOR_MAX = 14

# Critério do laço completo (envio + tick + leitura + codificação), por execução.
# PROPOSTA (plano da Etapa 2, D1): p99 < 7 ms (a REGRA_PASSO aplicada ao laço);
# laços acima do passo <= 0,1 % das amostras; máximo < 2 passos; no --realtime,
# overruns após o aquecimento <= 0,1 % e atraso máximo < 1 passo.
CRITERIO_LACO = {
    "p99_max_s": 0.007,
    "fracao_acima_do_passo_max": 0.001,
    "max_em_passos": 2.0,
    "fracao_overruns_max": 0.001,
    "atraso_max_em_passos": 1.0,
}

# Períodos no vcan0 (candump -ta, só no --realtime), relativos ao ciclo de cada ID.
# PROPOSTA (plano da Etapa 2, D3): média = ciclo ± 1 %; p1 e p99 = ciclo ± 10 %;
# máximo < 2 ciclos (nenhum quadro perdido).
TOL_PERIODO = {"media_rel": 0.01, "p1_p99_rel": 0.10, "max_em_ciclos": 2.0}

# Velocidade no CAN x get_velocity() do mesmo passo, com acelerador constante.
# PROPOSTA: até 1 LSB do VehicleSpeed (o cantools arredonda: o erro esperado é <= 0,5 LSB).
TOL_VELOCIDADE_LSB = 1.0
# PROPOSTA: 1000 passos (10 s) com acelerador 0,5: o ego passa de 20 km/h.
PASSOS_VELOCIDADE = 1000
# PROPOSTA: abaixo disso o teste de velocidade seria trivial (ego quase parado).
VELOCIDADE_MIN_TESTE_KMH = 20.0
