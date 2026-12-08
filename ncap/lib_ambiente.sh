#!/bin/bash
# ncap/lib_ambiente.sh — funções comuns do up_ncap.sh e do down_ncap.sh.

# pgrep_python PADRÃO: PIDs só do processo python cuja linha de comando casa com
# PADRÃO (o sudo-rs cria dois "sudo ... python ..." acima de cada módulo; mesmo
# padrão do 2_down_environment.sh).
pgrep_python() {
    pgrep -d ' ' -f "^[^ ]*python[0-9.]* .*$1"
}

# conflitos_ambiente_completo: lista (uma por linha) o que do ambiente completo
# (1_up_environment.sh) está no ar. Devolve 0 se achou algo.
# O ambiente NCAP não pode subir junto: o cliente e o módulo de controles aplicam
# no veículo os comandos do CAN e brigam com o ncap/run.py; o 2_down apagaria o
# vcan0 e mataria o servidor por baixo dos testes.
conflitos_ambiente_completo() {
    local achou=1 dev ns lista_ns modulo pids
    for dev in vcan1 veth-s; do
        if ip link show dev "${dev}" > /dev/null 2>&1; then
            echo "  - interface ${dev}"
            achou=0
        fi
    done
    lista_ns=$(ip netns list 2>/dev/null | awk '{print $1}')
    for ns in sender receiver; do
        if grep -qx "${ns}" <<< "${lista_ns}"; then
            echo "  - namespace de rede ${ns} (AVTP)"
            achou=0
        fi
    done
    for modulo in CARLA_client_module vehicle_controls_module receiver; do
        pids=$(pgrep_python "${modulo}\.py")
        if [[ -n "${pids}" ]]; then
            echo "  - ${modulo}.py (PID ${pids})"
            achou=0
        fi
    done
    return ${achou}
}

# pids_carla: PIDs do servidor do CARLA (o CarlaUE4.sh e o binário)
pids_carla() {
    pgrep -d ' ' -f "CarlaUE4"
}

# pids_ncap_run: PIDs do ncap/run.py (python -m ncap.run ou python ncap/run.py)
pids_ncap_run() {
    pgrep_python "ncap(/run\.py|\.run)( |$)"
}
