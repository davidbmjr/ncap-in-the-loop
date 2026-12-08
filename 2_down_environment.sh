#!/bin/bash

usage() {
    cat <<EOF
Usage: $0 [-h|--help]

Tear down the "Yes, CARLA CAN" simulation environment.

What this script does:
  1. Stops the vehicle controls module
  2. Stops the CARLA client module (waits up to 10 seconds for a clean exit)
  3. Stops the CARLA simulator
  4. Removes the vxcan bridge (can-gw routes, vcan1)
  5. Removes the virtual CAN bus (vcan0) and unloads the vcan/can-gw kernel modules

Options:
  -h, --help    Show this help message and exit
EOF
}

for arg in "$@"; do
    case "$arg" in
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $arg"; usage; exit 1 ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AVTP_DIR="${SCRIPT_DIR}/avtp_network"
VCAN_INTERFACE="${VCAN_INTERFACE:-vcan0}"

# Os módulos Python e o receiver sobem com sudo e rodam como root: o kill do
# usuário receberia EPERM (e o kill -0 do laço de espera falharia na hora).
# Por isso usam sudo kill. O servidor do CARLA roda como o usuário.

# pgrep_python SCRIPT: PIDs só do processo python que roda SCRIPT. O sudo-rs cria
# dois processos "sudo ... python SCRIPT" e ambos repassariam o SIGTERM ao python
# (sinais repetidos interrompiam a limpeza do cliente). Por isso o padrão exige
# que a linha de comando COMECE pelo python. O receiver também entra, porque o
# "ip netns exec" faz exec do python.
pgrep_python() {
    pgrep -d ' ' -f "^[^ ]*python[0-9.]* .*$1"
}

# Stop vehicle controls module
echo "Stopping vehicle controls module..."
VEHICLE_CONTROLS_PID=$(pgrep_python "vehicle_controls_module\.py")
if [ -n "$VEHICLE_CONTROLS_PID" ]; then
    sudo kill $VEHICLE_CONTROLS_PID
    echo "vehicle_controls_module (PID $VEHICLE_CONTROLS_PID) stopped."
else
    echo "vehicle_controls_module process not found."
fi

# Stop CARLA client module and wait for it to exit so sensor streams are
# cleanly closed before the CARLA server is killed.
echo "Stopping CARLA client module..."
CARLA_CLIENT_PID=$(pgrep_python "CARLA_client_module\.py")
if [ -n "$CARLA_CLIENT_PID" ]; then
    sudo kill $CARLA_CLIENT_PID
    echo "Waiting for CARLA_client_module (PID $CARLA_CLIENT_PID) to exit..."
    # Espera até 10 s: 50 verificações a cada 0,2 s (antes eram 10 × 0,2 s = 2 s).
    WAIT_SECONDS=10
    POLL_INTERVAL=0.2
    MAX_POLLS=50   # WAIT_SECONDS / POLL_INTERVAL
    POLLS=0
    while sudo kill -0 $CARLA_CLIENT_PID 2>/dev/null; do
        if [ $POLLS -ge $MAX_POLLS ]; then
            echo "Timed out after ${WAIT_SECONDS}s; force-killing CARLA_client_module."
            sudo kill -9 $CARLA_CLIENT_PID 2>/dev/null
            break
        fi
        sleep $POLL_INTERVAL
        POLLS=$((POLLS + 1))
    done
    echo "CARLA_client_module (PID $CARLA_CLIENT_PID) stopped."
else
    echo "CARLA_client_module process not found."
fi


# Stop AVTP Receiver (caso esteja a rodar em background ou num terminal)
echo "Stopping AVTP receiver..."
RECEIVER_PID=$(pgrep_python "receiver\.py")
if [ -n "$RECEIVER_PID" ]; then
    sudo kill $RECEIVER_PID 2>/dev/null || true
    echo "AVTP receiver (PID $RECEIVER_PID) stopped."
else
    echo "AVTP receiver process not found."
fi
# Garantia: fecha a janela do ffplay se o receiver não a fechou (antes, um
# receiver morto pelo SIGTERM deixava o ffplay órfão).
# O [m] impede que o padrão case com a linha de comando do próprio "sudo pkill".
sudo pkill -f 'AVTP Live Strea[m]' 2>/dev/null || true



# Stop CARLA simulator only after the client has fully exited
echo "Stopping CARLA simulator..."
CARLA_PID=$(pgrep -d ' ' -f "CarlaUE4")
if [ -n "$CARLA_PID" ]; then
    kill $CARLA_PID
    echo "CARLA (PID $CARLA_PID) stopped."
else
    echo "CARLA process not found."
fi

# Bring virtual CAN bus down
echo "Bringing virtual CAN bus down..."
sudo cangw -D -s vcan1 -d "${VCAN_INTERFACE}" -e 2>/dev/null || true
sudo cangw -D -s "${VCAN_INTERFACE}" -d vcan1 -e 2>/dev/null || true
sudo ip link set down vcan1 2>/dev/null || true
sudo ip link delete vcan1 2>/dev/null || true
sudo ip link set down "${VCAN_INTERFACE}"
sudo ip link delete "${VCAN_INTERFACE}"
sudo modprobe -r can-gw 2>/dev/null || true
sudo modprobe -r vcan


# Limpa a rede virtual AVTP e o namespace
echo "Tearing down AVTP virtual network..."
if [ -f "${AVTP_DIR}/setup.sh" ]; then
    sudo bash "${AVTP_DIR}/setup.sh" --teardown
else
    # Fallback caso o setup.sh não seja encontrado
    sudo ip netns delete sender 2>/dev/null || true
    sudo ip netns delete receiver 2>/dev/null || true
    sudo ip netns delete switch 2>/dev/null || true
fi
# O 1_up move o veth-s para o namespace do host; apagar os namespaces não o
# remove. Apagar o veth-s remove também o par (veth-s-sw).
sudo ip link delete veth-s 2>/dev/null || true

echo "Environment is down!"