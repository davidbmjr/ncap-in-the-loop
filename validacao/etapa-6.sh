#!/bin/bash
# =============================================================================
# validacao/etapa-6.sh — verificações da Etapa 6 (malha fechada: a ECU de AEB
# no laço do run.py, passo travado).
#
# Cada verificação positiva tem a negativa, que TEM que falhar pelo motivo
# certo: cópias com mutação da arbitragem (ARBITRAGEM_PATH), da espera pelo
# 0x0A0 (ELO_ECU_PATH), da malha (MALHA_PATH), do run.py (RUN_PATH), das
# parcelas do laço (ESTAT_PATH), da frenagem (FRENAGEM_PATH), do painel
# (VISUAL_PATH, REPLAY_PATH), do conferir_laco (CONFERIR_LACO_PATH), da ECU
# (AEB_ECU_PATH: órfã) e do down_ncap.sh (DOWN_NCAP_PATH).
#
# "Pronto quando" (ROADMAP): o CCRs da Etapa 3 evita a batida ou reduz a
# velocidade de impacto, e o freio é aplicado no máximo um passo depois do
# pedido (esperado: 0). A ordem radar -> 0x110 é contada pelos timestamps do
# kernel (candump -ta any) com o run.py real e a ECU no laço: tem que dar 0.
#
# Seção do vcan (EXIGIR_VCAN=1 transforma a ausência em falha): ECU órfã e a
# malha ponta a ponta no vcan com a ECU real (mundo falso, sem o CARLA).
#
# Seção do CARLA (servidor SEM janela e RECÉM-INICIADO; EXIGIR_CARLA=1): D1 com
# a ECU (primeiro, com o servidor mais novo), frenagem (DECEL_MAX_CARLA),
# pytest -m carla da malha, CCRs 50 com a ECU (livre e --realtime) com o
# candump e o conferir_laco, o negativo real da ordem antiga, 5 repetições e a
# latência da ECU com carga. Só vale na tomada.
#
# No fim, roda uma CÓPIA do validacao/etapa-5.sh (que roda a do visual.sh, com
# as do 4, 3, 2 e 1), com as evidências em etapa-6/regressao-etapa-5/: prova
# que, sem a ECU, nada mudou. SEM_REGRESSAO=1 pula essa parte e SEM_CARLA=1 pula
# a seção do servidor (só para desenvolvimento: não vale como validação).
#
# Uso:   conda activate n4s_env && bash validacao/etapa-6.sh
# Saída: validacao/evidencias/etapa-6/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/etapa-6"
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

echo "== Etapa 6: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
if [[ "${SEM_REGRESSAO:-0}" != 1 && "${CONDA_DEFAULT_ENV:-}" != "n4s_env" ]]; then
    echo "[FALHA] conda ativo: '${CONDA_DEFAULT_ENV:-nenhum}'. A regressão precisa do n4s_env."
    echo "        Rode: conda activate n4s_env  (ou SEM_REGRESSAO=1)"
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
# sem nenhum teste pulado (o radar.dbc fica fora do git: sem ele, os testes da ECU pulam)
sem_pulados() { ! grep -qE "^SKIPPED" "${EVID}/pytest_$1.txt"; }
T_ARB="tests/ncap/test_ncap_arbitragem.py"
T_MALHA="tests/ncap/test_ncap_malha.py"
T_RADAR="tests/ncap/test_ncap_radar.py"
T_CL="tests/ncap/test_ncap_conferir_laco.py"
T_ESTAT="tests/ncap/test_ncap_estatisticas.py"
T_FREN="tests/ncap/test_ncap_frenagem.py"
T_VISUAL="tests/ncap/test_ncap_visual.py"
T_REPLAY="tests/ncap/test_ncap_replay.py"
T_DOWN="tests/ncap/test_ncap_down_ecu.py"
T_ORFA="tests/ncap/test_ncap_aeb_orfa.py"
T_MALHA_VCAN="tests/ncap/test_ncap_malha_vcan.py"
T_MALHA_CARLA="tests/ncap/test_ncap_malha_carla.py"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA nem vcan) e o radar.dbc fora do git"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v -rs > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
# os pulados por marcador (carla, vcan) rodam nas seções 8 e 10; os outros não podem pular
grep -E "^SKIPPED .*(malha|conferir_laco|aeb_ecu|radar|0x201|visual|replay)" "${EVID}/pytest.txt" \
    | grep -vE "rode com pytest -m (carla|vcan)|NCAP_VISUAL_CARLA=1" \
    && falha "testes da malha/ECU/radar pulados (falta o ncap/dbc/radar.dbc? ele fica fora do git)"
fora_do_git() { [[ -z "$(git ls-files "$1")" ]] && git check-ignore -q --no-index "$1"; }
esperar "ncap/dbc/radar.dbc: git check-ignore passa e git ls-files vem vazio" fora_do_git ncap/dbc/radar.dbc

