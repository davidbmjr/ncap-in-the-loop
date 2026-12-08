#!/bin/bash

CARLA_FOLDER_NAME="${CARLA_FOLDER_NAME:-carla-0-9-15}"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-n4s_env}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DBC_PATH="${DBC_PATH:-data/carla.dbc}"
VCAN_INTERFACE="${VCAN_INTERFACE:-vcan0}"
MAP="${MAP:-}"
AVTP_CAPTURE="${AVTP_CAPTURE:-0}"
MODULE_CHECK_SECONDS="${MODULE_CHECK_SECONDS:-5}"
AVTP_DIR="${SCRIPT_DIR}/avtp_network"

usage() {
    cat <<EOF
Usage: $0 [-h|--help] [--dbc <path>] [--vcan <name>] [--map <name>]

Start the "Yes, CARLA CAN" simulation environment.

What this script does:
  1. Launches the CARLA simulator in headless, low-quality mode
  2. Creates the virtual CAN bus (${VCAN_INTERFACE:-vcan0}) using the Linux kernel vcan module
  3. Creates a second virtual CAN bus (vcan1) for the attacker and bridges them via can-gw
     so that candump labels attacker frames as 'R' and normal frames as 'T'
  4. Waits 5 seconds for CARLA to initialise
  5. Starts the CARLA client module (spawns the vehicle and sensors)
  6. Starts the vehicle controls module (translates vehicle state into CAN frames)
  The output of both modules goes to logs/carla_client.log and logs/vehicle_controls.log

Options:
  -h, --help      Show this help message and exit
  --dbc <path>    Path to the DBC file defining the virtual CAN network schema
                  (default: data/carla.dbc)
  --vcan <name>   Name of the virtual CAN interface to create (default: vcan0)
  --map <name>    CARLA map to load in the client (e.g. Town01, Town10HD).
                  If omitted, the client uses the map currently loaded by CARLA.

Environment variables:
  CARLA_FOLDER_NAME     Directory where CARLA is installed (default: carla-0-9-15)
  CONDA_ENV_NAME        Conda environment that must be active (default: n4s_env)
  DBC_PATH              DBC file path, overridden by --dbc if provided
  VCAN_INTERFACE        Virtual CAN interface name, overridden by --vcan if provided (default: vcan0)
  MAP                   CARLA map name, overridden by --map if provided
  VK_ICD_FILENAMES      Force a specific Vulkan ICD file (skips auto-detection)
  MODULE_CHECK_SECONDS  Seconds to wait before checking that both modules are still
                        running (default: 5)
  AVTP_CAPTURE          1 = record AVTP traffic to avtp_capture_*.pcap (default: 0, off;
                        each file can exceed 1.5 GB)
EOF
}

# Allow overriding the DBC file via --dbc argument
while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --dbc) DBC_PATH="$2"; shift 2 ;;
        --vcan) VCAN_INTERFACE="$2"; shift 2 ;;
        --map) MAP="$2"; shift 2 ;;
        *) echo "Unknown argument: $1"; usage; exit 1 ;;
    esac
done

# Exporta o diretório do projeto para o PYTHONPATH (preservado pelo sudo via SUDO_ENV) para evitar problemas com importação de módulos
export PYTHONPATH="${SCRIPT_DIR}:${PYTHONPATH:-}"

# O Ubuntu 26.04 usa o sudo-rs, que ignora o -E: preserva só as variáveis necessárias.
# CARLA_WIN_*/CONTROLS_WIN_*: tamanho e monitor das janelas (gui/layout.py)
SUDO_ENV="--preserve-env=PYTHONPATH,DISPLAY,XAUTHORITY,WAYLAND_DISPLAY,XDG_RUNTIME_DIR"
SUDO_ENV+=",CARLA_WIN_SCALE,CARLA_WIN_DISPLAY,CONTROLS_WIN_SCALE,CONTROLS_WIN_DISPLAY"

