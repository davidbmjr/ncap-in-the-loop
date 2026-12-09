#!/bin/bash
# =============================================================================
# ncap/demo_ccrs.sh — demonstração guiada do CCRs: sem a ECU x com a ECU, ao
# vivo na janela do CARLA, e o replay da execução com a ECU em câmera lenta.
#
# Uso: conda activate n4s_env && ./ncap/demo_ccrs.sh [--velocidade V] [--sem-pausa]
#      V de 10 a 80 km/h (padrão 50). --sem-pausa não espera ENTER entre os passos.
#
# Usa só comandos que já existem: up_ncap.sh/down_ncap.sh (troca para o servidor
# COM janela, se precisar; o sudo pede a senha uma vez, antes do 1º passo),
# python -m ncap.run --visual --gravar e python -m ncap.replay.
# As gravações e os relatórios vão para validacao/evidencias/gravacoes/.
# =============================================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-n4s_env}"
GRAVACOES="${REPO}/validacao/evidencias/gravacoes"
VELOCIDADE=50
SEM_PAUSA=0
# shellcheck source=ncap/lib_demo.sh
source "${SCRIPT_DIR}/lib_demo.sh"

usage() { sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --velocidade) VELOCIDADE=${2:-}; shift 2 || { usage; exit 1; } ;;
        --sem-pausa) SEM_PAUSA=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Argumento desconhecido: $1"; usage; exit 1 ;;
    esac
done
if ! velocidade_valida "${VELOCIDADE}"; then
    echo "ERRO: --velocidade '${VELOCIDADE}': use um número de 10 a 80 (km/h)." >&2
    exit 1
fi
V=$(nome_v "${VELOCIDADE}")

conferir_conda
conferir_radar
cd "${REPO}" || exit 1

titulo "Demo 1 — CCRs a ${V} km/h: sem a ECU x com a ECU"
cat <<FIM
O CCRs (Car-to-Car Rear stationary) do Euro NCAP: o carro de teste anda a ${V} km/h
na direção de um carro parado na mesma faixa. O mesmo teste roda duas vezes, sem a
ECU de AEB e com ela, e depois a execução com a ECU é reproduzida em câmera lenta.
FIM
preparar_servidor janela
pausa

SEM="demo-sem-ecu-${V}"
COM="demo-com-ecu-${V}"

titulo "Passo 1 de 3 — sem a ECU"
cat <<FIM
Na janela: a câmera atrás do carro de teste, que acelera até ${V} km/h. Acima dele, o
painel amarelo com o que a ECU veria no CAN (velocidade, DistLong e TTC), caindo.
Sem ninguém para frear, ele bate em velocidade cheia: REPROVADO, em vermelho.
FIM
pausa
rodar_ccrs "${V}" nenhuma "${GRAVACOES}/${SEM}.json" \
    --cenario ccrs --velocidade "${V}" --visual --gravar "${SEM}"
RC_SEM=${ULTIMO_RC}

titulo "Passo 2 de 3 — com a ECU de AEB na malha"
cat <<FIM
O mesmo teste, com a ECU de AEB lendo o CAN e respondendo o 0x0A0 a cada passo. O painel
ganha o pedido da ECU: "AEB estágio 1" (alerta), depois "estágio 2 ... FREIO" e "estágio 3
... FREIO". O carro para antes do alvo: APROVADO, em verde.
FIM
pausa
rodar_ccrs "${V}" software "${GRAVACOES}/${COM}.json" \
    --cenario ccrs --velocidade "${V}" --ecu software --visual --gravar "${COM}"
RC_COM=${ULTIMO_RC}

titulo "Passo 3 de 3 — replay da execução com a ECU, em câmera lenta"
cat <<FIM
A gravação do passo 2, a meia velocidade, a partir de 1 s antes do T0 (o instante em que o
teste começa a valer, com o TTC em 4 s). O painel é refeito a partir da gravação, e a marca
T0 aparece acima dele.
FIM
pausa
echo "-> python -m ncap.replay ${COM} --fator 0.5 --a-partir t0"
"${PY}" -m ncap.replay "${COM}" --fator 0.5 --a-partir t0
rc=$?
echo "   código de saída: rc=${rc}"
if [[ ${rc} -ne 0 ]]; then
    echo "ERRO: o replay saiu com $(explicar_codigo "${rc}")" >&2
    exit "${rc}"
fi

titulo "Resumo"
"${PY}" -m ncap.demo_resumo tabela \
    "${V}:nenhuma:${RC_SEM}:${GRAVACOES}/${SEM}.json" "${V}:software:${RC_COM}:${GRAVACOES}/${COM}.json"
echo
echo "Gravações e relatórios: ${GRAVACOES}/${SEM}*, ${GRAVACOES}/${COM}*"
lembrar_reinicio
if [[ "${SEM_PAUSA}" != 1 ]]; then
    printf 'Descer o servidor agora (./ncap/down_ncap.sh)? [s/N] '
    read -r resp || resp=""
    echo
    if [[ "${resp}" =~ ^[sS] ]]; then
        "${SCRIPT_DIR}/down_ncap.sh"
    fi
fi
exit 0
