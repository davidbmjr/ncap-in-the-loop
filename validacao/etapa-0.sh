#!/bin/bash
# =============================================================================
# validacao/etapa-0.sh — verificações da Etapa 0 que não precisam de sudo.
#
# Os scripts de subida/descida rodam numa pasta temporária (sandbox), com
# stubs no PATH:
#   sudo   registra os argumentos e só executa o python falso;
#   sleep  retorna na hora;
#   pgrep  aplica o padrão a uma tabela de processos falsa (PIDs impossíveis,
#          acima do pid_max), sem linha do CarlaUE4: nunca acha um processo real.
# Nada de verdade sobe, desce ou morre: nem o servidor do CARLA, nem o vcan.
#
# Cada verificação positiva tem a negativa: a mesma verificação roda contra
# a versão anterior à etapa e TEM que falhar.
#
# Uso:   conda activate n4s_env && bash validacao/etapa-0.sh
# Saída: validacao/evidencias/etapa-0/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-0"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

PRESERVE="--preserve-env=PYTHONPATH,DISPLAY,XAUTHORITY,WAYLAND_DISPLAY,XDG_RUNTIME_DIR"
# PIDs acima do pid_max do Linux (4194304): nunca são processos reais.
# Por módulo: dois "sudo ..." (o sudo-rs cria dois) e o python (final 3).
PID_CONTROLES=99999913; PID_CLIENTE=99999923; PID_RECEIVER=99999933

