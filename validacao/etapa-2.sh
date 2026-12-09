#!/bin/bash
# =============================================================================
# validacao/etapa-2.sh — verificações da Etapa 2 (ponte: estado do veículo no
# CAN) que não precisam de sudo.
#
# Cada verificação positiva tem a negativa, que TEM que falhar: cópias com
# mutação do código (o mutante é carregado por *_PATH) ou do script.
# O up_ncap roda num sandbox com stubs (sudo, ip, pgrep, sleep) e um servidor
# falso: nada de verdade sobe.
#
# A seção do CARLA roda só se o servidor responder em localhost:2000 e o vcan0
# existir (EXIGIR_CARLA=1 transforma a ausência em falha). Ela inclui uma
# execução --realtime com um único candump -ta e a análise dos períodos.
# SEM_CARLA=1 pula essa seção (só para desenvolvimento e para a cópia no
# validacao/fix-light-state.sh: não vale como validação da etapa).
#
# No fim, roda uma CÓPIA do validacao/etapa-1.sh (regressão), com as
# evidências em validacao/evidencias/etapa-2/regressao-etapa-1/ (as da Etapa 1
# ficam intactas). SEM_REGRESSAO=1 pula essa parte.
#
# Uso:   conda activate n4s_env && bash validacao/etapa-2.sh
# Saída: validacao/evidencias/etapa-2/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-2"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
sb_seguro() { work_seguro && [[ -n "${1:-}" && "$1" == "${WORK}/"?* ]]; }
limpar_processos() {
    if work_seguro; then pkill -f "${WORK}/" 2>/dev/null || true
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; pkill não executado"; fi
}
limpar_tudo() {
    [[ -n "${CANDUMP_PID:-}" ]] && kill "${CANDUMP_PID}" 2>/dev/null
    limpar_processos
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; rm -rf não executado"; fi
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

echo "== Etapa 2: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"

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
        for e in "$@"; do [[ "${t}" == "${e}" || "${t}" == "${e}["* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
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

echo; echo "== 1. ncap/dbc/veiculo.dbc: 7 IDs, ciclos, DLC 8, CRC no byte 0, contador 0..14, layout"
esperar "layout do DBC e ida e volta no cantools" pytest_com tests/ncap/test_ncap_veiculo_dbc.py dbc
mutante ncap/dbc/veiculo.dbc "${WORK}/veiculo_fator.dbc" \
    ' SG_ VehicleSpeed : 16|16@1- (0.01,0)' ' SG_ VehicleSpeed : 16|16@1- (0.1,0)'
negativo_pytest "fator do VehicleSpeed (mutante: 0,1 km/h)" dbc_fator test_layout_dos_sinais \
    tests/ncap/test_ncap_veiculo_dbc.py VEICULO_DBC_PATH="${WORK}/veiculo_fator.dbc"
mutante ncap/dbc/veiculo.dbc "${WORK}/veiculo_contador15.dbc" \
    ' SG_ VehicleSpeed_Counter : 8|4@1+ (1,0) [0|14]' ' SG_ VehicleSpeed_Counter : 8|4@1+ (1,0) [0|15]'
negativo_pytest "contador de 0 a 14 (mutante: [0|15])" dbc_contador \
    test_crc_no_byte_0_e_contador_de_0_a_14_nos_bits_8_a_11 \
    tests/ncap/test_ncap_veiculo_dbc.py VEICULO_DBC_PATH="${WORK}/veiculo_contador15.dbc"
mutante ncap/dbc/veiculo.dbc "${WORK}/veiculo_150_10ms.dbc" \
    'BA_ "GenMsgCycleTime" BO_ 336 100;' 'BA_ "GenMsgCycleTime" BO_ 336 10;'
negativo_pytest "ciclo do 0x150 (mutante: 10 ms)" dbc_ciclo test_os_sete_ids_com_nome_ciclo_e_dlc_8 \
    tests/ncap/test_ncap_veiculo_dbc.py VEICULO_DBC_PATH="${WORK}/veiculo_150_10ms.dbc"

echo; echo "== 2. ncap/ponte.py: sinais ISO, rodas (rad/s, bitola em m), agenda, contador, saturação"
esperar "ponte (conversões, agenda, contador, ida e volta, saturação, erros de envio)" \
    pytest_com tests/ncap/test_ncap_ponte.py ponte
mutante ncap/ponte.py "${WORK}/ponte_contador_congelado.py" \
    "            self.contadores[fid] = (c + 1) % (config.CONTADOR_MAX + 1)" "            self.contadores[fid] = c"
negativo_pytest "contador +1 por transmissão (mutante: congelado)" ponte_contador \
    test_contador_de_0_a_14_por_mensagem tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_contador_congelado.py"
mutante ncap/ponte.py "${WORK}/ponte_contador_15.py" \
    "            self.contadores[fid] = (c + 1) % (config.CONTADOR_MAX + 1)" "            self.contadores[fid] = (c + 1) % 16"
# (o 15 nem codifica: o DBC declara [0|14] e o cantools estrito recusa)
negativo_pytest "contador volta a 0 depois do 14 (mutante: chega a 15)" ponte_contador15 \
    "test_contador_de_0_a_14_por_mensagem test_luzes_so_sao_lidas_a_cada_periodo_de_leitura test_luzes_repetem_o_ultimo_valor_e_mudanca_aparece_na_leitura_seguinte" tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_contador_15.py"
mutante ncap/ponte.py "${WORK}/ponte_guinada.py" "    return -angular.z" "    return angular.z"
negativo_pytest "guinada ISO (mutante: sem a inversão)" ponte_guinada \
    "test_guinada_iso_positiva_para_a_esquerda test_ego_virando_a_roda_de_fora_e_mais_rapida test_estado_do_ego_vira_quadros_iso" \
    tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_guinada.py"
mutante ncap/ponte.py "${WORK}/ponte_lateral.py" \
    "    return produto(aceleracao, frente), -produto(aceleracao, direita)" \
    "    return produto(aceleracao, frente), produto(aceleracao, direita)"
negativo_pytest "aceleração lateral ISO (mutante: sem a inversão)" ponte_lateral \
    "test_aceleracoes_iso_lateral_positiva_para_a_esquerda test_estado_do_ego_vira_quadros_iso" \
    tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_lateral.py"
mutante ncap/ponte.py "${WORK}/ponte_rodas_graus.py" \
    "    meia = math.radians(guinada_graus_s) * bitola_m / 2.0" "    meia = guinada_graus_s * bitola_m / 2.0"
negativo_pytest "rodas com ω em rad/s (mutante: °/s direto)" ponte_rodas_graus \
    "test_rodas_com_guinada_em_rad_s test_ego_virando_a_roda_de_fora_e_mais_rapida" \
    tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_rodas_graus.py"
mutante ncap/ponte.py "${WORK}/ponte_bitola_cm.py" "    return cm / 100.0" "    return cm"
negativo_pytest "bitola em m (mutante: fica em cm)" ponte_bitola_cm \
    "test_bitola_em_metros_a_partir_de_cm test_ego_virando_a_roda_de_fora_e_mais_rapida" \
    tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_bitola_cm.py"
mutante ncap/ponte.py "${WORK}/ponte_agenda_todo_passo.py" \
    "    return j == 0 or (j * passo_us) // ciclo_us != ((j - 1) * passo_us) // ciclo_us" "    return True"
negativo_pytest "0x150 a cada 100 ms (mutante: a cada passo)" ponte_agenda \
    "test_agenda_10_e_100_ms_com_passo_de_10_ms test_agenda_72_ms_media_exata_em_1000_passos test_contador_de_0_a_14_por_mensagem test_luzes_so_sao_lidas_a_cada_periodo_de_leitura test_luzes_repetem_o_ultimo_valor_e_mudanca_aparece_na_leitura_seguinte" \
    tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_agenda_todo_passo.py"
mutante ncap/ponte.py "${WORK}/ponte_agenda_round.py" \
    "    return j == 0 or (j * passo_us) // ciclo_us != ((j - 1) * passo_us) // ciclo_us" \
    "    return j % max(1, round(ciclo_us / passo_us)) == 0"
negativo_pytest "agenda por floor(k·passo/ciclo) (mutante: n = round(ciclo/passo))" ponte_agenda_round \
    test_agenda_72_ms_media_exata_em_1000_passos tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_agenda_round.py"
mutante ncap/ponte.py "${WORK}/ponte_sem_saturar.py" \
    "                v, saturou = saturar(estado[s.name], s.minimum, s.maximum)" \
    "                v, saturou = estado[s.name], False"
negativo_pytest "saturação na faixa do DBC (mutante: sem saturar)" ponte_saturar \
    test_fora_da_faixa_satura_e_conta tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_sem_saturar.py"

echo; echo "== 3. ncap/run.py: ordem do laço (envio -> tick -> leitura), laço medido, --sem-ponte"
esperar "run.executar/main com a ponte (e os testes da Etapa 1)" pytest_com tests/ncap/test_ncap_run.py run
mutante ncap/run.py "${WORK}/run_envio_depois.py" \
    "            if ponte:
                ponte.enviar()         # logo depois do prazo: o jitter fica só no despertar
            if radar:
                radar.enviar()
            t0 = relogio()
            frame = world.tick()
" "            if radar:
                radar.enviar()
            t0 = relogio()
            frame = world.tick()
            if ponte:
                ponte.enviar()
"
negativo_pytest "envio ANTES do tick (mutante: envia depois)" run_envio_depois \
    "test_ponte_envia_antes_do_tick_o_estado_do_tick_anterior test_laco_acima_do_passo_conta_o_trabalho_da_ponte" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_envio_depois.py"
mutante ncap/run.py "${WORK}/run_laco_e_tick.py" \
    '        "laco_acima_do_passo": sum(1 for t in lacos[aq:] if t > op.passo),' \
    '        "laco_acima_do_passo": sum(1 for t in tempos[aq:] if t > op.passo),'
negativo_pytest "'> passo' do laço inteiro (mutante: só o tick)" run_laco_tick \
    test_laco_acima_do_passo_conta_o_trabalho_da_ponte \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_laco_e_tick.py"
mutante ncap/run.py "${WORK}/run_sem_ponte_padrao.py" \
    '        r = executar(client, op, bus=barramentos.get("veiculo"), bus_radar=barramentos.get("radar"))' \
    '        r = executar(client, op, bus_radar=barramentos.get("radar"))'
negativo_pytest "ponte ligada por padrão no vcan0 (mutante: main sem o barramento)" run_sem_ponte \
    test_main_publica_no_vcan0_por_padrao tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_ponte_padrao.py"
# revisão da Etapa 2: colisão reprova, reta suficiente, limite de velocidade no "andando"
mutante ncap/run.py "${WORK}/run_ignora_colisao.py" \
    '        sensor.listen(lambda e: colisoes.append((e.frame, e.other_actor.id, e.other_actor.type_id)))' \
    '        sensor.listen(lambda e: None)'
negativo_pytest "colisão reprova a execução (mutante: ignora a colisão)" run_ignora_colisao \
    "test_colisao_reprova_a_execucao test_main_colisao_sai_com_6_e_grava_o_json" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_ignora_colisao.py"
mutante ncap/run.py "${WORK}/run_sem_reta.py" \
    '    if desvio > config.RETA_DESVIO_MAX_GRAUS:' '    if False:'
negativo_pytest "reta suficiente para o andando inteiro (mutante: não confere)" run_sem_reta \
    "test_reta_insuficiente_recusa_antes_de_criar_o_ego test_reta_insuficiente_vale_tambem_com_spawn_explicito test_main_reta_insuficiente_sai_com_5" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_reta.py"
mutante ncap/run.py "${WORK}/run_sem_limite.py" \
    '            if pi is not None:         # piloto PI' '            if False:         # piloto PI'
negativo_pytest "limite de velocidade no andando (mutante: acelerador constante)" run_sem_limite \
    test_andando_limita_a_velocidade tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_limite.py"
mutante ncap/medir_desempenho.py "${WORK}/medir_ignora_colisao.py" \
    '    return run.COLISAO if rel.get("colisoes") else run.OK' '    return run.OK'
negativo_pytest "medir_desempenho: colisão reprova (mutante: código 0 com colisão)" medir_ignora_colisao \
    test_colisao_aparece_no_resumo_e_reprova tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_ignora_colisao.py"
esperar "piloto PI (limite de velocidade do andando; Etapa 3)" pytest_com tests/ncap/test_ncap_piloto.py piloto
chk_help() { "${PY}" -m ncap.run --help > "${EVID}/run_help.txt" 2>&1 && grep -q -- "--sem-ponte" "${EVID}/run_help.txt" \
    && grep -q -- "--bus {vcan,valuecan}" "${EVID}/run_help.txt"; }
esperar "--help lista --sem-ponte e --bus" chk_help

echo; echo "== 4. ncap/periodos.py: candump -ta separado por ID, períodos e contadores (tolerância D3)"
esperar "periodos (captura boa, quadro perdido, jitter de 2 ms, contador congelado, poucos quadros)" \
    pytest_com tests/ncap/test_ncap_periodos.py periodos
mutante ncap/periodos.py "${WORK}/periodos_sem_contador.py" \
    '        "contador": r["saltos_contador"] == 0,' '        "contador": True,'
negativo_pytest "contador sem salto (mutante: não confere)" periodos_contador \
    "test_quadro_perdido_reprova test_contador_congelado_reprova test_cli_codigos_de_saida" \
    tests/ncap/test_ncap_periodos.py PERIODOS_PATH="${WORK}/periodos_sem_contador.py"
mutante ncap/periodos.py "${WORK}/periodos_como_td.py" \
    "        quadros.setdefault(int(ident, 16), []).append(" "        quadros.setdefault(0x110, []).append("
negativo_pytest "separa por ID (mutante: intervalo até o quadro anterior de qualquer ID, como o -td)" \
    periodos_td "test_captura_boa_passa test_separa_por_id_e_nao_pelo_quadro_anterior test_quadro_perdido_reprova test_jitter_de_2_ms_reprova test_contador_congelado_reprova test_periodo_medio_fora_reprova test_atraso_isolado_de_um_passo_passa_e_dois_ciclos_reprova test_poucos_quadros_reprova test_cli_codigos_de_saida" \
    tests/ncap/test_ncap_periodos.py PERIODOS_PATH="${WORK}/periodos_como_td.py"
mutante ncap/periodos.py "${WORK}/periodos_max_3.py" \
    '        "maximo": r["max_ms"] < ciclo * tol["max_em_ciclos"],' '        "maximo": True,'
negativo_pytest "máximo < 2 ciclos (mutante: não confere)" periodos_max \
    "test_atraso_isolado_de_um_passo_passa_e_dois_ciclos_reprova test_quadro_perdido_reprova" \
    tests/ncap/test_ncap_periodos.py PERIODOS_PATH="${WORK}/periodos_max_3.py"

echo; echo "== 5. critério do laço (D1): p99, > passo, máximo, overruns e atraso no tempo real"
esperar "estatisticas.avaliar_laco" pytest_com tests/ncap/test_ncap_estatisticas.py estatisticas
esperar "medir_desempenho: tabela do laço, custo da ponte, critério por execução" pytest_com tests/ncap/test_ncap_medir.py medir
mutante ncap/estatisticas.py "${WORK}/estat_so_p99.py" \
    '    return {"itens": itens, "ok": all(i["ok"] for i in itens.values())}' \
    '    return {"itens": itens, "ok": itens["p99"]["ok"]}'
negativo_pytest "o critério olha também os picos (mutante: só o p99)" estat_so_p99 \
    "test_criterio_do_laco_reprova_cada_item" \
    tests/ncap/test_ncap_estatisticas.py ESTAT_PATH="${WORK}/estat_so_p99.py"
mutante ncap/medir_desempenho.py "${WORK}/medir_so_p99.py" \
    '    return {"execucoes": por_execucao, "ok": all(a["ok"] for a in por_execucao.values())}' \
    '    return {"execucoes": por_execucao, "ok": all(a["itens"]["p99"]["ok"] for a in por_execucao.values())}'
negativo_pytest "o medir_desempenho reprova o laço pelos picos (mutante: só o p99)" medir_so_p99 \
    "test_laco_com_pico_acima_de_2_passos_nao_cabe test_laco_reprova_mesmo_com_p99_baixo_se_os_picos_passam_do_passo test_laco_overruns_no_tempo_real_reprovam test_laco_que_nao_cabe_tem_prioridade_no_codigo_de_saida" \
    tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_so_p99.py"
mutante ncap/config.py "${WORK}/config_sem_proposta_laco.py" \
    "# PROPOSTA (plano da Etapa 2, D1): p99 < 7 ms" "# (plano da Etapa 2, D1): p99 < 7 ms"
negativo_pytest "CRITERIO_LACO marcado como PROPOSTA (mutante: sem a marca)" config_laco \
    test_escolhas_nossas_estao_marcadas_como_proposta \
    tests/ncap/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta_laco.py"

echo; echo "== 6. up_ncap.sh sobe o servidor já no Town04 (Engine.ini no HOME do servidor; sandbox com stubs)"
STUBS="${WORK}/bin"; mkdir -p "${STUBS}"
cat > "${STUBS}/sudo" <<'STUB'
#!/bin/bash
echo "sudo $*" >> "${STUB_LOG}"
exit 0
STUB
cat > "${STUBS}/ip" <<'STUB'
#!/bin/bash
case "$1 $2" in
    "link show") dev="${@: -1}"
        for item in ${FAKE_LINKS:-}; do
            [[ "${item}" == "${dev}" ]] && { echo "9: ${dev}: <NOARP,UP,LOWER_UP> mtu 72 state UNKNOWN"; exit 0; }
        done
        echo "Device \"${dev}\" does not exist." >&2; exit 1 ;;
    "netns list") exit 0 ;;
esac
exit 0
STUB
cat > "${STUBS}/pgrep" <<'STUB'
#!/bin/bash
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
d=$(LC_ALL=C awk -v d="${1:-0}" -v k="${SLEEP_SCALE:-0.02}" 'BEGIN { printf "%.3f", d * k }')
exec /usr/bin/sleep "${d}"
STUB
chmod +x "${STUBS}"/*
# Servidor falso que imita o build Shipping: ignora o mapa da linha de comando e
# carrega o GameDefaultMap do Engine.ini do SEU HOME (sem ele: Town10HD_Opt).
cat > "${WORK}/CarlaUE4_falso.sh" <<'SRV'
#!/bin/bash
d="$(dirname "$0")"
echo "$*" > "${d}/iniciado.txt"
echo "${HOME}" > "${d}/home_servidor.txt"
ini="${HOME}/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor/Engine.ini"
mapa=""
[[ -z "${FAKE_IGNORA_INI:-}" ]] && mapa=$(sed -n 's|^GameDefaultMap=/Game/Carla/Maps/\([^.]*\)\..*|\1|p' "${ini}" 2>/dev/null)
echo "${mapa:-Town10HD_Opt}" > "${d}/mapa.txt"
porta=""; for a in "$@"; do [[ "${a}" == -carla-rpc-port=* ]] && porta=${a#*=}; done
exec python3 -c 'import socket, sys, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8); time.sleep(30)' "${porta}" "$(readlink -f "$0")"
SRV
chmod +x "${WORK}/CarlaUE4_falso.sh"
# conferência falsa: o mapa que o servidor falso "carregou"; registra o HOME que recebeu
cat > "${WORK}/mapa_servidor_falso.py" <<'PYEOF'
import os
d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "carla_falso")
open(os.path.join(d, "home_conferencia.txt"), "w").write(os.environ.get("HOME", ""))
print(open(os.path.join(d, "mapa.txt")).read().strip())
PYEOF
porta_livre() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
export STUBS_DIR="${STUBS}"
roda_ncap() {   # roda_ncap SCRIPT TAG [VAR=valor ...]
    local src=$1 tag=$2; shift 2
    local sb="${WORK}/ncap_${tag}"
    sb_seguro "${sb}" || { echo "[aviso] sandbox inválido: ${sb}"; return 1; }
    rm -rf "${sb}"; mkdir -p "${sb}/ncap" "${sb}/carla_falso"
    cp ncap/lib_ambiente.sh "${sb}/ncap/lib_ambiente.sh"; cp "${src}" "${sb}/ncap/up_ncap.sh"
    cp "${WORK}/CarlaUE4_falso.sh" "${sb}/carla_falso/CarlaUE4.sh"
    cp "${WORK}/mapa_servidor_falso.py" "${sb}/ncap/mapa_servidor.py"
    : > "${sb}/sudo.log"; : > "${sb}/proc_table.txt"
    ( cd "${sb}" && env PATH="${STUBS}:${PATH}" STUB_LOG="${sb}/sudo.log" PROC_TABLE="${PROC_TABLE:-${sb}/proc_table.txt}" \
        CARLA_FOLDER_NAME=carla_falso CARLA_PORT="${CARLA_PORT_TESTE}" UP_NCAP_TIMEOUT=5 "$@" \
        timeout 60 bash -c '
            for c in sudo ip pgrep sleep; do
                [[ "$(command -v "${c}")" == "${STUBS_DIR}/${c}" ]] || { echo "stub ausente: ${c}"; exit 99; }
            done
            exec bash ncap/up_ncap.sh' < /dev/null > "${sb}/saida.txt" 2>&1 )
    echo $? > "${sb}/rc"
    cp "${sb}/saida.txt" "${EVID}/${tag}_terminal.txt"; echo "rc=$(cat "${sb}/rc")" >> "${EVID}/${tag}_terminal.txt"
    [[ -f "${sb}/carla_falso/iniciado.txt" ]] && cp "${sb}/carla_falso/iniciado.txt" "${EVID}/${tag}_argumentos.txt"
    limpar_processos
    return 0
}
sb_ncap() { echo "${WORK}/ncap_$1"; }
rc_de() { cat "$(sb_ncap "$1")/rc"; }
CARLA_PORT_TESTE=$(porta_livre)
# chk_mapa TAG MAPA: Engine.ini gerado com o MAPA no HOME só do servidor; o servidor
# (falso, como o Shipping) subiu nele; a conferência rodou com o HOME de verdade
chk_mapa() {
    local sb; sb=$(sb_ncap "$1")
    local ini="${sb}/.carla_home/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor/Engine.ini"
    [[ "$(rc_de "$1")" -eq 0 ]] \
        && grep -qx "GameDefaultMap=/Game/Carla/Maps/$2.$2" "${ini}" \
        && grep -qx "ServerDefaultMap=/Game/Carla/Maps/$2.$2" "${ini}" \
        && [[ "$(cat "${sb}/carla_falso/home_servidor.txt")" == "${sb}/.carla_home" ]] \
        && [[ "$(cat "${sb}/carla_falso/home_conferencia.txt")" == "${HOME}" ]] \
        && [[ "$(cat "${sb}/carla_falso/iniciado.txt")" == "-RenderOffScreen -quality-level=Low -nosound -carla-rpc-port=${CARLA_PORT_TESTE}" ]] \
        && grep -q "Subindo o servidor do CARLA ($2," "${sb}/saida.txt" \
        && grep -q "Mapa conferido: $2." "${sb}/saida.txt"
}
roda_ncap ncap/up_ncap.sh up_town04 "FAKE_LINKS=vcan0 vcan2"
esperar "up_ncap sobe no Town04: Engine.ini no HOME só do servidor, mapa conferido" chk_mapa up_town04 Town04
cp "$(sb_ncap up_town04)/.carla_home/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor/Engine.ini" "${EVID}/up_town04_Engine.ini" 2>/dev/null
roda_ncap ncap/up_ncap.sh up_town05 "FAKE_LINKS=vcan0 vcan2" UP_NCAP_MAPA=Town05
esperar "UP_NCAP_MAPA=Town05: Engine.ini com o Town05" chk_mapa up_town05 Town05
mutante ncap/up_ncap.sh "${WORK}/up_sem_home.sh" \
    '( cd "${REPO}" && HOME="${UP_NCAP_HOME}" exec' '( cd "${REPO}" && exec'
roda_ncap "${WORK}/up_sem_home.sh" up_mut_sem_home "FAKE_LINKS=vcan0 vcan2"
negativo "o servidor recebe o HOME com o Engine.ini (mutante: sem o HOME)" chk_mapa up_mut_sem_home Town04
# servidor que sobe no mapa errado (FAKE_IGNORA_INI: o Engine.ini não pegou): o up_ncap recusa
chk_mapa_errado() { local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 1 ]] && grep -q "ERRO: o servidor subiu no mapa 'Town10HD_Opt', e não no Town04" "${sb}/saida.txt"; }
roda_ncap ncap/up_ncap.sh up_mapa_errado "FAKE_LINKS=vcan0 vcan2" FAKE_IGNORA_INI=1
esperar "servidor no mapa errado: up_ncap sai com erro (rc=$(rc_de up_mapa_errado))" chk_mapa_errado up_mapa_errado
mutante ncap/up_ncap.sh "${WORK}/up_sem_conferencia_mapa.sh" \
    'if [[ -n "${SERVIDOR_PID}" ]]; then
    mapa=' 'if false; then
    mapa='
roda_ncap "${WORK}/up_sem_conferencia_mapa.sh" up_mut_sem_conferencia "FAKE_LINKS=vcan0 vcan2" FAKE_IGNORA_INI=1
negativo "up_ncap confere o mapa depois de subir (mutante: sem a conferência)" chk_mapa_errado up_mut_sem_conferencia
# sem o n4s_env ativo: para antes de qualquer sudo e de subir o servidor
chk_sem_conda() { local sb; sb=$(sb_ncap "$1")
    [[ "$(rc_de "$1")" -eq 1 ]] && grep -q "ERRO: o ambiente conda 'n4s_env' não está ativo" "${sb}/saida.txt" \
        && [[ ! -s "${sb}/sudo.log" ]] && [[ ! -f "${sb}/carla_falso/iniciado.txt" ]]; }
roda_ncap ncap/up_ncap.sh up_sem_conda CONDA_DEFAULT_ENV=base
esperar "sem o n4s_env ativo: ERRO antes do sudo e do servidor" chk_sem_conda up_sem_conda
# servidor já no ar: reaproveitado, com o aviso do mapa não conferido
python3 -c 'import socket, sys, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8); time.sleep(20)' "${CARLA_PORT_TESTE}" "${WORK}/ouvinte" &
OUVINTE=$!
for _ in $(seq 40); do timeout 1 bash -c "</dev/tcp/127.0.0.1/${CARLA_PORT_TESTE}" 2>/dev/null && break; /usr/bin/sleep 0.05; done
echo "${OUVINTE} /proj/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen" > "${WORK}/tabela_carla.txt"
roda_ncap ncap/up_ncap.sh up_ja_no_ar "FAKE_LINKS=vcan0 vcan2" PROC_TABLE="${WORK}/tabela_carla.txt"
kill "${OUVINTE}" 2>/dev/null; wait "${OUVINTE}" 2>/dev/null
chk_ja() { local sb; sb=$(sb_ncap up_ja_no_ar)
    [[ "$(rc_de up_ja_no_ar)" -eq 0 ]] && grep -q "reaproveitado" "${sb}/saida.txt" \
        && grep -q "AVISO: o mapa do servidor reaproveitado não foi conferido" "${sb}/saida.txt" \
        && [[ ! -f "${sb}/carla_falso/iniciado.txt" ]]; }
esperar "servidor já no ar: reaproveitado, com o AVISO do mapa" chk_ja
esperar "bash -n ncap/up_ncap.sh" bash -n ncap/up_ncap.sh

echo; echo "== 7. com o servidor do CARLA (localhost:2000) e o vcan0"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings()
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1])' 2>/dev/null
}
# feat/gravacao-replay: um servidor COM janela (UP_NCAP_JANELA=1) não vale para validar
# (o tick passa a medir a renderização): a seção do CARLA falha com a instrução e não roda.
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: a seção do CARLA não rodou (não vale como validação)"
elif servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): as validações exigem o servidor sem janela; a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1; then
    pgrep -af CarlaUE4-Linux-Shipping | grep -v pgrep > "${EVID}/servidor.txt"
    echo "servidor: $(cat "${EVID}/servidor.txt")"
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    # D4: mapa registrado ANTES do 1º run.py desta validação. Num servidor subido pelo
    # up_ncap (marca logs/up_ncap_servidor.pid = PID do CarlaUE4.sh), tem que ser o Town04.
    MAPA_ANTES="${ANTES##* }"
    echo "mapa antes do 1º run.py: ${MAPA_ANTES:-?}" | tee "${EVID}/mapa_antes.txt"
    do_up_ncap() {
        local pid; pid=$(cat logs/up_ncap_servidor.pid 2>/dev/null) || return 1
        [[ -n "${pid}" ]] && ps -p "${pid}" -o args= 2>/dev/null | grep -q "CarlaUE4.sh"
    }
    if do_up_ncap; then
        echo "servidor subido pelo up_ncap (PID $(cat logs/up_ncap_servidor.pid))" | tee -a "${EVID}/mapa_antes.txt"
        esperar "servidor do up_ncap já no Town04 antes do 1º run.py (D4; mapa: ${MAPA_ANTES:-?})" \
            test "${MAPA_ANTES}" = "Town04"
    else
        echo "servidor não foi subido pelo up_ncap: mapa só registrado" | tee -a "${EVID}/mapa_antes.txt"
    fi
    pytest_carla() { "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ -v > "${EVID}/pytest_carla.txt" 2>&1; }
    esperar "pytest -m carla (velocidade = get_velocity até 1 LSB, quadros por passo, sinais ISO, Etapa 1)" pytest_carla
    tail -1 "${EVID}/pytest_carla.txt"

    # tempo real com um único candump -ta (D3: a tolerância vale só aqui)
    PASSOS_RT=3020
    TOTAL=$(( PASSOS_RT * 6 + (PASSOS_RT + 9) / 10 ))
    stdbuf -oL candump -ta -n "${TOTAL}" vcan0 > "${EVID}/candump_realtime.txt" 2>&1 &
    CANDUMP_PID=$!
    /usr/bin/sleep 0.5
    timeout 300 "${PY}" -m ncap.run --cenario andando --realtime --passos "${PASSOS_RT}" \
        --json "${EVID}/run_realtime.json" > "${EVID}/run_realtime.txt" 2>&1
    RC_RT=$?
    for _ in $(seq 40); do kill -0 "${CANDUMP_PID}" 2>/dev/null || break; /usr/bin/sleep 0.1; done
    kill "${CANDUMP_PID}" 2>/dev/null; wait "${CANDUMP_PID}" 2>/dev/null; CANDUMP_PID=""
    cat "${EVID}/run_realtime.txt" | tail -2
    esperar "ncap.run --realtime --passos ${PASSOS_RT} (rc=${RC_RT})" test "${RC_RT}" -eq 0
    "${PY}" -m ncap.periodos "${EVID}/candump_realtime.txt" --passos "${PASSOS_RT}" \
        --json "${EVID}/periodos_realtime.json" > "${EVID}/periodos_realtime.txt" 2>&1
    RC_P=$?
    cat "${EVID}/periodos_realtime.txt"
    esperar "períodos e contadores no candump -ta dentro da tolerância (rc=${RC_P})" test "${RC_P}" -eq 0
    # negativo com dados reais: a mesma captura sem um quadro do 0x120 tem que reprovar
    awk 'BEGIN{n=0} / 120 +\[8\]/{n++; if (n==1500) next} {print}' "${EVID}/candump_realtime.txt" > "${WORK}/captura_sem_1.txt"
    periodos_sem_1() {
        "${PY}" -m ncap.periodos "${WORK}/captura_sem_1.txt" --passos "${PASSOS_RT}" > "${EVID}/periodos_negativo.txt" 2>&1
    }
    negativo "periodos.py na captura real sem 1 quadro do 0x120" periodos_sem_1

    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta ao modo assíncrono (get_settings: ${DEPOIS})" \
        test "${DEPOIS%% *}" = "False" -a "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000) ou vcan0 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000) ou vcan0 indisponível: testes 'carla' não rodaram"
fi

echo; echo "== 8. regressão: validacao/etapa-1.sh (cópia, evidências em etapa-2/regressao-etapa-1/)"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1"
else
    REG="${EVID}/regressao-etapa-1"; mkdir -p "${REG}"
    sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" validacao/etapa-1.sh > "${WORK}/etapa-1-regressao.sh"
    if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-1-regressao.sh"; then
        bash "${WORK}/etapa-1-regressao.sh" > "${REG}/terminal.txt" 2>&1
        RC_E1=$?
        grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
        echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
        esperar "etapa-1.sh termina com código 0 (rc=${RC_E1})" test "${RC_E1}" -eq 0
    else
        falha "não consegui redirecionar as evidências da cópia do etapa-1.sh"
    fi
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
