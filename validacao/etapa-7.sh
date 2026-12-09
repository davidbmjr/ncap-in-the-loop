#!/bin/bash
# =============================================================================
# validacao/etapa-7.sh — verificações da Etapa 7 (automação: a matriz do CCRs
# com relatório em CSV e HTML).
#
# Cada verificação positiva tem a negativa, que TEM que falhar pelo motivo
# certo: cópias com mutação da matriz (MATRIZ_PATH), do relatório HTML
# (RELATORIO_HTML_PATH) e do config (CONFIG_PATH).
#
# "Pronto quando" (ROADMAP): a matriz inteira roda sem acompanhamento
# (pytest -m carla ... -k ccrs), e uma segunda execução dá os mesmos vereditos.
# Com o passo travado, exigimos também o resultado bit a bit (assinatura do
# ncap.repeticoes: hash da série de velocidade e da distância final).
#
# Seção do CARLA (servidor SEM janela e RECÉM-INICIADO, na tomada;
# EXIGIR_CARLA=1 transforma a ausência em falha): matriz 1 pelo pytest, matriz
# 2 pelo ncap.matriz, a comparação, o CCRs 50 de referência (sem e com a ECU)
# tirado da própria matriz e um negativo com os dados reais.
#
# Regressão LEVE (decisão do usuário, 2026-12-09): o run.py, a malha e o
# piloto não mudaram nesta etapa; o CCRs 50 de referência, sem e com a ECU,
# bit a bit, faz o papel da cadeia etapa-6 -> ... -> 1, que não roda aqui.
# SEM_CARLA=1 pula a seção do servidor (só para desenvolvimento). SEM_REGRESSAO
# é aceito e não muda nada (não há cadeia).
#
# Uso:   conda activate n4s_env && bash validacao/etapa-7.sh
# Saída: validacao/evidencias/etapa-7/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-7"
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
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Etapa 7: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"

# mutante ORIGEM DESTINO "TRECHO" "TROCA" (o TRECHO tem que aparecer exatamente uma vez)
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
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider ${teste} -v -rfEs > "${EVID}/pytest_${tag}.txt" 2>&1
}
# so_falha TAG TESTE...: o pytest TAG falhou e SÓ nos testes indicados (motivo certo)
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
# negativo_pytest NOME TAG "ESPERADOS" "TESTES" VAR=valor: falha, e só nos ESPERADOS
negativo_pytest() {
    local nome=$1 tag=$2 esperados=$3 teste=$4; shift 4
    if pytest_com "${teste}" "${tag}" "$@"; then
        falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    elif local -a lista && read -ra lista <<< "${esperados}" && so_falha "${tag}" "${lista[@]}"; then
        ok "negativo: '${nome}' falha no caso errado, como esperado"
    else
        falha "negativo: '${nome}' falhou pelo motivo errado (veja pytest_${tag}.txt)"
    fi
}
T_MATRIZ="tests/ncap/test_ncap_matriz.py"
T_MATRIZ_CARLA="tests/ncap/test_ncap_matriz_carla.py"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA nem vcan)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v -rs > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
grep -E "^SKIPPED .*matriz" "${EVID}/pytest.txt" | grep -vE "rode com pytest -m carla|NCAP_MATRIZ_CARLA=1" \
    && falha "testes da matriz pulados por outro motivo"

echo; echo "== 1. matriz: velocidades do protocolo, situação de cada caso, comparação e relatório (sem CARLA)"
esperar "matriz: classificação, execução com run.py falso, --comparar, CSV e HTML" pytest_com "${T_MATRIZ}" matriz

mutante ncap/config.py "${WORK}/config_sem_80.py" \
    'range(int(CCRS_VELOCIDADE_MIN_KMH), int(CCRS_VELOCIDADE_MAX_KMH) + 1,' \
    'range(int(CCRS_VELOCIDADE_MIN_KMH), int(CCRS_VELOCIDADE_MAX_KMH),'
negativo_pytest "matriz com as 15 velocidades do protocolo (mutante: sem a de 80 km/h)" config_sem_80 \
    "test_velocidades_da_matriz_sao_as_do_protocolo_10_a_80_de_5_em_5" "${T_MATRIZ}" CONFIG_PATH="${WORK}/config_sem_80.py"

