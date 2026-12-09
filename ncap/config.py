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
EVIDENCIAS_ETAPA_3 = "validacao/evidencias/etapa-3"

# --- Ponte: estado do veículo no CAN (Etapa 2) -------------------------------------
# Layout, ciclos (GenMsgCycleTime) e faixas no DBC; a ponte (ncap/ponte.py) lê daqui.
DBC_VEICULO = "ncap/dbc/veiculo.dbc"
# Contador de 0 a 14, como no perfil P01 do AUTOSAR E2E (15 reservado).
# PROPOSTA: a escolha do perfil P01 (o DBC traz [0|14]).
CONTADOR_MAX = 14

# Leitura das luzes (LightState do 0x150, fix/light-state). O get_light_state é RPC (~0,2 ms,
# com picos de 9,4 ms na D1 da Etapa 4): a ponte só o chama a cada este período e repete o
# último valor nos 0x150 do meio (que continuam saindo a cada 100 ms, como no DBC).
# PROPOSTA: 1 s; uma mudança nas luzes chega ao CAN com até 1 s de atraso (nos cenários NCAP
# ninguém muda as luzes).
PERIODO_LEITURA_LUZES_MS = 1000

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

# --- CCRs (Etapa 3): Euro NCAP TEST PROTOCOL – AEB Car-to-Car systems -----------------
# Referência: versão 4.3.1, fevereiro de 2024 ("Implementation 2023"). Os valores com
# seção (§) vêm do protocolo; os marcados PROPOSTA são escolha nossa.
PROTOCOLO = {"nome": "Euro NCAP TEST PROTOCOL - AEB Car-to-Car systems", "versao": "4.3.1",
             "data": "2024-02", "implementacao": "2023"}
CCRS_TTC_T0_S = 4.0           # §4.1.1: T0 (início do teste) = TTC 4 s
CCRS_VELOCIDADE_MIN_KMH = 10.0  # §8.2.2.1: CCRs AEB de 10 a 80 km/h, de 5 em 5 km/h
CCRS_VELOCIDADE_MAX_KMH = 80.0  # §8.2.2.1
CCRS_VELOCIDADE_PASSO_KMH = 5.0  # §8.2.2.1: "de 5 em 5 km/h"
CCRS_TOL_VUT_KMH = (0.0, 1.0)   # §8.4.2: velocidade do VUT "+1,0 km/h" -> faixa [v, v + 1,0]
CCRS_TOL_GVT_KMH = 1.0        # §8.4.2: velocidade do GVT ±1,0 km/h (alvo parado: |v| <= 1)
CCRS_TOL_LATERAL_M = 0.05     # §8.4.2 e §3.3.1: CCR, 0 ± 0,05 m (eixo dianteiro do VUT x traseira do GVT)
CCRS_RESOLUCAO_KMH = 0.1      # §4.2: velocidades registradas com 0,1 km/h
# PROPOSTA: o protocolo só tem tolerância de guinada no CCFtap (0 ± 1,0 °/s, §8.4.2);
# aplicamos o mesmo valor ao CCR.
CCRS_TOL_GUINADA_GRAUS_S = 1.0
CCRS_VELOCIDADE_PADRAO_KMH = 50.0  # PROPOSTA: topo da faixa AEB + FCW (10-50 km/h, §8.2.2.1)
CCRS_SETPOINT_ACIMA_KMH = 0.5  # PROPOSTA: o piloto mira o meio da faixa [v, v + 1]
CCRS_ALVO_BLUEPRINT = "vehicle.lincoln.mkz_2020"  # PROPOSTA: o GVT (§5) é um carro comum no CARLA
CCRS_ALVO_FREIO_DE_MAO = True  # PROPOSTA: alvo com física ligada e freio de mão (a batida é física)
# PROPOSTA: distância de aceleração = v²/(2·A) + v·T_ESTAB (medido: 50,5 km/h na faixa
# em 62 m e 80,5 km/h em 103 m, com o PI e acelerador até 1,0)
CCRS_A_ACEL = 2.0             # PROPOSTA: m/s² (medido ~4,3 m/s² de 0 a 80 km/h)
CCRS_T_ESTAB_S = 3.0          # PROPOSTA: s na velocidade antes do T0
CCRS_FOLGA_M = 10.0           # PROPOSTA: m além de d_acel + v·TTC(T0)
CCRS_COMPRIMENTOS_M = 6.0     # PROPOSTA: meia caixa do ego + meia do alvo, para a reta (antes de criar os atores)
CCRS_TETO_EXTRA_S = 2.0       # PROPOSTA: teto de passos = tempo previsto até o alvo + isto
CCRS_PARADO_KMH = 0.1         # PROPOSTA: abaixo disto, o ego parou (fim sem contato)
# Repetições ("mesmo resultado em 5 repetições", ROADMAP). PROPOSTA: mesmo veredito,
# V_impact a até a resolução (§4.2) da mediana e o passo do impacto a até 1 passo dela.
REPETICOES_N = 5              # PROPOSTA (ROADMAP: 5 repetições)
REPETICAO_TOL_KMH = 0.1       # PROPOSTA: = CCRS_RESOLUCAO_KMH
REPETICAO_TOL_PASSOS = 1      # PROPOSTA

