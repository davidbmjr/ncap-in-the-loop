#!/bin/bash
# =============================================================================
# ncap/down_ncap.sh — desce o ambiente NCAP (servidor do CARLA, vcan0, vcan2).
#
# 1. Recusa se o ambiente completo estiver no ar (use ./2_down_environment.sh).
# 2. Manda SIGINT (= Ctrl+C) ao ncap/run.py e espera até 10 s: o finally dele
#    destrói o ego e devolve o servidor ao modo assíncrono.
# 3. Encerra o servidor do CARLA (até 10 s; depois kill -9).
# 4. Apaga o vcan2 e o vcan0 e descarrega o módulo vcan [sudo].
# =============================================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=ncap/lib_ambiente.sh
source "${SCRIPT_DIR}/lib_ambiente.sh"

for arg in "$@"; do
    case "${arg}" in
        -h|--help) sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Argumento desconhecido: ${arg}"; exit 1 ;;
    esac
done

if lista=$(conflitos_ambiente_completo); then
    echo "ERRO: o ambiente completo (1_up_environment.sh) está no ar:" >&2
    echo "${lista}" >&2
    echo "      Use ./2_down_environment.sh para descer." >&2
    exit 1
fi

# espera_sair "PIDS" TENTATIVAS: espera os PIDs terminarem (0,2 s por tentativa)
espera_sair() {
    local pids=$1 n=$2 i p vivos
    for ((i = 0; i < n; i++)); do
        vivos=""
        for p in ${pids}; do kill -0 "${p}" 2>/dev/null && vivos+="${p} "; done
        [[ -z "${vivos}" ]] && return 0
        sleep 0.2
    done
    return 1
}

RUN_PIDS=$(pids_ncap_run)
if [[ -n "${RUN_PIDS}" ]]; then
    echo "Interrompendo o ncap/run.py (PID ${RUN_PIDS}) com SIGINT, para ele restaurar o servidor..."
    kill -INT ${RUN_PIDS} 2>/dev/null
    if ! espera_sair "${RUN_PIDS}" 50; then
        echo "AVISO: o ncap/run.py não saiu em 10 s; enviando SIGTERM." >&2
        kill -TERM ${RUN_PIDS} 2>/dev/null
        espera_sair "${RUN_PIDS}" 25
    fi
else
    echo "ncap/run.py não está rodando."
fi

CARLA_PIDS=$(pids_carla)
if [[ -n "${CARLA_PIDS}" ]]; then
    echo "Encerrando o servidor do CARLA (PID ${CARLA_PIDS})..."
    kill ${CARLA_PIDS} 2>/dev/null
    if ! espera_sair "${CARLA_PIDS}" 50; then
        echo "AVISO: o servidor não saiu em 10 s; kill -9." >&2
        kill -9 ${CARLA_PIDS} 2>/dev/null
    fi
else
    echo "Servidor do CARLA não está rodando."
fi

echo "Apagando vcan2 e vcan0..."
sudo ip link delete vcan2 2>/dev/null || true
sudo ip link delete vcan0 2>/dev/null || true
sudo modprobe -r vcan 2>/dev/null || true
echo "Ambiente NCAP encerrado."
