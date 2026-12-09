#!/bin/bash
# ncap/lib_demo.sh — funções comuns do demo_ccrs.sh e do demo_matriz.sh (feat/demos).
# Precisa de SCRIPT_DIR, REPO, CONDA_ENV_NAME e SEM_PAUSA definidos pelo script.

# shellcheck source=ncap/lib_ambiente.sh
source "${SCRIPT_DIR}/lib_ambiente.sh"

titulo() { printf '\n==================================================================\n %s\n==================================================================\n' "$*"; }

# pausa: espera ENTER (o --sem-pausa pula)
pausa() {
    [[ "${SEM_PAUSA}" == 1 ]] && return 0
    # printf + read (o read -p só mostra o texto num terminal; com tee ou stdin redirecionado, sumiria)
    printf '  [ENTER para continuar, Ctrl+C para sair] '
    read -r _ || true
    echo
}

# conferir_conda: o mesmo critério do up_ncap.sh (antes de qualquer sudo)
conferir_conda() {
    if [[ "${CONDA_DEFAULT_ENV:-}" != "${CONDA_ENV_NAME}" || ! -x "${CONDA_PREFIX:-}/bin/python" ]]; then
        echo "ERRO: o ambiente conda '${CONDA_ENV_NAME}' não está ativo (ativo: '${CONDA_DEFAULT_ENV:-nenhum}')." >&2
        echo "      Rode: conda activate ${CONDA_ENV_NAME}  e execute este script de novo." >&2
        exit 1
    fi
    PY="${CONDA_PREFIX}/bin/python"
}

# explicar_codigo RC: o que o código quer dizer (a tabela do README)
explicar_codigo() {
    "${PY}" -m ncap.demo_resumo codigo "$1"
}

# conferir_radar: a ECU e o radar emulado precisam do ncap/dbc/radar.dbc (fora do git)
conferir_radar() {
    if [[ ! -f "${REPO}/ncap/dbc/radar.dbc" ]]; then
        echo "ERRO: ncap/dbc/radar.dbc não encontrado (fica fora do git; copie à mão, veja o README, Instalação)." >&2
        echo "      $(explicar_codigo 10)" >&2
        exit 10
    fi
}

# modo_servidor: "nenhum", "janela" ou "sem_janela", pela linha de comando do binário do CARLA
# (o mesmo critério do up_ncap.sh: -RenderOffScreen = sem janela)
modo_servidor() {
    local linhas
    linhas=$(pgrep -af "CarlaUE4-Linux-Shipping" 2>/dev/null | grep "CarlaUE4-Linux-Shipping")
    if [[ -z "${linhas}" ]]; then
        echo nenhum
    elif grep -q -- " -RenderOffScreen" <<< "${linhas}"; then
        echo sem_janela
    else
        echo janela
    fi
}

descrever_modo() {
    case "$1" in
        janela) echo "COM janela" ;;
        sem_janela) echo "SEM janela" ;;
        *) echo "não está rodando" ;;
    esac
}

