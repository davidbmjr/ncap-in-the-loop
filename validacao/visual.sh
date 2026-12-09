#!/bin/bash
# =============================================================================
# validacao/visual.sh — verificações da validação visual do CCRs (branch
# feat/gravacao-replay, fora das etapas do ROADMAP) que não precisam de sudo.
#
#   - ncap.run --gravar (recorder com caminho absoluto, stop no finally);
#   - python -m ncap.replay (câmera no ego, T0 e impacto, servidor limpo no fim,
#     código 12 com mapa diferente);
#   - ncap.run --visual (câmera e texto com o que a ECU vê no CAN; D1 não se aplica);
#   - UP_NCAP_JANELA=1 no up_ncap (sandbox com stubs: nada de sudo nem servidor real);
#   - medir_desempenho e etapa-1..4.sh recusam o servidor com janela;
#   - os trechos dos mutantes dos etapa-1..4.sh continuam valendo (conferir_mutantes.py).
#
# Cada verificação positiva tem a negativa (mutante carregado por *_PATH, ou cópia
# do script), que TEM que falhar pelo motivo certo.
#
# A seção do CARLA roda só se o servidor responder em localhost:2000 com o vcan0 e o
# vcan2 (EXIGIR_CARLA=1 transforma a ausência em falha). Ela prova que o --visual e o
# --gravar não mudam a simulação (CCRs 50 km/h: reprovado, 50,4897519399514 km/h no
# passo 1283 nas 4 combinações) e que o replay deixa o servidor limpo. RODE NUM
# SERVIDOR SEM JANELA E RECÉM-INICIADO.
#
# ANTES da seção do CARLA (que liga a renderização no --visual e roda o replay), roda
# uma CÓPIA do etapa-4.sh (que roda as do 3, 2 e 1), com as evidências em
# validacao/evidencias/visual/regressao-etapa-4/: a D1 dela mede o servidor mais novo.
# No fim, só como informação, um "andando" de 5000 passos depois do --visual e do replay,
# comparado com a D1 do início (na 1ª rodada, a D1 depois do --visual reprovou pelo tick). SEM_REGRESSAO=1 pula essa parte;
# SEM_CARLA=1 pula a seção do servidor (só para desenvolvimento: não vale como validação).
#
# Uso:   conda activate n4s_env && bash validacao/visual.sh
# Saída: validacao/evidencias/visual/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/visual"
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

echo "== Visual: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
if [[ "${CONDA_DEFAULT_ENV:-}" != "n4s_env" ]]; then
    # o sandbox do up_ncap e as cópias dos etapa-N.sh recusam sem o n4s_env ativo
    echo "[FALHA] conda ativo: '${CONDA_DEFAULT_ENV:-nenhum}'. Rode: conda activate n4s_env"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"
echo "máquina: $("${PY}" -c 'from ncap import maquina; print(maquina.descrever(maquina.estado()))' 2>&1)"
echo "servidor: $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"
SRV_PID=$(pgrep -f CarlaUE4-Linux-Shipping | head -1)
[[ -n "${SRV_PID}" ]] && echo "servidor: PID ${SRV_PID}, usuário $(ps -o user= -p "${SRV_PID}") (este script: $(id -un))"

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
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider ${teste} -v > "${EVID}/pytest_${tag}.txt" 2>&1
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
T_VISUAL="tests/ncap/test_ncap_visual.py"
T_REPLAY="tests/ncap/test_ncap_replay.py"

# =============================================================================
echo; echo "== 0. pytest tests/ (sem CARLA)"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v -rs > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0
grep -E "^SKIPPED .*(radar|0x201)" "${EVID}/pytest.txt" && falha "testes do radar/painel pulados (falta o radar.dbc?)"