# --- Radar ARS408 emulado no vcan2 (Etapa 4; ncap/radar.py) ----------------------------
# Referência: "Standard Radar Interface - Technical Documentation", Continental Engineering
# Services, V1.12 (10/10/2019; ARS408 SW 04.30.02), em docs_locais/ (fora do git). Os
# valores com § ou Tab. vêm dela; os marcados PROPOSTA são escolha nossa.
# O DBC (subconjunto transcrito, só o SensorID 0) fica FORA do git até decidir a licença:
# em outra máquina, copie à mão para este caminho.
DBC_RADAR = "ncap/dbc/radar.dbc"
DBC_RADAR_ORIGINAL = "ncap/dbc/ARS40X_CAN_Database_ID0-7.dbc"  # DBC da Continental (fora do git)
PDF_RADAR_0X201 = "ncap/dbc/radar_pdf_0x201.json"  # Tab. 11 transcrita, só para o teste (fora do git)
# PROPOSTA: ciclo nominal da lista de objetos, dentro dos 70-80 ms da Fig. 25 (§10). Com passo
# de 10 ms, a agenda dá intervalos de 70 e 80 ms, com média de 72.
RADAR_CICLO_OBJETOS_MS = 72
RADAR_CICLO_OBJETOS_FAIXA_MS = (70.0, 80.0)  # §10, Fig. 25: "70-80 msec"
RADAR_CICLO_ESTADO_MS = 1000  # §7, §7.1, Fig. 8: 0x201 e 0x700 "once per second"
RADAR_MAX_OBJETOS = 100       # §10.1, Tab. 40: "max. 100 Objects"
RADAR_MEAS_COUNTER_MODULO = 65536  # §10.1, Tab. 40: volta a 0 depois de 65535
RADAR_ALCANCE_M = 250.0       # §7.1, Tab. 11: RadarState_MaxDistanceCfg padrão 250 m
# PROPOSTA: meia abertura em azimute. O §2 remete à "Technical Description" (fora deste PDF);
# 50° é só o limite do filtro de azimute do 0x202 (§6.2, Tab. 5), usado como referência.
RADAR_AZIMUTE_GRAUS = 50.0
# PROPOSTA: radar no centro do para-choque dianteiro do ego (o §5 supõe o radar "na frente").
RADAR_POSICAO = "centro do para-choque dianteiro do ego (bounding_box), no plano"
# PROPOSTA: RCS fixo por tipo de ator (o emulador não calcula reflexão)
RADAR_RCS_DBM2 = {"vehicle": 10.0, "walker": -5.0}
# PROPOSTA: abaixo disto (m/s, velocidade do objeto sobre o solo), o objeto está parado:
# DynProp 0x1 (stationary) se nunca andou, 0x6 (stopped) se já andou (Tab. 41).
RADAR_PARADO_M_S = 0.5
RADAR_INTERFACE_VERSION = 0   # PROPOSTA: o PDF não dá o valor do Obj_InterfaceVersion
RADAR_SORT_INDEX = 1          # PROPOSTA: 0x1 "sorted by range" (Tab. 11); o corte em 100 fica com os mais perto
RADAR_VERSAO = (4, 30, 2)     # §7.7, Tab. 24: Major/Minor/Patch = SW ARS408 04.30.02 (capa do PDF)
RADAR_VERSAO_EXTENDED_RANGE = 0  # PROPOSTA: versão de alcance padrão (Tab. 24/25)
RADAR_VERSAO_COUNTRY_CODE = 0    # PROPOSTA: versão internacional (Tab. 24/25)
# Períodos no vcan2 (candump -ta, só no --realtime; ncap/periodos_radar.py).
# PROPOSTA (plano da Etapa 4, D1): o intervalo NOMINAL (pela agenda, em passos) fica em
# {70, 80} ms; o MEDIDO em [70 - jitter, 80 + jitter]; média = ciclo nominal ± 1 %;
# 0 saltos de MeasCounter. O 0x201 usa a TOL_PERIODO da Etapa 2.
TOL_RADAR = {"jitter_ms": 2.0, "media_rel": 0.01}
EVIDENCIAS_ETAPA_4 = "validacao/evidencias/etapa-4"

