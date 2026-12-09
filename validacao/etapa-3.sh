#!/bin/bash
# =============================================================================
# validacao/etapa-3.sh — verificações da Etapa 3 (CCRs: alvo parado, sem ECU)
# que não precisam de sudo.
#
# Cada verificação positiva tem a negativa, que TEM que falhar pelo motivo
# certo: cópias com mutação do código (carregadas por *_PATH) e, na seção do
# CARLA, os JSON reais das repetições alterados.
#
# A seção do CARLA roda só se o servidor responder em localhost:2000 e o vcan0
# existir (EXIGIR_CARLA=1 transforma a ausência em falha). Ela inclui o
# "Pronto quando": 5 repetições do CCRs a 50 km/h, todas reprovadas em
# velocidade cheia e com o mesmo resultado (ncap.repeticoes).
# RODE NUM SERVIDOR RECÉM-INICIADO: o desempenho do servidor cai com o tempo de
# uso (Etapa 3: 57 min no ar e o etapa-2.sh inteiro -> p99 do laço de 1,9 para
# ~8 ms). O resumo registra há quanto tempo o servidor está no ar.
#
# No fim, roda CÓPIAS do validacao/etapa-2.sh (com SEM_REGRESSAO=1) e do
# validacao/etapa-1.sh (regressão), com as evidências em
# validacao/evidencias/etapa-3/regressao-etapa-N/. SEM_REGRESSAO=1 pula essa parte.
#
# Uso:   conda activate n4s_env && bash validacao/etapa-3.sh
# Saída: validacao/evidencias/etapa-3/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-3"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
limpar_tudo() {
    if work_seguro; then pkill -f "${WORK}/" 2>/dev/null || true; rm -rf "${WORK}"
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

echo "== Etapa 3: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"
echo "servidor: $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"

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
        for e in "$@"; do [[ "${t}" == "${e}" || "${t}" == "${e}["* ]] && esperado=1; done
        [[ ${esperado} -eq 1 ]] || { echo "        (falha inesperada em ${t})"; return 1; }
    done
}
# negativo_pytest NOME TAG "ESPERADOS" TESTE VAR=mutante: falha, e só nos ESPERADOS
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
# integração do CCRs no mundo falso (run.executar): caem com qualquer erro do avaliador
INTEG="test_ccrs_bate_no_alvo_e_reprova test_alvo_na_mesma_faixa_pelos_waypoints_e_nao_em_linha_reta \
test_alvo_na_altura_do_spawn_mesmo_sem_posicao_do_ego_antes_do_tick test_alvo_na_faixa_vizinha_nao_bate_e_e_invalido \
test_colisao_com_outro_ator_antes_do_alvo_invalida_no_run test_velocidade_fora_da_tolerancia_vira_invalido_no_run \
test_main_codigo_do_veredito"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0

echo; echo "== 1. ncap/piloto.py: PI com anti-windup (único controlador de velocidade)"
esperar "piloto PI (faixa, saturação, anti-windup, integrador limitado)" pytest_com tests/ncap/test_ncap_piloto.py piloto
mutante ncap/piloto.py "${WORK}/piloto_sem_antiwindup.py" \
    "        if not (saturado_alto or saturado_baixo):
            self.integral = max(-self.integral_max, min(self.integral_max, candidata))" \
    "        self.integral = candidata"
negativo_pytest "anti-windup (mutante: integra sempre, sem limite)" piloto_sem_antiwindup \
    "test_sobressinal_pequeno_na_subida test_anti_windup_depois_de_10_s_preso test_integrador_limitado" \
    tests/ncap/test_ncap_piloto.py PILOTO_PATH="${WORK}/piloto_sem_antiwindup.py"

echo; echo "== 2. ncap/ccrs.py: T0, tolerâncias (janela com fim como parâmetro), V_impact, veredito, alvo"
esperar "ccrs (avaliador puro e integração com o run.py num mundo falso)" pytest_com tests/ncap/test_ncap_ccrs.py ccrs
mutante ncap/ccrs.py "${WORK}/ccrs_v_no_evento.py" \
    '"v_impacto_kmh": antes["v_kmh"] if antes else None' '"v_impacto_kmh": no_frame["v_kmh"] if no_frame else None'
negativo_pytest "V_impact = estado antes do contato (mutante: frame do evento)" ccrs_v_no_evento \
    "test_v_impacto_e_o_estado_antes_do_contato_e_o_passo_do_contato_fica_fora_da_janela ${INTEG}" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_v_no_evento.py"