echo; echo "== 1. trechos dos mutantes dos etapa-1..4.sh (a regressão depende deles)"
"${PY}" validacao/conferir_mutantes.py > "${EVID}/conferir_mutantes.txt" 2>&1
rc=$?; cat "${EVID}/conferir_mutantes.txt"
esperar "conferir_mutantes: todos os trechos aparecem 1 vez no código atual" test ${rc} -eq 0
# negativo 1: um trecho que não existe mais (cópia do etapa-4.sh com o trecho do código 10 trocado)
"${PY}" - validacao/etapa-4.sh "${WORK}/etapa-4-trecho-velho.sh" <<'PYEOF'
import sys
s = open(sys.argv[1], encoding="utf-8").read()
t = '"        if not op.sem_radar and not radar_mod.dbc_existe():"'
assert s.count(t) == 1
open(sys.argv[2], "w", encoding="utf-8").write(s.replace(t, '"        if not op.sem_radar and not radar_mod.dbc_existe(caminho):"'))
PYEOF
chk_conferir() { "${PY}" validacao/conferir_mutantes.py "$1" > "${EVID}/conferir_$2.txt" 2>&1 && return 0
                 grep -q "$3" "${EVID}/conferir_$2.txt" && return 1; echo "        (falhou pelo motivo errado)"; return 0; }
negativo "conferir_mutantes pega um trecho que sumiu do código" chk_conferir "${WORK}/etapa-4-trecho-velho.sh" trecho_velho "trecho aparece 0 vez"
# negativo 2: uma chamada que não dá para analisar (variável indefinida) é listada, nunca pulada
{ cat validacao/etapa-4.sh; echo 'mutante ncap/run.py "${WORK}/x.py" "${NAO_DEFINIDA}" "y"'; } > "${WORK}/etapa-4-indefinida.sh"
negativo "conferir_mutantes lista a chamada que não conseguiu analisar" chk_conferir "${WORK}/etapa-4-indefinida.sh" indefinida "não analisado"

echo; echo "== 2. ncap.run --gravar: caminho absoluto, start antes do ego, stop no limpar (também no Ctrl+C)"
esperar "visual e gravação no run.py (mundo falso)" pytest_com "${T_VISUAL}" visual
mutante ncap/run.py "${WORK}/run_sem_stop.py" \
    "            parar_gravacao(client, gravacao, log)" "            pass"
negativo_pytest "stop_recorder no limpar (mutante: não para a gravação)" run_sem_stop \
    "test_gravacao_comeca_antes_do_ego_e_termina_antes_de_destruir test_ctrl_c_encerra_a_gravacao_e_restaura" \
    "${T_VISUAL}" RUN_PATH="${WORK}/run_sem_stop.py"
mutante ncap/run.py "${WORK}/run_caminho_relativo.py" \
    "    return os.path.abspath(arq)" "    return arq"
negativo_pytest "caminho da gravação absoluto (mutante: relativo, iria para o .carla_home/)" run_caminho_relativo \
    "test_caminho_da_gravacao_e_sempre_absoluto" "${T_VISUAL}" RUN_PATH="${WORK}/run_caminho_relativo.py"

echo; echo "== 3. python -m ncap.replay: follow do ego, T0/impacto, mapa (código 12), servidor limpo no fim, painel (texto do --visual refeito do JSON)"
esperar "replay (cliente e mundo falsos)" pytest_com "${T_REPLAY}" replay
mutante ncap/replay.py "${WORK}/replay_keep.py" \
    "            client.stop_replayer(False)      # keep_actors=False" "            client.stop_replayer(True)      # keep_actors=False"
negativo_pytest "stop_replayer(False) (mutante: True, mantém os atores)" replay_keep \
    "test_replay_segue_o_ego_marca_t0_e_impacto_e_termina_limpo test_stop_replayer_sem_manter_os_atores test_ctrl_c_no_meio_para_o_replay_e_limpa test_stop_replayer_false_remove_os_atores_quando_a_limpeza_pelo_id_falha" \
    "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_keep.py"
# o mesmo mutante pelo EFEITO (não pelo argumento): com a limpeza pelo id falhando, só o
# stop_replayer(False) tira os carros; com True eles sobram e o replay sai com 1
negativo_pytest "stop_replayer(False) pelo efeito: limpeza pelo id falhando (mutante: True deixa sobras)" replay_keep_efeito \
    "test_stop_replayer_false_remove_os_atores_quando_a_limpeza_pelo_id_falha" \
    "${T_REPLAY}::test_stop_replayer_false_remove_os_atores_quando_a_limpeza_pelo_id_falha" REPLAY_PATH="${WORK}/replay_keep.py"
mutante ncap/replay.py "${WORK}/replay_sem_destruir.py" \
    "            if novos:" "            if False:"
negativo_pytest "atores deixados pelo replay destruídos pelo id (mutante: não destrói)" replay_sem_destruir \
    "test_replay_segue_o_ego_marca_t0_e_impacto_e_termina_limpo test_ctrl_c_no_meio_para_o_replay_e_limpa test_main_ok_grava_o_resultado" \
    "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_sem_destruir.py"