# --- ECU de AEB em software (Etapa 5; ncap/dut/) -----------------------------------------
# O protocolo Euro NCAP avalia o resultado (evitar ou reduzir o impacto), não fixa os limiares
# da ECU: todos os valores abaixo são PROPOSTA. Saídas no ncap/dbc/dut.dbc (0x0A0, 0x0A1).
DBC_DUT = "ncap/dbc/dut.dbc"
# PROPOSTA: alerta (FCW). Ordem de grandeza: o teste de confirmação de FCW da NHTSA cobra o
# alerta com TTC >= 2,1 s para o alvo parado; aqui, com 0,5 s de folga.
AEB_TTC_ALERTA_S = 2.6
# PROPOSTA: frenagem parcial e total (TTC e desaceleração pedida). Cinemática do plano da
# Etapa 5 (massa pontual, 8 m/s² de máximo, 0,1 s de latência, 0,2 s de subida): para sem
# contato de 10 a 80 km/h (sobra ~2 m a 80). Com 6 m/s² bateria acima de ~70 km/h: a Etapa 6
# mede a desaceleração real do CARLA. Conferido por test_ncap_aeb_logica (malha fechada).
AEB_TTC_PARCIAL_S = 2.0       # PROPOSTA: s
AEB_DECEL_PARCIAL = 4.0       # PROPOSTA: m/s²
AEB_TTC_TOTAL_S = 1.4         # PROPOSTA: s
AEB_DECEL_TOTAL = 9.8         # PROPOSTA: m/s² (~1 g = "frenagem máxima"; a bancada satura o pedal em 1)
# PROPOSTA: meia largura do corredor à frente; cobre a sobreposição de 50 % (~0,95 m entre os
# centros) e exclui a faixa vizinha (3,5 m).
AEB_CORREDOR_MEIA_M = 1.5
AEB_VREL_MIN_M_S = 0.25       # 1 LSB do Obj_VrelLong (radar.dbc): abaixo disso, "não se aproxima"
# PROPOSTA: listas seguidas com o mesmo Obj_ID antes de um objeto poder disparar a frenagem
# (objeto novo perto do T0 a 80 km/h; fantasma de uma lista só).
AEB_CONFIRMAR_CICLOS = 2
# PROPOSTA: ciclos do radar (de 80 ms, o pior da agenda) em que um alvo longe que saiu da lista
# continua extrapolado; >= AEB_CONFIRMAR_CICLOS, para cobrir a troca de Obj_ID.
AEB_COAST_CICLOS = 3
# PROPOSTA: alvo que sai da lista a esta distância (extrapolada) ou menos = colisão iminente:
# mantido até o ego parar. Maior que 1 ciclo de 80 ms a 80 km/h (1,8 m); a Etapa 4 mostrou o
# alvo saindo da lista a ~1 m do contato.
AEB_PERDA_PERTO_M = 2.0
# PROPOSTA: ciclos do radar (de 80 ms) sem nenhuma lista -> degradado (não inicia frenagem).
AEB_RADAR_AUSENTE_CICLOS = 3
AEB_V_MIN_KMH = 5.0           # PROPOSTA: abaixo disto a ECU não inicia frenagem
AEB_V_PARADO_KMH = 0.5        # PROPOSTA: ego parado (pelo 0x110, nunca pela aceleração)
AEB_SEGURAR_PARADO_S = 2.0    # PROPOSTA: freio segurado com o ego parado, contado em quadros 0x110
AEB_MEDIANA_ACEL = 5          # PROPOSTA: amostras válidas do LongAccel na mediana (só diagnóstico)
AEB_STATUS_A_CADA = 10        # PROPOSTA: um 0x0A1 a cada 10 quadros 0x110 (100 ms, o ciclo do DBC)
EVIDENCIAS_ETAPA_5 = "validacao/evidencias/etapa-5"

