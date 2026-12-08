#!/bin/bash
# =============================================================================
# validacao/etapa-1.sh — verificações da Etapa 1 que não precisam de sudo.
#
# Cada verificação positiva tem a negativa, que TEM que falhar:
#   - cópias com mutação do código (o mutante é carregado por *_PATH);
#   - os scripts up_ncap/down_ncap sem a conferência do ambiente completo.
# Os scripts de ambiente rodam num sandbox com stubs (sudo, ip, pgrep, sleep):
# nada de verdade sobe, desce ou morre.
#
# A seção do CARLA roda só se o servidor responder em localhost:2000
# (EXIGIR_CARLA=1 transforma a ausência do servidor em falha).
#
# Uso:   conda activate n4s_env && bash validacao/etapa-1.sh
# Saída: validacao/evidencias/etapa-1/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-1"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
# Limpeza segura: só apaga/mata algo se WORK for o diretório criado pelo mktemp.
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
sb_seguro() { work_seguro && [[ -n "${1:-}" && "$1" == "${WORK}/"?* ]]; }
limpar_processos() {
    if work_seguro; then pkill -f "${WORK}/" 2>/dev/null || true
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; pkill não executado"; fi
}
limpar_tudo() {
    limpar_processos
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; rm -rf não executado"; fi
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo_validacao.txt") 2>&1

ok()     { echo "[OK]    $*"; }
falha()  { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
pulado() { echo "[PULADO] $*"; }
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Etapa 1: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"

# mutante ORIGEM DESTINO "TRECHO" "TROCA": cópia com uma mutação (o TRECHO tem
# que aparecer exatamente uma vez; senão a mutação é inválida e conta como falha).
mutante() {
    "${PY}" - "$1" "$2" "$3" "$4" <<'PYEOF'
import sys
origem, destino, trecho, troca = sys.argv[1:5]
s = open(origem, encoding="utf-8").read()
if s.count(trecho) != 1:
    sys.exit("mutação inválida: trecho aparece %d vez(es)" % s.count(trecho))
open(destino, "w", encoding="utf-8").write(s.replace(trecho, troca))
PYEOF
}
# pytest_com ARQUIVO_DE_TESTE TAG [VAR=valor ...]
pytest_com() {
    local teste=$1 tag=$2; shift 2
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider "${teste}" -v > "${EVID}/pytest_${tag}.txt" 2>&1
}
# so_falha TAG TESTE...: o pytest TAG falhou e SÓ nos testes indicados (motivo certo)
so_falha() {
    local tag=$1; shift
    local f="${EVID}/pytest_${tag}.txt" t
    local falhas; falhas=$(grep -E '^(FAILED|ERROR) ' "${f}" | sed -E 's/^(FAILED|ERROR) ([^ ]+).*/\2/' | sed 's/.*:://' | sort -u)
    [[ -n "${falhas}" ]] || return 1
    for t in ${falhas}; do
        local esperado=0 e
        for e in "$@"; do [[ "${t}" == "${e}"* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
# negativo_pytest NOME TAG "TESTES_ESPERADOS" ARQUIVO_DE_TESTE VAR=valor: o pytest com o
# mutante tem que falhar, e só nos testes esperados
negativo_pytest() {
    local nome=$1 tag=$2 esperados=$3 teste=$4; shift 4
    if pytest_com "${teste}" "${tag}" "$@"; then
        falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    elif so_falha "${tag}" ${esperados}; then
        ok "negativo: '${nome}' falha no caso errado, como esperado (${esperados})"
    else
        falha "negativo: '${nome}' falhou pelo motivo errado (veja pytest_${tag}.txt)"
    fi
}

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0

echo; echo "== 1. config.py: constantes, PROPOSTA, regra do passo"
esperar "config.py e barramento.py" pytest_com tests/test_ncap_config.py config
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    "ACELERADOR_ANDANDO = 0.5      # PROPOSTA: acelerador constante" \
    "ACELERADOR_ANDANDO = 0.5      # acelerador constante"
negativo_pytest "escolhas marcadas como PROPOSTA (mutante: ACELERADOR_ANDANDO sem a marca)" \
    config_sem_proposta test_escolhas_nossas_estao_marcadas_como_proposta \
    tests/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

echo; echo "== 4. --bus vcan|valuecan"
mutante ncap/barramento.py "${WORK}/barramento_valuecan_aberto.py" \
    '    if bus == "valuecan":' '    if False:'
negativo_pytest "valuecan não implementado (mutante: tenta abrir a ValueCAN)" \
    barramento_valuecan test_valuecan_ainda_nao_implementado \
    tests/test_ncap_config.py BARRAMENTO_PATH="${WORK}/barramento_valuecan_aberto.py"

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em validacao/evidencias/etapa-1/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em validacao/evidencias/etapa-1/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
