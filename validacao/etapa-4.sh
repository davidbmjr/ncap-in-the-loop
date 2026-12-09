#!/bin/bash
# =============================================================================
# validacao/etapa-4.sh — verificações da Etapa 4 (emulador do radar ARS408 no
# vcan2) que não precisam de sudo.
#
# Cada verificação positiva tem a negativa, que TEM que falhar pelo motivo
# certo: cópias com mutação do código (carregadas por *_PATH), do radar.dbc
# (RADAR_DBC_PATH), um índice do git temporário com o radar.dbc "versionado" e,
# na seção do CARLA, a captura real do vcan2 com um ciclo removido.
#
# O ncap/dbc/radar.dbc e o ncap/dbc/radar_pdf_0x201.json ficam FORA do git
# (licença em aberto). Sem eles, os testes que dependem deles pulam com aviso e
# este script FALHA na seção 1 (a etapa não está validada sem o DBC).
#
# A seção do CARLA roda só se o servidor responder em localhost:2000 e o vcan0
# e o vcan2 existirem (EXIGIR_CARLA=1 transforma a ausência em falha). Ela
# inclui o "Pronto quando": DistLong x distância real, alvo 2 m à esquerda,
# períodos no --realtime (candump -ta vcan2) e a D1 com a ponte E o radar.
# RODE NUM SERVIDOR RECÉM-INICIADO (o desempenho do servidor cai com o uso).
#
# No fim, roda CÓPIAS do etapa-3.sh e do etapa-2.sh (as duas com
# SEM_REGRESSAO=1, para não repetir a regressão delas) e do etapa-1.sh, com as
# evidências em validacao/evidencias/etapa-4/regressao-etapa-N/.
# SEM_REGRESSAO=1 pula essa parte; SEM_CARLA=1 pula a seção do servidor (só para
# desenvolvimento: não vale como validação).
#
# Uso:   conda activate n4s_env && bash validacao/etapa-4.sh
# Saída: validacao/evidencias/etapa-4/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-4"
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

echo "== Etapa 4: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
if [[ "${SEM_REGRESSAO:-0}" != 1 && "${CONDA_DEFAULT_ENV:-}" != "n4s_env" ]]; then
    # as cópias do etapa-1/2.sh rodam o up_ncap no sandbox, e ele recusa sem o n4s_env ativo
    echo "[FALHA] conda ativo: '${CONDA_DEFAULT_ENV:-nenhum}'. A regressão (up_ncap no sandbox) precisa do n4s_env."
    echo "        Rode: conda activate n4s_env  (ou SEM_REGRESSAO=1)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"
echo "servidor: $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"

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
RADAR_TESTES="tests/ncap/test_ncap_radar.py tests/ncap/test_ncap_periodos_radar.py"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v -rs > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
grep -E "^SKIPPED .*(radar|0x201)" "${EVID}/pytest.txt" && falha "testes do radar pulados (falta o radar.dbc ou a Tab. 11?)"

echo; echo "== 1. ncap/dbc/radar.dbc: fora do git, igual ao original sinal a sinal, 0x201 conforme a Tab. 11"
for arq in ncap/dbc/radar.dbc ncap/dbc/radar_pdf_0x201.json; do
    esperar "${arq} existe nesta máquina (fora do git: copie à mão)" test -f "${arq}"
done
fora_do_git() {   # fora_do_git ARQ [índice]: ignorado e fora do índice
    [[ -z "$(GIT_INDEX_FILE="${2:-$(git rev-parse --git-path index)}" git ls-files "$1")" ]] \
        && git check-ignore -q --no-index "$1"
}
for arq in ncap/dbc/radar.dbc ncap/dbc/radar_pdf_0x201.json; do
    esperar "${arq}: git check-ignore passa e git ls-files vem vazio" fora_do_git "${arq}"
done
# negativo: um índice temporário com o radar.dbc "versionado" (--info-only: nenhum objeto é gravado)
cp "$(git rev-parse --git-path index)" "${WORK}/index"
GIT_INDEX_FILE="${WORK}/index" git update-index --add --info-only ncap/dbc/radar.dbc
negativo "radar.dbc fora do git (índice temporário com ele versionado)" fora_do_git ncap/dbc/radar.dbc "${WORK}/index"
negativo_pytest "teste do git pega o radar.dbc versionado (índice temporário)" dbc_versionado \
    "test_fora_do_git" tests/ncap/test_ncap_radar_dbc.py GIT_INDEX_FILE="${WORK}/index"
