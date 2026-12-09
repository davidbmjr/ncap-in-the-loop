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
    # o tee da substituição de processo tem que gravar tudo (até o "== RESULTADO")
    # antes de o script sair: fecha a saída e espera por ele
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
        # nome exato, ou o nome com parâmetros (test_x[14.0]); nunca só o prefixo
        for e in "$@"; do [[ "${t}" == "${e}" || "${t}" == "${e}["* ]] && esperado=1; done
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

# --- autoverificação do so_falha (nome exato, não prefixo) ---------------------
log_falso() { printf 'FAILED tests/ncap/test_x.py::%s - AssertionError\n' "$2" > "${EVID}/pytest_autoteste_$1.txt"; }
log_falso exato test_a
log_falso param "test_a[14.0]"
log_falso prefixo test_ab
esperar "so_falha aceita o nome exato" so_falha autoteste_exato test_a
esperar "so_falha aceita o nome com parâmetros (test_a[14.0])" so_falha autoteste_param test_a
negativo "so_falha não aceita outro teste com o mesmo prefixo (test_ab com test_a esperado)" \
    so_falha autoteste_prefixo test_a
rm -f "${EVID}"/pytest_autoteste_*.txt

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0

echo; echo "== 1. config.py, estatísticas, regra do passo, reta"
esperar "config.py e barramento.py" pytest_com tests/ncap/test_ncap_config.py config
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    "ACELERADOR_ANDANDO = 0.5      # PROPOSTA: acelerador constante" \
    "ACELERADOR_ANDANDO = 0.5      # acelerador constante"
negativo_pytest "escolhas marcadas como PROPOSTA (mutante: ACELERADOR_ANDANDO sem a marca)" \
    config_sem_proposta test_escolhas_nossas_estao_marcadas_como_proposta \
    tests/ncap/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

esperar "estatísticas, regra do passo e escolha da reta" pytest_com tests/ncap/test_ncap_estatisticas.py estatisticas
mutante ncap/estatisticas.py "${WORK}/estat_menor_igual.py" "        if p99_s < limite:" "        if p99_s <= limite:"
negativo_pytest "p99 igual ao limite já não cabe (mutante: <= no lugar de <)" \
    estat_menor_igual "test_regra_do_passo_nas_fronteiras test_regra_do_passo_acima_do_limite_nao_escolhe[14.0]" \
    tests/ncap/test_ncap_estatisticas.py ESTAT_PATH="${WORK}/estat_menor_igual.py"
mutante ncap/estatisticas.py "${WORK}/estat_sem_parada.py" "    return None" "    return regra[-1][1]"
negativo_pytest "p99 acima de 14 ms não escolhe passo (mutante: fica com 20 ms)" \
    estat_sem_parada test_regra_do_passo_acima_do_limite_nao_escolhe \
    tests/ncap/test_ncap_estatisticas.py ESTAT_PATH="${WORK}/estat_sem_parada.py"
mutante ncap/reta.py "${WORK}/reta_sem_180.py" \
    "    return (a - b + 180.0) % 360.0 - 180.0" "    return a - b"
negativo_pytest "reta que cruza ±180° (mutante: diferença de ângulo sem volta)" \
    reta_sem_180 "test_diferenca_de_angulo_passa_por_180 test_escolhe_o_trecho_mais_reto" \
    tests/ncap/test_ncap_estatisticas.py RETA_PATH="${WORK}/reta_sem_180.py"

echo; echo "== 2. tempo real: overruns, sem rajada; estado de energia da máquina"
esperar "RelogioTempoReal" pytest_com tests/ncap/test_ncap_tempo_real.py tempo_real
mutante ncap/tempo_real.py "${WORK}/tr_sem_overrun.py" "        if agora > self._prazo:" "        if False:"
negativo_pytest "overrun contado (mutante: nunca conta)" \
    tr_sem_overrun "test_tick_lento_conta_overrun_e_atraso test_depois_do_atraso_nao_ha_rajada test_varios_overruns_seguidos" \
    tests/ncap/test_ncap_tempo_real.py TEMPO_REAL_PATH="${WORK}/tr_sem_overrun.py"
mutante ncap/tempo_real.py "${WORK}/tr_rajada.py" \
    "            base = agora                      # recomeça daqui: sem rajada" \
    "            base = self._prazo"
negativo_pytest "sem rajada depois do atraso (mutante: mantém os prazos antigos)" \
    tr_rajada "test_depois_do_atraso_nao_ha_rajada test_varios_overruns_seguidos" \
    tests/ncap/test_ncap_tempo_real.py TEMPO_REAL_PATH="${WORK}/tr_rajada.py"
esperar "estado de energia (tomada/bateria, governor, EPP, perfil)" pytest_com tests/ncap/test_ncap_maquina.py maquina
mutante ncap/maquina.py "${WORK}/maquina_com_mouse.py" \
    '            if _ler(d / "scope") == "Device":' '            if False:'
