#!/bin/bash
# =============================================================================
# validacao/fix-light-state.sh — o get_light_state (RPC) só a cada
# config.PERIODO_LEITURA_LUZES_MS (1 s, PROPOSTA); o 0x150 continua a cada 100 ms,
# repetindo o último valor lido.
#
# 1. pytest tests/ (sem CARLA) e dois mutantes da ponte, que TÊM que falhar nos
#    testes das luzes: "lê em todo 0x150" (o comportamento da Etapa 2) e "nunca
#    lê de novo depois da 1ª leitura".
# 1b. Cópia do etapa-2.sh (SEM_CARLA=1 SEM_REGRESSAO=1), com as evidências em
#    validacao/evidencias/fix-light-state/regressao-etapa-2/: os negativos da
#    ponte citam os testes das luzes nas listas de falhas esperadas (foi o que
#    escapou na 1ª versão deste fix). Precisa do n4s_env ativo (up_ncap no sandbox).
# 2. Com o servidor (RODE NUM SERVIDOR RECÉM-INICIADO): a D1 "depois"
#    (medir_desempenho, ponte + radar) em validacao/evidencias/fix-light-state/depois/
#    e a comparação com as duas D1 da Etapa 4 (referências; não se mede o "antes").
#    Uma execução por lado é ruidosa: a comparação mostra os números, sem
#    afirmar causa.
#
# O etapa-4.sh completo (regressão) fica para a validação do usuário.
# Uso:   conda activate n4s_env && bash validacao/fix-light-state.sh
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/fix-light-state"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
limpar_tudo() {
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; nada apagado"; fi
    exec 1>&- 2>&-
    [[ -n "${TEE_PID:-}" ]] && wait "${TEE_PID}" 2>/dev/null
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo_validacao.txt") 2>&1
TEE_PID=$!

ok()     { echo "[OK]    $*"; }
falha()  { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
pulado() { echo "[PULADO] $*"; }
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }

echo "== fix/light-state: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"
PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: ative o n4s_env (conda activate n4s_env)"
    exit 2
fi
if [[ "${CONDA_DEFAULT_ENV:-}" != "n4s_env" ]]; then
    echo "[FALHA] conda ativo: '${CONDA_DEFAULT_ENV:-nenhum}'. A cópia do etapa-2.sh (up_ncap no sandbox) precisa do n4s_env."
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"
echo "servidor: $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"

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
pytest_com() {
    local teste=$1 tag=$2; shift 2
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider ${teste} -v > "${EVID}/pytest_${tag}.txt" 2>&1
}
so_falha() {
    local tag=$1; shift
    local f="${EVID}/pytest_${tag}.txt" t
    local falhas; falhas=$(grep -E '^(FAILED|ERROR) ' "${f}" | sed -E 's/^(FAILED|ERROR) ([^ ]+).*/\2/' | sed 's/.*:://' | sort -u)
    [[ -n "${falhas}" ]] || return 1
    for t in ${falhas}; do
        local esperado=0 e
        for e in "$@"; do [[ "${t}" == "${e}" || "${t}" == "${e}["* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
negativo_pytest() {
    local nome=$1 tag=$2 esperados=$3 teste=$4; shift 4
    if pytest_com "${teste}" "${tag}" "$@"; then
        falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    elif local -a lista && read -ra lista <<< "${esperados}" && so_falha "${tag}" "${lista[@]}"; then
        ok "negativo: '${nome}' falha no caso errado, como esperado (${esperados})"
    else
        falha "negativo: '${nome}' falhou pelo motivo errado (veja pytest_${tag}.txt)"
    fi
}

# =============================================================================
echo; echo "== 1. pytest e mutantes da ponte"
esperar "pytest tests/ passa" pytest_com tests/ todos
grep -E "passed|failed" "${EVID}/pytest_todos.txt" | tail -1
esperar "ponte: luzes a cada PERIODO_LEITURA_LUZES_MS" pytest_com tests/ncap/test_ncap_ponte.py ponte

LUZES="test_luzes_so_sao_lidas_a_cada_periodo_de_leitura test_luzes_repetem_o_ultimo_valor_e_mudanca_aparece_na_leitura_seguinte"
TRECHO='            if self.luzes is None or agenda(self.j, self.passo, config.PERIODO_LEITURA_LUZES_MS):'
mutante ncap/ponte.py "${WORK}/ponte_todo_0x150.py" "${TRECHO}" '            if True:'
negativo_pytest "lê as luzes só a cada 1 s (mutante: lê em todo 0x150, como na Etapa 2)" ponte_todo_0x150 \
    "${LUZES}" tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_todo_0x150.py"
mutante ncap/ponte.py "${WORK}/ponte_uma_vez.py" "${TRECHO}" '            if self.luzes is None:'
negativo_pytest "relê as luzes a cada 1 s (mutante: só a 1ª leitura)" ponte_uma_vez \
    "${LUZES}" tests/ncap/test_ncap_ponte.py PONTE_PATH="${WORK}/ponte_uma_vez.py"
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    '# PROPOSTA: 1 s; uma mudança nas luzes' '# 1 s; uma mudança nas luzes'
negativo_pytest "PERIODO_LEITURA_LUZES_MS marcado como PROPOSTA (mutante: sem a marca)" config_sem_proposta \
    "test_escolhas_nossas_estao_marcadas_como_proposta" tests/ncap/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

# =============================================================================
echo; echo "== 1b. cópia do etapa-2.sh (SEM_CARLA=1, SEM_REGRESSAO=1) em fix-light-state/regressao-etapa-2/"
REG="${EVID}/regressao-etapa-2"; rm -rf "${REG}"; mkdir -p "${REG}"
sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" validacao/etapa-2.sh > "${WORK}/etapa-2-regressao.sh"
if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-2-regressao.sh"; then
    SEM_CARLA=1 SEM_REGRESSAO=1 bash "${WORK}/etapa-2-regressao.sh" > "${REG}/terminal.txt" 2>&1
    RC_E=$?
    grep -E "^\[FALHA\]|^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
    echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
    esperar "etapa-2.sh (sem CARLA) termina com código 0 (rc=${RC_E})" test "${RC_E}" -eq 0
else
    falha "não consegui redirecionar as evidências da cópia do etapa-2.sh"
fi

# =============================================================================
echo; echo "== 2. D1 'depois' com o servidor (localhost:2000, vcan0, vcan2)"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: a D1 não rodou (não vale como validação)"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    DES="${EVID}/depois"; rm -rf "${DES}"; mkdir -p "${DES}"
    timeout 900 "${PY}" -m ncap.medir_desempenho --saida "${DES}" > "${DES}/terminal.txt" 2>&1
    RC_D1=$?
    grep -E "^(servidor \(|máquina \(|LAÇO|DECISÃO)" "${DES}/resumo.txt"
    chk_d1() { test "${RC_D1}" -eq 0 && grep -q "LAÇO: passo de 10 ms confirmado" "${DES}/resumo.txt"; }
    esperar "D1 depois: medir_desempenho rc=0 e 'LAÇO: passo de 10 ms confirmado' (rc=${RC_D1})" chk_d1

    echo; echo "comparação (uma execução por lado; diferenças pequenas não provam causa):"
    "${PY}" - "${DES}" "${EVID}/referencia-etapa-4-usuario" <<'PYEOF' | tee "${EVID}/comparacao.txt"
import json, os, sys
depois, ref_usuario = sys.argv[1:3]
EXEC = ["parado_livre", "andando_livre", "parado_tempo_real", "andando_tempo_real"]
def linhas(rotulo, pasta):
    for e in EXEC:
        f = os.path.join(pasta, "desempenho_%s_10ms.json" % e)
        if not os.path.exists(f):
            print("%-22s %-20s (sem o arquivo)" % (rotulo, e)); continue
        r = json.load(open(f))
        l, p = r["laco"], r["ponte"]
        g = p["getters"].get("get_light_state") or {}
        luz = p.get("luzes") or {}
        print("%-22s %-20s %8.2f %8.2f %8d %10.3f %8s %9.3f" % (
            rotulo, e, l["p99_ms"], l["max_ms"], r["laco_acima_do_passo"],
            (p["leitura"] or {}).get("max_ms", float("nan")), g.get("n", "-"), g.get("max_ms", float("nan"))))
print("%-22s %-20s %8s %8s %8s %10s %8s %9s" % ("rodada", "execução", "laço p99", "laço máx", "> passo",
                                               "leitura máx", "luzes n", "luzes máx"))
print("%-22s %-20s  (números do etapa-4.md)" % ("etapa-4 (Claude)", "parado_livre"))
print("%-22s %-20s %8.2f %8.2f %8d %10s %8d %9.3f" % ("etapa-4 (Claude)", "parado_livre", 1.99, 11.33, 4, "9.447", 501, 9.404))
print("%-22s %-20s %8.2f %8.2f %8d" % ("etapa-4 (Claude)", "andando_livre", 2.22, 11.64, 4))
print("%-22s %-20s %8.2f %8.2f %8d" % ("etapa-4 (Claude)", "parado_tempo_real", 1.96, 4.50, 0))
print("%-22s %-20s %8.2f %8.2f %8d" % ("etapa-4 (Claude)", "andando_tempo_real", 1.80, 4.24, 0))
linhas("etapa-4 (usuário)", ref_usuario)
linhas("fix/light-state", depois)
PYEOF
    chk_leituras() {
        "${PY}" - "${DES}" <<'PYEOF'
import json, os, sys
r = json.load(open(os.path.join(sys.argv[1], "desempenho_parado_livre_10ms.json")))
luz, g = r["ponte"]["luzes"], r["ponte"]["getters"]["get_light_state"]
print("luzes no parado_livre: %s; get_light_state n=%d" % (luz, g["n"]))
sys.exit(0 if luz["periodo_leitura_ms"] == 1000 and g["n"] == luz["leituras"] <= 52 and luz["repeticoes"] > 400 else 1)
PYEOF
    }
    esperar "na D1, o get_light_state roda ~1 vez por segundo (n <= 52 em 5000 passos) e o 0x150 repete o valor" chk_leituras
else
    if [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then falha "EXIGIR_CARLA=1, mas o servidor/vcan0/vcan2 não estão no ar"
    else pulado "servidor do CARLA, vcan0 ou vcan2 fora do ar: D1 não rodou"; fi
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#${REPO}/}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#${REPO}/}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