mutante ncap/ccrs.py "${WORK}/ccrs_contato_na_janela.py" \
    'janela = [a for a in amostras if t0 is not None and t0["passo"] <= a["passo"] < fim_janela]' \
    'janela = [a for a in amostras if t0 is not None and t0["passo"] <= a["passo"] <= fim_janela]'
negativo_pytest "o passo do contato fica fora da janela (mutante: dentro)" ccrs_contato_na_janela \
    "test_v_impacto_e_o_estado_antes_do_contato_e_o_passo_do_contato_fica_fora_da_janela test_fim_da_janela_antes_do_impacto ${INTEG}" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_contato_na_janela.py"
mutante ncap/ccrs.py "${WORK}/ccrs_sem_velocidade.py" \
    '    for nome, t in tol.items():
        if not t["ok"]:' '    for nome, t in tol.items():
        if not t["ok"] and nome != "velocidade":'
negativo_pytest "velocidade fora de [v, v + 1] depois do T0 invalida (mutante: não confere)" ccrs_sem_velocidade \
    "test_fim_da_janela_antes_do_impacto test_velocidade_fora_da_faixa_depois_do_t0_invalida test_acima_de_v_mais_1_tambem_invalida ${INTEG}" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_sem_velocidade.py"
mutante ncap/ccrs.py "${WORK}/ccrs_qualquer_colisao.py" \
    'do_alvo = [e for e in eventos if e[1] == alvo_id]' 'do_alvo = list(eventos)'
negativo_pytest "impacto só com o alvo (mutante: qualquer colisão)" ccrs_qualquer_colisao \
    "test_colisao_com_outro_ator_antes_do_alvo_invalida test_colisao_com_outro_ator_sozinha_nao_e_impacto ${INTEG}" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_qualquer_colisao.py"
mutante ncap/ccrs.py "${WORK}/ccrs_linha_reta.py" \
    '        wp_alvo = wp_ego.next(self.distancia_centros_m)[0]     # pelos waypoints da faixa
' '        from types import SimpleNamespace as _N
        _t = wp_ego.transform; _f = unitario_horizontal(_t.get_forward_vector())
        _l = _N(x=_t.location.x + _f[0] * self.distancia_centros_m, y=_t.location.y + _f[1] * self.distancia_centros_m, z=_t.location.z)
        wp_alvo = _N(transform=_N(location=_l, rotation=_t.rotation, get_forward_vector=_t.get_forward_vector))
'
negativo_pytest "alvo pelos waypoints da faixa (mutante: em linha reta)" ccrs_linha_reta \
    "test_alvo_na_mesma_faixa_pelos_waypoints_e_nao_em_linha_reta" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_linha_reta.py"
mutante ncap/ccrs.py "${WORK}/ccrs_altura_do_ego.py" \
    "        if z_spawn is None:
            z_spawn = ego.get_transform().location.z" "        z_spawn = ego.get_transform().location.z"
negativo_pytest "altura do alvo pelo spawn (mutante: ego.get_transform antes do 1º tick)" ccrs_altura \
    "test_alvo_na_altura_do_spawn_mesmo_sem_posicao_do_ego_antes_do_tick" \
    tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_altura_do_ego.py"

echo; echo "== 3. ncap/run.py: códigos 7/8, reta do CCRs, mapa (código 9), --renderizacao, limpeza pelo id"
esperar "run (Etapas 1 a 3)" pytest_com tests/ncap/test_ncap_run.py run
mutante ncap/run.py "${WORK}/run_codigo_ok.py" \
    '        return CODIGO_VEREDITO[r["ccrs"]["veredito"]]' '        return OK'
negativo_pytest "código de saída do veredito (mutante: sempre 0)" run_codigo_ok "test_main_codigo_do_veredito" \
    tests/ncap/test_ncap_ccrs.py RUN_PATH="${WORK}/run_codigo_ok.py"
mutante ncap/run.py "${WORK}/run_reta_ccrs.py" \
    "        return ccrs.reta_exigida_m(op.velocidade)" "        return config.RETA_DISTANCIA_M"
negativo_pytest "reta do CCRs até o alvo (mutante: 200 m fixos)" run_reta_ccrs \
    "test_reta_insuficiente_recusa_o_ccrs" tests/ncap/test_ncap_ccrs.py RUN_PATH="${WORK}/run_reta_ccrs.py"
mutante ncap/run.py "${WORK}/run_carrega_mapa.py" \
    "    if _nome_mapa(world) != op.mapa and not op.carregar_mapa:" "    if False:"
negativo_pytest "mapa errado recusado sem load_world (mutante: carrega)" run_carrega_mapa \
    "test_mapa_errado_e_recusado_sem_load_world test_main_mapa_errado_sai_com_9" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_carrega_mapa.py"