# Exige o ambiente conda ativo: o python do sistema (3.14) não tem o pacote carla 0.9.15.
if [[ "${CONDA_DEFAULT_ENV:-}" != "${CONDA_ENV_NAME}" || ! -x "${CONDA_PREFIX:-}/bin/python" ]]; then
    echo "ERRO: o ambiente conda '${CONDA_ENV_NAME}' não está ativo (ativo: '${CONDA_DEFAULT_ENV:-nenhum}')." >&2
    echo "      Rode: conda activate ${CONDA_ENV_NAME}  e execute este script de novo." >&2
    exit 1
fi
PYTHON_EXEC="${CONDA_PREFIX}/bin/python"

echo "Using Python binary: ${PYTHON_EXEC}"

# Saída do servidor e dos módulos em logs/ (pasta ignorada pelo git)
LOG_DIR="${SCRIPT_DIR}/logs"
mkdir -p "${LOG_DIR}"



# On hybrid Intel/NVIDIA systems, Vulkan may default to the Intel GPU and cause
# crashes. Force the NVIDIA ICD if available; otherwise fall back to the default.
# Skip auto-detection if the user already set VK_ICD_FILENAMES explicitly.
if [[ -n "${VK_ICD_FILENAMES}" ]]; then
    echo "VK_ICD_FILENAMES already set to '${VK_ICD_FILENAMES}'. Skipping auto-detection."
else
    NVIDIA_ICD=$(find /usr/share/vulkan/icd.d /etc/vulkan/icd.d 2>/dev/null -name "nvidia_icd*.json" | head -1)
    if [[ -n "${NVIDIA_ICD}" ]]; then
        echo "NVIDIA Vulkan ICD detected (${NVIDIA_ICD}). Forcing VK_ICD_FILENAMES to use NVIDIA GPU."
        export VK_ICD_FILENAMES="${NVIDIA_ICD}"
    else
        echo "No NVIDIA Vulkan ICD found. Using system default GPU."
    fi
fi

# Start CARLA simulator in the background
echo "Starting CARLA simulator..."
# stdout e stderr vão para o log: senão o servidor prende o terminal (e um
# "| tee" nunca termina, porque o servidor continua com o pipe aberto).
echo "  (log: logs/carla_server.log)"
./${CARLA_FOLDER_NAME}/CarlaUE4.sh -RenderOffScreen -quality-level=Low -nosound \
    > "${LOG_DIR}/carla_server.log" 2>&1 &

echo "Setting up AVTP virtual network..."
# Remove a ponta veth-s que tiver sobrado de uma sessão interrompida
# (senão o setup.sh falha com "RTNETLINK answers: File exists").
sudo ip link delete veth-s 2>/dev/null || true
# Captura AVTP (tcpdump em .pcap) só com AVTP_CAPTURE=1: cada arquivo pode passar de 1,5 GB.
AVTP_SETUP_ARGS=()
if [[ "${AVTP_CAPTURE}" == "1" ]]; then
    echo "AVTP_CAPTURE=1: gravando o tráfego AVTP em avtp_capture_*.pcap"
    AVTP_SETUP_ARGS+=(--capture)
fi
sudo bash "${AVTP_DIR}/setup.sh" "${AVTP_SETUP_ARGS[@]}"

# 3. Mover a ponta veth-s para o Host (permite ao CARLA rodar no Host com acesso ao AVTP L2)
echo "Exposing AVTP sender interface to Host..."
sudo ip netns exec sender ip link set veth-s netns 1
sleep 1
sudo ip link set dev veth-s up 



# Set up virtual CAN bus
echo "Setting up virtual CAN bus..."
sudo modprobe vcan
sudo modprobe can-gw
sudo ip link add dev "${VCAN_INTERFACE}" type vcan 2>/dev/null || true
sudo ip link set up "${VCAN_INTERFACE}" 2>/dev/null || true

# Set up attacker CAN bus and bridge it to the main bus via can-gw.
# Frames sent on vcan1 are forwarded to vcan0 and marked 'R' (received) by candump,
# while frames sent directly on vcan0 are marked 'T' (transmitted).
echo "Setting up attacker CAN bus and can-gw bridge..."
sudo ip link add dev vcan1 type vcan 2>/dev/null || true
sudo ip link set up vcan1
sudo cangw -A -s vcan1 -d "${VCAN_INTERFACE}" -e 2>/dev/null || true
sudo cangw -A -s "${VCAN_INTERFACE}" -d vcan1 -e 2>/dev/null || true