negativo_pytest "bateria do mouse ignorada (mutante: sem o filtro scope=Device)" \
    maquina_com_mouse "test_bateria_do_mouse_e_ignorada test_notebook_na_bateria_com_mouse_ligado test_mudancas_e_descricao" \
    tests/ncap/test_ncap_maquina.py MAQUINA_PATH="${WORK}/maquina_com_mouse.py"

echo; echo "== 3. ncap/run.py com mundo falso: síncrono, ego, restauração no finally"
esperar "run.executar/main (finally, Ctrl+C, SIGTERM, servidor já síncrono)" pytest_com tests/ncap/test_ncap_run.py run
mutante ncap/run.py "${WORK}/run_sem_restaurar.py" \
    "                world.apply_settings(original)
" "                pass
"
negativo_pytest "finally restaura as configurações (mutante: sem apply_settings(original))" \
    run_sem_restaurar "test_sincrono_com_o_passo_e_sem_renderizacao_e_restaura_no_fim test_ctrl_c_no_meio_restaura_e_destroi test_erro_no_tick_restaura test_destroy_que_falha_nao_impede_a_restauracao test_sinais_ignorados_durante_a_limpeza_e_devolvidos_depois test_reta_insuficiente_recusa_antes_de_criar_o_ego test_destroy_que_devolve_false_e_refeito_pelo_id" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_restaurar.py"
mutante ncap/run.py "${WORK}/run_limpeza_interrompivel.py" \
    "        signal.signal(s, signal.SIG_IGN)" "        pass"
negativo_pytest "sinais ignorados durante a limpeza (mutante: um 2º Ctrl+C interromperia)" \
    run_limpeza_interrompivel test_sinais_ignorados_durante_a_limpeza_e_devolvidos_depois \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_limpeza_interrompivel.py"
mutante ncap/run.py "${WORK}/run_aceita_sincrono.py" \
    "    if original.synchronous_mode:" "    if False:"
negativo_pytest "servidor já síncrono é recusado (mutante: aceita)" \
    run_aceita_sincrono "test_servidor_ja_sincrono_e_recusado_sem_mexer_em_nada test_main_servidor_sincrono_sai_com_3" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_aceita_sincrono.py"

esperar "estabilização depois do mapa (ticks E relógio, com teto)" pytest_com tests/ncap/test_ncap_estabilizacao.py estabilizacao
mutante ncap/estabilizacao.py "${WORK}/estab_uma_condicao.py" \
    "    while (len(tempos) < passos_min or relogio() - inicio < segundos_min)" \
    "    while (len(tempos) < passos_min and relogio() - inicio < segundos_min)"
negativo_pytest "as DUAS condições (mutante: basta uma)" \
    estab_uma_condicao "test_ticks_rapidos_o_relogio_manda test_ticks_lentos_os_passos_mandam test_teto_impede_laco_sem_fim" \
    tests/ncap/test_ncap_estabilizacao.py ESTABILIZACAO_PATH="${WORK}/estab_uma_condicao.py"
mutante ncap/run.py "${WORK}/run_sem_estabilizar.py" "        if carregou:
            # depois" "        if False:
            # depois"
negativo_pytest "run.py estabiliza depois de carregar o mapa (mutante: não estabiliza)" \
    run_sem_estabilizar test_estabiliza_depois_de_carregar_o_mapa \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_estabilizar.py"

mutante ncap/run.py "${WORK}/run_acima_2x.py" \
    '        "acima_do_passo": sum(1 for t in tempos[aq:] if t > op.passo),' \
    '        "acima_do_passo": sum(1 for t in tempos[aq:] if t > 2 * op.passo),'
negativo_pytest "ticks acima do passo (mutante: compara com 2x o passo)" \
    run_acima_2x test_conta_ticks_acima_do_passo \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_acima_2x.py"
mutante ncap/config.py "${WORK}/config_1000_passos.py" "PASSOS_MEDICAO = 5000" "PASSOS_MEDICAO = 1000"
chk_passos() { grep -qE '^PASSOS_MEDICAO = ([5-9][0-9]{3}|[1-9][0-9]{4,})$' "$1"; }
esperar "PASSOS_MEDICAO >= 5000 no config.py" chk_passos ncap/config.py
negativo "PASSOS_MEDICAO >= 5000 (mutante: 1000)" chk_passos "${WORK}/config_1000_passos.py"

echo; echo "== 3b. medir_desempenho: pior p99, decisão final, resumo com o estado da máquina"
esperar "consolidar/decisao_final/texto_resumo" pytest_com tests/ncap/test_ncap_medir.py medir
mutante ncap/medir_desempenho.py "${WORK}/medir_melhor_p99.py" \
    '    pior = max(resultados, key=lambda r: r["tick"]["p99_ms"])' \
    '    pior = min(resultados, key=lambda r: r["tick"]["p99_ms"])'
