#!/bin/bash
# =============================================================================
# ncap/up_ncap.sh — ambiente das etapas NCAP: só o servidor do CARLA (sem
# janela, qualidade Low) e os barramentos vcan0 (veículo) e vcan2 (radar).
#
# Recusa subir se o ambiente completo (1_up_environment.sh) estiver no ar:
# vcan1, veth-s, namespaces AVTP ou os módulos do Yes, CARLA CAN.
# Não cria vcan1, can-gw nem rede AVTP; não sobe os módulos de teclado/cliente.
#
# Uso: ./ncap/up_ncap.sh          (pede a senha do sudo para o vcan)
# Depois: conda activate n4s_env && python -m ncap.run
# Descer: ./ncap/down_ncap.sh
# =============================================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${SCRIPT_DIR}/.." && pwd)"
CARLA_FOLDER_NAME="${CARLA_FOLDER_NAME:-carla-0-9-15}"
CARLA_PORT="${CARLA_PORT:-2000}"
UP_NCAP_TIMEOUT="${UP_NCAP_TIMEOUT:-60}"
# Etapa 2 (D4): o servidor já sobe no mapa dos testes, para o run.py não precisar
# de load_world (o CARLA 0.9.15 cai num load_world depois de execuções do run.py).
# O build Shipping do CARLA IGNORA o mapa da linha de comando: o mapa inicial vem do
# GameDefaultMap de um Engine.ini gerado num HOME próprio (UP_NCAP_HOME), que só o
# processo do servidor recebe. Depois de subir, o mapa é conferido (python do n4s_env).
UP_NCAP_MAPA="${UP_NCAP_MAPA:-Town04}"
UP_NCAP_HOME="${UP_NCAP_HOME:-${REPO}/.carla_home}"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-n4s_env}"
VCAN_VEICULO="vcan0"
VCAN_RADAR="vcan2"
# shellcheck source=ncap/lib_ambiente.sh
source "${SCRIPT_DIR}/lib_ambiente.sh"

usage() {
    cat <<FIM
Uso: $0 [-h|--help]

Sobe o ambiente das etapas NCAP:
  1. confere que o ambiente completo (1_up_environment.sh) NÃO está no ar;
  2. cria e ativa o ${VCAN_VEICULO} (veículo) e o ${VCAN_RADAR} (radar) [sudo];
  3. sobe o servidor do CARLA já no mapa ${UP_NCAP_MAPA} (Engine.ini gerado em
     UP_NCAP_HOME, o HOME só do servidor), sem janela e com qualidade Low (se já
     não estiver rodando), com a saída em logs/carla_server.log;
  4. espera a porta ${CARLA_PORT} responder (até UP_NCAP_TIMEOUT=${UP_NCAP_TIMEOUT} s);
  5. confere o mapa do servidor que subiu (python do ${CONDA_ENV_NAME}).

Precisa do ambiente conda ${CONDA_ENV_NAME} ativo.
Variáveis: CARLA_FOLDER_NAME (padrão carla-0-9-15), CARLA_PORT (2000),
           UP_NCAP_TIMEOUT (60), UP_NCAP_MAPA (Town04), UP_NCAP_HOME (.carla_home)
FIM
}

for arg in "$@"; do
    case "${arg}" in
        -h|--help) usage; exit 0 ;;
        *) echo "Argumento desconhecido: ${arg}"; usage; exit 1 ;;
    esac
done

# 1. nunca junto com o ambiente completo (antes de qualquer sudo)
if lista=$(conflitos_ambiente_completo); then
    recusar_conflito "${lista}" "Rode ./2_down_environment.sh antes de subir o ambiente NCAP."
fi

# o mapa é conferido com o python do n4s_env (o do sistema não tem o carla 0.9.15)
if [[ "${CONDA_DEFAULT_ENV:-}" != "${CONDA_ENV_NAME}" || ! -x "${CONDA_PREFIX:-}/bin/python" ]]; then
    echo "ERRO: o ambiente conda '${CONDA_ENV_NAME}' não está ativo (ativo: '${CONDA_DEFAULT_ENV:-nenhum}')." >&2
    echo "      Rode: conda activate ${CONDA_ENV_NAME}  e execute este script de novo." >&2
    exit 1
fi
PYTHON_EXEC="${CONDA_PREFIX}/bin/python"

LOG_DIR="${REPO}/logs"
mkdir -p "${LOG_DIR}"

# 2. barramentos: reaproveita os que já existem (sem sudo); cria os que faltam
#    e ativa os que estão DOWN
criar=(); ativar=(); prontos=()
for dev in "${VCAN_VEICULO}" "${VCAN_RADAR}"; do
    case "$(estado_vcan "${dev}")" in
        up)      prontos+=("${dev}") ;;
        down)    ativar+=("${dev}") ;;
        *)       criar+=("${dev}") ;;
    esac
