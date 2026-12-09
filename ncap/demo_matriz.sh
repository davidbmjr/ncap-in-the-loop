#!/bin/bash
# =============================================================================
# ncap/demo_matriz.sh — demonstração guiada da variação de velocidades e do
# relatório da matriz do CCRs.
#
# Uso: conda activate n4s_env && ./ncap/demo_matriz.sh [--visual] [--comparar] [--sem-pausa] [V ...]
#   --visual    servidor COM janela; o CCRs só COM a ECU, em cada V (padrão 20 50 75),
#               e a tabela com a situação de cada caso (a classificação do ncap.matriz);
#   (sem ele)   servidor SEM janela; python -m ncap.matriz (as V, se houver; senão, as
#               15 do protocolo) e o relatório matriz.html aberto no fim;
#   --comparar  (sem --visual) roda a matriz duas vezes e confere que são idênticas bit
#               a bit (--comparar A B --anotar);
#   --sem-pausa não espera ENTER entre os passos.
# Saída: validacao/evidencias/demos/<data>/ (ou DEMO_SAIDA), dentro do repo: o Firefox
# em snap não lê o /tmp. O servidor é trocado só se precisar (o sudo pede a senha uma
# vez, antes do 1º passo).
# =============================================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-n4s_env}"
VISUAL=0
COMPARAR=0
SEM_PAUSA=0
VELOCIDADES=()
# shellcheck source=ncap/lib_demo.sh
source "${SCRIPT_DIR}/lib_demo.sh"

usage() { sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

for arg in "$@"; do
    case "${arg}" in
        --visual) VISUAL=1 ;;
        --comparar) COMPARAR=1 ;;
        --sem-pausa) SEM_PAUSA=1 ;;
        -h|--help) usage; exit 0 ;;
        -*) echo "Argumento desconhecido: ${arg}"; usage; exit 1 ;;
        *) if ! velocidade_valida "${arg}"; then
               echo "ERRO: velocidade '${arg}': use números de 10 a 80 (km/h)." >&2
               exit 1
           fi
           VELOCIDADES+=("$(nome_v "${arg}")") ;;
    esac
done
if [[ ${VISUAL} -eq 1 && ${COMPARAR} -eq 1 ]]; then
    echo "ERRO: --comparar é da matriz (sem janela): não combina com --visual." >&2
    exit 1
fi

conferir_conda
conferir_radar
cd "${REPO}" || exit 1
SAIDA="${DEMO_SAIDA:-${REPO}/validacao/evidencias/demos/$(date +%Y-%m-%d_%H%M%S)}"