mutante ncap/replay.py "${WORK}/replay_sem_mapa.py" \
    "    if mapa != atual:" "    if False:"
negativo_pytest "mapa da gravação diferente recusa com 12 (mutante: não confere; faria load_world)" replay_sem_mapa \
    "test_mapa_diferente_recusa_com_12_sem_replay_file" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_sem_mapa.py"
# painel do replay (feat/replay-painel): o texto do --visual refeito do JSON, como o CAN mostrou
mutante ncap/replay.py "${WORK}/replay_painel_sem_atraso.py" \
    '            quadros = ponte.codificar({"VehicleSpeed": serie[i - 1]}, {visual_mod.ID_VELOCIDADE})' \
    '            quadros = ponte.codificar({"VehicleSpeed": serie[i]}, {visual_mod.ID_VELOCIDADE})'
negativo_pytest "painel: velocidade com o atraso de 1 passo do CAN (mutante: serie[i])" replay_painel_sem_atraso \
    "test_painel_velocidade_com_atraso_de_1_passo" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_painel_sem_atraso.py"
mutante ncap/replay.py "${WORK}/replay_painel_sem_segurar.py" \
    "        h = listas.get(i)
" "        h = listas.get(i)
        painel.objetos = painel.objetos if h is not None else []
"
negativo_pytest "painel: o radar segura a última lista entre os ciclos (mutante: só no j exato)" replay_painel_sem_segurar \
    "test_painel_radar_segura_a_ultima_lista_entre_os_ciclos test_painel_quantiza_como_o_can test_painel_sem_dados_ou_sem_radar_dbc" \
    "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_painel_sem_segurar.py"
mutante ncap/replay.py "${WORK}/replay_painel_sem_quantizar.py" \
    '            quadros = radar.quadros_objetos([dict(o) for o in h["objetos"]])' \
    '            quadros = []
            painel.objetos = [(o["x"], o["y"], o["vx"]) for o in h["objetos"]]'
negativo_pytest "painel: DistLong e VrelLong quantizadas pelos quadros (mutante: a verdade do histórico)" replay_painel_sem_quantizar \
    "test_painel_quantiza_como_o_can" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_painel_sem_quantizar.py"
# desenho: redesenhado a cada tick no ego, com a vida padrão do CARLA, 1 quadro (com mais, o texto
# anterior fica para trás no mundo: dois textos, visto na 680M); marcas acima do painel
mutante ncap/replay.py "${WORK}/replay_painel_so_no_bloco.py" \
    "            if 0 <= p < len(textos):" \
    "            if 0 <= p < len(textos) and p // config.VISUAL_TEXTO_PASSOS != bloco_mostrado:"
negativo_pytest "painel: redesenhado a cada tick no ego (mutante: só quando o valor troca)" replay_painel_so_no_bloco \
    "test_replay_redesenha_o_painel_a_cada_tick_no_ego" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_painel_so_no_bloco.py"
mutante ncap/replay.py "${WORK}/replay_painel_vida_longa.py" \
    "                            texto, draw_shadow=True, color=carla.Color(255, 255, 0))   # sem life_time: 1 quadro" \
    "                            texto, draw_shadow=True, color=carla.Color(255, 255, 0), life_time=0.033)   # 2 quadros"
negativo_pytest "painel: vida de 1 quadro, sem life_time (mutante: 2 quadros, o texto anterior fica atrás)" replay_painel_vida_longa \
    "test_replay_redesenha_o_painel_a_cada_tick_no_ego" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_painel_vida_longa.py"
mutante ncap/replay.py "${WORK}/replay_marca_na_altura_do_painel.py" \
    "    z = loc.z + config.VISUAL_TEXTO_ALTURA_M + config.REPLAY_MARCA_ACIMA_M     # acima do painel" \
    "    z = loc.z + config.VISUAL_TEXTO_ALTURA_M     # acima do painel"
negativo_pytest "marcas do T0/impacto acima do painel (mutante: na mesma altura, uma cobre a outra)" replay_marca_na_altura_do_painel \
    "test_replay_redesenha_o_painel_a_cada_tick_no_ego" "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_marca_na_altura_do_painel.py"