# preparar_servidor PEDIDO (janela|sem_janela): deixa o servidor no modo pedido, com o vcan0 e o
# vcan2 no ar. Só troca (e só pede o sudo) se precisar; o sudo -v vem ANTES de qualquer down/up,
# para a senha não interromper a demonstração no meio. Confere o modo depois da troca.
preparar_servidor() {
    local pedido=$1 atual vcans_ok=1 dev janela
    atual=$(modo_servidor)
    for dev in vcan0 vcan2; do
        [[ "$(estado_vcan "${dev}")" == up ]] || vcans_ok=0
    done
    echo "Servidor do CARLA: $(descrever_modo "${atual}"); esta demonstração usa o servidor $(descrever_modo "${pedido}")."
    if [[ "${atual}" == "${pedido}" && ${vcans_ok} -eq 1 ]]; then
        echo "Servidor e barramentos já estão como precisa: reaproveitados."
        return 0
    fi
    echo
    echo "Para trocar o servidor (./ncap/down_ncap.sh e ./ncap/up_ncap.sh), o sudo vai pedir a senha"
    echo "AGORA, uma vez só: assim a demonstração não para no meio esperando a senha."
    if ! sudo -v; then
        echo "ERRO: o sudo não foi autorizado; nada foi trocado." >&2
        exit 1
    fi
    if [[ "${atual}" != nenhum && "${atual}" != "${pedido}" ]]; then
        echo "-> ./ncap/down_ncap.sh"
        "${SCRIPT_DIR}/down_ncap.sh" || { echo "ERRO: o down_ncap.sh falhou." >&2; exit 1; }
    fi
    janela=0; [[ "${pedido}" == janela ]] && janela=1
    echo "-> UP_NCAP_JANELA=${janela} ./ncap/up_ncap.sh"
    UP_NCAP_JANELA=${janela} "${SCRIPT_DIR}/up_ncap.sh" || { echo "ERRO: o up_ncap.sh falhou." >&2; exit 1; }
    atual=$(modo_servidor)
    if [[ "${atual}" != "${pedido}" ]]; then
        echo "ERRO: depois da troca, o servidor está $(descrever_modo "${atual}"), e não $(descrever_modo "${pedido}")." >&2
        echo "      Rode ./ncap/down_ncap.sh e repita a demonstração." >&2
        exit 1
    fi
    echo "Servidor $(descrever_modo "${pedido}") no ar."
}

# rodar_ccrs V ECU JSON ARGS...: roda o python -m ncap.run ARGS e confere o resultado
# (o código fica em ULTIMO_RC, para a tabela do fim).
#   - código fora de 0/7/8: para a demo com o significado do código (e o mesmo código);
#   - senão, a situação vem do ncap.demo_resumo (a mesma classificação do ncap.matriz):
#     esperado segue; limite_bancada é explicado e segue; falha para a demo (código 1).
rodar_ccrs() {
    local v=$1 ecu=$2 arq=$3 rc linha sit motivo
    shift 3
    rm -f "${arq}"
    echo "-> python -m ncap.run $*"
    "${PY}" -m ncap.run "$@"
    rc=$?
    echo "   código de saída: rc=${rc}"
    ULTIMO_RC=${rc}
    case "${rc}" in
        0|7|8) ;;
        *) echo "ERRO: o ncap.run saiu com um código inesperado: $(explicar_codigo "${rc}")" >&2
           echo "      A demonstração parou aqui." >&2
           exit "${rc}" ;;
    esac
    linha=$("${PY}" -m ncap.demo_resumo situacao "${v}" "${ecu}" "${rc}" "${arq}")
    sit=${linha%%$'\t'*}; motivo=${linha#*$'\t'}
    case "${sit}" in
        esperado)
            echo "   resultado esperado: ${motivo}." ;;
        limite_bancada)
            echo "   INVÁLIDO por limite da bancada (não é erro da demonstração): ${motivo}."
            echo "   O carro de teste anda com o volante fixo e, nessa velocidade, deriva mais que os"
            echo "   0,05 m de tolerância lateral do protocolo. A bancada se recusa a dar um veredito." ;;
        *)
            echo "ERRO: resultado fora do esperado (${sit}): ${motivo}" >&2
            echo "      A demonstração parou aqui. Relatório: ${arq}" >&2
            exit 1 ;;
    esac
}

# velocidade_valida V: número de 10 a 80 (a faixa do CCRs, §8.2.2.1)
velocidade_valida() {
    LC_ALL=C awk -v v="$1" 'BEGIN { exit !(v ~ /^[0-9]+([.][0-9]+)?$/ && v + 0 >= 10 && v + 0 <= 80) }'
}

# nome_v V: 50 -> 50, 52.50 -> 52.5 (o %g do ncap.matriz.nome_caso)
nome_v() {
    LC_ALL=C printf '%g' "$1"
}

lembrar_reinicio() {
    echo
    echo "Lembrete: antes de medir ou validar, reinicie o servidor SEM janela:"
    echo "  ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
}
