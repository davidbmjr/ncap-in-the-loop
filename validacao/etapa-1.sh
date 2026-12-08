#!/bin/bash
# =============================================================================
# validacao/etapa-1.sh — verificações da Etapa 1 que não precisam de sudo.
#
# Cada verificação positiva tem a negativa, que TEM que falhar:
#   - cópias com mutação do código (o mutante é carregado por *_PATH);
#   - os scripts up_ncap/down_ncap sem a conferência do ambiente completo.
# Os scripts de ambiente rodam num sandbox com stubs (sudo, ip, pgrep, sleep):
# nada de verdade sobe, desce ou morre.
#
# A seção do CARLA roda só se o servidor responder em localhost:2000
# (EXIGIR_CARLA=1 transforma a ausência do servidor em falha).
#
# Uso:   conda activate n4s_env && bash validacao/etapa-1.sh
# Saída: validacao/evidencias/etapa-1/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-1"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
# Limpeza segura: só apaga/mata algo se WORK for o diretório criado pelo mktemp.
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
sb_seguro() { work_seguro && [[ -n "${1:-}" && "$1" == "${WORK}/"?* ]]; }
limpar_processos() {
    if work_seguro; then pkill -f "${WORK}/" 2>/dev/null || true
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; pkill não executado"; fi
}
limpar_tudo() {
    limpar_processos
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; rm -rf não executado"; fi
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo_validacao.txt") 2>&1

ok()     { echo "[OK]    $*"; }
falha()  { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
pulado() { echo "[PULADO] $*"; }
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Etapa 1: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"

# mutante ORIGEM DESTINO "TRECHO" "TROCA": cópia com uma mutação (o TRECHO tem
# que aparecer exatamente uma vez; senão a mutação é inválida e conta como falha).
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
# pytest_com ARQUIVO_DE_TESTE TAG [VAR=valor ...]
pytest_com() {
    local teste=$1 tag=$2; shift 2
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider "${teste}" -v > "${EVID}/pytest_${tag}.txt" 2>&1
}
# so_falha TAG TESTE...: o pytest TAG falhou e SÓ nos testes indicados (motivo certo)
so_falha() {
    local tag=$1; shift
    local f="${EVID}/pytest_${tag}.txt" t
    local falhas; falhas=$(grep -E '^(FAILED|ERROR) ' "${f}" | sed -E 's/^(FAILED|ERROR) ([^ ]+).*/\2/' | sed 's/.*:://' | sort -u)
    [[ -n "${falhas}" ]] || return 1
    for t in ${falhas}; do
        local esperado=0 e
        for e in "$@"; do [[ "${t}" == "${e}"* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
# negativo_pytest NOME TAG "TESTES_ESPERADOS" ARQUIVO_DE_TESTE VAR=valor: o pytest com o
# mutante tem que falhar, e só nos testes esperados
negativo_pytest() {
    local nome=$1 tag=$2 esperados=$3 teste=$4; shift 4
    if pytest_com "${teste}" "${tag}" "$@"; then
        falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    elif local -a lista && read -ra lista <<< "${esperados}" && so_falha "${tag}" "${lista[@]}"; then
        ok "negativo: '${nome}' falha no caso errado, como esperado (${esperados})"
    else
        falha "negativo: '${nome}' falhou pelo motivo errado (veja pytest_${tag}.txt)"
    fi
}

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0

echo; echo "== 1. config.py, estatísticas, regra do passo, reta"
esperar "config.py e barramento.py" pytest_com tests/test_ncap_config.py config
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    "ACELERADOR_ANDANDO = 0.5      # PROPOSTA: acelerador constante" \
    "ACELERADOR_ANDANDO = 0.5      # acelerador constante"
negativo_pytest "escolhas marcadas como PROPOSTA (mutante: ACELERADOR_ANDANDO sem a marca)" \
    config_sem_proposta test_escolhas_nossas_estao_marcadas_como_proposta \
    tests/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

esperar "estatísticas, regra do passo e escolha da reta" pytest_com tests/test_ncap_estatisticas.py estatisticas
mutante ncap/estatisticas.py "${WORK}/estat_menor_igual.py" "        if p99_s < limite:" "        if p99_s <= limite:"
negativo_pytest "p99 igual ao limite já não cabe (mutante: <= no lugar de <)" \
    estat_menor_igual "test_regra_do_passo_nas_fronteiras test_regra_do_passo_acima_do_limite_nao_escolhe[14.0]" \
    tests/test_ncap_estatisticas.py ESTAT_PATH="${WORK}/estat_menor_igual.py"
mutante ncap/estatisticas.py "${WORK}/estat_sem_parada.py" "    return None" "    return regra[-1][1]"
negativo_pytest "p99 acima de 14 ms não escolhe passo (mutante: fica com 20 ms)" \
    estat_sem_parada test_regra_do_passo_acima_do_limite_nao_escolhe \
    tests/test_ncap_estatisticas.py ESTAT_PATH="${WORK}/estat_sem_parada.py"
mutante ncap/reta.py "${WORK}/reta_sem_180.py" \
    "    return (a - b + 180.0) % 360.0 - 180.0" "    return a - b"
negativo_pytest "reta que cruza ±180° (mutante: diferença de ângulo sem volta)" \
    reta_sem_180 "test_diferenca_de_angulo_passa_por_180 test_escolhe_o_trecho_mais_reto" \
    tests/test_ncap_estatisticas.py RETA_PATH="${WORK}/reta_sem_180.py"

echo; echo "== 2. tempo real: overruns, sem rajada; estado de energia da máquina"
esperar "RelogioTempoReal" pytest_com tests/test_ncap_tempo_real.py tempo_real
mutante ncap/tempo_real.py "${WORK}/tr_sem_overrun.py" "        if agora > self._prazo:" "        if False:"
negativo_pytest "overrun contado (mutante: nunca conta)" \
    tr_sem_overrun "test_tick_lento_conta_overrun_e_atraso test_depois_do_atraso_nao_ha_rajada test_varios_overruns_seguidos" \
    tests/test_ncap_tempo_real.py TEMPO_REAL_PATH="${WORK}/tr_sem_overrun.py"
mutante ncap/tempo_real.py "${WORK}/tr_rajada.py" \
    "            base = agora                      # recomeça daqui: sem rajada" \
    "            base = self._prazo"
negativo_pytest "sem rajada depois do atraso (mutante: mantém os prazos antigos)" \
    tr_rajada "test_depois_do_atraso_nao_ha_rajada test_varios_overruns_seguidos" \
    tests/test_ncap_tempo_real.py TEMPO_REAL_PATH="${WORK}/tr_rajada.py"
esperar "estado de energia (tomada/bateria, governor, EPP, perfil)" pytest_com tests/test_ncap_maquina.py maquina
mutante ncap/maquina.py "${WORK}/maquina_com_mouse.py" \
    '            if _ler(d / "scope") == "Device":' '            if False:'
negativo_pytest "bateria do mouse ignorada (mutante: sem o filtro scope=Device)" \
    maquina_com_mouse "test_bateria_do_mouse_e_ignorada test_notebook_na_bateria_com_mouse_ligado test_mudancas_e_descricao" \
    tests/test_ncap_maquina.py MAQUINA_PATH="${WORK}/maquina_com_mouse.py"

echo; echo "== 3. ncap/run.py com mundo falso: síncrono, ego, restauração no finally"
esperar "run.executar/main (finally, Ctrl+C, SIGTERM, servidor já síncrono)" pytest_com tests/test_ncap_run.py run
mutante ncap/run.py "${WORK}/run_sem_restaurar.py" \
    "                world.apply_settings(original)
" "                pass
"
negativo_pytest "finally restaura as configurações (mutante: sem apply_settings(original))" \
    run_sem_restaurar "test_sincrono_com_o_passo_e_sem_renderizacao_e_restaura_no_fim test_ctrl_c_no_meio_restaura_e_destroi test_erro_no_tick_restaura test_destroy_que_falha_nao_impede_a_restauracao test_sinais_ignorados_durante_a_limpeza_e_devolvidos_depois" \
    tests/test_ncap_run.py RUN_PATH="${WORK}/run_sem_restaurar.py"
mutante ncap/run.py "${WORK}/run_limpeza_interrompivel.py" \
    "        signal.signal(s, signal.SIG_IGN)" "        pass"
negativo_pytest "sinais ignorados durante a limpeza (mutante: um 2º Ctrl+C interromperia)" \
    run_limpeza_interrompivel test_sinais_ignorados_durante_a_limpeza_e_devolvidos_depois \
    tests/test_ncap_run.py RUN_PATH="${WORK}/run_limpeza_interrompivel.py"
mutante ncap/run.py "${WORK}/run_aceita_sincrono.py" \
    "    if original.synchronous_mode:" "    if False:"
negativo_pytest "servidor já síncrono é recusado (mutante: aceita)" \
    run_aceita_sincrono "test_servidor_ja_sincrono_e_recusado_sem_mexer_em_nada test_main_servidor_sincrono_sai_com_3" \
    tests/test_ncap_run.py RUN_PATH="${WORK}/run_aceita_sincrono.py"

echo; echo "== 4. --bus vcan|valuecan"
mutante ncap/barramento.py "${WORK}/barramento_valuecan_aberto.py" \
    '    if bus == "valuecan":' '    if False:'
negativo_pytest "valuecan não implementado (mutante: tenta abrir a ValueCAN)" \
    barramento_valuecan test_valuecan_ainda_nao_implementado \
    tests/test_ncap_config.py BARRAMENTO_PATH="${WORK}/barramento_valuecan_aberto.py"
chk_valuecan_cli() { # o run.py de verdade: --bus valuecan sai com 2 e a mensagem, sem tocar no servidor
    timeout 60 "${PY}" -m ncap.run --bus valuecan > "${EVID}/run_valuecan.txt" 2>&1
    local rc=$?; echo "rc=${rc}" >> "${EVID}/run_valuecan.txt"
    [[ ${rc} -eq 2 ]] && grep -q "valuecan (neoVI, HSCAN/HSCAN2) ainda não implementado" "${EVID}/run_valuecan.txt" \
        && ! grep -q "medindo\|carregando" "${EVID}/run_valuecan.txt"
}
esperar "python -m ncap.run --bus valuecan: código 2, 'não implementado'" chk_valuecan_cli
chk_help() { "${PY}" -m ncap.run --help > "${EVID}/run_help.txt" 2>&1 && grep -q -- "--bus {vcan,valuecan}" "${EVID}/run_help.txt"; }
esperar "--help lista --bus {vcan,valuecan}" chk_help

echo; echo "== 6. com o servidor do CARLA (localhost:2000)"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
# estado_servidor: "síncrono passo renderização-desligada" (ou vazio se não responder)
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
s = c.get_world().get_settings()
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode)' 2>/dev/null
}
if porta_aberta; then
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    pytest_carla() { "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ -v > "${EVID}/pytest_carla.txt" 2>&1; }
    esperar "pytest -m carla (run.py de verdade, 4 execuções curtas + SIGINT/SIGTERM)" pytest_carla
    tail -1 "${EVID}/pytest_carla.txt"
    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta ao modo assíncrono (get_settings: ${DEPOIS})" \
        test "${DEPOIS%% *}" = "False" -a "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA não responde em localhost:2000 (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA não responde em localhost:2000: testes 'carla' não rodaram"
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em validacao/evidencias/etapa-1/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em validacao/evidencias/etapa-1/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