mutante ncap/matriz.py "${WORK}/matriz_outro_motivo.py" \
    '    if len(c.get("motivos") or []) != len(falhas):
        return None' \
    '    if False:
        return None'
negativo_pytest "limite da bancada só com lateral/guinada (mutante: um motivo a mais também vira limite)" outro_motivo \
    "test_situacao_de_cada_caso" "${T_MATRIZ}" MATRIZ_PATH="${WORK}/matriz_outro_motivo.py"

mutante ncap/matriz.py "${WORK}/matriz_sem_veredito.py" \
    '        if x.get("veredito") != y.get("veredito"):' \
    '        if False:'
negativo_pytest "--comparar pega veredito diferente (mutante: veredito ignorado)" comparar_veredito \
    "test_veredito_diferente_na_segunda_execucao" "${T_MATRIZ}" MATRIZ_PATH="${WORK}/matriz_sem_veredito.py"

mutante ncap/matriz.py "${WORK}/matriz_sem_assinatura.py" \
    '        if x.get("assinatura") is None or x.get("assinatura") != y.get("assinatura"):' \
    '        if False:'
negativo_pytest "--comparar exige o resultado bit a bit (mutante: assinatura ignorada)" comparar_assinatura \
    "test_mesmo_veredito_mas_serie_diferente_nao_e_bit_a_bit" "${T_MATRIZ}" MATRIZ_PATH="${WORK}/matriz_sem_assinatura.py"

mutante ncap/matriz.py "${WORK}/matriz_d1_conta.py" \
    '    falhas = [l["caso"] for l in linhas if l["situacao"] not in SITUACOES_OK]' \
    '    falhas = [l["caso"] for l in linhas if l["situacao"] not in SITUACOES_OK or l.get("d1_ok") is False]'
negativo_pytest "D1 só informativa (mutante: D1 reprovada conta como falha no código de saída)" d1_conta \
    "test_d1_reprovada_nao_muda_a_situacao_nem_o_codigo" "${T_MATRIZ}" MATRIZ_PATH="${WORK}/matriz_d1_conta.py"

mutante ncap/relatorio_html.py "${WORK}/html_limite_verde.py" \
    '    if linha.get("situacao") == "limite_bancada":
        return "limite"' \
    '    if linha.get("situacao") == "limite_bancada":
        return "aprovado"'
negativo_pytest "inválido nunca em verde (mutante: limite da bancada pintado como aprovado)" html_limite_verde \
    "test_cor_do_selo_por_veredito" "${T_MATRIZ}" RELATORIO_HTML_PATH="${WORK}/html_limite_verde.py"

mutante ncap/relatorio_html.py "${WORK}/html_d1_vermelha.py" \
    '"—" if d1 is None else ("dentro" if d1 else "fora (informativo)"),' \
    '"—" if d1 is None else ("dentro" if d1 else "<span class=\"selo reprovado\">fora</span>"),'
negativo_pytest "D1 sem vermelho no relatório (mutante: selo vermelho na D1)" html_d1_vermelha \
    "test_d1_reprovada_nao_muda_a_situacao_nem_o_codigo" "${T_MATRIZ}" RELATORIO_HTML_PATH="${WORK}/html_d1_vermelha.py"

mutante ncap/relatorio_html.py "${WORK}/html_cartao_todas.py" \
    '    com = [l for l in linhas if l["ecu"] != "nenhuma" and l["velocidade_kmh"] in validas]' \
    '    com = [l for l in linhas if l["ecu"] != "nenhuma"]'
negativo_pytest "cartões com o denominador das velocidades válidas (mutante: todas as 15 no denominador)" html_cartao_todas \
    "test_cartoes_usam_as_velocidades_validas_como_denominador test_cartao_de_reducao_so_aparece_quando_ha_reducao" \
    "${T_MATRIZ}" RELATORIO_HTML_PATH="${WORK}/html_cartao_todas.py"

mutante ncap/relatorio_html.py "${WORK}/html_grafico_cheio.py" \
    "                    if invalido else 'fill=\"%s\"' % cor)" \
    "                    if False else 'fill=\"%s\"' % cor)"