echo; echo "== 1. arbitragem: freio = max(piloto, ECU), acelerador cortado, conversão pela tabela"
esperar "arbitragem em tabela (max, corte do acelerador, interpolação inversa, saturação)" pytest_com "${T_ARB}" arbitragem
mutante ncap/arbitragem.py "${WORK}/arb_min.py" \
    '    return Controle(0.0, max(freio, freio_ecu), freio_ecu, True)' \
    '    return Controle(0.0, min(freio, freio_ecu), freio_ecu, True)'
negativo_pytest "freio = max(piloto, ECU) (mutante: min)" arb_min \
    "test_arbitragem_em_tabela" "${T_ARB}" ARBITRAGEM_PATH="${WORK}/arb_min.py"
mutante ncap/arbitragem.py "${WORK}/arb_acelerador.py" \
    '    return Controle(0.0, max(freio, freio_ecu), freio_ecu, True)' \
    '    return Controle(acel, max(freio, freio_ecu), freio_ecu, True)'
negativo_pytest "acelerador cortado com o AEB ativo (mutante: o do piloto segue)" arb_acelerador \
    "test_arbitragem_em_tabela" "${T_ARB}" ARBITRAGEM_PATH="${WORK}/arb_acelerador.py"
mutante ncap/arbitragem.py "${WORK}/arb_tabela.py" \
    '            return b0 + (b1 - b0) * (decel - d0) / (d1 - d0)' \
    '            return b1 - (b1 - b0) * (decel - d0) / (d1 - d0)'
negativo_pytest "conversão m/s² -> pedal pela tabela (mutante: interpolação invertida)" arb_tabela \
    "test_arbitragem_em_tabela test_conversao_pela_interpolacao_inversa_saturada_em_1" \
    "${T_ARB}" ARBITRAGEM_PATH="${WORK}/arb_tabela.py"

echo; echo "== 2. a ECU no laço (ECU falsa): espera pelo 0x0A0, timeout (13), duplicados (8), silêncio (15), freio no passo do pedido"
esperar "malha: espera, arbitragem antes do tick, timeout, duplicados, silêncio, ECU filha e códigos" \
    pytest_com "${T_MALHA}" malha
mutante ncap/elo_ecu.py "${WORK}/elo_timeout.py" \
    '                raise EcuSemResposta(passo, contador, self._agora() - a0)' \
    '                return Pedido(contador, False, False, 0, 0.0)'
negativo_pytest "ECU sem resposta reprova com 13 (mutante: timeout ignorado, o laço segue sem pedido)" elo_timeout \
    "test_ecu_que_para_de_responder_reprova_com_13 test_ecu_que_responde_com_o_eco_errado_tambem_estoura_o_timeout test_main_timeout_sai_com_13_e_grava_o_json" \
    "${T_MALHA}" ELO_ECU_PATH="${WORK}/elo_timeout.py"
mutante ncap/elo_ecu.py "${WORK}/elo_eco_velho.py" \
    '            if p.eco == contador:' \
    '            if p.eco in (contador, (contador - 1) % 15):'
negativo_pytest "só o eco do passo atual é resposta (mutante: o eco do passo anterior também vale)" elo_eco_velho \
    "test_eco_de_passo_ja_respondido_na_espera_seguinte_invalida" "${T_MALHA}" ELO_ECU_PATH="${WORK}/elo_eco_velho.py"
mutante ncap/elo_ecu.py "${WORK}/elo_duplicados.py" \
    '        self.ecos_duplicados += 1
' '        pass
'
negativo_pytest "0x0A0 de passo já respondido invalida (mutante: ecos_duplicados ignorado)" elo_duplicados \
    "test_dois_0x0a0_no_mesmo_passo_invalida test_dreno_final_pega_o_duplicado_atrasado test_duplicado_no_ccrs_invalida_o_veredito test_eco_de_passo_ja_respondido_na_espera_seguinte_invalida" \
    "${T_MALHA}" ELO_ECU_PATH="${WORK}/elo_duplicados.py"
mutante ncap/malha.py "${WORK}/malha_meio.py" \
    '        if controle != self.aplicado:
            self.ego.apply_control(self.fabrica_controle(throttle=c.acelerador, steer=0.0, brake=c.freio))
            self.aplicado = controle
' '        self._depois = (controle, c)
' && mutante "${WORK}/malha_meio.py" "${WORK}/malha_depois_do_tick.py" \
    '        self.serie["freio"].append(round(self.aplicado[1], 4))
' '        self.serie["freio"].append(round(self.aplicado[1], 4))
        controle, c = self._depois
        if controle != self.aplicado:
            self.ego.apply_control(self.fabrica_controle(throttle=c.acelerador, steer=0.0, brake=c.freio))
            self.aplicado = controle