mutante ncap/replay.py "${WORK}/replay_marca_uma_vez.py" \
    '                if m["vista"] and agora < m["ate_s"]:      # redesenhada no ego por REPLAY_MARCA_S' \
    '                if m["vista"] and not m["no_mundo"]:      # redesenhada no ego por REPLAY_MARCA_S'
negativo_pytest "marcas redesenhadas no ego por REPLAY_MARCA_S (mutante: uma vez só, fica para trás no mundo)" replay_marca_uma_vez \
    "test_replay_segue_o_ego_marca_t0_e_impacto_e_termina_limpo test_replay_redesenha_o_painel_a_cada_tick_no_ego" \
    "${T_REPLAY}" REPLAY_PATH="${WORK}/replay_marca_uma_vez.py"

echo; echo "== 4. ncap.run --visual, servidor com janela (servidor.py, medir_desempenho)"
mutante ncap/run.py "${WORK}/run_visual_desliga.py" \
    '        op.renderizacao = "manter"' '        op.renderizacao = "desligar"'
negativo_pytest "--visual mantém a renderização (mutante: desliga)" run_visual_desliga \
    "test_visual_forca_renderizacao_e_recusa_realtime_e_desligar test_visual_e_gravacao_nao_mudam_a_simulacao" \
    "${T_VISUAL}" RUN_PATH="${WORK}/run_visual_desliga.py"
mutante ncap/run.py "${WORK}/run_visual_no_laco.py" \
    "            lacos.append(relogio() - inicio_laco)
            if vis:
                vis.passo(i)" "            if vis:
                vis.passo(i)
            lacos.append(relogio() - inicio_laco)"
negativo_pytest "--visual fora do tempo medido do laço (mutante: dentro)" run_visual_no_laco \
    "test_visual_fica_fora_do_tempo_medido_e_d1_nao_se_aplica" "${T_VISUAL}" RUN_PATH="${WORK}/run_visual_no_laco.py"
mutante ncap/visual.py "${WORK}/visual_ttc_sinal.py" \
    "    return dist_long_m / -vrel_long_m_s" "    return dist_long_m / vrel_long_m_s"
negativo_pytest "TTC = DistLong / -VrelLong (mutante: sinal trocado)" visual_ttc_sinal \
    "test_ttc test_painel_le_a_velocidade_e_o_objeto_mais_perto_do_can test_main_visual_mostra_o_que_a_ecu_ve_no_can_e_grava_o_json_ao_lado" \
    "${T_VISUAL}" VISUAL_PATH="${WORK}/visual_ttc_sinal.py"
esperar "servidor.py: janela esperada e com_janela" pytest_com tests/ncap/test_ncap_servidor.py servidor
mutante ncap/servidor.py "${WORK}/servidor_ignora_esperada.py" \
    "        if not janela_esperada:" "        if True:"
negativo_pytest "com janela esperada (--visual), sem aviso (mutante: avisa sempre)" servidor_ignora_esperada \
    "test_com_janela_esperada_nao_avisa_mas_o_resto_continua" tests/ncap/test_ncap_servidor.py \
    SERVIDOR_PATH="${WORK}/servidor_ignora_esperada.py"
esperar "medir_desempenho recusa janela (11), --visual e --gravar" pytest_com tests/ncap/test_ncap_medir.py medir
mutante ncap/medir_desempenho.py "${WORK}/medir_aceita_janela.py" \
    "        if servidor_local.com_janela(processo):" "        if False:"
negativo_pytest "medir_desempenho recusa o servidor com janela (mutante: mede assim mesmo)" medir_aceita_janela \
    "test_recusa_servidor_com_janela_antes_de_medir" tests/ncap/test_ncap_medir.py MEDIR_PATH="${WORK}/medir_aceita_janela.py"
esperar "config: constantes novas marcadas como PROPOSTA" pytest_com tests/ncap/test_ncap_config.py config
chk_help() { "${PY}" -m ncap.run --help > "${EVID}/run_help.txt" 2>&1 && grep -q -- "--visual" "${EVID}/run_help.txt" \
             && grep -q -- "--gravar" "${EVID}/run_help.txt" && "${PY}" -m ncap.replay --help > "${EVID}/replay_help.txt" 2>&1; }
esperar "ncap.run --help mostra --visual e --gravar; ncap.replay --help" chk_help