negativo_pytest "colunas do limite da bancada hachuradas no gráfico (mutante: cor cheia como as válidas)" html_grafico_cheio \
    "test_grafico_marca_as_colunas_do_limite_da_bancada" "${T_MATRIZ}" RELATORIO_HTML_PATH="${WORK}/html_grafico_cheio.py"

echo; echo "== 2. trechos dos mutantes dos etapa-1..7.sh (o config.py mudou; a regressão depende deles)"
"${PY}" validacao/conferir_mutantes.py > "${EVID}/conferir_mutantes.txt" 2>&1
rc=$?; tail -3 "${EVID}/conferir_mutantes.txt"
esperar "conferir_mutantes: todos os trechos aparecem 1 vez no código atual" test ${rc} -eq 0

echo; echo "== 3. com o servidor do CARLA (localhost:2000), o vcan0 e o vcan2: a matriz duas vezes"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings(); w.wait_for_tick(5.0)
n = sum(1 for a in w.get_actors() if a.type_id.startswith(("vehicle.", "sensor.")))
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1], "atores=%d" % n)' 2>/dev/null
}
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
silencio_vcan() {   # ninguém no vcan0/vcan2 (uma ECU esquecida estragaria a matriz)
    [[ -z "$(timeout 0.5 candump -n 1 any 2>/dev/null)" ]]
}
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: a matriz com o servidor não rodou (só para desenvolvimento; não vale como validação)"
elif servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    esperar "servidor assíncrono, no Town04 e sem vehicle/sensor antes (${ANTES})" \
        test "${ANTES}" = "False None False Town04 atores=0"
    esperar "vcan0/vcan2 em silêncio antes da seção do CARLA" silencio_vcan

    # matriz 1: o comando do "Pronto quando" (pytest parametrizado, -k ccrs)
    M1="${EVID}/matriz-1"; rm -rf "${M1}"; mkdir -p "${M1}"
    timeout 2400 env NCAP_MATRIZ_CARLA=1 NCAP_MATRIZ_SAIDA="${M1}" "${PY}" -B -m pytest -p no:cacheprovider \
        -m carla "${T_MATRIZ_CARLA}" -k ccrs -v -rxXfE > "${M1}/pytest.txt" 2>&1
    RC_M1=$?; tail -1 "${M1}/pytest.txt"
    grep -cE "PASSED|XFAIL" "${M1}/pytest.txt" | sed 's/^/  casos com o esperado ou limite da bancada: /'
    esperar "Pronto quando: a matriz inteira roda sem acompanhamento (pytest -m carla -k ccrs; rc=${RC_M1})" test "${RC_M1}" -eq 0
    trinta() {
        [[ "$("${PY}" -c 'import json, sys; print(json.load(open(sys.argv[1]))["resumo"]["casos"])' "$1/matriz.json" 2>/dev/null)" == 30 ]] \
            && test -s "$1/matriz.csv" && test -s "$1/matriz.html"
    }
    esperar "matriz 1 com os 30 casos (15 velocidades x sem/com ECU) e o relatório (json, csv, html)" trinta "${M1}"

    # matriz 2: a segunda execução, pelo ncap.matriz
    M2="${EVID}/matriz-2"; rm -rf "${M2}"
    timeout 2400 "${PY}" -m ncap.matriz --saida "${M2}" > "${EVID}/matriz-2.txt" 2>&1
    RC_M2=$?; tail -4 "${EVID}/matriz-2.txt" | sed 's/^/  /'
    esperar "matriz 2 (python -m ncap.matriz): todos os casos esperados ou limite da bancada (rc=${RC_M2})" test "${RC_M2}" -eq 0

    "${PY}" -m ncap.matriz --comparar "${M1}" "${M2}" --anotar > "${EVID}/comparacao.txt" 2>&1
    RC_CMP=$?; sed 's/^/  /' "${EVID}/comparacao.txt" | head -20
    esperar "Pronto quando: a segunda execução dá os mesmos vereditos, bit a bit (rc=${RC_CMP})" test "${RC_CMP}" -eq 0
    esperar "relatório do cliente (matriz-1/matriz.html) com a reprodutibilidade: '2 execuções independentes, resultado idêntico bit a bit'" \
        grep -q "2 execuções independentes, resultado idêntico bit a bit (30 de 30 casos)" "${M1}/matriz.html"

    # negativo com os dados reais: a matriz 2 com um caso alterado tem que diferir
    neg_real() {
        local M3="${WORK}/matriz-alterada"
        cp -r "${M2}" "${M3}"
        "${PY}" - "${M3}/matriz.json" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1]))