'
negativo_pytest "pedido aplicado antes do tick do mesmo passo (mutante: depois do tick, 1 passo de atraso)" malha_depois \
    "test_pedido_vale_no_tick_do_mesmo_passo_com_o_acelerador_cortado test_ccrs_janela_termina_no_primeiro_pedido_de_freio" \
    "${T_MALHA}" MALHA_PATH="${WORK}/malha_depois_do_tick.py"
mutante ncap/run.py "${WORK}/run_sem_silencio.py" \
    '            vistos = elo_ecu.silencio(bus_ecu, config.ECU_SILENCIO_S)' \
    '            vistos = 0'
negativo_pytest "outra ECU respondendo no vcan0 recusa com 15 (mutante: silêncio não conferido)" run_sem_silencio \
    "test_main_outra_ecu_respondendo_recusa_com_15_sem_tocar_no_servidor" "${T_MALHA}" RUN_PATH="${WORK}/run_sem_silencio.py"
mutante ncap/run.py "${WORK}/run_janela.py" \
    'fim_janela=malha.primeiro_pedido if malha else None)' 'fim_janela=None)'
negativo_pytest "janela das tolerâncias termina no 1º pedido de freio (mutante: vai até o impacto)" run_janela \
    "test_ccrs_janela_termina_no_primeiro_pedido_de_freio" "${T_MALHA}" RUN_PATH="${WORK}/run_janela.py"

echo; echo "== 3. ordem radar -> 0x110 no run.py e o conferir_laco (captura sintética)"
esperar "ordem no run.py (barramentos falsos) e conferir_laco (ordem, eco, 0x0A0 a mais, atraso pelo 0x140)" \
    pytest_com "${T_RADAR} ${T_CL}" ordem
esperar "testes da ordem e do conferir_laco não pulados" sem_pulados ordem
mutante ncap/run.py "${WORK}/run_ordem_antiga.py" \
    '            if radar:
                radar.enviar()
            t_radar = relogio()
            if ponte:
                ponte.enviar()         # logo depois do prazo: o jitter fica só no despertar
' '            if ponte:
                ponte.enviar()         # logo depois do prazo: o jitter fica só no despertar
            t_radar = relogio()
            if radar:
                radar.enviar()
'
negativo_pytest "a lista do radar sai antes do 0x110 do mesmo passo (mutante: ordem antiga, ponte -> radar)" run_ordem_antiga \
    "test_run_lista_do_radar_sai_antes_do_0x110_do_mesmo_passo test_captura_do_laco_passa_em_tudo test_main_grava_o_resultado" \
    "${T_RADAR} ${T_CL}" RUN_PATH="${WORK}/run_ordem_antiga.py"
mutante ncap/dut/conferir_laco.py "${WORK}/cl_sem_ordem.py" \
    '            a["ordem"]["depois_do_0x110"] == 0 and a["ordem"]["comparadas"] > 0,' \
    '            a["ordem"]["comparadas"] > 0,'
negativo_pytest "conferir_laco reprova lista depois do 0x110 (mutante: não conta a ordem)" cl_sem_ordem \
    "test_negativo_ordem_antiga_radar_depois_do_0x110" "${T_CL}" CONFERIR_LACO_PATH="${WORK}/cl_sem_ordem.py"

echo; echo "== 4. orçamento de tempo real: laço por parcela e atribuição dos laços acima do passo"
esperar "parcelas (tick, radar, ponte, espera_ecu, resto) e a parcela dominante" pytest_com "${T_ESTAT}" estatisticas
mutante ncap/estatisticas.py "${WORK}/estat_culpa_espera.py" \
    '            acima[max(PARCELAS, key=lambda p: series[p][k])] += 1' \
    '            acima["espera_ecu"] += 1'
negativo_pytest "estouro atribuído à parcela dominante (mutante: culpa sempre a espera pela ECU)" estat_culpa \
    "test_parcelas_separa_tick_espera_ponte_radar_e_resto" "${T_ESTAT}" ESTAT_PATH="${WORK}/estat_culpa_espera.py"

echo; echo "== 5. frenagem (mundo falso): faixa crível (0,8 v0 até 25 km/h), MFDD do UNECE R13-H informativo"
esperar "cenário de frenagem, medir_frenagem (massa pontual) e robustez da parada do CCRs" \
    pytest_com "${T_FREN} tests/ncap/test_ncap_medir_frenagem.py tests/ncap/test_ncap_ccrs.py" frenagem
mutante ncap/frenagem.py "${WORK}/frenagem_faixa_ate_10.py" \
    '            kf = next(k for k in range(k80, len(v)) if v[k] <= v_fim_faixa)' '            kf = k10'
negativo_pytest "faixa crível termina em 25 km/h (mutante: vai até 0,1 v0, com o artefato)" frenagem_faixa \
    "test_faixa_crivel_ignora_o_artefato_abaixo_de_25_kmh" "${T_FREN}" FRENAGEM_PATH="${WORK}/frenagem_faixa_ate_10.py"