mutante ncap/run.py "${WORK}/run_renderizacao.py" \
    '        if op.renderizacao == "desligar":
            ajustes.no_rendering_mode = True' '        ajustes.no_rendering_mode = True'
negativo_pytest "--renderizacao manter (mutante: desliga sempre)" run_renderizacao \
    "test_renderizacao_manter_nao_mexe_no_no_rendering_mode" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_renderizacao.py"
mutante ncap/run.py "${WORK}/run_sem_destroy_id.py" \
    "                if ator.destroy() is False and client is not None:" \
    "                if ator.destroy() is False and False:"
negativo_pytest "destroy() False refeito pelo id (mutante: não refaz)" run_sem_destroy_id \
    "test_destroy_que_devolve_false_e_refeito_pelo_id" \
    tests/ncap/test_ncap_run.py RUN_PATH="${WORK}/run_sem_destroy_id.py"
esperar "medir_desempenho repassa --renderizacao e mostra o uso do servidor" pytest_com tests/ncap/test_ncap_medir.py medir

echo; echo "== 4. ncap/repeticoes.py: mesmo resultado em N execuções e velocidade cheia"
esperar "repeticoes (critério, sobras, código do run, evidência)" pytest_com tests/ncap/test_ncap_repeticoes.py repeticoes
mutante ncap/repeticoes.py "${WORK}/rep_so_veredito.py" \
    "    consistente = not problemas
" "    consistente = not [p for p in problemas if 'V_impact' not in p and 'passo do impacto' not in p]
"
negativo_pytest "compara V_impact e passo (mutante: só o veredito)" rep_so_veredito \
    "test_v_impacto_longe_da_mediana_nao_e_consistente test_passo_longe_da_mediana_nao_e_consistente test_divergencia_sai_com_1" \
    tests/ncap/test_ncap_repeticoes.py REPETICOES_PATH="${WORK}/rep_so_veredito.py"
mutante ncap/repeticoes.py "${WORK}/rep_sem_cheia.py" "    if validos and not all(cheias):" "    if False:"
negativo_pytest "pronto exige velocidade cheia (mutante: não confere)" rep_sem_cheia \
    "test_reprovado_com_reducao_de_velocidade_nao_e_pronto" \
    tests/ncap/test_ncap_repeticoes.py REPETICOES_PATH="${WORK}/rep_sem_cheia.py"

echo; echo "== 5. servidor (tempo no ar e CPU) e config (PROPOSTA)"
esperar "servidor.estado com o uso do binário" pytest_com tests/ncap/test_ncap_servidor.py servidor
mutante ncap/servidor.py "${WORK}/servidor_sem_uso.py" '"uso": uso(pid, comando_ps)}' '"uso": None}'
negativo_pytest "estado registra o uso (mutante: sem o uso)" servidor_sem_uso \
    "test_estado test_estado_chama_o_ps_com_o_pid_do_binario" \
    tests/ncap/test_ncap_servidor.py SERVIDOR_PATH="${WORK}/servidor_sem_uso.py"
esperar "config: constantes do protocolo e PROPOSTAs" pytest_com tests/ncap/test_ncap_config.py config
mutante ncap/config.py "${WORK}/config_sem_proposta.py" \
    "CCRS_PARADO_KMH = 0.1         # PROPOSTA: abaixo" "CCRS_PARADO_KMH = 0.1         # abaixo"
negativo_pytest "CCRS_PARADO_KMH marcado como PROPOSTA (mutante: sem a marca)" config_sem_proposta \
    "test_escolhas_nossas_estao_marcadas_como_proposta" \
    tests/ncap/test_ncap_config.py CONFIG_PATH="${WORK}/config_sem_proposta.py"

