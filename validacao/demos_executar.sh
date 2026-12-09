#!/bin/bash
# =============================================================================
# validacao/demos_executar.sh — a seção do CARLA do validacao/demos.sh: roda as
# 3 demonstrações em sequência, com --sem-pausa, e para na primeira que falhar.
#
#   1. ncap/demo_ccrs.sh             -> servidor COM janela no fim
#   2. ncap/demo_matriz.sh --visual  -> servidor COM janela no fim (reaproveitado)
#   3. ncap/demo_matriz.sh --comparar -> servidor SEM janela no fim (pronto para medir)
#
# O sudo pede a senha UMA vez, no começo (as demos trocam o servidor com o
# down_ncap/up_ncap). Antes de cada demo, sudo -n -v renova a senha sem perguntar;
# se ela expirou, para com rc 1 antes de qualquer down/up.
# Depois de cada demo, confere o código e o modo do servidor.
#
# Uso (pelo demos.sh): bash validacao/demos_executar.sh SAIDA
#   SAIDA/<demo>.txt = a saída de cada demo; SAIDA/visual e SAIDA/comparar = DEMO_SAIDA.
#   DEMOS_DIR (padrão ncap/) = onde estão os scripts das demos (o sandbox troca).
# Imprime uma linha "[demo] NOME rc=N modo=M" por demo. Sai com 0 se as 3 passarem.
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEMOS_DIR="${DEMOS_DIR:-${REPO}/ncap}"
SAIDA="${1:?uso: demos_executar.sh SAIDA}"
mkdir -p "${SAIDA}"

# modo_servidor (e o lib_ambiente) vêm do lib_demo.sh das demos
SCRIPT_DIR="${DEMOS_DIR}"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-n4s_env}"
SEM_PAUSA=1
# shellcheck source=ncap/lib_demo.sh
source "${DEMOS_DIR}/lib_demo.sh"

echo "As demonstrações trocam o servidor do CARLA (./ncap/down_ncap.sh e ./ncap/up_ncap.sh, com e sem"
echo "janela), e isso usa o sudo. A senha é pedida AGORA, uma vez só, para a rodada não parar no meio."
if ! sudo -v; then
    echo "ERRO: o sudo não foi autorizado; nenhuma demo rodou." >&2
    exit 1
fi

# demo NOME MODO_ESPERADO DEMO_SAIDA SCRIPT ARGS...
demo() {
    local nome=$1 modo_esperado=$2 dsaida=$3 script=$4 rc modo
    shift 4
    if ! sudo -n -v 2> /dev/null; then
        echo "ERRO: a senha do sudo expirou; rode de novo." >&2
        exit 1
    fi
    echo
    echo "== demo ${nome}: $(basename "${script}") $* --sem-pausa"
    if [[ -n "${dsaida}" ]]; then
        [[ "${dsaida}" == "${SAIDA}"/* ]] && rm -rf "${dsaida}"
        DEMO_SAIDA="${dsaida}" bash "${script}" "$@" --sem-pausa < /dev/null > "${SAIDA}/${nome}.txt" 2>&1
    else
        bash "${script}" "$@" --sem-pausa < /dev/null > "${SAIDA}/${nome}.txt" 2>&1
    fi
    rc=$?
    modo=$(modo_servidor)
    tail -n 15 "${SAIDA}/${nome}.txt"
    echo "[demo] ${nome} rc=${rc} modo=${modo}"
    if [[ ${rc} -ne 0 || "${modo}" != "${modo_esperado}" ]]; then
        echo "ERRO: a demo ${nome} falhou (rc=${rc}; servidor ${modo}, esperado ${modo_esperado}); as seguintes não rodam." >&2
        exit 1
    fi
}

demo ccrs janela "" "${DEMOS_DIR}/demo_ccrs.sh"
demo visual janela "${SAIDA}/visual" "${DEMOS_DIR}/demo_matriz.sh" --visual
demo comparar sem_janela "${SAIDA}/comparar" "${DEMOS_DIR}/demo_matriz.sh" --comparar
exit 0