mutante ncap/medir_frenagem.py "${WORK}/mf_pelo_mfdd.py" \
    '    pontos = sorted((r["freio"], r["decel_faixa_m_s2"]) for r in resultados' \
    '    pontos = sorted((r["freio"], r["mfdd_m_s2"]) for r in resultados'
negativo_pytest "tabela pela faixa crível (mutante: pelo MFDD)" mf_pelo_mfdd \
    "test_matriz_completa_propoe_a_tabela_a_50_kmh test_desaceleracao_abaixo_do_minimo_pede_decisao test_matriz_pela_linha_de_comando" \
    tests/ncap/test_ncap_medir_frenagem.py MEDIR_FRENAGEM_PATH="${WORK}/mf_pelo_mfdd.py"
mutante ncap/medir_frenagem.py "${WORK}/mf_sem_conferencia.py" \
    '            "ok": rc == 0 and obtida is not None and lim[0] <= obtida <= lim[1]}' '            "ok": rc == 0}'
negativo_pytest "conferência da tabela a ± 15 % (mutante: aceita qualquer desaceleração)" mf_sem_conferencia \
    "test_conferencia_fora_da_tolerancia_pede_decisao test_pedido_parcial_fora_do_alcance_e_so_informativo" \
    tests/ncap/test_ncap_medir_frenagem.py MEDIR_FRENAGEM_PATH="${WORK}/mf_sem_conferencia.py"
mutante ncap/ccrs.py "${WORK}/ccrs_sempre_resiste.py" \
    '            "resiste": gap_final > extra}' '            "resiste": True}'
negativo_pytest "robustez da parada ao artefato (mutante: sempre resiste)" ccrs_sempre_resiste \
    "test_robustez_parada_compara_com_um_carro_real" tests/ncap/test_ncap_ccrs.py CCRS_PATH="${WORK}/ccrs_sempre_resiste.py"
mutante ncap/frenagem.py "${WORK}/frenagem_k80.py" \
    '        k80 = next(k for k in range(k0, len(v)) if v[k] <= 0.8 * v0)' '        k80 = k0'
negativo_pytest "MFDD entre 0,8 v0 e 0,1 v0 (mutante: desde o início da frenagem, com a subida do freio)" frenagem_k80 \
    "test_mede_a_desaceleracao_da_massa_pontual test_run_frenagem_mede_e_descreve test_faixa_crivel_ignora_o_artefato_abaixo_de_25_kmh" \
    "${T_FREN}" FRENAGEM_PATH="${WORK}/frenagem_k80.py"

echo; echo "== 6. painel do --visual e do replay: o 0x0A0 só com a ECU (sem ela, o texto de antes)"
esperar "painel e replay (com e sem a ECU; o replay refaz o texto desenhado)" \
    pytest_com "${T_VISUAL} ${T_REPLAY}" painel
esperar "testes do painel não pulados" sem_pulados painel
sem_mudanca() { git diff --quiet etapa-5 -- "$1"; }
esperar "validacao/visual.sh igual ao da tag etapa-5 (nenhuma expectativa mudou)" sem_mudanca validacao/visual.sh
mutante ncap/visual.py "${WORK}/visual_aeb_sempre.py" \
    '        if self.ecu:
            t += " | " + texto_aeb(self.pedido)' '        t += " | " + texto_aeb(self.pedido)'
negativo_pytest "sem a ECU, o texto do painel não muda (mutante: segmento AEB sempre)" visual_aeb \
    "test_painel_le_a_velocidade_e_o_objeto_mais_perto_do_can test_lista_incompleta_nao_substitui_a_anterior_e_lista_vazia_limpa test_sem_ecu_o_painel_ignora_o_0x0a0_e_o_texto_nao_muda" \
    "${T_VISUAL}" VISUAL_PATH="${WORK}/visual_aeb_sempre.py"
mutante ncap/replay.py "${WORK}/replay_sem_ecu.py" '        if i < len(pedidos):' '        if False:'
negativo_pytest "o replay refaz o 0x0A0 de cada passo (mutante: ignora a série da ECU)" replay_sem_ecu \
    "test_painel_com_a_ecu_refaz_o_0x0a0_de_cada_passo test_painel_com_a_ecu_no_timeout_segura_o_ultimo_pedido" \
    "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_sem_ecu.py"

echo; echo "== 7. down_ncap.sh encerra também a ECU de AEB solta (sem sudo; só processos do teste)"
esperar "bash -n: down_ncap.sh e lib_ambiente.sh" bash -c 'bash -n ncap/down_ncap.sh && bash -n ncap/lib_ambiente.sh'
esperar "pids_aeb_ecu acha só a ECU; o bloco do down_ncap manda SIGINT depois do run e antes do servidor" \
    pytest_com "${T_DOWN}" down