# Give CARLA a moment to initialise before connecting clients
echo "Waiting for CARLA to start..."
sleep 5

# Executa os módulos Python no Host com privilégios para o Scapy
echo "Starting CARLA client module..."
CLIENT_ARGS=(--vcan "${VCAN_INTERFACE}")
if [[ -n "${MAP}" ]]; then
    echo "Requesting CARLA map: ${MAP}"
    CLIENT_ARGS+=(--map "${MAP}")
fi

# Executar os módulos Python no Host com sudo ${SUDO_ENV} (Acesso a vcan0 + veth-s Socket RAW + localhost)
echo ""
echo "======================================================================"
echo " INFRAESTRUTURA DE REDE E CARLA PRONTOS!"
echo " Agora, abra OUTRO terminal e inicie o RECEIVER:"
echo ""
echo "   xhost +local:sudo "
echo ""
echo ""
echo "   PYTHONPATH=. sudo ${SUDO_ENV} ip netns exec receiver \"\$CONDA_PREFIX/bin/python\" avtp_network/receiver.py -i veth-r -o logs/"
echo ""
echo "======================================================================"
read -p "Pressione [ENTER] AQUI após iniciar o receiver para subir os clientes do CARLA..."

# Executar os módulos Python no Host.
# A saída de cada módulo vai para logs/ (o log da câmera imprime uma linha por quadro);
# -u deixa o python sem buffer, para o log aparecer na hora.
echo "Starting CARLA client module... (log: logs/carla_client.log)"
sudo ${SUDO_ENV} "${PYTHON_EXEC}" -u "${SCRIPT_DIR}/CARLA_client_module.py" "${CLIENT_ARGS[@]}" \
    > "${LOG_DIR}/carla_client.log" 2>&1 &
CLIENT_PID=$!

echo "Starting vehicle controls module... (log: logs/vehicle_controls.log)"
sudo ${SUDO_ENV} "${PYTHON_EXEC}" -u "${SCRIPT_DIR}/vehicle_controls_module.py" --dbc "${DBC_PATH}" --vcan "${VCAN_INTERFACE}" \
    > "${LOG_DIR}/vehicle_controls.log" 2>&1 &
CONTROLS_PID=$!

# Confere se os módulos continuam de pé (ex.: --map com nome errado derruba o
# cliente logo depois de subir). O PID é o do sudo, que sai junto com o python.
# Usa ps (e não kill -0): o sudo roda como root e o kill -0 do usuário daria EPERM.
modulo_vivo() {
    local estado
    estado=$(ps -o stat= -p "$1" 2>/dev/null) && [[ -n "${estado}" && "${estado}" != Z* ]]
}
echo "Conferindo os módulos em ${MODULE_CHECK_SECONDS} s..."
sleep "${MODULE_CHECK_SECONDS}"
MODULO_MORTO=0
for modulo in "CARLA_client_module:${CLIENT_PID}:carla_client.log" \
              "vehicle_controls_module:${CONTROLS_PID}:vehicle_controls.log"; do
    IFS=: read -r nome pid arquivo <<< "${modulo}"
    if ! modulo_vivo "${pid}"; then
        echo "ERRO: ${nome} encerrou; veja logs/${arquivo}" >&2
        echo "----- últimas linhas de logs/${arquivo} -----" >&2
        tail -n 10 "${LOG_DIR}/${arquivo}" >&2
        echo "---------------------------------------------" >&2
        MODULO_MORTO=1
    fi
done
if [[ ${MODULO_MORTO} -ne 0 ]]; then
    echo "O ambiente NÃO está completo. Rode ./2_down_environment.sh para limpar." >&2
    exit 1
fi

echo "Environment is completely up!"
echo "Para acompanhar os módulos: tail -f logs/carla_client.log logs/vehicle_controls.log"