echo "  divergências aceitas (PDF v1.12 prevalece), listadas no teste:"
"${PY}" -c 'import sys; sys.path.insert(0, "tests/ncap"); import test_ncap_radar_dbc as t
print("    DLC:", t.DLC_ACEITO); print("    sinais novos:", {hex(k): sorted(v) for k, v in t.SO_NO_NOSSO.items()})
print("    faixas:", t.FAIXA_ACEITA); print("    unidades:", t.UNIDADE_ACEITA); print("    enums:", t.ENUM_ACEITO)
print("    ciclo:", t.CICLO_ACEITO)' 2>&1 | tee "${EVID}/divergencias_aceitas.txt"
esperar "radar.dbc x DBC original e x Tab. 11 do PDF" pytest_com tests/ncap/test_ncap_radar_dbc.py radar_dbc
# dbc_negativo NOME "TRECHO" "TROCA": o teste de comparação com o original tem que pegar
dbc_negativo() {
    local nome=$1 esperados="test_sinal_a_sinal_identico_ao_original_fora_as_divergencias_listadas"
    mutante ncap/dbc/radar.dbc "${WORK}/radar_${nome}.dbc" "$2" "$3"
    [[ "${nome}" == ordem_de_bytes ]] && esperados="${esperados} test_carrega_no_modo_estrito"
    negativo_pytest "radar.dbc com ${nome} errado (o teste de comparação pega)" "dbc_${nome}" "${esperados}" \
        tests/ncap/test_ncap_radar_dbc.py RADAR_DBC_PATH="${WORK}/radar_${nome}.dbc"
}
dbc_negativo offset "Obj_DistLong : 15|13@0+ (0.2,-500)" "Obj_DistLong : 15|13@0+ (0.2,-499)"
dbc_negativo escala "Obj_DistLat : 18|11@0+ (0.2,-204.6)" "Obj_DistLat : 18|11@0+ (0.25,-204.6)"
dbc_negativo ordem_de_bytes "Obj_VrelLong : 39|10@0+" "Obj_VrelLong : 39|10@1+"
dbc_negativo signed "Obj_VrelLat : 45|9@0+" "Obj_VrelLat : 45|9@0-"
mutante ncap/dbc/radar.dbc "${WORK}/radar_erros_trocados.dbc" \
    ' SG_ RadarState_Persistent_Error : 21|1@0+ (1,0) [0|1] "" ExternalUnit' \
    ' SG_ RadarState_Persistent_Error : 16|1@0+ (1,0) [0|1] "" ExternalUnit'
negativo_pytest "0x201: Persistent_Error no bit da Tab. 11 (mutante: bit 16)" dbc_erro_0x201 \
    "test_0x201_conforme_a_tab_11_do_pdf" tests/ncap/test_ncap_radar_dbc.py RADAR_DBC_PATH="${WORK}/radar_erros_trocados.dbc"

echo; echo "== 2. ncap/radar.py: eixos (§5), agenda (Fig. 25), ordem (§10), DynProp (Tab. 41), 0x201/0x700 (§7)"
esperar "radar (geometria, agenda, ordem, DynProp, IDs, 0x201, integração com o run.py)" pytest_com "${RADAR_TESTES}" radar
mutante ncap/radar.py "${WORK}/radar_lateral.py" \
    "    return dx * frente[0] + dy * frente[1], -(dx * direita[0] + dy * direita[1])" \
    "    return dx * frente[0] + dy * frente[1], (dx * direita[0] + dy * direita[1])"
negativo_pytest "sinal lateral (mutante: y positivo à direita)" radar_lateral \
    "test_alvo_a_esquerda_tem_y_positivo_nos_dois_rumos test_alvo_a_esquerda_sai_com_dist_lat_positiva" \
    "${RADAR_TESTES}" RADAR_PATH="${WORK}/radar_lateral.py"
mutante ncap/radar.py "${WORK}/radar_perde_ciclos.py" \
    "        return agenda(j, self.passo, self.ciclo_objetos), agenda(j, self.passo, self.ciclo_estado)" \
    "        return agenda(j, self.passo, self.ciclo_objetos) and self.meas % 10 != 9, agenda(j, self.passo, self.ciclo_estado)"