# --- Malha fechada (Etapa 6): a ECU no laço do run.py ------------------------------------
# Dois conceitos SEPARADOS (plano da Etapa 6, item 3):
#  - timeout de falha da ECU (abaixo): só detecta uma ECU morta ou travada no modo do veredito
#    (passo travado). Ali o relógio não muda o resultado, então a margem é grande;
#  - orçamento de tempo real: é a distribuição da espera pelo 0x0A0 medida no laço, separada do
#    tick e da ponte (relatório do run.py e D1 do medir_desempenho). Não é este valor.
# PROPOSTA: 3 ciclos do 0x110 (30 ms), como os "3 ciclos" propostos para os testes INT; ~10x o
# pior máximo da latência da ECU medido na Etapa 5 (3,2 ms; p99 0,64-0,99 ms). A espera vem
# ANTES do tick: os picos do world.tick() (9,24 ms) não somam a ela.
ECU_TIMEOUT_S = 0.030
ECU_PRONTA_TIMEOUT_S = 15.0   # PROPOSTA: a ECU filha tem que dizer "ECU pronta" neste tempo (carrega os DBCs)
# PROPOSTA: antes de começar, nenhum 0x0A0 pode aparecer no barramento por 100 ms (10 ciclos do
# 0x110): uma ECU esquecida de outra execução responderia junto e contaminaria o teste.
ECU_SILENCIO_S = 0.100
# PROPOSTA: no fim, o dreno espera 50 ms (5 ciclos) por um 0x0A0 a mais (duplicado atrasado)
ECU_DRENO_FINAL_S = 0.050
ECU_SAIDA_DIR = "logs/ecu"    # log, resumo e stderr da ECU filha (--ecu software); logs/ fica fora do git
# Conversão do pedido de desaceleração (0x0A0) em pedal de freio: pontos (pedal, m/s²) da
# frenagem do ego no CARLA a 50 km/h (python -m ncap.medir_frenagem), na faixa crível (de 0,8 v0
# até FRENAGEM_FAIXA_FIM_KMH, pela distância; o MFDD do R13-H inclui o artefato abaixo de
# ~20 km/h). A do pedal 1 é a DECEL_MAX_CARLA.
# PROPOSTA, medida em 2026-12-09 (servidor novo, na tomada; validacao/evidencias/etapa-6/frenagem/).
# Limite do CARLA: com o acelerador em 0, o ego já desacelera ~4,7 m/s² (pedal 0,01: 4,66): um
# pedido abaixo disso não é alcançável (o parcial de 4,0 m/s² sai a 5,34, +33 %: otimista).
FREIO_DECEL_TABELA = ((0.0, 0.0), (0.05, 5.476), (0.1, 5.713), (0.15, 5.935), (0.25, 6.371), (0.5, 7.629),
                      (0.75, 7.941), (1.0, 9.061))