done
if [[ ${#prontos[@]} -eq 2 ]]; then
    echo "${VCAN_VEICULO} e ${VCAN_RADAR} já existem: reaproveitados."
elif [[ ${#prontos[@]} -eq 1 ]]; then
    echo "${prontos[0]} já existe: reaproveitado."
fi
if [[ ${#criar[@]} -gt 0 ]]; then
    echo "Criando ${criar[*]}..."
    sudo modprobe vcan
    for dev in "${criar[@]}"; do
        sudo ip link add dev "${dev}" type vcan 2>/dev/null || true
        sudo ip link set up "${dev}"
    done
fi
for dev in "${ativar[@]}"; do
    echo "Ativando ${dev} (estava DOWN)..."
    sudo ip link set up "${dev}"
done

# 3. servidor do CARLA
SERVIDOR_PID=""
ja_rodando=$(pids_carla)
if [[ -n "${ja_rodando}" ]]; then
    echo "O servidor do CARLA já está rodando (PID ${ja_rodando}): reaproveitado."
    echo "AVISO: o mapa do servidor reaproveitado não foi conferido aqui (o ncap.run confere e, se for"
    echo "       outro, faz load_world). Para trocar de mapa: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
else
    echo "Subindo o servidor do CARLA (${UP_NCAP_MAPA}, sem janela, Low, porta ${CARLA_PORT}; log: logs/carla_server.log)..."
    # O mapa inicial: GameDefaultMap no Engine.ini do HOME do servidor (o Shipping
    # ignora o mapa da linha de comando). Gerado de novo a cada subida.
    INI_DIR="${UP_NCAP_HOME}/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor"
    mkdir -p "${INI_DIR}"
    printf '[/Script/EngineSettings.GameMapsSettings]\nGameDefaultMap=/Game/Carla/Maps/%s.%s\nServerDefaultMap=/Game/Carla/Maps/%s.%s\n' \
        "${UP_NCAP_MAPA}" "${UP_NCAP_MAPA}" "${UP_NCAP_MAPA}" "${UP_NCAP_MAPA}" > "${INI_DIR}/Engine.ini"
    # stdout e stderr no log: nada em segundo plano escreve no terminal.
    # HOME trocado só no processo do servidor (o exec do subshell); nada mais herda.
    ( cd "${REPO}" && HOME="${UP_NCAP_HOME}" exec "./${CARLA_FOLDER_NAME}/CarlaUE4.sh" \
        -RenderOffScreen -quality-level=Low \
        -nosound -carla-rpc-port="${CARLA_PORT}" ) > "${LOG_DIR}/carla_server.log" 2>&1 &
    SERVIDOR_PID=$!
    # marca: este servidor foi subido pelo up_ncap (o validacao/etapa-2.sh exige o mapa nele)
    echo "${SERVIDOR_PID}" > "${LOG_DIR}/up_ncap_servidor.pid"
fi

# 4. espera a porta
porta_aberta() { timeout 1 bash -c "</dev/tcp/127.0.0.1/${CARLA_PORT}" 2>/dev/null; }
mostrar_log() {
    echo "----- últimas linhas de logs/carla_server.log -----" >&2
    tail -n 10 "${LOG_DIR}/carla_server.log" >&2 2>/dev/null
    echo "---------------------------------------------------" >&2
}
echo "Esperando a porta ${CARLA_PORT} (até ${UP_NCAP_TIMEOUT} s)..."
for ((i = 0; i < UP_NCAP_TIMEOUT; i++)); do
    porta_aberta && break
    if [[ -n "${SERVIDOR_PID}" ]] && ! kill -0 "${SERVIDOR_PID}" 2>/dev/null; then
        echo "ERRO: o servidor do CARLA encerrou ao subir." >&2
        mostrar_log
        exit 1
    fi
    sleep 1
done
if ! porta_aberta; then
    echo "ERRO: o servidor do CARLA não respondeu na porta ${CARLA_PORT} em ${UP_NCAP_TIMEOUT} s." >&2
    mostrar_log
    echo "      Rode ./ncap/down_ncap.sh para limpar." >&2
    exit 1
fi

# 5. confere o mapa do servidor que acabou de subir (antes de qualquer run.py)
if [[ -n "${SERVIDOR_PID}" ]]; then
    mapa=$("${PYTHON_EXEC}" "${SCRIPT_DIR}/mapa_servidor.py" --porta "${CARLA_PORT}" --timeout "${UP_NCAP_TIMEOUT}")
    if [[ "${mapa}" != "${UP_NCAP_MAPA}" ]]; then
        echo "ERRO: o servidor subiu no mapa '${mapa:-?}', e não no ${UP_NCAP_MAPA}" >&2
        echo "      (Engine.ini: ${UP_NCAP_HOME}/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor/Engine.ini)." >&2
        echo "      Rode ./ncap/down_ncap.sh para descer o servidor." >&2
        exit 1
    fi
    echo "Mapa conferido: ${mapa}."
fi

echo "Ambiente NCAP no ar: CARLA em localhost:${CARLA_PORT}, ${VCAN_VEICULO} e ${VCAN_RADAR}."
echo "Próximo passo: conda activate n4s_env && python -m ncap.run"
echo "Para descer:   ./ncap/down_ncap.sh"