# guarda de janela nos etapa-N.sh: a função de cada script com um pgrep falso no PATH
STUBS="${WORK}/bin"; mkdir -p "${STUBS}"
printf '#!/bin/bash\necho "${FAKE_PGREP_LINHA}"\n' > "${STUBS}/pgrep_linha"; chmod +x "${STUBS}/pgrep_linha"
COM_JANELA="7 /x/CarlaUE4-Linux-Shipping CarlaUE4 -windowed -ResX=1280 -ResY=720 -quality-level=Low -nosound"
SEM_JANELA="7 /x/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen -quality-level=Low -nosound"
# chk_guarda SCRIPT: a guarda vem antes da seção do CARLA e reconhece o servidor com e sem janela
chk_guarda() {
    local f=$1 def
    def=$(grep '^servidor_com_janela()' "${f}") || return 1
    grep -qE '^(if|elif) servidor_com_janela; then' "${f}" || return 1
    [[ $(grep -nE '^(if|elif) servidor_com_janela; then' "${f}" | cut -d: -f1) -lt \
       $(grep -nE '^(if|elif) porta_aberta' "${f}" | cut -d: -f1) ]] || return 1
    mkdir -p "${WORK}/pg"; cp "${STUBS}/pgrep_linha" "${WORK}/pg/pgrep"
    PATH="${WORK}/pg:${PATH}" FAKE_PGREP_LINHA="${COM_JANELA}" bash -c "PY='${PY}'; ${def}; servidor_com_janela" || return 1
    ! PATH="${WORK}/pg:${PATH}" FAKE_PGREP_LINHA="${SEM_JANELA}" bash -c "PY='${PY}'; ${def}; servidor_com_janela"
}
for N in 1 2 3 4; do
    esperar "etapa-${N}.sh: falha com instrução se o servidor estiver com janela (antes da seção do CARLA)" \
        chk_guarda "validacao/etapa-${N}.sh"
done
# versão de logo antes do commit que criou a guarda (97de34b); o develop já tem a guarda desde 5b49330
git show 97de34b^:validacao/etapa-4.sh > "${WORK}/etapa-4-sem-guarda.sh" 2>/dev/null
negativo "guarda de janela (etapa-4.sh de antes do 97de34b, sem a guarda)" chk_guarda "${WORK}/etapa-4-sem-guarda.sh"

echo; echo "== 5. up_ncap.sh com UP_NCAP_JANELA (sandbox: sudo, ip, pgrep e sleep falsos; servidor falso)"
cat > "${STUBS}/sudo" <<'STUB'
#!/bin/bash
echo "sudo $*" >> "${STUB_LOG}"
exit 0
STUB
cat > "${STUBS}/ip" <<'STUB'
#!/bin/bash
# "link show dev X": X existe e está UP se estiver em FAKE_LINKS; "netns list": vazio
case "$1 $2" in
    "link show") dev="${@: -1}"
        for item in ${FAKE_LINKS:-}; do
            [[ "${item}" == "${dev}" ]] && { echo "9: ${dev}: <NOARP,UP,LOWER_UP> mtu 72 state UNKNOWN"; exit 0; }
        done
        echo "Device \"${dev}\" does not exist." >&2; exit 1 ;;
    "netns list") exit 0 ;;