DECEL_MAX_CARLA = FREIO_DECEL_TABELA[-1][1]   # PROPOSTA: a do pedal 1 a 50 km/h (9,06 m/s², medida)
# PROPOSTA: a pior desaceleração do pedal 1 na faixa crível (a 80 km/h: 7,47 e 7,45 m/s² em duas
# matrizes de 2026-12-09); é a da malha fechada cinemática da Etapa 5 (tests/ncap/test_ncap_aeb_logica.py)
DECEL_MAX_CARLA_PIOR = 7.45
DECEL_MAX_MINIMA = 6.0        # PROPOSTA: abaixo disto, os TTCs da Etapa 5 têm que ser revistos (para e mostra)
# Cenário de frenagem (python -m ncap.run --cenario frenagem; matriz: python -m ncap.medir_frenagem)
FRENAGEM_SEGURAR_S = 1.0      # PROPOSTA: s na velocidade antes de frear
FRENAGEM_PARADO_KMH = 0.5     # PROPOSTA: parado (fim da frenagem), como o AEB_V_PARADO_KMH
FRENAGEM_TETO_S = 60.0        # PROPOSTA: teto de tempo simulado do cenário
# PROPOSTA: só para a reta exigida (antes de medir): decel >= max(1,0; 4,0 x pedal) m/s²
FRENAGEM_DECEL_ESTIMADA_MIN = 1.0
FRENAGEM_DECEL_ESTIMADA_POR_PEDAL = 4.0   # PROPOSTA: ver acima
# PROPOSTA: (km/h, pedal) da matriz; a 50 km/h a curva do pedal (com os pedais baixos, onde
# fica o pedido parcial da ECU), e o pedal 1 a 20 e a 80 km/h
FRENAGEM_MATRIZ = ((50.0, 0.05), (50.0, 0.10), (50.0, 0.15), (50.0, 0.25), (50.0, 0.5), (50.0, 0.75),
                   (50.0, 1.0), (20.0, 1.0), (80.0, 1.0))
# PROPOSTA: faixa crível da desaceleração, de 0,8 v0 (o vb do R13-H) até 25 km/h, pela distância.
# Abaixo de ~20 km/h o veículo do CARLA 0.9.15 freia a 20-26 m/s² (artefato da física; medido
# em 2026-12-09): o MFDD (até 0,1 v0) inclui essa cauda e fica só como informação.
FRENAGEM_FAIXA_FIM_KMH = 25.0
FRENAGEM_TOL_REL = 0.10       # PROPOSTA: teste -m carla: decel do pedal 1 a 50 km/h (faixa) = DECEL_MAX_CARLA ± 10 %
# PROPOSTA: conferência da tabela em uso: pedir FRENAGEM_CONFERENCIA_DECEL a 50 km/h (pedal pela
# tabela) e medir a desaceleração na faixa crível; tem que ficar a ± 15 % do pedido. É um pedido
# que a tabela alcança (entre os pedais 0,25 e 0,5); o AEB_DECEL_PARCIAL (4,0) fica abaixo do piso
# do acelerador zero e é medido só como informação (o otimismo fica visível no relatório)
FRENAGEM_CONFERENCIA_DECEL = 7.0
FRENAGEM_CONFERENCIA_KMH = 50.0    # PROPOSTA: km/h da conferência (a da tabela)
FRENAGEM_CONFERENCIA_TOL_REL = 0.15   # PROPOSTA: ± 15 %
# PROPOSTA: robustez do "aprovado" ao artefato: abaixo de ARTEFATO_FRENAGEM_KMH, um carro real
# precisaria de v²/(2 x DECEL_CARRO_REAL) para parar; a diferença para o que o CARLA percorreu
# é a distância extra que a parada teria que sobrar
ARTEFATO_FRENAGEM_KMH = 20.0
DECEL_CARRO_REAL = 8.0        # PROPOSTA: m/s², carro real freando abaixo de 20 km/h
EVIDENCIAS_ETAPA_6 = "validacao/evidencias/etapa-6"