mutante ncap/down_ncap.sh "${WORK}/down_sem_ecu.sh" 'ECU_PIDS=$(pids_aeb_ecu)
' 'ECU_PIDS=
'
negativo_pytest "down_ncap encerra a ECU (mutante: não procura a ECU)" down_sem_ecu \
    "test_bloco_do_down_ncap_encerra_a_ecu_com_sigint test_down_ncap_interrompe_a_ecu_depois_do_run_e_antes_do_servidor test_sem_ecu_o_bloco_nao_faz_nada" \
    "${T_DOWN}" DOWN_NCAP_PATH="${WORK}/down_sem_ecu.sh"

echo; echo "== 7b. controle do ego por apply_batch_sync e repetições bit a bit (achado da 1ª rodada completa)"
T_CTL="tests/ncap/test_ncap_controle.py"
T_REP="tests/ncap/test_ncap_repeticoes.py"
esperar "controle em lote síncrono nos três caminhos (malha, PI, acelerador constante), erro = código 16" \
    pytest_com "${T_CTL}" controle
mutante ncap/controle.py "${WORK}/controle_assincrono.py" \
    '        respostas = self._client.apply_batch_sync([carla.command.ApplyVehicleControl(self._ego.id, controle)], False)
' '        self._ego.apply_control(controle)
        respostas = [type("R", (), {"error": ""})()]
'
negativo_pytest "controle por apply_batch_sync (mutante: volta ao apply_control assíncrono)" controle_assincrono \
    "test_aplica_por_lote_sincrono_sem_tick_e_repassa_o_resto_ao_ego test_resposta_com_erro_ou_sem_resposta_e_falha test_acelerador_constante_do_andando_vai_por_lote test_piloto_pi_sem_a_ecu_vai_por_lote test_malha_com_a_ecu_vai_por_lote_antes_do_tick_do_passo test_servidor_que_nao_aplica_o_controle_sai_com_16" \
    "${T_CTL}" CONTROLE_PATH="${WORK}/controle_assincrono.py"
mutante ncap/controle.py "${WORK}/controle_sem_erro.py" \
    '        if len(respostas or []) != 1 or erros:' '        if False:'
negativo_pytest "resposta do apply_batch_sync conferida (mutante: erro ignorado)" controle_sem_erro \
    "test_resposta_com_erro_ou_sem_resposta_e_falha test_servidor_que_nao_aplica_o_controle_sai_com_16" \
    "${T_CTL}" CONTROLE_PATH="${WORK}/controle_sem_erro.py"
esperar "repetições com a ECU: bit a bit (séries reais divergentes do experimento não são consistentes)" \
    pytest_com "${T_REP}" repeticoes
mutante ncap/repeticoes.py "${WORK}/rep_sem_bit_a_bit.py" '    if diferentes:' '    if False:'
negativo_pytest "repetições com a ECU bit a bit (mutante: só veredito, 1º freio e parada)" rep_sem_bit_a_bit \
    "test_com_ecu_serie_divergente_da_serie_a_nao_e_consistente" "${T_REP}" REPETICOES_PATH="${WORK}/rep_sem_bit_a_bit.py"

echo; echo "== 8. vcan (sem o CARLA): ECU órfã e a malha ponta a ponta com a ECU real"
silencio_vcan() {   # ninguém no vcan0/vcan2 (uma ECU esquecida estragaria as medições seguintes)
    [[ -z "$(timeout 0.5 candump -n 1 any 2>/dev/null)" ]]
}
if ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    esperar "vcan0/vcan2 em silêncio antes (nenhuma ECU ou ncap.run esquecido)" silencio_vcan
    esperar "pytest -m vcan: a ECU sai sozinha quando o pai morre (SIGKILL) e a malha no vcan com a ECU real" \
        pytest_com "-m vcan ${T_ORFA} ${T_MALHA_VCAN}" vcan
    esperar "testes do vcan não pulados" sem_pulados vcan
    grep -E "^=+ .* in [0-9.]+s" "${EVID}/pytest_vcan.txt" | tail -1
    mutante ncap/dut/aeb_ecu.py "${WORK}/ecu_meio.py" \
        '        if not avisar_quando_o_pai_morrer():' '        if False:' \
        && mutante "${WORK}/ecu_meio.py" "${WORK}/ecu_orfa.py" \
        '    if pai_pid is not None and _getppid() != pai_pid:' '    if False:'
    negativo_pytest "a ECU não sobrevive ao pai (mutante: sem o PR_SET_PDEATHSIG e sem o getppid)" ecu_orfa \
        "test_ecu_sai_sozinha_quando_o_pai_morre_com_sigkill" "-m vcan ${T_ORFA}" AEB_ECU_PATH="${WORK}/ecu_orfa.py"
    negativo_pytest "malha no vcan: ordem radar -> 0x110 pelo timestamp do kernel (mutante: ordem antiga)" vcan_ordem_antiga \
        "test_ccrs_com_a_ecu_real_no_vcan" "-m vcan ${T_MALHA_VCAN}" RUN_PATH="${WORK}/run_ordem_antiga.py"
    esperar "vcan0/vcan2 em silêncio depois (nenhuma ECU órfã dos negativos)" silencio_vcan