negativo_pytest "decisão pelo PIOR p99 (mutante: pelo melhor)" \
    medir_melhor_p99 "test_decisao_usa_o_pior_p99 test_acima_de_14ms_nao_decide test_decisao_final_pela_ultima_medicao test_resumo_tem_tabela_maquina_e_decisao test_resumo_sem_passo_pede_decisao" \
    tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_melhor_p99.py"
mutante ncap/medir_desempenho.py "${WORK}/medir_sem_aviso.py" \
    '    if rel["maquina"]["mudancas"]:' '    if False:'
negativo_pytest "aviso quando a máquina muda no meio (mutante: sem aviso)" \
    medir_sem_aviso test_resumo_avisa_quando_a_maquina_muda_no_meio \
    tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_sem_aviso.py"

echo; echo "== 3c. servidor no relatório: linha do pgrep, avisos fora de -RenderOffScreen/Low"
esperar "servidor.py (par sh + binário sem aviso; janela; Epic; 2 servidores; nenhum)" pytest_com tests/ncap/test_ncap_servidor.py servidor
mutante ncap/servidor.py "${WORK}/servidor_sem_qualidade.py" \
    '    if (qualidade or "").lower() != "low":' '    if False:'
negativo_pytest "aviso de qualidade diferente de Low (mutante: sem a conferência)" \
    servidor_sem_qualidade test_qualidade_epic_ou_padrao \
    tests/ncap/test_ncap_servidor.py SERVIDOR_PATH="${WORK}/servidor_sem_qualidade.py"
mutante ncap/servidor.py "${WORK}/servidor_sem_offscreen.py" \
    '    if "-RenderOffScreen" not in args:' '    if False:'
negativo_pytest "aviso de servidor com janela (mutante: sem a conferência)" \
    servidor_sem_offscreen test_com_janela \
    tests/ncap/test_ncap_servidor.py SERVIDOR_PATH="${WORK}/servidor_sem_offscreen.py"
mutante ncap/servidor.py "${WORK}/servidor_conta_tudo.py" \
    '    return [l for l in linhas if _tipo(l) == "binario"]' '    return [l for l in linhas if _tipo(l)]'
negativo_pytest "2 linhas por servidor (mutante: conta o .sh como outro servidor)" \
    servidor_conta_tudo "test_par_real_sh_e_binario_nao_gera_aviso test_up_ncap_com_porta_explicita test_dois_servidores_contam_so_os_binarios test_outros_processos_com_o_nome_na_linha_nao_contam test_nenhum_servidor test_estado test_estado_chama_o_ps_com_o_pid_do_binario" \
    tests/ncap/test_ncap_servidor.py SERVIDOR_PATH="${WORK}/servidor_conta_tudo.py"
mutante ncap/servidor.py "${WORK}/servidor_por_texto.py" \
    '    return [l for l in linhas if _tipo(l) == "binario"]' '    return [l for l in linhas if BINARIO in l]'
negativo_pytest "só o executável conta (mutante: o texto na linha basta)" \
    servidor_por_texto test_outros_processos_com_o_nome_na_linha_nao_contam \
    tests/ncap/test_ncap_servidor.py SERVIDOR_PATH="${WORK}/servidor_por_texto.py"
mutante ncap/medir_desempenho.py "${WORK}/medir_sem_servidor.py" \
    '        linhas.append("AVISO (servidor): %s" % aviso)' '        pass'
negativo_pytest "resumo com os avisos do servidor (mutante: sem os avisos)" \
    medir_sem_servidor test_resumo_mostra_o_servidor_e_os_avisos \
    tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_sem_servidor.py"

echo; echo "== 4. --bus vcan|valuecan"
mutante ncap/barramento.py "${WORK}/barramento_valuecan_aberto.py" \
    '    if bus == "valuecan":' '    if False:'
negativo_pytest "valuecan não implementado (mutante: tenta abrir a ValueCAN)" \
    barramento_valuecan test_valuecan_ainda_nao_implementado \
    tests/ncap/test_ncap_config.py BARRAMENTO_PATH="${WORK}/barramento_valuecan_aberto.py"
chk_valuecan_cli() { # o run.py de verdade: --bus valuecan sai com 2 e a mensagem, sem tocar no servidor
    timeout 60 "${PY}" -m ncap.run --bus valuecan > "${EVID}/run_valuecan.txt" 2>&1
    local rc=$?; echo "rc=${rc}" >> "${EVID}/run_valuecan.txt"
    [[ ${rc} -eq 2 ]] && grep -q "valuecan (neoVI, HSCAN/HSCAN2) ainda não implementado" "${EVID}/run_valuecan.txt" \
        && ! grep -q "medindo\|carregando" "${EVID}/run_valuecan.txt"
}
esperar "python -m ncap.run --bus valuecan: código 2, 'não implementado'" chk_valuecan_cli
chk_help() { "${PY}" -m ncap.run --help > "${EVID}/run_help.txt" 2>&1 && grep -q -- "--bus {vcan,valuecan}" "${EVID}/run_help.txt"; }
esperar "--help lista --bus {vcan,valuecan}" chk_help