negativo_pytest "agenda sem ciclo perdido (mutante: perde 1 ciclo em 10)" radar_perde_ciclos \
    "test_agenda_sem_ciclo_perdido_intervalos_nominais_70_80_e_meas_counter test_distancia_decodificada_segue_a_real_do_passo_em_que_foi_gerada test_run_ccrs_publica_o_radar_e_ao_passo_ve_o_estado_gerado test_run_lista_do_radar_sai_antes_do_0x110_do_mesmo_passo" \
    "${RADAR_TESTES}" RADAR_PATH="${WORK}/radar_perde_ciclos.py"
mutante ncap/radar.py "${WORK}/radar_ciclo_90.py" \
    "        self.ciclo_objetos = config.RADAR_CICLO_OBJETOS_MS" "        self.ciclo_objetos = 90"
negativo_pytest "intervalo em [70, 80] ms (mutante: ciclo de 90 ms)" radar_ciclo_90 \
    "test_agenda_sem_ciclo_perdido_intervalos_nominais_70_80_e_meas_counter test_distancia_decodificada_segue_a_real_do_passo_em_que_foi_gerada" \
    "${RADAR_TESTES}" RADAR_PATH="${WORK}/radar_ciclo_90.py"
mutante ncap/radar.py "${WORK}/radar_ordem.py" \
    "        return quadros

    # -- o laço --" "        return quadros[1:] + quadros[:1]

    # -- o laço --"
negativo_pytest "0x60B depois do 0x60A (mutante: 0x60B antes)" radar_ordem \
    "test_ordem_0x201_0x700_0x60a_e_os_0x60b" "${RADAR_TESTES}" RADAR_PATH="${WORK}/radar_ordem.py"
mutante ncap/radar.py "${WORK}/radar_dyn.py" \
    "        return STOPPED if ja_andou else STATIONARY" "        return STOPPED"
negativo_pytest "DynProp do alvo parado = 0x1 stationary (mutante: 0x6 stopped)" radar_dyn \
    "test_dyn_prop test_distancia_decodificada_segue_a_real_do_passo_em_que_foi_gerada" \
    "${RADAR_TESTES}" RADAR_PATH="${WORK}/radar_dyn.py"
mutante ncap/periodos_radar.py "${WORK}/periodos_sem_ordem.py" \
    '        "ordem": not erros_ordem,' '        "ordem": True,'
negativo_pytest "periodos_radar confere a ordem (mutante: não confere)" periodos_sem_ordem \
    "test_0x60b_antes_do_0x60a_reprova" "${RADAR_TESTES}" PERIODOS_RADAR_PATH="${WORK}/periodos_sem_ordem.py"

echo; echo "== 3. ncap/run.py e medir_desempenho: radar no laço, --sem-radar, código 10"
esperar "run (Etapas 1 a 4)" pytest_com tests/ncap/test_ncap_run.py run
mutante ncap/run.py "${WORK}/run_sem_envio_radar.py" \
    "            if radar:
                radar.enviar()
" ""
negativo_pytest "o run.py envia o radar a cada passo (mutante: não envia)" run_sem_envio_radar \
    "test_run_ccrs_publica_o_radar_e_ao_passo_ve_o_estado_gerado test_run_lista_do_radar_sai_antes_do_0x110_do_mesmo_passo" \
    "${RADAR_TESTES}" RUN_PATH="${WORK}/run_sem_envio_radar.py"
mutante ncap/run.py "${WORK}/run_sem_codigo_10.py" \
    "        if not op.sem_radar and not radar_mod.dbc_existe():" "        if False:"
negativo_pytest "radar.dbc ausente sai com 10 antes do servidor (mutante: não confere)" run_sem_codigo_10 \
    "test_main_sem_radar_dbc_sai_com_10_sem_tocar_no_servidor" "${RADAR_TESTES}" RUN_PATH="${WORK}/run_sem_codigo_10.py"