WORK="$(mktemp -d)"
# Limpeza segura: só apaga/mata algo se WORK for o diretório criado pelo mktemp.
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
# sb_seguro DIR: DIR é um subdiretório do WORK
sb_seguro() { work_seguro && [[ -n "${1:-}" && "$1" == "${WORK}/"?* ]]; }
limpar_processos() {
    if work_seguro; then pkill -f "${WORK}/" 2>/dev/null || true
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; pkill não executado"; fi
}
limpar_tudo() {
    exec 7>&- 2>/dev/null
    limpar_processos
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; rm -rf não executado"; fi
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo.txt") 2>&1

ok()    { echo "[OK]    $*"; }
falha() { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
# esperar NOME comando...: a verificação tem que passar
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }
# negativo NOME comando...: a verificação tem que FALHAR no caso errado
# (código anterior à etapa, ou stdin que nunca fecha no caso do read -p)
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Etapa 0: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

# --- Python do n4s_env -------------------------------------------------------
PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
if [[ ! -x "${PY}" ]]; then
    echo "[FALHA] python do conda não encontrado. Rode: conda activate n4s_env (ou PYTHON=/caminho/python)"
    exit 2
fi
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"

# --- Versão de referência para os testes negativos (antes da Etapa 0) -------
BASE_REF="${BASE_REF:-$(git log --format=%H -1 --grep="Merge branch 'feat/ocultar-paineis' into develop")}"
if [[ -z "${BASE_REF}" ]]; then echo "[FALHA] commit de referência não encontrado"; exit 2; fi
echo "Referência antiga (negativos): $(git log --format='%h %s' -1 "${BASE_REF}")"
OLD="${WORK}/antigo"; mkdir -p "${OLD}"
for f in 0_install_dependencies.sh 1_up_environment.sh 2_down_environment.sh vehicle_controls_module.py; do
    git show "${BASE_REF}:${f}" > "${OLD}/${f}"
done

# versao_antes "MENSAGEM" ARQUIVO DESTINO: grava em DESTINO o ARQUIVO como era
# logo antes do commit com essa mensagem (antes de o commit existir: o HEAD).
versao_antes() {
    local ref; ref="$(git log --format=%H -1 --grep="$1")"
    ref="${ref:+${ref}^}"; ref="${ref:-HEAD}"
    git show "${ref}:$2" > "$3"
    git log --format=%h -1 "${ref}"
}

# --- Stubs --------------------------------------------------------------------
STUBS="${WORK}/bin"; mkdir -p "${STUBS}" "${WORK}/conda/bin"
FAKE_PY="${WORK}/conda/bin/python"
cat > "${FAKE_PY}" <<'EOF'
#!/bin/bash
# python falso: imita o log da câmera, uma linha por quadro. Fica vivo 3 s
# (FAKE_PY_MODO=morre: sai na hora com erro, como um módulo que cai ao subir).
echo "  [TX MPEG-TS] Frame     1  (python falso) args: $*"
echo "stderr do python falso" >&2
[[ "${FAKE_PY_MODO:-vive}" == morre ]] && exit 1
exec -a "$0 (python falso vivo)" /usr/bin/sleep 3
EOF
cat > "${STUBS}/sudo" <<'EOF'
#!/bin/bash
echo "sudo $*" >> "${STUB_LOG}"
args=("$@")
while [[ ${#args[@]} -gt 0 && "${args[0]}" == -* ]]; do args=("${args[@]:1}"); done
if [[ ${#args[@]} -gt 0 && "${args[0]}" == "${FAKE_PY}" ]]; then exec "${args[@]}"; fi
exit 0
EOF
cat > "${STUBS}/sleep" <<'EOF'
#!/bin/bash
# com SLEEP_LOG definido, registra a duração pedida; dorme duração × SLEEP_SCALE
# (padrão 0: não dorme)
[[ -n "${SLEEP_LOG:-}" ]] && echo "$*" >> "${SLEEP_LOG}"
d=$(LC_ALL=C awk -v d="${1:-0}" -v k="${SLEEP_SCALE:-0}" 'BEGIN { printf "%.3f", d * k }')
[[ "${d}" != "0.000" ]] && exec /usr/bin/sleep "${d}"
exit 0
EOF
# Tabela de processos falsa, como o "pgrep -af" mostrou com o ambiente no ar
PROC_TABLE="${WORK}/proc_table.txt"
PYB=/home/usuario/miniconda3/envs/n4s_env/bin/python
cat > "${PROC_TABLE}" <<EOF
99999911 sudo ${PRESERVE} ${PYB} -u /proj/vehicle_controls_module.py --dbc data/carla.dbc --vcan vcan0
99999912 sudo ${PRESERVE} ${PYB} -u /proj/vehicle_controls_module.py --dbc data/carla.dbc --vcan vcan0
${PID_CONTROLES} ${PYB} -u /proj/vehicle_controls_module.py --dbc data/carla.dbc --vcan vcan0
99999921 sudo ${PRESERVE} ${PYB} -u /proj/CARLA_client_module.py --vcan vcan0 --map Town04
99999922 sudo ${PRESERVE} ${PYB} -u /proj/CARLA_client_module.py --vcan vcan0 --map Town04
${PID_CLIENTE} ${PYB} -u /proj/CARLA_client_module.py --vcan vcan0 --map Town04
99999931 sudo ${PRESERVE} ip netns exec receiver ${PYB} avtp_network/receiver.py -i veth-r -o logs/
99999932 sudo ${PRESERVE} ip netns exec receiver ${PYB} avtp_network/receiver.py -i veth-r -o logs/
${PID_RECEIVER} ${PYB} avtp_network/receiver.py -i veth-r -o logs/
EOF
cat > "${STUBS}/pgrep" <<'EOF'
#!/bin/bash
# pgrep falso: [-d DELIM] [-f] PADRÃO, aplicado (ERE) às linhas de comando da PROC_TABLE
delim=$'\n'; pat=""
while [[ $# -gt 0 ]]; do
    case "$1" in -d) delim=$2; shift 2 ;; -f|-a) shift ;; *) pat=$1; shift ;; esac
done
out=()
while read -r pid cmd; do [[ ${cmd} =~ ${pat} ]] && out+=("${pid}"); done < "${PROC_TABLE}"
[[ ${#out[@]} -eq 0 ]] && exit 1
(IFS="${delim}"; echo "${out[*]}")
EOF
chmod +x "${FAKE_PY}" "${STUBS}"/*

# Servidor do CARLA falso: escreve no stdout e no stderr e fica vivo 30 s.
# O exec -a põe o caminho do sandbox na linha de comando (limpar_processos o acha).
cat > "${WORK}/CarlaUE4_falso.sh" <<'EOF'
#!/bin/bash
echo "servidor falso: stdout"
echo "servidor falso: stderr" >&2
exec -a "$(readlink -f "$0") (servidor falso)" /usr/bin/sleep 30
EOF
chmod +x "${WORK}/CarlaUE4_falso.sh"

# run_up ARQUIVO TAG [VAR=valor ...] — roda uma cópia do 1_up no sandbox.
# UP_PIPE=1: a saída passa por um pipe ("1_up | cat"), como num "| tee".
run_up() {
    local src=$1 tag=$2; shift 2
    local sb="${WORK}/up_${tag}"
    sb_seguro "${sb}" || { echo "[aviso] sandbox inválido: ${sb}"; return 1; }
    rm -rf "${sb}"; mkdir -p "${sb}/avtp_network"
    cp "${src}" "${sb}/1_up_environment.sh"; : > "${sb}/avtp_network/setup.sh"; : > "${sb}/sudo.log"
    mkdir -p "${sb}/carla_falso"; cp "${WORK}/CarlaUE4_falso.sh" "${sb}/carla_falso/CarlaUE4.sh"
    local cmd="bash 1_up_environment.sh"
    [[ "${UP_PIPE:-0}" == 1 ]] && cmd="bash 1_up_environment.sh | cat"
    ( cd "${sb}" && env -u CONDA_PREFIX -u CONDA_DEFAULT_ENV -u AVTP_CAPTURE \
        PATH="${STUBS}:${PATH}" STUB_LOG="${sb}/sudo.log" FAKE_PY="${FAKE_PY}" \
        CARLA_FOLDER_NAME=nao_existe VK_ICD_FILENAMES=stub SLEEP_SCALE="${UP_SLEEP_SCALE:-0.1}" "$@" \
        timeout "${UP_TIMEOUT:-30}" bash -c "${cmd}" < "${UP_STDIN:-/dev/null}" > "${sb}/saida.txt" 2>&1 )
    echo $? > "${sb}/rc"
    [[ -f "${sb}/logs/carla_server.log" ]] && cp "${sb}/logs/carla_server.log" "${EVID}/up_${tag}_carla_server.log"
    limpar_processos   # servidor e pythons falsos que ainda estejam vivos
    # os módulos sobem em segundo plano: espera o python falso escrever os logs
    for _ in $(seq 30); do
        [[ -s "${sb}/logs/carla_client.log" && -s "${sb}/logs/vehicle_controls.log" ]] && break
        sleep 0.1
    done
    cp "${sb}/saida.txt" "${EVID}/up_${tag}_terminal.txt"
    cp "${sb}/sudo.log" "${EVID}/up_${tag}_sudo.txt"
    echo "rc=$(cat "${sb}/rc")" >> "${EVID}/up_${tag}_terminal.txt"
}
sb_up() { echo "${WORK}/up_$1"; }

# run_down ARQUIVO TAG — roda uma cópia do 2_down no sandbox
run_down() {
    local src=$1 tag=$2 sb="${WORK}/down_$2"
    sb_seguro "${sb}" || { echo "[aviso] sandbox inválido: ${sb}"; return 1; }
    rm -rf "${sb}"; mkdir -p "${sb}/avtp_network"
    cp "${src}" "${sb}/2_down_environment.sh"; : > "${sb}/avtp_network/setup.sh"; : > "${sb}/sudo.log"; : > "${sb}/sleep.log"
    ( cd "${sb}" && env PATH="${STUBS}:${PATH}" STUB_LOG="${sb}/sudo.log" SLEEP_LOG="${sb}/sleep.log" FAKE_PY="${FAKE_PY}" PROC_TABLE="${PROC_TABLE}" \
        timeout 30 bash 2_down_environment.sh < /dev/null > "${sb}/saida.txt" 2>&1 )
    echo "rc=$?" >> "${sb}/saida.txt"
    cp "${sb}/saida.txt" "${EVID}/down_${tag}_terminal.txt"
    cp "${sb}/sudo.log" "${EVID}/down_${tag}_sudo.txt"
    cp "${sb}/sleep.log" "${EVID}/down_${tag}_sleep.txt"
}
sb_down() { echo "${WORK}/down_$1"; }

# --- Verificações (cada uma devolve 0 = passou) ---------------------------------
chk_gitignore_diff() { # ANTES DEPOIS: nada some; o que entra é só output_stream*
    local removidos adicionados
    removidos=$(LC_ALL=C comm -23 <(LC_ALL=C sort "$1") <(LC_ALL=C sort "$2"))
    adicionados=$(LC_ALL=C comm -13 <(LC_ALL=C sort "$1") <(LC_ALL=C sort "$2"))
    { echo "# deixaram de ser ignorados:"; echo "${removidos}"; echo "# passaram a ser ignorados:"; echo "${adicionados}"; } \
        > "${WORK}/gitignore_diff_$(basename "$2").txt"
    [[ -z "${removidos}" ]] && ! grep -v '^output_stream' <<< "${adicionados}" | grep -q .
}
chk_ffmpeg() {   # o bloco do "apt-get install" do 0_install inclui ffmpeg
    awk '/apt-get install/ {dentro=1} dentro {print} dentro && !/\\[[:space:]]*(#.*)?$/ {dentro=0}' "$1" \
        | sed 's/#.*//' | grep -qw ffmpeg
}
chk_sudo_e() {   # nenhuma linha com "sudo -E" fora de comentário
    local f linhas=""
    for f in "$@"; do linhas+="$(grep -Hn 'sudo -E' "${f}" | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#')"; done
    echo "${linhas}" > "${WORK}/sudo_e.txt"
    [[ -z "${linhas}" ]]
}
chk_guard() {    # sem conda: sai != 0, explica, e não chega a chamar sudo
    local sb; sb=$(sb_up "$1"); local rc; rc=$(cat "${sb}/rc")
    [[ ${rc} -ne 0 && ${rc} -ne 124 ]] && grep -q "conda activate n4s_env" "${sb}/saida.txt" && [[ ! -s "${sb}/sudo.log" ]]
}
chk_logs() {     # saída dos módulos em logs/, e não no terminal
    local sb; sb=$(sb_up "$1")
    grep -q "TX MPEG-TS" "${sb}/logs/carla_client.log" 2>/dev/null \
        && grep -q "CARLA_client_module.py" "${sb}/logs/carla_client.log" \
        && grep -q "vehicle_controls_module.py" "${sb}/logs/vehicle_controls.log" 2>/dev/null \
        && grep -q "stderr do python falso" "${sb}/logs/vehicle_controls.log" \
        && ! grep -q "TX MPEG-TS" "${sb}/saida.txt"
}
# preserve_ok LINHA SEGUIDO_DE: a LINHA tem "sudo --preserve-env=LISTA SEGUIDO_DE" e a
# LISTA contém as 5 variáveis originais (variáveis a mais são aceitas).
PRESERVE_VARS=(PYTHONPATH DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_RUNTIME_DIR)
preserve_ok() {
    local lista v
    lista=$(grep -oE -- "sudo --preserve-env=[^ ]+ $2" <<< "$1" | head -1)
    lista=${lista#sudo --preserve-env=}; lista=${lista%% *}
    [[ -n "${lista}" ]] || return 1
    for v in "${PRESERVE_VARS[@]}"; do [[ ",${lista}," == *",${v},"* ]] || return 1; done
}
chk_preserve() { # os dois módulos e a instrução do receiver usam --preserve-env com as 5 variáveis
    local sb; sb=$(sb_up "$1")
    preserve_ok "$(grep "CARLA_client_module.py" "${sb}/sudo.log")" "" \
        && preserve_ok "$(grep "vehicle_controls_module.py" "${sb}/sudo.log")" "" \
        && preserve_ok "$(grep "receiver.py" "${sb}/saida.txt")" "ip netns exec receiver" \
        && grep "receiver.py" "${sb}/saida.txt" | grep -qE -- "-o logs/\"?$"
}
chk_pipe() {     # com pipe, a subida termina; a saída do servidor vai para logs/carla_server.log
    local sb; sb=$(sb_up "$1"); local rc; rc=$(cat "${sb}/rc")
    [[ ${rc} -ne 124 ]] \
        && grep -q "servidor falso: stdout" "${sb}/logs/carla_server.log" 2>/dev/null \
        && grep -q "servidor falso: stderr" "${sb}/logs/carla_server.log" \
        && ! grep -q "servidor falso" "${sb}/saida.txt"
}
chk_modulo_morto() { # um módulo que cai logo depois de subir faz o 1_up falhar, com o log
    local sb; sb=$(sb_up "$1"); local rc; rc=$(cat "${sb}/rc")
    [[ ${rc} -ne 0 && ${rc} -ne 124 ]] \
        && grep -q "ERRO: CARLA_client_module encerrou; veja logs/carla_client.log" "${sb}/saida.txt" \
        && grep -q "stderr do python falso" "${sb}/saida.txt" \
        && ! grep -q "Environment is completely up!" "${sb}/saida.txt"
}
chk_read() {     # o read -p não trava com stdin fechado: termina e chega ao fim
    local sb; sb=$(sb_up "$1"); local rc; rc=$(cat "${sb}/rc")
    [[ ${rc} -ne 124 ]] && grep -q "Environment is completely up!" "${sb}/saida.txt"
}
chk_capture_off() { grep -Eq 'avtp_network/setup\.sh$' "$(sb_up "$1")/sudo.log" && ! grep -q 'setup\.sh --capture' "$(sb_up "$1")/sudo.log"; }
chk_capture_on()  { grep -Eq 'avtp_network/setup\.sh --capture$' "$(sb_up "$1")/sudo.log"; }
chk_veth_up() {  # apaga o veth-s que sobrou ANTES do setup.sh
    local log; log="$(sb_up "$1")/sudo.log"
    local a b; a=$(grep -n 'ip link delete veth-s' "${log}" | head -1 | cut -d: -f1)
    b=$(grep -n 'avtp_network/setup\.sh' "${log}" | head -1 | cut -d: -f1)
    [[ -n "${a}" && -n "${b}" && ${a} -lt ${b} ]]
}
chk_down_veth() { # apaga o veth-s DEPOIS do teardown
    local log; log="$(sb_down "$1")/sudo.log"
    local a b; a=$(grep -n 'setup\.sh --teardown' "${log}" | head -1 | cut -d: -f1)
    b=$(grep -n 'ip link delete veth-s' "${log}" | tail -1 | cut -d: -f1)
    [[ -n "${a}" && -n "${b}" && ${b} -gt ${a} ]]
}
chk_down_sudo_kill() { # os 3 processos Python são mortos via sudo, e a espera usa sudo kill -0
    local log; log="$(sb_down "$1")/sudo.log"
    local pid
    for pid in ${PID_CONTROLES} ${PID_CLIENTE} ${PID_RECEIVER}; do
        grep -qE "^sudo kill( [0-9]+)* ${pid}( |\$)" "${log}" || return 1
    done
    grep -qE "^sudo kill -0( [0-9]+)* ${PID_CLIENTE}( |\$)" "${log}"
}
chk_down_pgrep_python() { # o kill vai só para o python de cada módulo, nunca para os sudo
    local log; log="$(sb_down "$1")/sudo.log"
    grep -E '^sudo kill' "${log}" > "${EVID}/down_$1_kills.txt"
    grep -qx "sudo kill ${PID_CONTROLES}" "${log}" && grep -qx "sudo kill ${PID_CLIENTE}" "${log}" \
        && grep -qx "sudo kill ${PID_RECEIVER}" "${log}" \
        && ! grep -E '^sudo kill' "${log}" | grep -qE '999999[123][12]'
}
# Espera de 10 s de verdade antes do kill -9 do cliente. O stub do kill -0 diz
# sempre "vivo", então a descida espera o tempo todo: 50 esperas de 0,2 s
# = 51 'sudo kill -0' antes do 'sudo kill -9' (a última verificação dispara o -9).
# Também soma as durações pedidas ao sleep entre eles: tem que dar 10,0 s.
ESPERA_KILL0=51
ESPERA_TOTAL="10.0"
chk_down_espera() {
    local sb log n9 n0 total
    sb=$(sb_down "$1"); log="${sb}/sudo.log"
    n9=$(grep -nE "^sudo kill -9( [0-9]+)* ${PID_CLIENTE}( |\$)" "${log}" | head -1 | cut -d: -f1)
    if [[ -z "${n9}" ]]; then echo "sem 'sudo kill -9'" > "${EVID}/down_$1_espera.txt"; return 1; fi
    n0=$(head -n "${n9}" "${log}" | grep -cE "^sudo kill -0( [0-9]+)* ${PID_CLIENTE}( |\$)")
    total=$(LC_ALL=C awk '{s += $1} END {printf "%.1f", s}' "${sb}/sleep.log")
    echo "'sudo kill -0' antes do 'sudo kill -9': ${n0} (esperado ${ESPERA_KILL0}); espera total: ${total} s (esperado ${ESPERA_TOTAL})" \
        > "${EVID}/down_$1_espera.txt"
    [[ ${n0} -eq ${ESPERA_KILL0} && "${total}" == "${ESPERA_TOTAL}" ]]
}
chk_pytest_receiver() { # RECEIVER TAG: o receiver trata SIGTERM e roda o close() uma vez
    RECEIVER_PATH="$1" "${PY}" -B -m pytest -p no:cacheprovider tests/fork_ajustes/test_receiver_sigterm.py -v \
        > "${EVID}/pytest_receiver_$2.txt" 2>&1
}
chk_down_pkill_ffplay() { # depois do kill do receiver, o 2_down fecha o ffplay que sobrar
    local log a b; log="$(sb_down "$1")/sudo.log"
    a=$(grep -nE "^sudo kill( [0-9]+)* ${PID_RECEIVER}( |\$)" "${log}" | head -1 | cut -d: -f1)
    b=$(grep -nF "sudo pkill -f AVTP Live Strea" "${log}" | head -1 | cut -d: -f1)
    [[ -n "${a}" && -n "${b}" && ${b} -gt ${a} ]]
}
chk_pytest_kctrl() { # KEYBOARD_CONTROL TAG: o KeyboardControl não abre barramento CAN
    KCTRL_PATH="$1" "${PY}" -B -m pytest -p no:cacheprovider tests/fork_ajustes/test_keyboard_control_can.py -v \
        > "${EVID}/pytest_kctrl_$2.txt" 2>&1
}
chk_pytest_sigterm() { # CCM VCM TAG: SIGTERM repetido e limpeza protegida do cliente
    CCM_PATH="$1" VCM_PATH="$2" "${PY}" -B -m pytest -p no:cacheprovider tests/fork_ajustes/test_sigterm.py -v \
        > "${EVID}/pytest_sigterm_$3.txt" 2>&1
}
chk_pytest_vcm() { # teste do shutdown do barramento contra um vehicle_controls_module.py
    VCM_PATH="$1" "${PY}" -B -m pytest -p no:cacheprovider tests/fork_ajustes/test_vehicle_controls_shutdown.py -v \
        > "${EVID}/pytest_shutdown_$2.txt" 2>&1
}

# =============================================================================
echo; echo "== 1. pytest tests/"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
esperar "teste do shutdown do CAN passa no código novo" chk_pytest_vcm "${REPO}/vehicle_controls_module.py" novo
negativo "teste do shutdown do CAN" chk_pytest_vcm "${OLD}/vehicle_controls_module.py" antigo
MSG_SIGTERM='fix: SIGTERM múltiplo interrompia a limpeza do cliente CARLA'
REF_SIGTERM=$(versao_antes "${MSG_SIGTERM}" CARLA_client_module.py "${WORK}/ccm_antes_sigterm.py")
versao_antes "${MSG_SIGTERM}" vehicle_controls_module.py "${WORK}/vcm_antes_sigterm.py" > /dev/null
esperar "2º SIGTERM não interrompe a limpeza; finally do cliente protegido" \
    chk_pytest_sigterm "${REPO}/CARLA_client_module.py" "${REPO}/vehicle_controls_module.py" novo
negativo "SIGTERM idempotente e finally protegido (contra ${REF_SIGTERM})" \
    chk_pytest_sigterm "${WORK}/ccm_antes_sigterm.py" "${WORK}/vcm_antes_sigterm.py" antes_sigterm
MSG_FFPLAY='fix: receiver fecha o ffplay no SIGTERM'
REF_FFPLAY=$(versao_antes "${MSG_FFPLAY}" avtp_network/receiver.py "${WORK}/receiver_antes_ffplay.py")
MSG_KCTRL='fix: KeyboardControl abria um barramento CAN que nunca usava nem fechava'
REF_KCTRL=$(versao_antes "${MSG_KCTRL}" gui/keyboard_control.py "${WORK}/kctrl_antes.py")
esperar "KeyboardControl não abre um barramento CAN próprio" chk_pytest_kctrl "${REPO}/gui/keyboard_control.py" novo
negativo "KeyboardControl sem barramento próprio (contra ${REF_KCTRL})" chk_pytest_kctrl "${WORK}/kctrl_antes.py" antes_kctrl
esperar "receiver trata SIGTERM e fecha o ffplay (close) uma vez" chk_pytest_receiver "${REPO}/avtp_network/receiver.py" novo
negativo "receiver trata SIGTERM (contra ${REF_FFPLAY})" chk_pytest_receiver "${WORK}/receiver_antes_ffplay.py" antes_ffplay

echo; echo "== 1b. dependências (0_install_dependencies.sh)"
esperar "0_install instala ffmpeg (ffplay do receiver)" chk_ffmpeg 0_install_dependencies.sh
negativo "0_install instala ffmpeg" chk_ffmpeg "${OLD}/0_install_dependencies.sh"

echo; echo "== 2. sintaxe dos scripts (bash -n)"
for f in 0_install_dependencies.sh 1_up_environment.sh 2_down_environment.sh validacao/etapa-0.sh; do
    esperar "bash -n ${f}" bash -n "${f}"
done

echo; echo "== 3. grep 'sudo -E' só em comentários"
grep -n "sudo -E" ./*.sh > "${EVID}/grep_sudo_E.txt"; echo "(saída bruta: grep_sudo_E.txt)"
esperar "sem 'sudo -E' fora de comentários em *.sh" chk_sudo_e ./*.sh
negativo "sem 'sudo -E' fora de comentários" chk_sudo_e "${OLD}/1_up_environment.sh"

echo; echo "== 4. subida sem o conda ativo"
run_up 1_up_environment.sh sem_conda
run_up 1_up_environment.sh conda_base CONDA_DEFAULT_ENV=base CONDA_PREFIX="${WORK}/conda"
esperar "sem conda: para com mensagem e sem chamar sudo" chk_guard sem_conda
esperar "conda 'base' ativo: para com mensagem e sem chamar sudo" chk_guard conda_base
run_up "${OLD}/1_up_environment.sh" antigo_sem_conda
negativo "proteção do conda" chk_guard antigo_sem_conda

echo; echo "== 5/8/9. subida com conda (python falso)"
run_up 1_up_environment.sh com_conda CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda"
run_up 1_up_environment.sh captura CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda" AVTP_CAPTURE=1
run_up "${OLD}/1_up_environment.sh" antigo_com_conda CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda"
cp "$(sb_up com_conda)/logs/carla_client.log" "${EVID}/up_com_conda_carla_client.log" 2>/dev/null
cp "$(sb_up com_conda)/logs/vehicle_controls.log" "${EVID}/up_com_conda_vehicle_controls.log" 2>/dev/null
esperar "logs dos módulos em logs/ e terminal sem [TX MPEG-TS]" chk_logs com_conda
negativo "logs em logs/" chk_logs antigo_com_conda
esperar "módulos e receiver com sudo ${PRESERVE}; receiver grava em logs/" chk_preserve com_conda
negativo "sudo --preserve-env" chk_preserve antigo_com_conda
# a lista pode ter variáveis a mais, mas não pode perder nenhuma das 5 originais
sed 's/^SUDO_ENV="--preserve-env=PYTHONPATH,DISPLAY,XAUTHORITY,/SUDO_ENV="--preserve-env=PYTHONPATH,DISPLAY,/' \
    1_up_environment.sh > "${WORK}/1_up_sem_xauthority.sh"
if grep -q XAUTHORITY "${WORK}/1_up_sem_xauthority.sh"; then
    falha "mutação inválida: o 1_up sem XAUTHORITY ainda tem XAUTHORITY"
else
    run_up "${WORK}/1_up_sem_xauthority.sh" sem_xauthority CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda"
    negativo "--preserve-env com as 5 variáveis (mutante: sem XAUTHORITY)" chk_preserve sem_xauthority
fi
esperar "veth-s antigo apagado antes do setup.sh" chk_veth_up com_conda
negativo "veth-s apagado antes do setup.sh" chk_veth_up antigo_com_conda
esperar "captura AVTP desligada por padrão (setup.sh sem --capture)" chk_capture_off com_conda
esperar "AVTP_CAPTURE=1 liga a captura (setup.sh --capture)" chk_capture_on captura
negativo "captura desligada por padrão" chk_capture_off antigo_com_conda
esperar "read -p com stdin de /dev/null não trava (rc=$(cat "$(sb_up com_conda)/rc"), chega ao fim)" chk_read com_conda
# negativo do read: com stdin que nunca fecha, o read trava e o timeout (124) pega
mkfifo "${WORK}/fifo"; exec 7<> "${WORK}/fifo"
UP_STDIN="${WORK}/fifo" UP_TIMEOUT=5 run_up 1_up_environment.sh stdin_preso CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda"
exec 7>&-
negativo "read -p não trava (stdin que nunca fecha, rc=$(cat "$(sb_up stdin_preso)/rc"))" chk_read stdin_preso

echo; echo "== 5b. servidor do CARLA (falso) com a saída da subida num pipe"
MSG_SERVIDOR='fix: saída do servidor CARLA em logs/carla_server.log'
REF_SERVIDOR=$(versao_antes "${MSG_SERVIDOR}" 1_up_environment.sh "${WORK}/1_up_antes_servidor.sh")
UP_PIPE=1 UP_TIMEOUT=10 run_up 1_up_environment.sh pipe \
    CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda" CARLA_FOLDER_NAME=carla_falso
UP_PIPE=1 UP_TIMEOUT=10 run_up "${WORK}/1_up_antes_servidor.sh" pipe_antes \
    CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda" CARLA_FOLDER_NAME=carla_falso
limpar_processos
esperar "com '| cat' a subida termina (rc=$(cat "$(sb_up pipe)/rc")) e o servidor escreve em logs/carla_server.log" chk_pipe pipe
negativo "subida com pipe termina (contra ${REF_SERVIDOR}, rc=$(cat "$(sb_up pipe_antes)/rc"))" chk_pipe pipe_antes

echo; echo "== 5c. módulo que cai logo depois de subir"
MSG_MODULOS='fix: 1_up confere se os módulos continuam de pé'
REF_MODULOS=$(versao_antes "${MSG_MODULOS}" 1_up_environment.sh "${WORK}/1_up_antes_modulos.sh")
run_up 1_up_environment.sh modulo_morto CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda" FAKE_PY_MODO=morre
run_up "${WORK}/1_up_antes_modulos.sh" modulo_morto_antes CONDA_DEFAULT_ENV=n4s_env CONDA_PREFIX="${WORK}/conda" FAKE_PY_MODO=morre
esperar "módulo morto: 1_up sai com erro (rc=$(cat "$(sb_up modulo_morto)/rc")) e mostra o log" chk_modulo_morto modulo_morto
negativo "1_up detecta módulo morto (contra ${REF_MODULOS}, rc=$(cat "$(sb_up modulo_morto_antes)/rc"))" chk_modulo_morto modulo_morto_antes
esperar "módulos vivos: 1_up termina com rc=0 (rc=$(cat "$(sb_up com_conda)/rc"))" test "$(cat "$(sb_up com_conda)/rc")" -eq 0

echo; echo "== 6. descida"
run_down 2_down_environment.sh novo
run_down "${OLD}/2_down_environment.sh" antigo
esperar "descida apaga o veth-s depois do teardown" chk_down_veth novo
negativo "veth-s apagado na descida" chk_down_veth antigo
esperar "descida mata os módulos com sudo kill (e espera com sudo kill -0)" chk_down_sudo_kill novo
negativo "sudo kill na descida" chk_down_sudo_kill antigo
REF_PGREP=$(versao_antes "${MSG_SIGTERM}" 2_down_environment.sh "${WORK}/2_down_antes_pgrep.sh")
run_down "${WORK}/2_down_antes_pgrep.sh" antes_pgrep
esperar "descida mata só o python de cada módulo (não os 2 sudo)" chk_down_pgrep_python novo
negativo "kill só no python (contra ${REF_PGREP}, que mata os sudo também)" chk_down_pgrep_python antes_pgrep
versao_antes "${MSG_FFPLAY}" 2_down_environment.sh "${WORK}/2_down_antes_ffplay.sh" > /dev/null
run_down "${WORK}/2_down_antes_ffplay.sh" antes_ffplay
esperar "descida fecha o ffplay órfão (sudo pkill depois do receiver)" chk_down_pkill_ffplay novo
negativo "pkill do ffplay na descida (contra ${REF_FFPLAY})" chk_down_pkill_ffplay antes_ffplay
esperar "descida espera 10 s pelo cliente antes do kill -9 ($(chk_down_espera novo; cat "${EVID}/down_novo_espera.txt"))" chk_down_espera novo
# Negativo da espera: a versão logo antes da correção do laço (já com sudo kill -0,
# mas 10 × 0,2 s = 2 s). Antes do commit existir, essa versão é o HEAD.
ESPERA_REF="$(git log --format=%H -1 --grep='fix: descida espera 10 s')"
ESPERA_REF="${ESPERA_REF:+${ESPERA_REF}^}"; ESPERA_REF="${ESPERA_REF:-HEAD}"
git show "${ESPERA_REF}:2_down_environment.sh" > "${WORK}/2_down_laco_2s.sh"
run_down "${WORK}/2_down_laco_2s.sh" laco_2s
negativo "espera de 10 s contra $(git log --format=%h -1 "${ESPERA_REF}") ($(chk_down_espera laco_2s; cat "${EVID}/down_laco_2s_espera.txt"))" chk_down_espera laco_2s

echo; echo "== 7. .gitignore"
esperar "logs/ é ignorado (git check-ignore logs/x.log)" git check-ignore -q logs/x.log
GI_REF="$(git log --format=%H -1 --grep='chore: corrige .gitignore')"
if [[ -n "${GI_REF}" ]]; then
    git show "${GI_REF}^:.gitignore" > "${WORK}/gitignore_antes"
    git ls-files --others --ignored --directory --exclude-from="${WORK}/gitignore_antes" > "${EVID}/gitignore_ignorados_antes.txt"
    git ls-files --others --ignored --directory --exclude-from=.gitignore > "${EVID}/gitignore_ignorados_depois.txt"
    # A linha quebrada "output_stream*# documentação..." não ignorava nada; a corrigida
    # ignora os output_stream*.ts (intenção original). Fora isso, nada pode mudar.
    esperar "o .gitignore corrigido só passa a ignorar output_stream* e não deixa de ignorar nada (vs $(git log --format=%h -1 "${GI_REF}")^)" \
        chk_gitignore_diff "${EVID}/gitignore_ignorados_antes.txt" "${EVID}/gitignore_ignorados_depois.txt"
    # negativo: um .gitignore sem a linha '*.md' deixa de ignorar CLAUDE.md etc.
    grep -vx '\*\.md' .gitignore > "${WORK}/gitignore_sem_md"
    git ls-files --others --ignored --directory --exclude-from="${WORK}/gitignore_sem_md" > "${WORK}/ignorados_sem_md.txt"
    negativo "o .gitignore não deixa de ignorar nada (.gitignore sem '*.md')" \
        chk_gitignore_diff "${EVID}/gitignore_ignorados_antes.txt" "${WORK}/ignorados_sem_md.txt"
else
    falha "commit 'chore: corrige .gitignore' não encontrado"
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em validacao/evidencias/etapa-0/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em validacao/evidencias/etapa-0/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