echo; echo "== 5. ncap/up_ncap.sh e ncap/down_ncap.sh no sandbox (stubs: sudo, ip, pgrep, sleep)"
STUBS="${WORK}/bin"; mkdir -p "${STUBS}"
cat > "${STUBS}/sudo" <<'STUB'
#!/bin/bash
# sudo falso: só registra
echo "sudo $*" >> "${STUB_LOG}"
exit 0
STUB
cat > "${STUBS}/ip" <<'STUB'
#!/bin/bash
# ip falso: "link show dev X" acha X se estiver em FAKE_LINKS ("X" = UP, "X:down" = DOWN);
# "netns list" lista FAKE_NETNS
case "$1 $2" in
    "link show") dev="${@: -1}"
        for item in ${FAKE_LINKS:-}; do
            [[ "${item}" == "${dev}" ]] && { echo "9: ${dev}: <NOARP,UP,LOWER_UP> mtu 72 state UNKNOWN"; exit 0; }
            [[ "${item}" == "${dev}:down" ]] && { echo "9: ${dev}: <NOARP> mtu 72 state DOWN"; exit 0; }
        done
        echo "Device \"${dev}\" does not exist." >&2; exit 1 ;;
    "netns list") for n in ${FAKE_NETNS:-}; do echo "${n} (id: 0)"; done; exit 0 ;;
esac
echo "ip falso: comando inesperado sem sudo: $*" >&2; exit 0
STUB
cat > "${STUBS}/pgrep" <<'STUB'
#!/bin/bash
# pgrep falso: [-d DELIM] [-f] PADRÃO, aplicado (ERE) às linhas da PROC_TABLE
delim=$'\n'; pat=""
while [[ $# -gt 0 ]]; do
    case "$1" in -d) delim=$2; shift 2 ;; -f|-a) shift ;; *) pat=$1; shift ;; esac