# ---------------------------------------------------------------------------
if [[ ${VISUAL} -eq 1 ]]; then
    [[ ${#VELOCIDADES[@]} -gt 0 ]] || VELOCIDADES=(20 50 75)
    titulo "Demo 2 — a variação de velocidades na tela (${VELOCIDADES[*]} km/h)"
    cat <<FIM
Para cada velocidade, o CCRs COM a ECU de AEB, na janela do CARLA. O caso sem a ECU já
apareceu na Demo 1 e está na matriz completa. No fim, uma tabela com a situação de cada
caso: esperado, limite da bancada ou falha (a mesma classificação da matriz).
Relatórios: ${SAIDA}/
FIM
    preparar_servidor janela
    mkdir -p "${SAIDA}"
    pausa
    CASOS=()
    n=0
    for v in "${VELOCIDADES[@]}"; do
        n=$((n + 1))
        arq="${SAIDA}/ccrs-${v}kmh-ecu-software.json"
        titulo "Caso ${n} de ${#VELOCIDADES[@]} — ${v} km/h, com a ECU"
        if LC_ALL=C awk -v v="${v}" 'BEGIN { exit !(v + 0 >= 70) }'; then
            echo "A ${v} km/h, o carro de teste deriva mais que os 0,05 m de tolerância lateral (anda com o"
            echo "volante fixo). Ele deve parar antes do alvo, mas o teste sai INVÁLIDO (limite da bancada)."
        else
            echo "A ECU vê o alvo no radar, pede o freio pelo CAN e o carro deve parar antes do alvo."
        fi
        pausa
        rodar_ccrs "${v}" software "${arq}" --cenario ccrs --velocidade "${v}" --ecu software --visual \
            --json "${arq}" --ecu-saida "${arq%.json}_ecu"
        CASOS+=("${v}:software:${ULTIMO_RC}:${arq}")
    done
    titulo "Resumo"
    "${PY}" -m ncap.demo_resumo tabela "${CASOS[@]}"
    echo
    echo "Relatórios: ${SAIDA}/"
    lembrar_reinicio
    exit 0
fi

# ---------------------------------------------------------------------------
ARGS_V=()
[[ ${#VELOCIDADES[@]} -gt 0 ]] && ARGS_V=(--velocidades "${VELOCIDADES[@]}")
DESC_V="${VELOCIDADES[*]:-as 15 velocidades do protocolo (10 a 80 km/h, de 5 em 5)}"
titulo "Demo 3 — a matriz do CCRs e o relatório do cliente"
cat <<FIM
A matriz roda SEM janela: ${DESC_V} x {sem a ECU, com a ECU}, cada caso num processo
novo do ncap.run. No fim, o relatório matriz.html: os cartões de resumo, a tabela sem x
com a ECU, o gráfico da velocidade de impacto e os limites da bancada.
FIM
[[ ${COMPARAR} -eq 1 ]] && echo "Com --comparar: a matriz roda duas vezes, e as duas têm que ser idênticas bit a bit."
echo "Saída: ${SAIDA}/"
preparar_servidor sem_janela
mkdir -p "${SAIDA}"
pausa

RC_FINAL=0
if [[ ${COMPARAR} -eq 1 ]]; then titulo "Matriz (execução A)"; else titulo "Matriz"; fi
echo "-> python -m ncap.matriz --saida ${SAIDA}/matriz-a ${ARGS_V[*]}"
"${PY}" -m ncap.matriz --saida "${SAIDA}/matriz-a" "${ARGS_V[@]}"
rc=$?
if [[ ${rc} -ne 0 ]]; then
    echo "AVISO: a matriz A saiu com rc=${rc}: algum caso com falha (veja as linhas FALHA acima)." >&2
    RC_FINAL=1
fi
if [[ ${COMPARAR} -eq 1 ]]; then
    titulo "Matriz (execução B, independente)"
    pausa
    echo "-> python -m ncap.matriz --saida ${SAIDA}/matriz-b ${ARGS_V[*]}"
    "${PY}" -m ncap.matriz --saida "${SAIDA}/matriz-b" "${ARGS_V[@]}"
    rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "AVISO: a matriz B saiu com rc=${rc}: algum caso com falha (veja as linhas FALHA acima)." >&2
        RC_FINAL=1
    fi
    titulo "Comparação A x B (vereditos e bit a bit)"
    echo "-> python -m ncap.matriz --comparar ${SAIDA}/matriz-a ${SAIDA}/matriz-b --anotar"
    "${PY}" -m ncap.matriz --comparar "${SAIDA}/matriz-a" "${SAIDA}/matriz-b" --anotar
    rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "AVISO: as duas execuções diferem (rc=${rc})." >&2
        RC_FINAL=1
    fi
fi

HTML="${SAIDA}/matriz-a/matriz.html"
titulo "Relatório"
if [[ ! -f "${HTML}" ]]; then
    echo "ERRO: o relatório não foi gerado: ${HTML}" >&2
    exit 1
fi
echo "Relatório: ${HTML}"
if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] && command -v xdg-open > /dev/null 2>&1; then
    echo "Abrindo com o xdg-open..."
    ( xdg-open "${HTML}" > /dev/null 2>&1 & )
else
    echo "Sem tela (ou sem o xdg-open): abra o arquivo acima num navegador."
fi
exit ${RC_FINAL}