esac
exit 0
STUB
printf '#!/bin/bash\nexit 1\n' > "${STUBS}/pgrep"          # nenhum processo (nem servidor, nem módulos)
cat > "${STUBS}/sleep" <<'STUB'
#!/bin/bash
d=$(LC_ALL=C awk -v d="${1:-0}" 'BEGIN { printf "%.3f", d * 0.02 }')
exec /usr/bin/sleep "${d}"
STUB
chmod +x "${STUBS}"/*
# servidor falso: grava os argumentos e abre a porta por 3 s (sai sozinho: nada para matar)
cat > "${WORK}/CarlaUE4_falso.sh" <<'SRV'
#!/bin/bash
echo "$*" > "$(dirname "$0")/iniciado.txt"
porta=""; for a in "$@"; do [[ "${a}" == -carla-rpc-port=* ]] && porta=${a#*=}; done
exec python3 -c 'import socket, sys, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8); time.sleep(3)' "${porta}"
SRV
chmod +x "${WORK}/CarlaUE4_falso.sh"
porta_livre() { "${PY}" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
# roda_up ORIGEM TAG [VAR=valor ...]: cópia do up_ncap num sandbox (o REPO dele é o sandbox)
roda_up() {
    local src=$1 tag=$2; shift 2
    local sb="${WORK}/sb_${tag}" porta; porta=$(porta_livre)
    mkdir -p "${sb}/ncap" "${sb}/carla_falso"
    cp "${src}" "${sb}/ncap/up_ncap.sh"; cp ncap/lib_ambiente.sh "${sb}/ncap/"
    echo 'print("Town04")' > "${sb}/ncap/mapa_servidor.py"
    cp "${WORK}/CarlaUE4_falso.sh" "${sb}/carla_falso/CarlaUE4.sh"
    : > "${sb}/sudo.log"
    ( cd "${sb}" && env PATH="${STUBS}:${PATH}" STUB_LOG="${sb}/sudo.log" "FAKE_LINKS=vcan0 vcan2" \
        CARLA_FOLDER_NAME=carla_falso CARLA_PORT="${porta}" UP_NCAP_TIMEOUT=5 "$@" \
        timeout 60 bash ncap/up_ncap.sh < /dev/null > "${sb}/saida.txt" 2>&1 )
    echo $? > "${sb}/rc"; echo "${porta}" > "${sb}/porta"
    cp "${sb}/saida.txt" "${EVID}/up_${tag}_terminal.txt"; echo "rc=$(cat "${sb}/rc")" >> "${EVID}/up_${tag}_terminal.txt"
    [[ -f "${sb}/carla_falso/iniciado.txt" ]] && cp "${sb}/carla_falso/iniciado.txt" "${EVID}/up_${tag}_iniciado.txt"
    return 0
}
chk_args() {   # chk_args TAG "ARGUMENTOS ESPERADOS (sem a porta)" "TEXTO NA SAÍDA"
    local sb="${WORK}/sb_$1"
    [[ "$(cat "${sb}/rc")" -eq 0 ]] && [[ ! -s "${sb}/sudo.log" ]] \
        && [[ "$(cat "${sb}/carla_falso/iniciado.txt")" == "$2 -carla-rpc-port=$(cat "${sb}/porta")" ]] \
        && grep -q "$3" "${sb}/saida.txt"
}
roda_up ncap/up_ncap.sh padrao
esperar "sem UP_NCAP_JANELA: a linha de sempre (-RenderOffScreen -quality-level=Low -nosound)" \
    chk_args padrao "-RenderOffScreen -quality-level=Low -nosound" "Town04, sem janela, Low"
roda_up ncap/up_ncap.sh janela UP_NCAP_JANELA=1
esperar "UP_NCAP_JANELA=1: sem -RenderOffScreen, Low, janela 1280x720, aviso de que as medições recusam" \
    chk_args janela "-windowed -ResX=1280 -ResY=720 -quality-level=Low -nosound" "As medições (medir_desempenho, etapa-N.sh) recusam"
grep -q "Town04" "${WORK}/sb_janela/.carla_home/.config/Epic/CarlaUE4/Saved/Config/LinuxNoEditor/Engine.ini" \
    && ok "UP_NCAP_JANELA=1: o Engine.ini continua com o Town04" || falha "UP_NCAP_JANELA=1: Engine.ini sem o Town04"
roda_up ncap/up_ncap.sh invalido UP_NCAP_JANELA=sim
chk_invalido() { local sb="${WORK}/sb_invalido"; [[ "$(cat "${sb}/rc")" -eq 1 ]] && [[ ! -s "${sb}/sudo.log" ]] \
                 && [[ ! -f "${sb}/carla_falso/iniciado.txt" ]] && grep -q "UP_NCAP_JANELA='sim'" "${sb}/saida.txt"; }
esperar "UP_NCAP_JANELA inválido: código 1, sem sudo e sem servidor" chk_invalido
mutante ncap/up_ncap.sh "${WORK}/up_sempre_offscreen.sh" \
    '        "${ARGS_JANELA[@]}" -quality-level=Low \' '        -RenderOffScreen "${ARGS_JANELA[@]}" -quality-level=Low \'
roda_up "${WORK}/up_sempre_offscreen.sh" mut_offscreen UP_NCAP_JANELA=1
negativo "UP_NCAP_JANELA=1 sem -RenderOffScreen (mutante: mantém)" \
    chk_args mut_offscreen "-windowed -ResX=1280 -ResY=720 -quality-level=Low -nosound" "COM janela"

echo; echo "== 6. regressão: cópia do etapa-4.sh (roda as do 3, 2 e 1), em visual/regressao-etapa-4/ — ANTES do --visual e do replay: a D1 dela mede o servidor ainda sem renderização (na 1ª rodada completa, a D1 depois do --visual reprovou pelo tick)"
if [[ "${SEM_REGRESSAO:-0}" == 1 ]]; then
    pulado "SEM_REGRESSAO=1"
else
    REG="${EVID}/regressao-etapa-4"; rm -rf "${REG}"; mkdir -p "${REG}"
    sed -e "s|^REPO=.*|REPO=\"${REPO}\"|" -e "s|^EVID=.*|EVID=\"${REG}\"|" validacao/etapa-4.sh > "${WORK}/etapa-4-regressao.sh"
    if grep -q "^EVID=\"${REG}\"" "${WORK}/etapa-4-regressao.sh"; then
        bash "${WORK}/etapa-4-regressao.sh" > "${REG}/terminal.txt" 2>&1
        RC_E=$?
        grep -E "^== RESULTADO" "${REG}/resumo_validacao.txt" 2>/dev/null
        echo "  $(grep -c '^\[OK\]' "${REG}/resumo_validacao.txt") [OK], $(grep -c '^\[FALHA\]' "${REG}/resumo_validacao.txt") [FALHA], $(grep -c '^\[PULADO\]' "${REG}/resumo_validacao.txt") [PULADO]"
        for N in 3 2 1; do
            [[ -f "${REG}/regressao-etapa-${N}/resumo_validacao.txt" ]] && echo "  etapa-${N}: $(grep -E '^== RESULTADO' "${REG}/regressao-etapa-${N}/resumo_validacao.txt")"
        done
        esperar "etapa-4.sh (com as cópias do 3, 2 e 1) termina com código 0 (rc=${RC_E})" test "${RC_E}" -eq 0
    else
        falha "não consegui redirecionar as evidências da cópia do etapa-4.sh"
    fi
fi

echo; echo "== 7. com o servidor do CARLA (localhost:2000), o vcan0 e o vcan2: --visual/--gravar não mudam o CCRs; replay limpo"
porta_aberta() { timeout 2 bash -c '</dev/tcp/127.0.0.1/2000' 2>/dev/null; }
estado_servidor() {
    timeout 30 "${PY}" -c 'import carla
c = carla.Client("localhost", 2000); c.set_timeout(10)
w = c.get_world(); s = w.get_settings(); w.wait_for_tick(5.0)
n = sum(1 for a in w.get_actors() if a.type_id.startswith(("vehicle.", "sensor.")))
print(s.synchronous_mode, s.fixed_delta_seconds, s.no_rendering_mode, w.get_map().name.split("/")[-1], "atores=%d" % n)' 2>/dev/null
}
servidor_com_janela() { [[ "$("${PY}" -c 'from ncap import servidor as s; print(s.com_janela(s.estado()))' 2>/dev/null)" == True ]]; }
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: a seção do CARLA não rodou (só para desenvolvimento; não vale como validação)"
elif servidor_com_janela; then
    falha "servidor do CARLA COM janela: esta seção exige o servidor sem janela e recém-iniciado (./ncap/down_ncap.sh && ./ncap/up_ncap.sh)"
elif porta_aberta && ip link show dev vcan0 > /dev/null 2>&1 && ip link show dev vcan2 > /dev/null 2>&1; then
    CARLA_RODOU=1
    ANTES=$(estado_servidor); echo "servidor antes: ${ANTES}"
    esperar "servidor assíncrono, no Town04 e sem vehicle/sensor antes (${ANTES})" \
        test "${ANTES}" = "False None False Town04 atores=0"
    # chk_pytest_visual ARQ: rc 0 não basta (com tudo pulado o rc também é 0): exige passed > 0,
    # nenhum SKIPPED no -rs e nenhum failed/error no resumo final
    chk_pytest_visual() {
        local fim; fim=$(grep -E "^=+ .*(passed|failed|skipped|error).* in [0-9.]+s" "$1" | tail -1)
        [[ "${fim}" =~ ([0-9]+)\ passed ]] && [[ ${BASH_REMATCH[1]} -gt 0 ]] \
            && ! grep -qE "^SKIPPED" "$1" && ! grep -qE "skipped|failed|error" <<< "${fim}"
    }
    pytest_carla() { NCAP_VISUAL_CARLA=1 "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ncap/test_ncap_visual_carla.py -v -s -rs \
                     > "${EVID}/pytest_carla_visual.txt" 2>&1 && chk_pytest_visual "${EVID}/pytest_carla_visual.txt"; }
    esperar "pytest -m carla: CCRs 50 km/h igual nas 4 combinações (V_impact 50,4897519399514, passo 1283) e replay limpo; passed > 0 e nenhum pulado" pytest_carla
    grep -E "^=+ .* in [0-9.]+s" "${EVID}/pytest_carla_visual.txt" | tail -1
    # negativo: sem NCAP_VISUAL_CARLA, todos pulam (sem tocar no servidor), o rc é 0, e a verificação tem que reprovar
    pytest_carla_sem_variavel() { env -u NCAP_VISUAL_CARLA "${PY}" -B -m pytest -p no:cacheprovider -m carla tests/ncap/test_ncap_visual_carla.py -v -rs \
                     > "${EVID}/pytest_carla_visual_sem_variavel.txt" 2>&1 && chk_pytest_visual "${EVID}/pytest_carla_visual_sem_variavel.txt"; }
    negativo "testes visuais com o CARLA têm que passar, não só terminar com rc=0 (sem NCAP_VISUAL_CARLA: todos pulados)" pytest_carla_sem_variavel
    grep -oE "VISUAL: .*" "${EVID}/pytest_carla_visual.txt" | tee "${EVID}/visual_carla_resumo.txt"
    tail -1 "${EVID}/pytest_carla_visual.txt"
    # efeito do gravador no laço (sem o visual): a D1 tem que continuar valendo com o --gravar
    chk_d1_gravar() { grep -E "VISUAL: gravar " "${EVID}/visual_carla_resumo.txt" | grep -q "| D1 ok"; }
    esperar "--gravar sozinho: D1 ok (compare o laço com o da linha 'base')" chk_d1_gravar
    DEPOIS=$(estado_servidor); echo "servidor depois: ${DEPOIS}"
    esperar "servidor de volta: assíncrono, sem vehicle/sensor (${DEPOIS})" test "${DEPOIS}" = "${ANTES}"
elif [[ "${EXIGIR_CARLA:-0}" == 1 ]]; then
    falha "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível (EXIGIR_CARLA=1)"
else
    pulado "servidor do CARLA (localhost:2000), vcan0 ou vcan2 indisponível: seção do CARLA não rodou"
fi


echo; echo "== 8. informação (sem [OK]/[FALHA]): andando 5000 passos DEPOIS do --visual e do replay x a D1 do início"
if [[ "${CARLA_RODOU:-0}" == 1 ]]; then
    "${PY}" -m ncap.run --cenario andando --passos 5000 --json "${EVID}/info_andando_depois_do_visual.json" \
        > "${EVID}/info_andando_depois_do_visual.txt" 2>&1
    echo "  rc=$? (ncap.run --cenario andando --passos 5000, livre)"
    "${PY}" - "${EVID}/info_andando_depois_do_visual.json" "${EVID}/regressao-etapa-4/desempenho/desempenho_andando_livre_10ms.json" <<'PYEOF'
import json, os, sys
for rotulo, arq in (("depois do --visual/replay", sys.argv[1]), ("D1 do início (andando_livre)", sys.argv[2])):
    if not os.path.exists(arq):
        print("  %-30s (sem o arquivo %s)" % (rotulo, arq)); continue
    r = json.load(open(arq, encoding="utf-8"))
    l, uso = r["laco"], (r.get("servidor") or {}).get("uso") or {}
    print("  %-30s laço p99 %.2f ms, máx %.2f ms, %d laços acima do passo | servidor no ar há %s s" % (
        rotulo, l["p99_ms"], l["max_ms"], r["laco_acima_do_passo"], uso.get("no_ar_s", "?")))
PYEOF
else
    echo "  (a seção do CARLA não rodou: nada a medir)"
fi
echo
echo "servidor (fim): $("${PY}" -c 'from ncap import servidor as s; print(s.descrever_uso(s.estado().get("uso")))' 2>&1)"
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em ${EVID#"${REPO}/"}/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em ${EVID#"${REPO}/"}/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