echo; echo "== 6. com o servidor do CARLA (localhost:2000) e o vcan0"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings(); w.wait_for_tick(5.0)
n = sum(1 for a in w.get_actors() if a.type_id.startswith(("vehicle.", "sensor.")))
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1], "atores=%d" % n)' 2>/dev/null
}
# feat/gravacao-replay: um servidor COM janela (UP_NCAP_JANELA=1) não vale para validar
# (o tick passa a medir a renderização): a seção do CARLA falha com a instrução e não roda.
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
if servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): as validações exigem o servidor sem janela; a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1; then
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    esperar "servidor assíncrono, no Town04 e sem vehicle/sensor antes (${ANTES})" \
        test "${ANTES}" = "False None False Town04 atores=0"
    pytest_carla() { "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ -v > "${EVID}/pytest_carla.txt" 2>&1; }
    esperar "pytest -m carla (CCRs reprova em velocidade cheia, alvo na faixa vizinha inválido, Etapas 1 e 2)" pytest_carla
    tail -1 "${EVID}/pytest_carla.txt"

    # Pronto quando: 5 repetições, todas reprovadas em velocidade cheia, mesmo resultado
    REP="${EVID}/repeticoes"; rm -rf "${REP}"; mkdir -p "${REP}"
    timeout 900 "${PY}" -m ncap.repeticoes --velocidade 50 --n 5 --saida "${REP}" > "${REP}/terminal.txt" 2>&1
    RC_REP=$?
    cat "${REP}/terminal.txt"
    esperar "Pronto quando: 5 repetições do CCRs a 50 km/h, reprovado em velocidade cheia, mesmo resultado (rc=${RC_REP})" \
        test "${RC_REP}" -eq 0
    confere_execucoes() {
        "${PY}" - "${REP}" <<'PYEOF'
import json, sys
ok = True
for i in range(5):
    r = json.load(open("%s/repeticoes-ccrs-50kmh-%d.json" % (sys.argv[1], i), encoding="utf-8"))
    c, d1 = r["ccrs"], r["criterio_laco"]
    lat = max(abs(c["tolerancias"]["lateral"]["min"]), abs(c["tolerancias"]["lateral"]["max"]))
    v = c["tolerancias"]["velocidade"]
    print("  repetição %d: erro lateral máx %.4f m | v de T0 ao impacto %.2f a %.2f km/h | D1 %s "
          "(laço p99 %.2f ms, máx %.2f ms, > passo %d) | servidor no ar %s s"
          % (i, lat, v["min"], v["max"], "ok" if d1["ok"] else "REPROVADA", d1["itens"]["p99"]["valor"],
             d1["itens"]["maximo"]["valor"], d1["itens"]["acima_do_passo"]["valor"],
             (r["servidor"].get("uso") or {}).get("no_ar_s", "?")))
    ok = ok and lat <= 0.03 and v["ok"] and d1["ok"]
sys.exit(0 if ok else 1)
PYEOF
    }
    esperar "erro lateral <= 0,03 m com steer = 0, PI em [v, v + 1] desde o T0 e D1 em todas" confere_execucoes
    # negativos com os JSON reais: o comparador tem que pegar a divergência e a redução
    compara_alterado() {   # compara_alterado CAMPO VALOR: altera a repetição 4 e roda o comparador
        "${PY}" - "${REP}" "$1" "$2" <<'PYEOF'
import json, sys
from ncap import repeticoes
pasta, campo, valor = sys.argv[1], sys.argv[2], float(sys.argv[3])
rs = [json.load(open("%s/repeticoes-ccrs-50kmh-%d.json" % (pasta, i), encoding="utf-8")) for i in range(5)]
imp = rs[4]["ccrs"]["impacto"]
if campo == "v_impacto_kmh":
    imp["v_impacto_kmh"] += valor
else:                                  # redução em todas: V_impact abaixo de v
    for r in rs:
        r["ccrs"]["impacto"]["v_impacto_kmh"] = valor
        r["ccrs"]["impacto_velocidade_cheia"] = 50.0 <= valor <= 51.0
c = repeticoes.comparar(rs, 50.0)
sys.exit(0 if c["pronto"] else 1)
PYEOF
    }
    negativo "repetições reais com uma V_impact 0,3 km/h acima" compara_alterado v_impacto_kmh 0.3
    negativo "repetições reais com redução de velocidade (V_impact 45 km/h)" compara_alterado reducao 45

    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta: assíncrono, sem vehicle/sensor (${DEPOIS})" test "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000) ou vcan0 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000) ou vcan0 indisponível: testes 'carla' e repetições não rodaram"
fi

echo; echo "== 7. regressão: cópias do etapa-2.sh (SEM_REGRESSAO=1) e do etapa-1.sh, evidências em etapa-3/regressao-etapa-N/"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1"
else
    for N in 2 1; do
        REG="${EVID}/regressao-etapa-${N}"; rm -rf "${REG}"; mkdir -p "${REG}"
        sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" "validacao/etapa-${N}.sh" \
            > "${WORK}/etapa-${N}-regressao.sh"
        if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-${N}-regressao.sh"; then
            SEM_REGRESSAO=1 bash "${WORK}/etapa-${N}-regressao.sh" > "${REG}/terminal.txt" 2>&1
            RC_E=$?
            grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
            echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
            esperar "etapa-${N}.sh termina com código 0 (rc=${RC_E})" test "${RC_E}" -eq 0
        else
            falha "não consegui redirecionar as evidências da cópia do etapa-${N}.sh"
        fi
    done
fi

echo
echo "servidor (fim): $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
