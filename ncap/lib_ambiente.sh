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

# recusar_conflito "LISTA" "DICA": a mensagem de conflito (sempre começa pela
# linha "ERRO: ..."; nada antes dela) no stderr, e sai com 1.
recusar_conflito() {
    {
        printf 'ERRO: o ambiente completo (1_up_environment.sh) está no ar:\n'
        printf '%s\n' "$1"
        printf '      %s\n' "$2"
    } >&2
    exit 1
}

# estado_vcan DEV: "up", "down" ou "ausente" (ip link show, sem sudo)
estado_vcan() {
    local saida
    saida=$(ip link show dev "$1" 2>/dev/null) || { echo ausente; return 0; }
    if [[ "${saida}" =~ \<([^>]*)\> && ",${BASH_REMATCH[1]}," == *",UP,"* ]]; then
        echo up
    else
        echo down
    fi
}

# pids_carla: PIDs do servidor do CARLA (o CarlaUE4.sh e o binário)
pids_carla() {
    pgrep -d ' ' -f "CarlaUE4"
}

# pids_ncap_run: PIDs do ncap/run.py (python -m ncap.run ou python ncap/run.py)
pids_ncap_run() {
    pgrep_python "ncap(/run\.py|\.run)( |$)"
}

# pids_aeb_ecu: PIDs da ECU de AEB em software (python -m ncap.dut.aeb_ecu ou ncap/dut/aeb_ecu.py).
# A filha do run.py já sai com ele (finally, PR_SET_PDEATHSIG); aqui é para uma ECU solta
# (rodada à mão, ou órfã) que continuaria respondendo 0x0A0 no vcan0 (Etapa 6).
pids_aeb_ecu() {
    pgrep_python "ncap(/dut/aeb_ecu\.py|\.dut\.aeb_ecu)( |$)"
}