# --- Validação visual (feat/gravacao-replay; fora do ROADMAP) ------------------------
# --gravar ARQ: um nome sem diretório vai para esta pasta (fora do git, como todas as
# evidências: a gravação é binária e se refaz rodando o run.py de novo). O caminho passado
# ao servidor é SEMPRE absoluto: o servidor roda com o HOME próprio do up_ncap, e um caminho
# relativo iria parar no .carla_home/.
GRAVACOES_DIR = "validacao/evidencias/gravacoes"
EVIDENCIAS_VISUAL = "validacao/evidencias/visual"
VISUAL_TEXTO_PASSOS = 10      # PROPOSTA: o texto no mundo é redesenhado a cada 10 passos (100 ms)
VISUAL_SEGURAR_S = 3.0        # PROPOSTA: ticks extras no fim (s de simulação) para o veredito aparecer
# PROPOSTA: câmera do espectador atrás do ego: (m atrás do centro, m acima, pitch em graus)
VISUAL_CAMERA = (8.0, 3.0, -12.0)
VISUAL_TEXTO_ALTURA_M = 2.5   # PROPOSTA: altura do texto acima do centro do ego
VISUAL_VREL_MIN_M_S = 0.25    # PROPOSTA: TTC só com VrelLong < -0,25 m/s (1 LSB do Obj_VrelLong)
REPLAY_ANTES_DO_T0_S = 1.0    # PROPOSTA: --a-partir t0 começa o replay 1 s antes do T0
REPLAY_MARCA_ACIMA_M = 1.0    # PROPOSTA: as marcas do T0 e do impacto ficam 1 m acima do painel do replay
REPLAY_MARCA_S = 3.0          # PROPOSTA: cada marca é redesenhada no ego por 3 s de relógio (a vida da marca antes)

# --- Matriz do CCRs (Etapa 7; ncap/matriz.py) ------------------------------------------
# As velocidades do protocolo (§8.2.2.1): de CCRS_VELOCIDADE_MIN_KMH a CCRS_VELOCIDADE_MAX_KMH,
# de CCRS_VELOCIDADE_PASSO_KMH em CCRS_VELOCIDADE_PASSO_KMH (15 velocidades, só 100 % de sobreposição).
MATRIZ_VELOCIDADES = tuple(float(v) for v in range(int(CCRS_VELOCIDADE_MIN_KMH), int(CCRS_VELOCIDADE_MAX_KMH) + 1,
                                                   int(CCRS_VELOCIDADE_PASSO_KMH)))
# PROPOSTA: as duas colunas do relatório: sem a ECU (referência: reprova em velocidade cheia) e com a
# ECU de AEB em software no laço (passo travado)
MATRIZ_ECUS = ("nenhuma", "software")
# PROPOSTA: teto de relógio de um caso (o CCRs 80 com a ECU leva ~10 s); estourou -> SIGINT ao run.py
# (a limpeza dele restaura o servidor) e o caso falha
MATRIZ_TIMEOUT_CASO_S = 300.0
# PROPOSTA: "limite da bancada" = inválido SÓ por estas tolerâncias (o ego anda com steer = 0, sem
# controle lateral: a deriva passa de 0,05 m nas velocidades altas; etapa-6.md). Nunca vira aprovado.
MATRIZ_TOLERANCIAS_DA_BANCADA = ("lateral", "guinada")
EVIDENCIAS_ETAPA_7 = "validacao/evidencias/etapa-7"