elif [[ "${EXIGIR_VCAN:-0}" == 1 ]]; then
    falha "vcan0 ou vcan2 indisponível (EXIGIR_VCAN=1): suba os barramentos com ./ncap/up_ncap.sh"
else
    pulado "vcan0 ou vcan2 indisponível: ECU órfã e malha no vcan não conferidas"
fi

echo; echo "== 9. trechos dos mutantes dos etapa-1..6.sh (a regressão depende deles)"
"${PY}" validacao/conferir_mutantes.py > "${EVID}/conferir_mutantes.txt" 2>&1
rc=$?; tail -3 "${EVID}/conferir_mutantes.txt"
esperar "conferir_mutantes: todos os trechos aparecem 1 vez no código atual" test ${rc} -eq 0

echo; echo "== 10. com o servidor do CARLA (localhost:2000), o vcan0 e o vcan2"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings(); w.wait_for_tick(5.0)
n = sum(1 for a in w.get_actors() if a.type_id.startswith(("vehicle.", "sensor.")))
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1], "atores=%d" % n)' 2>/dev/null
}
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
# captura CAP ARQ_JSON TXT ARGS...: candump -ta any gravando durante um ncap.run (ou cópia); rc do run
captura() {
    local cap=$1 json=$2 txt=$3; shift 3
    stdbuf -oL timeout 300 candump -ta any > "${cap}" 2>&1 &
    local cpid=$!
    /usr/bin/sleep 0.5
    timeout 240 "$@" --json "${json}" > "${txt}" 2>&1
    local rc=$?
    /usr/bin/sleep 0.3
    kill -INT "${cpid}" 2>/dev/null       # o candump que este script criou
    wait "${cpid}" 2>/dev/null
    return ${rc}
}
na_tomada_json() { [[ "$("${PY}" -c 'import json, sys
r = json.load(open(sys.argv[1]))
m = r.get("maquina") or {}
if "fonte" in m:      # JSON do run.py: um estado só (o do início)
    print(m["fonte"] == "tomada")
else:                 # resumos do medir_desempenho/latencia_carga: início e fim
    ini, fim = (m.get("inicio") or {}), (m.get("fim") or {})
    print(ini.get("fonte") == "tomada" and fim.get("fonte") in (None, "tomada") and not m.get("mudancas"))' "$1" 2>/dev/null)" == True ]]; }
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: D1 com a ECU, frenagem, CCRs com a ECU, repetições e latência com carga não rodaram (só para desenvolvimento; não vale como validação)"
elif servidor_com_janela; then
    falha "servidor do CARLA COM janela (sem -RenderOffScreen): as validações exigem o servidor sem janela; a seção do CARLA não rodou. Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    esperar "servidor assíncrono, no Town04 e sem vehicle/sensor antes (${ANTES})" \
        test "${ANTES}" = "False None False Town04 atores=0"
    esperar "vcan0/vcan2 em silêncio antes da seção do CARLA" silencio_vcan

    # D1 com a ECU primeiro, com o servidor mais novo (ponte + radar + ECU, uma ECU nova por execução)
    DES="${EVID}/desempenho"; rm -rf "${DES}"; mkdir -p "${DES}"
    timeout 1200 "${PY}" -m ncap.medir_desempenho --ecu software --saida "${DES}" > "${DES}/terminal.txt" 2>&1
    RC_D1=$?
    grep -E "^(servidor|máquina|LAÇO|DECISÃO)|^  (tick|espera|ponte|radar|resto|laço)|espera pelo 0x0A0|ECU software" "${DES}/resumo.txt"
    chk_d1() { test "${RC_D1}" -eq 0 && grep -q "LAÇO: passo de 10 ms confirmado" "${DES}/resumo.txt"; }
    esperar "D1 com a ponte, o radar e a ECU: medir_desempenho --ecu software rc=0 e 'LAÇO: passo de 10 ms confirmado' (rc=${RC_D1})" chk_d1
    espera_folgada() {   # a espera dentro do laço longe do timeout (paro e mostro se passar de 1/3 dele)
        "${PY}" - "${DES}" <<'PYEOF'
import glob, json, os, sys
from ncap import config
limite = config.ECU_TIMEOUT_S * 1000.0 / 3.0
pior = 0.0
for arq in sorted(glob.glob(os.path.join(sys.argv[1], "desempenho_*.json"))):
    e = json.load(open(arq)).get("ecu") or {}
    m = (e.get("espera") or {}).get("max_ms")
    if m is None:
        sys.exit("%s sem a espera pela ECU" % arq)
    pior = max(pior, m)
    print("  %s: espera máx %.3f ms" % (os.path.basename(arq), m))
print("  pior espera %.3f ms (limite para parar e mostrar: %.1f ms = 1/3 do timeout)" % (pior, limite))
sys.exit(0 if 0.0 < pior < limite else 1)
PYEOF
    }
    esperar "espera pelo 0x0A0 no laço: máximo < 1/3 do ECU_TIMEOUT_S em todas as execuções (senão, PARE e mostre)" espera_folgada
    esperar "D1 com a ECU medida na tomada" bash -c "grep -qE 'máquina \(início\): tomada' '${DES}/resumo.txt' && ! grep -q 'mudou durante' '${DES}/resumo.txt'"

    # frenagem: DECEL_MAX_CARLA e a FREIO_DECEL_TABELA (a proposta vai para o resumo; o config não é editado)
    FRE="${EVID}/frenagem"; rm -rf "${FRE}"; mkdir -p "${FRE}"
    timeout 1200 "${PY}" -m ncap.medir_frenagem --saida "${FRE}" > "${FRE}/terminal.txt" 2>&1
    RC_F=$?; cat "${FRE}/resumo.txt" 2>/dev/null | sed 's/^/  /'
    esperar "medir_frenagem: matriz completa, tabela válida, DECEL_MAX >= DECEL_MAX_MINIMA e conferida a 7 m/s² ± 15 % (rc=${RC_F}; 5 = DECIDIR)" test "${RC_F}" -eq 0

    pytest_carla() { "${PY}" -B -m pytest -p no:cacheprovider -m carla "${T_MALHA_CARLA}" -v -s -rs > "${EVID}/pytest_carla.txt" 2>&1; }
    esperar "pytest -m carla: CCRs 50 com a ECU (evita ou reduz, atraso 0), --ecu externa sem ECU = 13, frenagem = DECEL_MAX_CARLA ± tol" pytest_carla
    esperar "testes da malha com o CARLA não pulados" sem_pulados carla
    grep -E "^MALHA:" "${EVID}/pytest_carla.txt" | sed 's/^/  /'
    tail -1 "${EVID}/pytest_carla.txt"

    # Pronto quando com o run.py real: CCRs 50 com a ECU, livre e --realtime, e a captura de tudo
    for MODO in livre realtime; do
        EXTRA=(); [[ "${MODO}" == realtime ]] && EXTRA=(--realtime)
        B="${EVID}/ccrs_ecu_${MODO}"
        captura "${B}_candump.txt" "${B}.json" "${B}.txt" "${PY}" -m ncap.run --cenario ccrs --velocidade 50 \
            --ecu software --ecu-saida "${B}_ecu" "${EXTRA[@]}"
        RC_C=$?
        tail -2 "${B}.txt" | cut -c1-400 | sed 's/^/  /'
        chk_ccrs_ecu() {
            "${PY}" - "$1" <<'PYEOF'
import json, sys
r = json.load(open(sys.argv[1]))
c, e = r["ccrs"], r["ecu"]
imp = c.get("impacto") or {}
print("  %s, V_impact %s, 1º pedido no passo %s, atraso %s, duplicados %d" % (
    c["veredito"], imp.get("v_impacto_kmh"), e["freio"]["primeiro_pedido_passo"], e["freio"]["atraso_passos"],
    e["ecos_duplicados"]))
pa = c.get("parada")
if pa:   # informativo: o "aprovado" contra o artefato do freio do CARLA abaixo de 20 km/h
    print("  parou a %.2f m do alvo; extra de um carro real abaixo de %.0f km/h: %.2f m -> %s" % (
        pa["gap_final_m"], pa["limite_kmh"], pa["extra_m"], "resiste ao artefato" if pa["resiste"] else "OTIMISTA"))
ok = (c["veredito"] == "aprovado" or (c["veredito"] == "reprovado" and not c.get("impacto_velocidade_cheia"))) \
    and e["freio"]["atraso_passos"] == 0 and e["sem_resposta"] is None and e["ecos_duplicados"] == 0
sys.exit(0 if ok else 1)
PYEOF
        }
        esperar "Pronto quando (${MODO}): CCRs 50 com a ECU evita ou reduz o impacto, freio no passo do pedido (rc=${RC_C})" \
            chk_ccrs_ecu "${B}.json"
        "${PY}" -m ncap.dut.conferir_laco "${B}_candump.txt" "${B}.json" --saida "${B}_conferir_laco.json" \
            > "${B}_conferir_laco.txt" 2>&1
        RC_L=$?; sed 's/^/  /' "${B}_conferir_laco.txt"
        esperar "conferir_laco (${MODO}): 0 listas depois do 0x110, um 0x0A0 por 0x110, atraso pelo 0x140 <= 1 (rc=${RC_L}; se a ordem falhar, PARE e mostre)" \
            test "${RC_L}" -eq 0
    done
    esperar "CCRs com a ECU (livre) medido na tomada" na_tomada_json "${EVID}/ccrs_ecu_livre.json"
    # negativo real: o run.py com a ordem antiga (mutante), a ECU real e a captura de verdade
    neg_ordem_real() {
        local B="${EVID}/ccrs_ecu_ordem_antiga"
        PYTHONPATH="${REPO}" captura "${B}_candump.txt" "${B}.json" "${B}.txt" "${PY}" "${WORK}/run_ordem_antiga.py" \
            --cenario ccrs --velocidade 50 --ecu software --ecu-saida "${B}_ecu"
        "${PY}" -m ncap.dut.conferir_laco "${B}_candump.txt" "${B}.json" --saida "${B}_conferir_laco.json" \
            > "${B}_conferir_laco.txt" 2>&1
        local rc=$?
        grep -E "ordem|RESULTADO" "${B}_conferir_laco.txt" | cut -c1-200 | sed 's/^/  /'
        local n; n=$("${PY}" -c 'import json, sys; print(json.load(open(sys.argv[1]))["ordem"]["depois_do_0x110"])' \
            "${B}_conferir_laco.json" 2>/dev/null)
        # "passa" (verificação furada) a menos que reprove pela ordem
        [[ ${rc} -eq 0 || "${n:-0}" -eq 0 ]]
    }
    negativo "ordem radar -> 0x110 com o run.py real (cópia com a ordem antiga; reprova pela contagem do kernel)" neg_ordem_real

    # repetições com a ECU: o mesmo resultado nas 5
    REP="${EVID}/repeticoes"; rm -rf "${REP}"; mkdir -p "${REP}"
    timeout 1800 "${PY}" -m ncap.repeticoes --velocidade 50 --n 5 --ecu software --saida "${REP}" > "${REP}/terminal.txt" 2>&1
    RC_R=$?; tail -8 "${REP}/terminal.txt" | sed 's/^/  /'
    esperar "repeticoes --n 5 --ecu software: resultado bit a bit idêntico nas 5 (série de velocidade e distância final), evita ou reduz (rc=${RC_R})" test "${RC_R}" -eq 0

    # latência da ECU com carga (ociosa, CPU e com o CARLA): informação para o orçamento; só vale na tomada
    LAT="${EVID}/latencia_carga"; rm -rf "${LAT}"; mkdir -p "${LAT}"
    timeout 1800 "${PY}" -m ncap.dut.latencia_carga --saida "${LAT}" > "${LAT}/terminal.txt" 2>&1
    RC_LAT=$?; sed 's/^/  /' "${LAT}/resumo.txt" 2>/dev/null
    esperar "latência da ECU nas três condições (pareamento completo em cada uma; rc=${RC_LAT})" test "${RC_LAT}" -eq 0
    esperar "vcan0/vcan2 em silêncio no fim (nenhuma ECU órfã)" silencio_vcan

    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta: assíncrono, sem vehicle/sensor (${DEPOIS})" test "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível: a seção do CARLA não rodou"
fi

echo; echo "== 11. regressão: cópia do etapa-5.sh (roda a do visual.sh, com as do 4, 3, 2 e 1), em etapa-6/regressao-etapa-5/"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1 (só para desenvolvimento: a etapa não está validada sem a regressão)"
else
    REG="${EVID}/regressao-etapa-5"; rm -rf "${REG}"; mkdir -p "${REG}"
    sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" validacao/etapa-5.sh > "${WORK}/etapa-5-regressao.sh"
    if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-5-regressao.sh"; then
        bash "${WORK}/etapa-5-regressao.sh" > "${REG}/terminal.txt" 2>&1
        RC_5=$?
        grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
        echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
        V="${REG}/regressao-visual"
        [[ -f "${V}/resumo_validacao.txt" ]] && echo "  visual: $(grep -E '^== RESULTADO' "${V}/resumo_validacao.txt")"
        [[ -f "${V}/regressao-etapa-4/resumo_validacao.txt" ]] && echo "  etapa-4: $(grep -E '^== RESULTADO' "${V}/regressao-etapa-4/resumo_validacao.txt")"
        for N in 3 2 1; do
            [[ -f "${V}/regressao-etapa-4/regressao-etapa-${N}/resumo_validacao.txt" ]] && \
                echo "  etapa-${N}: $(grep -E '^== RESULTADO' "${V}/regressao-etapa-4/regressao-etapa-${N}/resumo_validacao.txt")"
        done
        esperar "etapa-5.sh (com as cópias do visual, 4, 3, 2 e 1) termina com código 0 (rc=${RC_5})" test "${RC_5}" -eq 0
    else
        falha "não consegui redirecionar as evidências da cópia do etapa-5.sh"
    fi
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