l = next(x for x in d["linhas"] if x["caso"] == "ccrs-50kmh-ecu-software")
l["assinatura"] = "0" * 16
json.dump(d, open(sys.argv[1], "w"))
PYEOF
        "${PY}" -m ncap.matriz --comparar "${M1}" "${M3}" > "${EVID}/comparacao_negativo.txt" 2>&1
    }
    negativo "--comparar com os dados reais pega um caso que não é bit a bit (assinatura trocada no 50 com a ECU)" neg_real

    # regressão leve: o CCRs 50 de referência, tirado da própria matriz
    referencia() {
        "${PY}" - "$1" <<'PYEOF'
import json, os, sys
d = sys.argv[1]
sem = json.load(open(os.path.join(d, "ccrs-50kmh-sem-ecu.json")))
com = json.load(open(os.path.join(d, "ccrs-50kmh-ecu-software.json")))
from ncap import repeticoes
imp = sem["ccrs"]["impacto"]
a_com = repeticoes.assinatura(com)
print("  sem a ECU: %s, V_impact %r km/h no passo %s" % (sem["ccrs"]["veredito"], imp["v_impacto_kmh"], imp["passo"]))
print("  com a ECU: %s, 1º pedido no passo %s, distância final %s m, assinatura %s" % (
    com["ccrs"]["veredito"], com["ecu"]["freio"]["primeiro_pedido_passo"], com["ccrs"]["serie"]["gap_m"][-1], a_com))
# referências: Etapa 3 (sem a ECU) e a rodada completa da Etapa 6 (repetições com a ECU, 2026-12-09)
ok = (imp["v_impacto_kmh"] == 50.4897519399514 and imp["passo"] == 1283
      and com["ccrs"]["veredito"] == "aprovado" and com["ecu"]["freio"]["primeiro_pedido_passo"] == 1083
      and a_com == "874b761ef7ac48d8")
sys.exit(0 if ok else 1)
PYEOF
    }
    esperar "regressão: CCRs 50 sem a ECU = 50,4897519399514 km/h no passo 1283; com a ECU = freio no passo 1083 e a assinatura da Etapa 6 (874b761ef7ac48d8)" \
        referencia "${M1}"
    na_tomada() { [[ "$("${PY}" -c 'import json, sys
m = json.load(open(sys.argv[1]))["maquina"]
print((m.get("inicio") or {}).get("fonte") == "tomada" and (m.get("fim") or {}).get("fonte") == "tomada")' "$1/matriz.json" 2>/dev/null)" == True ]]; }
    esperar "matriz 1 medida na tomada (início e fim)" na_tomada "${M1}"
    esperar "matriz 2 medida na tomada (início e fim)" na_tomada "${M2}"
    esperar "vcan0/vcan2 em silêncio no fim (nenhuma ECU órfã)" silencio_vcan

    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta: assíncrono, sem vehicle/sensor (${DEPOIS})" test "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível: a seção do CARLA não rodou"
fi

echo; echo "== 4. regressão"
echo "  leve, por decisão do usuário (2026-12-09): o run.py, a malha e o piloto não mudaram nesta etapa;"
echo "  a referência do CCRs 50, sem e com a ECU, bit a bit, está na seção 3. A cadeia etapa-6 -> ... -> 1 não roda."
git diff --quiet etapa-6-implementada -- ncap/run.py ncap/malha.py ncap/piloto.py ncap/ccrs.py ncap/controle.py \
    ncap/arbitragem.py ncap/ponte.py ncap/radar.py ncap/dut/ 2>/dev/null
esperar "run.py, malha, piloto, ccrs, controle, arbitragem, ponte, radar e a ECU iguais aos da tag etapa-6-implementada" \
    test $? -eq 0

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