done
out=()
[[ -f "${PROC_TABLE:-}" ]] && while read -r pid cmd; do [[ ${cmd} =~ ${pat} ]] && out+=("${pid}"); done < "${PROC_TABLE}"
[[ ${#out[@]} -eq 0 ]] && exit 1
(IFS="${delim}"; echo "${out[*]}")
STUB
cat > "${STUBS}/sleep" <<'STUB'
#!/bin/bash
# dorme duração × SLEEP_SCALE (padrão 0.02)
d=$(LC_ALL=C awk -v d="${1:-0}" -v k="${SLEEP_SCALE:-0.02}" 'BEGIN { printf "%.3f", d * k }')
exec /usr/bin/sleep "${d}"
STUB
chmod +x "${STUBS}"/*

# Processo falso (python): registra no ORDEM_LOG os sinais que recebe.
# MODO=teimoso ignora o SIGINT. O caminho do WORK na linha de comando deixa o
# limpar_processos achá-lo.
cat > "${WORK}/falso.py" <<'PYEOF'
import os, signal, sys, time
nome, modo, ordem = sys.argv[1], sys.argv[2], sys.argv[3]
def registrar(sig, frame):
    with open(ordem, "a") as f:
        f.write("%s %s\n" % (nome, signal.Signals(sig).name))
    if not (modo == "teimoso" and sig == signal.SIGINT):
        sys.exit(0)
signal.signal(signal.SIGINT, registrar)
signal.signal(signal.SIGTERM, registrar)
open(ordem + ".pronto." + nome, "w").close()
while True:
    time.sleep(0.05)
PYEOF
# processo_falso NOME MODO: sobe e devolve o PID quando estiver pronto
processo_falso() {
    python3 "${WORK}/falso.py" "$1" "$2" "${ORDEM_LOG}" > /dev/null 2>&1 &
    local pid=$! i
    for i in $(seq 50); do [[ -f "${ORDEM_LOG}.pronto.$1" ]] && break; /usr/bin/sleep 0.05; done
    echo "${pid}"
}

# Servidor do CARLA falso (CarlaUE4.sh): escreve no stdout/stderr, grava os
# argumentos e abre a porta (-carla-rpc-port). FAKE_SERVIDOR=mudo: não abre a
# porta; =morre: sai na hora.
cat > "${WORK}/CarlaUE4_falso.sh" <<'SRV'
#!/bin/bash
echo "$*" > "$(dirname "$0")/iniciado.txt"
echo "servidor falso: stdout"
echo "servidor falso: stderr" >&2
porta=""; for a in "$@"; do [[ "${a}" == -carla-rpc-port=* ]] && porta=${a#*=}; done
case "${FAKE_SERVIDOR:-ok}" in
    morre) exit 1 ;;
    mudo)  exec -a "$(readlink -f "$0") (servidor falso mudo)" /usr/bin/sleep 30 ;;
esac
exec python3 -c 'import socket, sys, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8); time.sleep(30)' "${porta}" "$(readlink -f "$0")"
SRV
chmod +x "${WORK}/CarlaUE4_falso.sh"
# Conferência do mapa falsa (Etapa 2, D4: o up_ncap confere o mapa depois de subir;
# aqui não há CARLA de verdade). Os testes do mapa ficam no validacao/etapa-2.sh.
cat > "${WORK}/mapa_servidor_falso.py" <<'PYEOF'
print("Town04")
PYEOF
porta_livre() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }

# roda_ncap SCRIPT_ORIGEM NOME_NO_SANDBOX TAG [VAR=valor ...]: roda uma cópia do
# script em WORK/ncap_TAG/ncap/, com os stubs na frente do PATH
roda_ncap() {
    local src=$1 nome=$2 tag=$3; shift 3
    local sb="${WORK}/ncap_${tag}"
    sb_seguro "${sb}" || { echo "[aviso] sandbox inválido: ${sb}"; return 1; }
    rm -rf "${sb}"; mkdir -p "${sb}/ncap" "${sb}/carla_falso"
    cp "${LIB_SRC:-ncap/lib_ambiente.sh}" "${sb}/ncap/lib_ambiente.sh"; cp "${src}" "${sb}/ncap/${nome}"
    cp "${WORK}/CarlaUE4_falso.sh" "${sb}/carla_falso/CarlaUE4.sh"
    cp "${WORK}/mapa_servidor_falso.py" "${sb}/ncap/mapa_servidor.py"
    : > "${sb}/sudo.log"; [[ -f "${sb}/proc_table.txt" ]] || : > "${sb}/proc_table.txt"
    ( cd "${sb}" && env PATH="${STUBS}:${PATH}" STUB_LOG="${sb}/sudo.log" PROC_TABLE="${PROC_TABLE:-${sb}/proc_table.txt}" \
        CARLA_FOLDER_NAME=carla_falso CARLA_PORT="${CARLA_PORT_TESTE}" UP_NCAP_TIMEOUT=5 "$@" \
        timeout 60 bash -c '
            # proteção: os comandos perigosos têm que ser os stubs
            for c in sudo ip pgrep sleep; do
                [[ "$(command -v "${c}")" == "${STUBS_DIR}/${c}" ]] || { echo "stub ausente: ${c}"; exit 99; }
            done
            exec bash "ncap/'"${nome}"'"' < /dev/null > "${sb}/saida.txt" 2>&1 )
    echo $? > "${sb}/rc"
    cp "${sb}/saida.txt" "${EVID}/${tag}_terminal.txt"; echo "rc=$(cat "${sb}/rc")" >> "${EVID}/${tag}_terminal.txt"
    cp "${sb}/sudo.log" "${EVID}/${tag}_sudo.txt"
    [[ -f "${sb}/logs/carla_server.log" ]] && cp "${sb}/logs/carla_server.log" "${EVID}/${tag}_carla_server.log"
    return 0
}
export STUBS_DIR="${STUBS}"
sb_ncap() { echo "${WORK}/ncap_$1"; }
rc_de() { cat "$(sb_ncap "$1")/rc"; }

CARLA_PORT_TESTE=$(porta_livre)
echo "porta do servidor falso: ${CARLA_PORT_TESTE}"

# --- up_ncap ---
chk_up_limpo() {
    local sb; sb=$(sb_ncap "$1")
    local esperado=$'sudo modprobe vcan\nsudo ip link add dev vcan0 type vcan\nsudo ip link set up vcan0\nsudo ip link add dev vcan2 type vcan\nsudo ip link set up vcan2'
    [[ "$(rc_de "$1")" -eq 0 ]] \
        && [[ "$(cat "${sb}/sudo.log")" == "${esperado}" ]] \
        && grep -q -- "-RenderOffScreen -quality-level=Low -nosound -carla-rpc-port=${CARLA_PORT_TESTE}" "${sb}/carla_falso/iniciado.txt" \
        && grep -q "servidor falso: stdout" "${sb}/logs/carla_server.log" \
        && grep -q "servidor falso: stderr" "${sb}/logs/carla_server.log" \
        && ! grep -q "servidor falso" "${sb}/saida.txt" \
        && grep -q "python -m ncap.run" "${sb}/saida.txt"
}
roda_ncap ncap/up_ncap.sh up_ncap.sh up_limpo
limpar_processos
esperar "up_ncap no ambiente limpo: rc=$(rc_de up_limpo), só vcan0/vcan2 no sudo, servidor Low sem janela, terminal limpo" chk_up_limpo up_limpo
esperar "up_ncap não mexe em vcan1, cangw, AVTP (setup.sh/netns/veth)" \
    bash -c '! grep -Eq "vcan1|cangw|setup\.sh|netns|veth" "$1"' _ "$(sb_ncap up_limpo)/sudo.log"

PRIMEIRA_LINHA_ERRO="ERRO: o ambiente completo (1_up_environment.sh) está no ar:"
# chk_recusa TAG ITEM: rc 1, a 1ª linha é o ERRO (nada antes), mensagem com o ITEM,
# nenhum sudo, nenhum servidor iniciado
chk_recusa() {
    local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 1 ]] \
        && [[ "$(head -1 "${sb}/saida.txt")" == "${PRIMEIRA_LINHA_ERRO}" ]] \
        && grep -qF -- "$2" "${sb}/saida.txt" \
        && [[ ! -s "${sb}/sudo.log" ]] && [[ ! -f "${sb}/carla_falso/iniciado.txt" ]]
}
PYB=/home/usuario/miniconda3/envs/n4s_env/bin/python
PRESERVE="--preserve-env=PYTHONPATH,DISPLAY,XAUTHORITY,WAYLAND_DISPLAY,XDG_RUNTIME_DIR"
tabela_modulo() { # MÓDULO -> tabela com os 2 sudo + o python (PIDs impossíveis)
    local t="${WORK}/tabela_$1.txt"
    { echo "99999901 sudo ${PRESERVE} ${PYB} -u /proj/$1 --vcan vcan0"
      echo "99999902 sudo ${PRESERVE} ${PYB} -u /proj/$1 --vcan vcan0"
      echo "99999903 ${PYB} -u /proj/$1 --vcan vcan0"; } > "${t}"
    echo "${t}"
}
TAB_RECEIVER="${WORK}/tabela_receiver.txt"
echo "99999913 ${PYB} avtp_network/receiver.py -i veth-r -o logs/" > "${TAB_RECEIVER}"
CONFLITOS=(
    "vcan1|interface vcan1|FAKE_LINKS=vcan0 vcan1 vcan2"
    "veth_s|interface veth-s|FAKE_LINKS=veth-s"
    "netns|namespace de rede sender|FAKE_NETNS=sender receiver"
    "cliente|CARLA_client_module.py (PID 99999903)|PROC_TABLE=$(tabela_modulo CARLA_client_module.py)"
    "controles|vehicle_controls_module.py (PID 99999903)|PROC_TABLE=$(tabela_modulo vehicle_controls_module.py)"
    "receiver|receiver.py (PID 99999913)|PROC_TABLE=${TAB_RECEIVER}"
)
for c in "${CONFLITOS[@]}"; do
    IFS='|' read -r tag item var <<< "${c}"
    roda_ncap ncap/up_ncap.sh up_ncap.sh "up_conflito_${tag}" "${var}"
    esperar "up_ncap recusa com ${item} no ar (rc=$(rc_de "up_conflito_${tag}"), sem sudo, sem servidor)" \
        chk_recusa "up_conflito_${tag}" "${item}"
done
limpar_processos
# negativo: up_ncap sem a conferência sobe com o ambiente completo no ar
mutante ncap/up_ncap.sh "${WORK}/up_sem_conferencia.sh" \
    "if lista=\$(conflitos_ambiente_completo); then" "if false; then"
roda_ncap "${WORK}/up_sem_conferencia.sh" up_ncap.sh up_mut_vcan1 "FAKE_LINKS=vcan0 vcan1 vcan2"
roda_ncap "${WORK}/up_sem_conferencia.sh" up_ncap.sh up_mut_cliente "PROC_TABLE=$(tabela_modulo CARLA_client_module.py)"
limpar_processos
negativo "up_ncap recusa com vcan1 (mutante sem a conferência: rc=$(rc_de up_mut_vcan1))" chk_recusa up_mut_vcan1 "interface vcan1"
negativo "up_ncap recusa com o cliente no ar (mutante sem a conferência: rc=$(rc_de up_mut_cliente))" \
    chk_recusa up_mut_cliente "CARLA_client_module.py"

chk_up_erro() { # TAG MENSAGEM: rc 1, mensagem e o fim do log do servidor
    local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 1 ]] && grep -q "$2" "${sb}/saida.txt" \
        && grep -q "últimas linhas de logs/carla_server.log" "${sb}/saida.txt" \
        && grep -q "servidor falso: stderr" "${sb}/saida.txt"
}
roda_ncap ncap/up_ncap.sh up_ncap.sh up_mudo FAKE_SERVIDOR=mudo
limpar_processos
esperar "porta que nunca abre: rc=$(rc_de up_mudo), erro e fim do log" chk_up_erro up_mudo "não respondeu na porta"
roda_ncap ncap/up_ncap.sh up_ncap.sh up_morre FAKE_SERVIDOR=morre
esperar "servidor que cai ao subir: rc=$(rc_de up_morre), erro e fim do log" chk_up_erro up_morre "encerrou ao subir"

# servidor já no ar: a tabela mostra um CarlaUE4 e a porta responde (um ouvinte à parte)
ORDEM_LOG="${WORK}/ordem_ja.txt"; : > "${ORDEM_LOG}"
python3 -c 'import socket, sys, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8); time.sleep(20)' "${CARLA_PORT_TESTE}" "${WORK}/ouvinte" &
OUVINTE=$!
for _ in $(seq 40); do timeout 1 bash -c "</dev/tcp/127.0.0.1/${CARLA_PORT_TESTE}" 2>/dev/null && break; /usr/bin/sleep 0.05; done
echo "${OUVINTE} /proj/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen" > "${WORK}/tabela_carla.txt"
roda_ncap ncap/up_ncap.sh up_ncap.sh up_ja_no_ar PROC_TABLE="${WORK}/tabela_carla.txt"
kill "${OUVINTE}" 2>/dev/null; wait "${OUVINTE}" 2>/dev/null
chk_up_ja() { local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 0 ]] && grep -q "já está rodando (PID ${OUVINTE}): reaproveitado" "${sb}/saida.txt" \
        && [[ ! -f "${sb}/carla_falso/iniciado.txt" ]]; }
esperar "servidor já no ar: reaproveitado, nenhum outro iniciado (rc=$(rc_de up_ja_no_ar))" chk_up_ja up_ja_no_ar

# vcan0/vcan2 que já existem: reaproveitados, sem sudo para eles
chk_up_vcans() { # TAG "SUDO ESPERADO" MENSAGEM
    local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 0 ]] && [[ "$(cat "${sb}/sudo.log")" == "$2" ]] && grep -qF "$3" "${sb}/saida.txt"
}
roda_ncap ncap/up_ncap.sh up_ncap.sh up_vcans_existem "FAKE_LINKS=vcan0 vcan2"
roda_ncap ncap/up_ncap.sh up_ncap.sh up_so_vcan0 "FAKE_LINKS=vcan0"
roda_ncap ncap/up_ncap.sh up_ncap.sh up_vcan2_down "FAKE_LINKS=vcan0 vcan2:down"
limpar_processos
esperar "vcan0 e vcan2 já existem: reaproveitados, nenhum sudo (rc=$(rc_de up_vcans_existem))" \
    chk_up_vcans up_vcans_existem "" "vcan0 e vcan2 já existem: reaproveitados."
esperar "só o vcan0 existe: cria só o vcan2" \
    chk_up_vcans up_so_vcan0 $'sudo modprobe vcan\nsudo ip link add dev vcan2 type vcan\nsudo ip link set up vcan2' "vcan0 já existe: reaproveitado."
esperar "vcan2 existe mas está DOWN: só o ativa" \
    chk_up_vcans up_vcan2_down "sudo ip link set up vcan2" "Ativando vcan2 (estava DOWN)"
mutante ncap/up_ncap.sh "${WORK}/up_sempre_cria.sh" '    case "$(estado_vcan "${dev}")" in' '    case ausente in'
roda_ncap "${WORK}/up_sempre_cria.sh" up_ncap.sh up_mut_vcans "FAKE_LINKS=vcan0 vcan2"
limpar_processos
negativo "vcan0/vcan2 existentes sem sudo (mutante: sempre cria)" \
    chk_up_vcans up_mut_vcans "" "vcan0 e vcan2 já existem: reaproveitados."
# 1ª linha do erro de conflito: mutante da lib que escreve uma linha em branco antes
mutante ncap/lib_ambiente.sh "${WORK}/lib_linha_em_branco.sh" "    {
        printf 'ERRO:" "    echo >&2
    {
        printf 'ERRO:"
LIB_SRC="${WORK}/lib_linha_em_branco.sh" roda_ncap ncap/down_ncap.sh down_ncap.sh down_mut_branco "FAKE_LINKS=vcan1"
LIB_SRC="${WORK}/lib_linha_em_branco.sh" roda_ncap ncap/up_ncap.sh up_ncap.sh up_mut_branco "FAKE_LINKS=vcan1"
chk_primeira_linha() { [[ "$(rc_de "$1")" -eq 1 && "$(head -1 "$(sb_ncap "$1")/saida.txt")" == "${PRIMEIRA_LINHA_ERRO}" ]]; }
negativo "down_ncap: 1ª linha é o ERRO (mutante: linha em branco antes)" chk_primeira_linha down_mut_branco
negativo "up_ncap: 1ª linha é o ERRO (mutante: linha em branco antes)" chk_primeira_linha up_mut_branco

# --- down_ncap ---
# prepara_down TAG MODO_RUN: processos falsos de verdade (ncap.run e CarlaUE4) e a tabela com os PIDs deles
prepara_down() {
    ORDEM_LOG="${WORK}/ordem_$1.txt"; : > "${ORDEM_LOG}"
    local run carla bin
    run=$(processo_falso ncap.run "$2"); carla=$(processo_falso carla normal); bin=$(processo_falso carla_bin normal)
    { echo "${run} ${PYB} -m ncap.run --passos 1000 --realtime"
      echo "${carla} /bin/sh ./carla-0-9-15/CarlaUE4.sh -RenderOffScreen -quality-level=Low -nosound"
      echo "${bin} /proj/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen"
    } > "${WORK}/tabela_down_$1.txt"
    DOWN_PIDS="${run} ${carla} ${bin}"
}
vivos() { local p n=0; for p in $1; do kill -0 "${p}" 2>/dev/null && n=$((n + 1)); done; echo "${n}"; }
chk_down_limpo() { # TAG: SIGINT no run antes do SIGTERM no CARLA; todos mortos; só vcan2/vcan0 apagados
    local sb; sb=$(sb_ncap "$1")
    local esperado=$'sudo ip link delete vcan2\nsudo ip link delete vcan0\nsudo modprobe -r vcan'
    [[ "$(rc_de "$1")" -eq 0 ]] && [[ "$(head -1 "${WORK}/ordem_$1.txt")" == "ncap.run SIGINT" ]] \
        && grep -qx "carla SIGTERM" "${WORK}/ordem_$1.txt" && grep -qx "carla_bin SIGTERM" "${WORK}/ordem_$1.txt" \
        && [[ "$(vivos "$2")" -eq 0 ]] && [[ "$(cat "${sb}/sudo.log")" == "${esperado}" ]]
}
prepara_down down_limpo normal
roda_ncap ncap/down_ncap.sh down_ncap.sh down_limpo PROC_TABLE="${WORK}/tabela_down_down_limpo.txt"
cp "${WORK}/ordem_down_limpo.txt" "${EVID}/down_limpo_sinais.txt"
esperar "down_ncap: SIGINT no ncap.run antes de encerrar o CARLA, vcan2/vcan0 apagados (rc=$(rc_de down_limpo); sinais: $(paste -sd, "${WORK}/ordem_down_limpo.txt"))" \
    chk_down_limpo down_limpo "${DOWN_PIDS}"
limpar_processos

prepara_down down_teimoso teimoso
roda_ncap ncap/down_ncap.sh down_ncap.sh down_teimoso PROC_TABLE="${WORK}/tabela_down_down_teimoso.txt"
chk_down_teimoso() { grep -q "não saiu em 10 s; enviando SIGTERM" "$(sb_ncap down_teimoso)/saida.txt" \
    && [[ "$(paste -sd, "${WORK}/ordem_down_teimoso.txt" | cut -d, -f1-2)" == "ncap.run SIGINT,ncap.run SIGTERM" ]] \
    && [[ "$(vivos "${DOWN_PIDS}")" -eq 0 ]]; }
esperar "run.py que ignora o SIGINT recebe SIGTERM depois de 10 s ($(paste -sd, "${WORK}/ordem_down_teimoso.txt"))" chk_down_teimoso
limpar_processos

chk_down_recusa() { # TAG: rc 1, ninguém recebeu sinal, nenhum sudo
    local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 1 ]] && grep -q "Use ./2_down_environment.sh" "${sb}/saida.txt" \
        && [[ "$(head -1 "${sb}/saida.txt")" == "${PRIMEIRA_LINHA_ERRO}" ]] \
        && [[ ! -s "${WORK}/ordem_$1.txt" ]] && [[ "$(vivos "$2")" -eq 3 ]] && [[ ! -s "${sb}/sudo.log" ]]
}
prepara_down down_conflito normal
roda_ncap ncap/down_ncap.sh down_ncap.sh down_conflito PROC_TABLE="${WORK}/tabela_down_down_conflito.txt" "FAKE_LINKS=vcan0 vcan1 vcan2"
esperar "down_ncap recusa com o ambiente completo no ar (rc=$(rc_de down_conflito)), sem matar nada" \
    chk_down_recusa down_conflito "${DOWN_PIDS}"
limpar_processos
mutante ncap/down_ncap.sh "${WORK}/down_sem_conferencia.sh" \
    "if lista=\$(conflitos_ambiente_completo); then" "if false; then"
prepara_down down_mut normal
roda_ncap "${WORK}/down_sem_conferencia.sh" down_ncap.sh down_mut PROC_TABLE="${WORK}/tabela_down_down_mut.txt" "FAKE_LINKS=vcan0 vcan1 vcan2"
negativo "down_ncap recusa com o ambiente completo (mutante sem a conferência: rc=$(rc_de down_mut))" \
    chk_down_recusa down_mut "${DOWN_PIDS}"
limpar_processos
esperar "bash -n: up_ncap.sh, down_ncap.sh, lib_ambiente.sh" \
    bash -c 'bash -n ncap/up_ncap.sh && bash -n ncap/down_ncap.sh && bash -n ncap/lib_ambiente.sh'

echo; echo "== 6. com o servidor do CARLA (localhost:2000)"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
# estado_servidor: "síncrono passo renderização-desligada" (ou vazio se não responder)
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
s = c.get_world().get_settings()
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode)' 2>/dev/null
}
# feat/gravacao-replay: um servidor COM janela (UP_NCAP_JANELA=1) não vale para validar
# (o tick passa a medir a renderização): a seção do CARLA falha com a instrução e não roda.
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
if servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): as validações exigem o servidor sem janela; a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta; then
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
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
