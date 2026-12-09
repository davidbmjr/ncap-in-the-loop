#!/bin/bash
# =============================================================================
# validacao/etapa-5.sh — verificações da Etapa 5 (ECU de AEB em software,
# ncap/dut/) que não precisam de sudo nem do CARLA.
#
# Cada verificação positiva tem a negativa, que TEM que falhar pelo motivo
# certo: cópias com mutação da lógica (AEB_LOGICA_PATH), da ECU (AEB_ECU_PATH),
# do dut.dbc (DUT_DBC_PATH) e do gerador de logs (ordem radar -> 0x110 trocada).
#
# "Pronto quando" (ROADMAP): testes em tabela (TTC -> decisão) e, reproduzindo um
# log com o canplayer, a ECU pede frenagem no instante esperado, sem o CARLA. A
# seção do canplayer precisa do vcan0 e do vcan2 (EXIGIR_VCAN=1 transforma a
# ausência em falha). Ela também conta, pelos timestamps do kernel, as listas do
# radar que chegaram DEPOIS do 0x110 do mesmo passo: tem que dar 0 (ajuste 2 da
# aprovação; se aparecer algum caso, pare e mostre antes de seguir).
#
# Latência da ECU (0x110 -> 0x0A0, timestamps do kernel): 5000 passos, só vale
# na tomada.
#
# No fim, roda uma CÓPIA do validacao/visual.sh (que roda a cópia do etapa-4.sh,
# com as do 3, 2 e 1), com as evidências em etapa-5/regressao-visual/. Precisa
# do servidor do CARLA SEM janela e RECÉM-INICIADO (EXIGIR_CARLA=1 recomendado).
# SEM_REGRESSAO=1 pula essa parte (só para desenvolvimento: não vale como
# validação). SEM_CARLA=1 é repassado à cópia do visual.sh.
#
# Uso:   conda activate n4s_env && bash validacao/etapa-5.sh
# Saída: validacao/evidencias/etapa-5/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-5"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
limpar_tudo() {
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; nada apagado"; fi
    exec 1>&- 2>&-
    [[ -n "${TEE_PID:-}" ]] && wait "${TEE_PID}" 2>/dev/null
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo_validacao.txt") 2>&1
TEE_PID=$!

ok()     { echo "[OK]    $*"; }
falha()  { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
pulado() { echo "[PULADO] $*"; }
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Etapa 5: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
if [[ "${SEM_REGRESSAO:-0}" != 1 && "${CONDA_DEFAULT_ENV:-}" != "n4s_env" ]]; then
    # a cópia do visual.sh (e as do etapa-1..4.sh dentro dela) recusa sem o n4s_env ativo
    echo "[FALHA] conda ativo: '${CONDA_DEFAULT_ENV:-nenhum}'. A regressão precisa do n4s_env."
    echo "        Rode: conda activate n4s_env  (ou SEM_REGRESSAO=1)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"

# mutante ORIGEM DESTINO "TRECHO" "TROCA" (o TRECHO tem que aparecer exatamente uma vez)
mutante() {
    "${PY}" - "$1" "$2" "$3" "$4" <<'PYEOF'
import sys
origem, destino, trecho, troca = sys.argv[1:5]
s = open(origem, encoding="utf-8").read()
if s.count(trecho) != 1:
    sys.exit("mutação inválida: trecho aparece %d vez(es)" % s.count(trecho))
open(destino, "w", encoding="utf-8").write(s.replace(trecho, troca))
PYEOF
}
pytest_com() {
    local teste=$1 tag=$2; shift 2
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider ${teste} -v > "${EVID}/pytest_${tag}.txt" 2>&1
}
# so_falha TAG TESTE...: o pytest TAG falhou e SÓ nos testes indicados (motivo certo)
so_falha() {
    local tag=$1; shift
    local f="${EVID}/pytest_${tag}.txt" t
    local falhas; falhas=$(grep -E '^(FAILED|ERROR) ' "${f}" | sed -E 's/^(FAILED|ERROR) ([^ ]+).*/\2/' | sed 's/.*:://' | sort -u)
    [[ -n "${falhas}" ]] || return 1
    for t in ${falhas}; do
        local esperado=0 e
        for e in "$@"; do [[ "${t}" == "${e}" || "${t}" == "${e}["* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
# negativo_pytest NOME TAG "ESPERADOS" "TESTES" VAR=valor: falha, e só nos ESPERADOS
negativo_pytest() {
    local nome=$1 tag=$2 esperados=$3 teste=$4; shift 4
    if pytest_com "${teste}" "${tag}" "$@"; then
        falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    elif local -a lista && read -ra lista <<< "${esperados}" && so_falha "${tag}" "${lista[@]}"; then
        ok "negativo: '${nome}' falha no caso errado, como esperado"
    else
        falha "negativo: '${nome}' falhou pelo motivo errado (veja pytest_${tag}.txt)"
    fi
}
T_LOGICA="tests/ncap/test_ncap_aeb_logica.py"
T_ECU="tests/ncap/test_ncap_aeb_ecu.py"
T_DBC="tests/ncap/test_ncap_dut_dbc.py"
T_CANPLAYER="tests/ncap/test_ncap_aeb_canplayer.py"
JSON_REAL="validacao/evidencias/etapa-4/ccrs_realtime.json"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA nem vcan)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v -rs > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
grep -E "^SKIPPED .*(test_ncap_aeb_ecu|radar|0x201)" "${EVID}/pytest.txt" \
    && falha "testes da ECU/radar pulados (falta o ncap/dbc/radar.dbc? ele fica fora do git)"

echo; echo "== 1. ncap/dbc/dut.dbc (versionado) e o radar.dbc (continua fora do git)"
esperar "ncap/dbc/dut.dbc está no git" test -n "$(git ls-files ncap/dbc/dut.dbc)"
fora_do_git() { [[ -z "$(git ls-files "$1")" ]] && git check-ignore -q --no-index "$1"; }
esperar "ncap/dbc/radar.dbc: git check-ignore passa e git ls-files vem vazio" fora_do_git ncap/dbc/radar.dbc
esperar "dut.dbc: layout, ciclos, CRC/contador e ida e volta" pytest_com "${T_DBC}" dut_dbc
mutante ncap/dbc/dut.dbc "${WORK}/dut_contador_15.dbc" \
    ' SG_ AEB_Echo : 12|4@1+ (1,0) [0|14] "" VEICULO' ' SG_ AEB_Echo : 12|4@1+ (1,0) [0|15] "" VEICULO'
negativo_pytest "eco com a faixa do contador do 0x110, 0-14 (mutante: 0-15)" dut_dbc_eco \
    "test_eco_tem_a_faixa_do_contador_do_0x110" "${T_DBC}" DUT_DBC_PATH="${WORK}/dut_contador_15.dbc"
mutante ncap/dbc/dut.dbc "${WORK}/dut_ciclo_20.dbc" \
    'BA_ "GenMsgCycleTime" BO_ 160 10;' 'BA_ "GenMsgCycleTime" BO_ 160 20;'
negativo_pytest "0x0A0 a cada 0x110, 10 ms (mutante: 20 ms)" dut_dbc_ciclo \
    "test_mensagens_ids_ciclos_e_layout" "${T_DBC}" DUT_DBC_PATH="${WORK}/dut_ciclo_20.dbc"

echo; echo "== 2. lógica (função pura): tabela TTC -> decisão, casos da Etapa 4, liberação, malha fechada cinemática"
esperar "aeb_logica: tabela, casos da Etapa 4, liberação, pureza e malha fechada (10 a 80 km/h)" \
    pytest_com "${T_LOGICA}" logica
mutante ncap/dut/aeb_logica.py "${WORK}/l_regra_antiga.py" \
    "        afastando = alvo is not None and alvo.passos == 0 and alvo.vrel >= lim.vrel_min" \
    "        afastando = alvo is not None and (alvo.vrel >= lim.vrel_min or (t is None or t > 3.0))"
negativo_pytest "ajuste 1: liberação por TTC sem olhar o VrelLong (regra antiga) solta antes de v = 0" l_regra_antiga \
    "test_malha_fechada_para_sem_contato_e_sem_soltar_antes_de_v_zero test_freando_com_o_alvo_quase_parado_relativamente_nao_solta" \
    "${T_LOGICA}" AEB_LOGICA_PATH="${WORK}/l_regra_antiga.py"
mutante ncap/dut/aeb_logica.py "${WORK}/l_sumiu_solta.py" \
    "    return alvo._replace(mantido=True, perto=distancia(alvo, lim) <= lim.perda_perto)" "    return None"
negativo_pytest "objeto sumiu = sem obstáculo (mutante: solta o alvo na hora)" l_sumiu_solta \
    "test_alvo_que_some_a_menos_de_1_m_nao_solta_o_freio test_alvo_longe_que_some_e_solto_depois_do_coast_sem_frenagem test_alvo_longe_que_some_durante_a_frenagem_e_solto_depois_do_coast test_troca_de_id_durante_a_frenagem_nao_solta" \
    "${T_LOGICA}" AEB_LOGICA_PATH="${WORK}/l_sumiu_solta.py"
mutante ncap/dut/aeb_logica.py "${WORK}/l_sem_confirmacao.py" \
    "vistos.get(o.id, 0) >= lim.confirmar]" "vistos.get(o.id, 0) >= 1]"
negativo_pytest "objeto novo só depois da confirmação (mutante: freia na 1ª lista)" l_sem_confirmacao \
    "test_objeto_novo_perto_do_t0_freia_so_depois_da_confirmacao test_fantasma_de_uma_lista_so_nunca_freia" \
    "${T_LOGICA}" AEB_LOGICA_PATH="${WORK}/l_sem_confirmacao.py"
mutante ncap/dut/aeb_logica.py "${WORK}/l_ttc_invertido.py" "    if t <= lim.ttc_total:" "    if t >= lim.ttc_total:"
negativo_pytest "comparação de TTC (mutante: invertida)" l_ttc_invertido \
    "test_tabela_ttc_decisao test_fronteira_com_extrapolacao_entre_as_listas_no_passo_exato test_alvo_longe_que_some_e_solto_depois_do_coast_sem_frenagem test_objeto_novo_perto_do_t0_freia_so_depois_da_confirmacao test_sem_lista_do_radar_degradado_e_nao_inicia_frenagem test_salto_de_meas_counter_e_lista_incompleta_so_viram_flag test_malha_fechada_usa_o_parcial_pedido_e_o_maximo_medido" \
    "${T_LOGICA}" AEB_LOGICA_PATH="${WORK}/l_ttc_invertido.py"
mutante ncap/dut/aeb_logica.py "${WORK}/l_acel_crua.py" "    t = ttc(alvo, lim)
" "    t = ttc(alvo, lim)
    if any(abs(a) > 10 for a in entrada.accels):
        t = None
"
negativo_pytest "o LongAccel cru fora da decisão (mutante: pico > 10 m/s² zera o TTC)" l_acel_crua \
    "test_picos_e_saturacao_do_0x121_nao_mudam_a_decisao" "${T_LOGICA}" AEB_LOGICA_PATH="${WORK}/l_acel_crua.py"

echo; echo "== 3. processo da ECU (barramentos falsos): eco, 0x0A1, dreno do radar, sinais, códigos"
esperar "aeb_ecu, log_ccrs e latencia (sem vcan)" pytest_com "${T_ECU}" ecu
mutante ncap/dut/aeb_ecu.py "${WORK}/e_eco_mais_1.py" '            "AEB_Echo": contador, ' '            "AEB_Echo": (contador + 1) % 15, '
negativo_pytest "eco do contador do 0x110 (mutante: eco + 1)" e_eco \
    "test_um_0x0a0_por_0x110_com_o_eco_do_contador_mesmo_sem_pedido" "${T_ECU}" AEB_ECU_PATH="${WORK}/e_eco_mais_1.py"
mutante ncap/dut/aeb_ecu.py "${WORK}/e_dreno_depois.py" \
    "        self.drenar_radar()                 # antes de decidir (A2)
        lista, incompleta = self.listas.tomar()" "        lista, incompleta = self.listas.tomar()
        self.drenar_radar()"
negativo_pytest "drena o radar ANTES de decidir (mutante: depois)" e_dreno \
    "test_drena_o_radar_antes_de_decidir" "${T_ECU}" AEB_ECU_PATH="${WORK}/e_dreno_depois.py"
mutante ncap/dut/log_ccrs.py "${WORK}/log_ordem.py" \
    "                       for t, canal, m, _ in self.quadros)" \
    "                       for t, canal, m, _ in sorted(self.quadros, key=lambda q: (q[0], q[1] == CANAIS[\"radar\"])))"

echo; echo "== 4. Pronto quando: canplayer no vcan0/vcan2, sem o CARLA (instante esperado, ordem radar -> 0x110)"
relatorio_ordem() { grep -E "^ordem: " "$1/relatorio.txt" 2>/dev/null; }
depois_do_0x110() { "${PY}" -c 'import json, sys; print(json.load(open(sys.argv[1]))["ordem"]["depois_do_0x110"])' "$1/relatorio.json" 2>/dev/null; }
reproduz() {   # reproduz DIR ARGS...: roda o ncap.dut.reproduzir e mostra o resumo
    local dir=$1; shift
    rm -rf "${dir}"
    "${PY}" -m ncap.dut.reproduzir "$@" --saida "${dir}" > "${dir}.txt" 2>&1
    local rc=$?
    grep -E "^(0x110|latência|frenagem|ordem|lado da ECU|pedido mantido|RESULTADO)" "${dir}.txt" | sed 's/^/  /'
    return ${rc}
}
if ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    ORDENS=()
    if [[ -f "${JSON_REAL}" ]]; then
        esperar "CCRs REAL a 50 km/h (Etapa 4, sem ECU): freio no instante esperado, eco, ordem e pedido mantido" \
            reproduz "${EVID}/canplayer-real" --json-run "${JSON_REAL}"
        ORDENS+=("${EVID}/canplayer-real")
    else
        falha "${JSON_REAL} não existe (evidência da Etapa 4, fora do git): rode o etapa-4.sh antes, ou copie o arquivo"
    fi
    esperar "sintético 80 km/h: objeto novo entrando a 250 m, alvo some a 1 m, picos e saturação no 0x121" \
        reproduz "${EVID}/canplayer-sintetico-80" --sintetico 80 --perder-a 1.0 --picos
    ORDENS+=("${EVID}/canplayer-sintetico-80")
    esperar "sintético 50 km/h (o alvo sai da lista no contato)" reproduz "${EVID}/canplayer-sintetico-50" --sintetico 50
    ORDENS+=("${EVID}/canplayer-sintetico-50")
    # ajuste 2: listas depois do 0x110 do mesmo passo, pelos timestamps do kernel
    TOTAL_DEPOIS=0
    for d in "${ORDENS[@]}"; do
        n=$(depois_do_0x110 "${d}"); echo "  ${d#"${REPO}/"}: $(relatorio_ordem "${d}")"
        TOTAL_DEPOIS=$((TOTAL_DEPOIS + ${n:-1}))
    done
    echo "${TOTAL_DEPOIS}" > "${EVID}/listas_depois_do_0x110.txt"
    if [[ ${TOTAL_DEPOIS} -eq 0 ]]; then
        ok "ajuste 2: 0 listas do radar chegaram depois do 0x110 do mesmo passo (timestamps do kernel)"
    else
        falha "ajuste 2: ${TOTAL_DEPOIS} lista(s) do radar chegaram DEPOIS do 0x110 do mesmo passo. PARE e mostre ao usuário antes de seguir."
    fi
    chk_pytest_vcan() {
        pytest_com "-m vcan ${T_CANPLAYER} -rs" vcan || return 1
        local fim; fim=$(grep -E "^=+ .* in [0-9.]+s" "${EVID}/pytest_vcan.txt" | tail -1)
        [[ "${fim}" =~ ([0-9]+)\ passed ]] && [[ ${BASH_REMATCH[1]} -ge 3 ]] && ! grep -qE "^SKIPPED" "${EVID}/pytest_vcan.txt"
    }
    esperar "pytest -m vcan: os 3 casos passam (real, sintético 80, negativo sem alvo) e nenhum pulado" chk_pytest_vcan
    grep -E "^=+ .* in [0-9.]+s" "${EVID}/pytest_vcan.txt" | tail -1
    # negativos com o canplayer real
    # neg_*: "passa" (rc 0 = verificação furada) a menos que a reprovação seja pelo motivo certo
    neg_eco() {
        AEB_ECU_PATH="${WORK}/e_eco_mais_1.py" reproduz "${EVID}/canplayer-neg-eco" --sintetico 50
        ! grep -qE "eco errado: [1-9]" "${EVID}/canplayer-neg-eco.txt"
    }
    negativo "pareamento pelo eco no canplayer (ECU mutante: eco + 1; reprova pelo eco errado)" neg_eco
    neg_ordem() {
        rm -rf "${EVID}/canplayer-neg-ordem"
        "${PY}" - "${WORK}/log_ordem.py" "${EVID}/canplayer-neg-ordem" > "${EVID}/canplayer-neg-ordem.txt" 2>&1 <<'PYEOF'
import importlib.util, json, os, sys
from ncap.dut import reproduzir
spec = importlib.util.spec_from_file_location("log_ccrs_mutante", sys.argv[1])
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
g, v = mod.sintetico(50.0)
r = reproduzir.reproduzir(g, v, sys.argv[2])
open(os.path.join(sys.argv[2], "relatorio.json"), "w").write(json.dumps(r, ensure_ascii=False, indent=1))
print(reproduzir.texto(r)); sys.exit(0 if r["ok"] else 1)
PYEOF
        grep -E "^(ordem|lado da ECU|RESULTADO)" "${EVID}/canplayer-neg-ordem.txt" | cut -c1-160 | sed 's/^/  /'
        local n; n=$(depois_do_0x110 "${EVID}/canplayer-neg-ordem")
        [[ "${n:-0}" -eq 0 ]]
    }
    negativo "ordem radar -> 0x110 conferida pelo timestamp (log mutante: 0x110 antes da lista; reprova pela contagem)" neg_ordem
elif [[ "${EXIGIR_VCAN:-0}" == 1 ]]; then
    falha "vcan0 ou vcan2 indisponível (EXIGIR_VCAN=1): suba os barramentos com ./ncap/up_ncap.sh"
else
    pulado "vcan0 ou vcan2 indisponível: a seção do canplayer não rodou (o Pronto quando não foi conferido)"
fi

echo; echo "== 5. latência da ECU (0x110 -> 0x0A0, timestamps do kernel), 5000 passos com a carga do radar"
if ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    esperar "latência medida: 5000 pares, nenhum eco errado, nenhuma lista fora de ordem" \
        reproduz "${EVID}/latencia" --latencia 5000
    na_tomada() { [[ "$("${PY}" -c 'import json, sys; r = json.load(open(sys.argv[1]))["maquina"]
print(r["inicio"]["fonte"] == "tomada" and r["fim"]["fonte"] == "tomada" and not r["mudancas"])' "${EVID}/latencia/relatorio.json" 2>/dev/null)" == True ]]; }
    esperar "latência medida na tomada, sem mudança no estado da máquina (na bateria não vale)" na_tomada
elif [[ "${EXIGIR_VCAN:-0}" == 1 ]]; then
    falha "vcan0 ou vcan2 indisponível (EXIGIR_VCAN=1)"
else
    pulado "vcan0 ou vcan2 indisponível: latência não medida"
fi

echo; echo "== 6. trechos dos mutantes dos etapa-1..5.sh (a regressão depende deles)"
"${PY}" validacao/conferir_mutantes.py > "${EVID}/conferir_mutantes.txt" 2>&1
rc=$?; tail -3 "${EVID}/conferir_mutantes.txt"
esperar "conferir_mutantes: todos os trechos aparecem 1 vez no código atual" test ${rc} -eq 0

echo; echo "== 7. regressão: cópia do visual.sh (roda a do etapa-4.sh, com as do 3, 2 e 1), em etapa-5/regressao-visual/"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1 (só para desenvolvimento: a etapa não está validada sem a regressão)"
else
    REG="${EVID}/regressao-visual"; rm -rf "${REG}"; mkdir -p "${REG}"
    sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" validacao/visual.sh > "${WORK}/visual-regressao.sh"
    if grep -q "^EVID=\"${REG}\"" "${WORK}/visual-regressao.sh"; then
        bash "${WORK}/visual-regressao.sh" > "${REG}/terminal.txt" 2>&1
        RC_V=$?
        grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
        echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
        [[ -f "${REG}/regressao-etapa-4/resumo_validacao.txt" ]] && echo "  etapa-4: $(grep -E '^== RESULTADO' "${REG}/regressao-etapa-4/resumo_validacao.txt")"
        for N in 3 2 1; do
            [[ -f "${REG}/regressao-etapa-4/regressao-etapa-${N}/resumo_validacao.txt" ]] && \
                echo "  etapa-${N}: $(grep -E '^== RESULTADO' "${REG}/regressao-etapa-4/regressao-etapa-${N}/resumo_validacao.txt")"
        done
        esperar "visual.sh (com as cópias do 4, 3, 2 e 1) termina com código 0 (rc=${RC_V})" test "${RC_V}" -eq 0
    else
        falha "não consegui redirecionar as evidências da cópia do visual.sh"
    fi
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