chk_help() { "${PY}" -m ncap.run --help > "${EVID}/run_help.txt" 2>&1 && grep -q -- "--sem-radar" "${EVID}/run_help.txt"; }
esperar "python -m ncap.run --help mostra --sem-radar" chk_help
esperar "medir_desempenho com o radar (repassa --sem-radar, custo do radar no resumo)" pytest_com tests/ncap/test_ncap_medir.py medir
esperar "config: constantes do radar citam o PDF ou são PROPOSTA" pytest_com tests/ncap/test_ncap_config.py config
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    "RADAR_INTERFACE_VERSION = 0   # PROPOSTA: o PDF" "RADAR_INTERFACE_VERSION = 0   # o PDF"
negativo_pytest "RADAR_INTERFACE_VERSION marcado como PROPOSTA (mutante: sem a marca)" config_sem_proposta \
    "test_escolhas_nossas_estao_marcadas_como_proposta" \
    tests/ncap/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

echo; echo "== 4. com o servidor do CARLA (localhost:2000), o vcan0 e o vcan2"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings(); w.wait_for_tick(5.0)
n = sum(1 for a in w.get_actors() if a.type_id.startswith(("vehicle.", "sensor.")))
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1], "atores=%d" % n)' 2>/dev/null
}
# feat/gravacao-replay: um servidor COM janela (UP_NCAP_JANELA=1) não vale para validar
# (o tick passa a medir a renderização): a seção do CARLA falha com a instrução e não roda.
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: testes 'carla', D1 e períodos não rodaram (só para desenvolvimento; não vale como validação)"
elif servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): as validações exigem o servidor sem janela; a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    esperar "servidor assíncrono, no Town04 e sem vehicle/sensor antes (${ANTES})" \
        test "${ANTES}" = "False None False Town04 atores=0"

    # D1 primeiro, com o servidor mais novo: ponte E radar ligados (critério do laço em cada execução)
    DES="${EVID}/desempenho"; rm -rf "${DES}"; mkdir -p "${DES}"
    timeout 900 "${PY}" -m ncap.medir_desempenho --saida "${DES}" > "${DES}/terminal.txt" 2>&1
    RC_D1=$?
    grep -E "^(servidor|máquina|LAÇO|DECISÃO)|custo do radar|^  (leitura|codificacao|envio|get_)|quadros 0x201" "${DES}/resumo.txt"
    chk_d1() { test "${RC_D1}" -eq 0 && grep -q "LAÇO: passo de 10 ms confirmado" "${DES}/resumo.txt"; }
    esperar "D1 com a ponte e o radar: medir_desempenho rc=0 e 'LAÇO: passo de 10 ms confirmado' (rc=${RC_D1})" chk_d1
    chk_radar_no_resumo() { grep -q "custo do radar em" "${DES}/resumo.txt" && ! grep -q "radar desligado" "${DES}/resumo.txt"; }
    esperar "o resumo da D1 mostra o tempo gasto no radar" chk_radar_no_resumo

    pytest_carla() { "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ -v -s > "${EVID}/pytest_carla.txt" 2>&1; }
    esperar "pytest -m carla (radar: DistLong, alvo à esquerda, --realtime; Etapas 1 a 3)" pytest_carla
    grep -E "^DistL|^0x60A|^0x201|^RESULTADO" "${EVID}/pytest_carla.txt"
    tail -1 "${EVID}/pytest_carla.txt"

    # Pronto quando (--realtime) com o candump de verdade: um único candump -ta vcan2 em arquivo,
    # que termina sozinho (timeout) depois do run.py
    CAP="${EVID}/candump_vcan2_realtime.txt"
    stdbuf -oL timeout 45 candump -ta vcan2 > "${CAP}" 2>&1 &
    CANDUMP_PID=$!
    /usr/bin/sleep 0.5
    timeout 120 "${PY}" -m ncap.run --cenario ccrs --velocidade 50 --realtime --json "${EVID}/ccrs_realtime.json" \
        > "${EVID}/ccrs_realtime.txt" 2>&1
    RC_RT=$?
    wait "${CANDUMP_PID}" 2>/dev/null
    tail -2 "${EVID}/ccrs_realtime.txt"
    esperar "ncap.run --cenario ccrs --realtime com o radar: reprovado, rc=7 (rc=${RC_RT})" test "${RC_RT}" -eq 7
    "${PY}" -m ncap.periodos_radar "${CAP}" --json "${EVID}/periodos_radar.json" > "${EVID}/periodos_radar.txt" 2>&1
    RC_P=$?; cat "${EVID}/periodos_radar.txt"
    esperar "Pronto quando: 0x60A em [70, 80] ms, média 72 ± 1 %, 0x60B depois do 0x60A, MeasCounter sem salto, 0x201 a 1 s (rc=${RC_P})" \
        test "${RC_P}" -eq 0
    sem_um_ciclo() {   # tira o 50º 0x60A e os 0x60B dele da captura real
        "${PY}" - "${CAP}" "${WORK}/sem_um_ciclo.txt" <<'PYEOF'
import sys
linhas = open(sys.argv[1], encoding="utf-8").read().splitlines()
ids = [l.split()[2] if len(l.split()) > 2 else "" for l in linhas]
k = [n for n, i in enumerate(ids) if i == "60A"][50]
fim = k + 1
while fim < len(ids) and ids[fim] == "60B":
    fim += 1
open(sys.argv[2], "w", encoding="utf-8").write("\n".join(linhas[:k] + linhas[fim:]) + "\n")
PYEOF
        "${PY}" -m ncap.periodos_radar "${WORK}/sem_um_ciclo.txt" > "${EVID}/periodos_radar_negativo.txt" 2>&1
    }
    negativo "captura real do vcan2 com um ciclo a menos" sem_um_ciclo

    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta: assíncrono, sem vehicle/sensor (${DEPOIS})" test "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível: testes 'carla', D1 e períodos não rodaram"
fi

echo; echo "== 5. regressão: cópias do etapa-3.sh e do etapa-2.sh (SEM_REGRESSAO=1) e do etapa-1.sh, em etapa-4/regressao-etapa-N/"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1"
else
    for N in 3 2 1; do
        REG="${EVID}/regressao-etapa-${N}"; rm -rf "${REG}"; mkdir -p "${REG}"
        sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" "validacao/etapa-${N}.sh" \
            > "${WORK}/etapa-${N}-regressao.sh"
        if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-${N}-regressao.sh"; then
            SEM_REGRESSAO=1 bash "${WORK}/etapa-${N}-regressao.sh" > "${REG}/terminal.txt" 2>&1
            RC_E=$?
            grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
            echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
            esperar "etapa-${N}.sh termina com código 0 (rc=${RC_E})" test "${RC_E}" -eq 0
        else
            falha "não consegui redirecionar as evidências da cópia do etapa-${N}.sh"
        fi
    done
    # ajuste 2 da aprovação: o radar (ligado por padrão no ncap.run) não muda a simulação:
    # as 5 repetições da cópia do etapa-3.sh dão EXATAMENTE o resultado da Etapa 3
    REP3="${EVID}/regressao-etapa-3/repeticoes"
    radar_nao_muda_a_simulacao() {
        "${PY}" - "${REP3}" <<'PYEOF'
import json, os, sys
V_ETAPA_3, PASSO_ETAPA_3 = 50.4897519399514, 1283      # validacao/etapa-3.md (5 de 5 idênticas)
ok, n = True, 0
for i in range(5):
    caminho = os.path.join(sys.argv[1], "repeticoes-ccrs-50kmh-%d.json" % i)
    if not os.path.exists(caminho):
        print("  falta %s" % caminho); ok = False; continue
    r = json.load(open(caminho, encoding="utf-8"))
    imp, rd = r["ccrs"]["impacto"], r.get("radar")
    n += 1
    print("  repetição %d: V_impact %r km/h, passo %s | radar %s" % (
        i, imp["v_impacto_kmh"], imp["passo"],
        "ligado (%d ciclos, %s)" % (rd["ciclos_objetos"], rd["quadros"]) if rd else "DESLIGADO"))
    ok = ok and rd is not None and rd["ciclos_objetos"] > 0
    ok = ok and imp["v_impacto_kmh"] == V_ETAPA_3 and imp["passo"] == PASSO_ETAPA_3
sys.exit(0 if ok and n == 5 else 1)
PYEOF
    }
    esperar "ajuste 2: com o radar ligado, as 5 repetições dão V_impact 50,4897519399514 km/h no passo 1283 (idêntico à Etapa 3)" \
        radar_nao_muda_a_simulacao
fi

echo
echo "servidor (fim): $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
