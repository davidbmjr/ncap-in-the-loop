#!/bin/bash
# =============================================================================
# validacao/demos.sh — verificações das demonstrações guiadas (feat/demos):
# ncap/demo_ccrs.sh, ncap/demo_matriz.sh, ncap/lib_demo.sh, ncap/demo_resumo.py
# e validacao/demos_executar.sh.
#
# Sem CARLA: bash -n (e shellcheck, se houver); pytest do demo_resumo; os
# scripts num sandbox com sudo, ip, pgrep, xdg-open, up_ncap/down_ncap e python
# falsos (a ordem dos comandos, os códigos, a troca do servidor e o sudo); e os
# mutantes, que têm que reprovar EXATAMENTE nos cenários esperados.
#
# Com o CARLA (SEM_CARLA=1 pula; na tomada): pede a senha do sudo uma vez e roda
# as 3 demos com --sem-pausa (demo_ccrs, demo_matriz --visual, demo_matriz
# --comparar), conferindo a referência do CCRs 50 (sem a ECU: 50,4897519399514
# km/h no passo 1283; com a ECU: freio no passo 1083, assinatura 874b761ef7ac48d8),
# a situação de 20/50/75 km/h e as duas matrizes idênticas bit a bit. No fim, o
# servidor fica SEM janela.
#
# Uso:   conda activate n4s_env && bash validacao/demos.sh
# Saída: validacao/evidencias/demos/validacao/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/demos/validacao"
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

echo "== Demos: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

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
T_RESUMO="tests/ncap/test_ncap_demo_resumo.py"

# =============================================================================
echo; echo "== 0. sintaxe"
for s in ncap/demo_ccrs.sh ncap/demo_matriz.sh ncap/lib_demo.sh validacao/demos_executar.sh; do
    esperar "bash -n ${s}" bash -n "${s}"
done
if command -v shellcheck > /dev/null 2>&1; then
    esperar "shellcheck nas demos" shellcheck -x -S warning ncap/demo_ccrs.sh ncap/demo_matriz.sh ncap/lib_demo.sh \
        validacao/demos_executar.sh
else
    pulado "shellcheck não instalado"
fi

echo; echo "== 1. ncap/demo_resumo.py (pytest)"
esperar "demo_resumo: situação da matriz, tabela e códigos iguais aos do README" pytest_com "${T_RESUMO}" resumo

mutante ncap/demo_resumo.py "${WORK}/resumo_limite_esperado.py" \
    '    return matriz.situacao(v_kmh, ecu, rc, _ler(arq))' \
    '    s = matriz.situacao(v_kmh, ecu, rc, _ler(arq))
    return (matriz.ESPERADO, s[1]) if s[0] == matriz.LIMITE_BANCADA else s'
negativo_pytest "a demo usa a classificação da matriz (mutante: limite da bancada vira esperado)" resumo_limite \
    "test_situacao_igual_a_da_matriz test_cli_situacao_imprime_situacao_e_motivo test_tabela_impacto_parada_e_freio" \
    "${T_RESUMO}" DEMO_RESUMO_PATH="${WORK}/resumo_limite_esperado.py"

mutante ncap/demo_resumo.py "${WORK}/resumo_sem_130.py" \
    '    130: ("interrompido (Ctrl+C), depois da limpeza", ""),' ''
negativo_pytest "códigos da demo = tabela do README (mutante: sem o 130)" resumo_sem_130 \
    "test_codigos_iguais_aos_da_tabela_do_readme" "${T_RESUMO}" DEMO_RESUMO_PATH="${WORK}/resumo_sem_130.py"

# =============================================================================
echo; echo "== 2. as demos no sandbox (sudo, ip, pgrep, xdg-open, up/down_ncap e python falsos)"
STUBS="${WORK}/bin"; mkdir -p "${STUBS}"
cat > "${STUBS}/sudo" <<'STUB'
#!/bin/bash
# sudo falso: registra; FAKE_SUDO_FALHA=1 recusa o -v; FAKE_SUDO_N_FALHA=K recusa o K-ésimo -n -v
echo "sudo $*" >> "${ORDEM_LOG}"
[[ "$*" == "-v" && "${FAKE_SUDO_FALHA:-0}" == 1 ]] && exit 1
if [[ "$*" == "-n -v" && -n "${FAKE_SUDO_N_FALHA:-}" ]]; then
    n=$(( $(cat "${ORDEM_LOG}.nv" 2>/dev/null || echo 0) + 1 )); echo "${n}" > "${ORDEM_LOG}.nv"
    [[ ${n} -ge ${FAKE_SUDO_N_FALHA} ]] && exit 1
fi
exit 0
STUB
cat > "${STUBS}/ip" <<'STUB'
#!/bin/bash
# ip falso: "link show dev X" acha X se estiver no arquivo LINKS_FILE (uma por linha, UP)
if [[ "$1 $2" == "link show" ]]; then
    dev="${@: -1}"
    grep -qx "${dev}" "${LINKS_FILE}" 2>/dev/null && { echo "9: ${dev}: <NOARP,UP,LOWER_UP> mtu 72 state UNKNOWN"; exit 0; }
    echo "Device \"${dev}\" does not exist." >&2; exit 1
fi
[[ "$1 $2" == "netns list" ]] && exit 0
echo "ip falso: comando inesperado: $*" >&2; exit 0
STUB
cat > "${STUBS}/pgrep" <<'STUB'
#!/bin/bash
# pgrep falso: [-d DELIM] [-a] [-f] PADRÃO, aplicado (ERE) às linhas "PID CMD" da PROC_TABLE
delim=$'\n'; pat=""; lista=0
while [[ $# -gt 0 ]]; do
    case "$1" in -d) delim=$2; shift 2 ;; -af|-fa) lista=1; shift ;; -a) lista=1; shift ;; -f) shift ;; *) pat=$1; shift ;; esac
done
out=()
[[ -f "${PROC_TABLE:-}" ]] && while read -r pid cmd; do
    [[ ${cmd} =~ ${pat} ]] || continue
    if [[ ${lista} -eq 1 ]]; then out+=("${pid} ${cmd}"); else out+=("${pid}"); fi
done < "${PROC_TABLE}"
[[ ${#out[@]} -eq 0 ]] && exit 1
if [[ ${lista} -eq 1 ]]; then printf '%s\n' "${out[@]}"; else (IFS="${delim}"; echo "${out[*]}"); fi
STUB
cat > "${STUBS}/xdg-open" <<'STUB'
#!/bin/bash
echo "xdg-open $*" >> "${ORDEM_LOG}"
STUB
chmod +x "${STUBS}"/*
export STUBS_DIR="${STUBS}"

LINHA_SEM_JANELA="4242 /c/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen -quality-level=Low -nosound -carla-rpc-port=2000"
LINHA_JANELA="4242 /c/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -windowed -ResX=1280 -ResY=720 -quality-level=Low -nosound -carla-rpc-port=2000"
export LINHA_SEM_JANELA LINHA_JANELA

# up_ncap/down_ncap falsos: registram e mudam a PROC_TABLE e os links
# (FAKE_UP_MODO_ERRADO=1: o up deixa o servidor no modo contrário ao pedido)
cat > "${WORK}/up_ncap_falso.sh" <<'STUB'
#!/bin/bash
echo "up JANELA=${UP_NCAP_JANELA:-0}" >> "${ORDEM_LOG}"
j=${UP_NCAP_JANELA:-0}; [[ "${FAKE_UP_MODO_ERRADO:-0}" == 1 ]] && j=$((1 - j))
if [[ ${j} == 1 ]]; then echo "${LINHA_JANELA}" > "${PROC_TABLE}"; else echo "${LINHA_SEM_JANELA}" > "${PROC_TABLE}"; fi
printf 'vcan0\nvcan2\n' > "${LINKS_FILE}"
STUB
cat > "${WORK}/down_ncap_falso.sh" <<'STUB'
#!/bin/bash
echo "down" >> "${ORDEM_LOG}"
: > "${PROC_TABLE}"; : > "${LINKS_FILE}"
STUB

# JSON sintético do run.py (os construtores do test_ncap_matriz.py)
cat > "${WORK}/json_falso.py" <<'PYEOF'
import json, os, sys
sys.path[:0] = [os.environ["REPO_REAL"], os.path.join(os.environ["REPO_REAL"], "tests", "ncap")]
from test_ncap_matriz import json_run
v, ecu, rc, tipo, arq = float(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
com = ecu != "nenhuma"
if tipo == "falha":
    r = json_run("inválido", motivos=["colisão com outro ator antes do alvo"], ecu=com)
elif rc == 8:
    r = json_run("inválido", v_imp=None if com else v + 0.5, cheia=not com, lat=0.17, ecu=com,
                 gap_final=4.04 if com else -0.1)
elif com:
    r = json_run("aprovado", v_imp=None, cheia=False, ecu=True, gap_final=9.2)
else:
    r = json_run(v_imp=v + 0.49)
os.makedirs(os.path.dirname(arq), exist_ok=True)
json.dump(r, open(arq, "w", encoding="utf-8"))
PYEOF
# python falso (o $CONDA_PREFIX/bin/python do sandbox): ncap.run, ncap.replay e ncap.matriz
# registrados e simulados; o resto (ncap.demo_resumo) vai ao python real, com o repo real.
cat > "${WORK}/python_falso" <<'STUB'
#!/bin/bash
if [[ "$1" == "-m" && "$2" =~ ^ncap\.(run|replay|matriz)$ ]]; then
    echo "python $*" >> "${ORDEM_LOG}"
fi
case "$1 $2" in
    "-m ncap.run")
        shift 2; v=""; ecu=nenhuma; arq=""; grav=""
        while [[ $# -gt 0 ]]; do
            case "$1" in --velocidade) v=$2; shift 2 ;; --ecu) ecu=$2; shift 2 ;; --json) arq=$2; shift 2 ;;
                         --gravar) grav=$2; shift 2 ;; *) shift ;; esac
        done
        [[ -z "${arq}" && -n "${grav}" ]] && arq="validacao/evidencias/gravacoes/${grav}.json"
        if [[ "${ecu}" == nenhuma ]]; then var=FAKE_RC_NENHUMA; tvar=FAKE_JSON_NENHUMA; padrao=7
        else var=FAKE_RC_SOFTWARE; tvar=FAKE_JSON_SOFTWARE; padrao=0; fi
        LC_ALL=C awk -v v="${v}" 'BEGIN { exit !(v + 0 >= 70) }' && padrao=8
        rc=${!var:-${padrao}}
        echo "ncap.run falso: rc=${rc}"
        REPO_REAL="${REPO_REAL}" "${PY_REAL}" "${JSON_FALSO}" "${v}" "${ecu}" "${rc}" "${!tvar:-ok}" "${arq}"
        exit "${rc}" ;;
    "-m ncap.replay") exit "${FAKE_RC_REPLAY:-0}" ;;
    "-m ncap.matriz")
        shift 2; saida=""; comparar=0
        while [[ $# -gt 0 ]]; do
            case "$1" in --saida) saida=$2; shift 2 ;; --comparar) comparar=1; shift ;; *) shift ;; esac
        done
        if [[ ${comparar} -eq 1 ]]; then
            echo "RESULTADO: as duas execuções são idênticas"; exit "${FAKE_RC_COMPARAR:-0}"
        fi
        mkdir -p "${saida}" && echo "<html></html>" > "${saida}/matriz.html"
        exit "${FAKE_RC_MATRIZ:-0}" ;;
esac
exec env PYTHONPATH="${REPO_REAL}" "${PY_REAL}" "$@"
STUB
chmod +x "${WORK}/up_ncap_falso.sh" "${WORK}/down_ncap_falso.sh" "${WORK}/python_falso"

# os arquivos das demos copiados para o sandbox (os mutantes trocam estas variáveis)
DEMO_CCRS_SRC=ncap/demo_ccrs.sh
DEMO_MATRIZ_SRC=ncap/demo_matriz.sh
LIB_DEMO_SRC=ncap/lib_demo.sh
EXECUTAR_SRC=validacao/demos_executar.sh

# montar_sb TAG MODO_INICIAL: o sandbox (cópias das demos, falsos, estado do servidor).
# MODO_INICIAL: nenhum|janela|sem_janela. SEM_RADAR_SB=1: sem o radar.dbc.
montar_sb() {
    local tag=$1 modo=$2 sb="${WORK}/sb_$1"
    [[ "${sb}" == "${WORK}"/sb_* ]] || return 1
    rm -rf "${sb}"; mkdir -p "${sb}/ncap/dbc" "${sb}/conda/bin" "${sb}/validacao"
    cp "${DEMO_CCRS_SRC}" "${sb}/ncap/demo_ccrs.sh"; cp "${DEMO_MATRIZ_SRC}" "${sb}/ncap/demo_matriz.sh"
    cp "${LIB_DEMO_SRC}" "${sb}/ncap/lib_demo.sh"; cp ncap/lib_ambiente.sh "${sb}/ncap/lib_ambiente.sh"
    cp "${EXECUTAR_SRC}" "${sb}/validacao/demos_executar.sh"
    cp "${WORK}/up_ncap_falso.sh" "${sb}/ncap/up_ncap.sh"; cp "${WORK}/down_ncap_falso.sh" "${sb}/ncap/down_ncap.sh"
    cp "${WORK}/python_falso" "${sb}/conda/bin/python"
    [[ "${SEM_RADAR_SB:-0}" == 1 ]] || touch "${sb}/ncap/dbc/radar.dbc"
    : > "${sb}/ordem.log"; : > "${sb}/links.txt"; : > "${sb}/proc.txt"
    case "${modo}" in
        janela) echo "${LINHA_JANELA}" > "${sb}/proc.txt"; printf 'vcan0\nvcan2\n' > "${sb}/links.txt" ;;
        sem_janela) echo "${LINHA_SEM_JANELA}" > "${sb}/proc.txt"; printf 'vcan0\nvcan2\n' > "${sb}/links.txt" ;;
    esac
}
# executar_sb TAG SCRIPT [ARGS...]: roda no sandbox, com os stubs na frente do PATH, as
# variáveis do cenário em CENARIO_ENV (array VAR=valor) e o stdin em CENARIO_STDIN
executar_sb() {
    local tag=$1 script=$2 sb="${WORK}/sb_$1"; shift 2
    printf '%s' "${CENARIO_STDIN:-}" > "${sb}/stdin.txt"
    ( cd "${sb}" && env -u DISPLAY -u WAYLAND_DISPLAY PATH="${STUBS}:${PATH}" ORDEM_LOG="${sb}/ordem.log" \
        PROC_TABLE="${sb}/proc.txt" LINKS_FILE="${sb}/links.txt" CONDA_DEFAULT_ENV=n4s_env \
        CONDA_PREFIX="${sb}/conda" PY_REAL="${PY}" REPO_REAL="${REPO}" JSON_FALSO="${WORK}/json_falso.py" \
        DEMO_SAIDA="${sb}/saida" DEMOS_DIR="${sb}/ncap" "${CENARIO_ENV[@]}" \
        timeout 60 bash -c '
            for c in sudo ip pgrep xdg-open; do
                [[ "$(command -v "${c}")" == "${STUBS_DIR}/${c}" ]] || { echo "stub ausente: ${c}"; exit 99; }
            done
            exec bash "$@"' _ "${script}" "$@" < "${sb}/stdin.txt" > "${sb}/saida.txt" 2>&1 )
    echo $? > "${sb}/rc"
    return 0
}
roda_demo() {
    local tag=$1 modo=$2; shift 2
    montar_sb "${tag}" "${modo}" && executar_sb "${tag}" "$@"
}
sb() { echo "${WORK}/sb_$1"; }
rc_de() { cat "$(sb "$1")/rc"; }
# ordem TAG: o ORDEM_LOG sem os caminhos do sandbox
ordem() { sed "s#$(sb "$1")/##g" "$(sb "$1")/ordem.log"; }
saida_tem() { grep -qF -- "$2" "$(sb "$1")/saida.txt"; }

RUN_SEM='python -m ncap.run --cenario ccrs --velocidade 50 --visual --gravar demo-sem-ecu-50'
RUN_COM='python -m ncap.run --cenario ccrs --velocidade 50 --ecu software --visual --gravar demo-com-ecu-50'
REPLAY='python -m ncap.replay demo-com-ecu-50 --fator 0.5 --a-partir t0'

# --- os cenários: cada um roda e se confere (chk_NOME); o nome vai para a lista de falhas ---
cen_sem_conda() {
    CENARIO_ENV=(CONDA_DEFAULT_ENV=base); roda_demo sem_conda janela ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de sem_conda)" == 1 ]] && [[ ! -s "$(sb sem_conda)/ordem.log" ]] && saida_tem sem_conda "n4s_env"
}
cen_sem_radar() {
    CENARIO_ENV=(); SEM_RADAR_SB=1 roda_demo sem_radar sem_janela ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de sem_radar)" == 10 ]] && [[ ! -s "$(sb sem_radar)/ordem.log" ]] && saida_tem sem_radar "radar.dbc" \
        && saida_tem sem_radar "código 10"
}
cen_ccrs_troca() {
    CENARIO_ENV=(); roda_demo ccrs_troca sem_janela ncap/demo_ccrs.sh --sem-pausa
    local esperado; esperado=$(printf '%s\n' "sudo -v" "down" "up JANELA=1" "${RUN_SEM}" "${RUN_COM}" "${REPLAY}")
    [[ "$(rc_de ccrs_troca)" == 0 ]] && [[ "$(ordem ccrs_troca)" == "${esperado}" ]] \
        && saida_tem ccrs_troca "REPROVADO" && saida_tem ccrs_troca "APROVADO" \
        && saida_tem ccrs_troca "parou a 9,20 m do alvo" && saida_tem ccrs_troca "down_ncap.sh && ./ncap/up_ncap.sh"
}
cen_ccrs_reaproveita() {
    CENARIO_ENV=(); roda_demo ccrs_reap janela ncap/demo_ccrs.sh --sem-pausa
    local esperado; esperado=$(printf '%s\n' "${RUN_SEM}" "${RUN_COM}" "${REPLAY}")
    [[ "$(rc_de ccrs_reap)" == 0 ]] && [[ "$(ordem ccrs_reap)" == "${esperado}" ]]
}
cen_ccrs_nenhum() {
    CENARIO_ENV=(); roda_demo ccrs_nenhum nenhum ncap/demo_ccrs.sh --sem-pausa
    local esperado; esperado=$(printf '%s\n' "sudo -v" "up JANELA=1" "${RUN_SEM}" "${RUN_COM}" "${REPLAY}")
    [[ "$(rc_de ccrs_nenhum)" == 0 ]] && [[ "$(ordem ccrs_nenhum)" == "${esperado}" ]]
}
cen_ccrs_75() {
    CENARIO_ENV=(); roda_demo ccrs_75 janela ncap/demo_ccrs.sh --velocidade 75 --sem-pausa
    [[ "$(rc_de ccrs_75)" == 0 ]] && ordem ccrs_75 | grep -qx "python -m ncap.replay demo-com-ecu-75 --fator 0.5 --a-partir t0" \
        && [[ $(grep -c "INVÁLIDO por limite da bancada" "$(sb ccrs_75)/saida.txt") -eq 2 ]] \
        && [[ $(grep -c "limite da bancada" <(sed -n '/Resumo/,$p' "$(sb ccrs_75)/saida.txt")) -eq 2 ]]
}
cen_ccrs_rc13() {
    CENARIO_ENV=(FAKE_RC_SOFTWARE=13); roda_demo ccrs_rc13 janela ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de ccrs_rc13)" == 13 ]] && saida_tem ccrs_rc13 "código 13: ECU sem resposta" \
        && ! ordem ccrs_rc13 | grep -q "ncap.replay"
}
cen_ccrs_falha() {
    CENARIO_ENV=(FAKE_RC_SOFTWARE=8 FAKE_JSON_SOFTWARE=falha); roda_demo ccrs_falha janela ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de ccrs_falha)" == 1 ]] && saida_tem ccrs_falha "resultado fora do esperado (falha)" \
        && ! ordem ccrs_falha | grep -q "ncap.replay"
}
cen_sem_pausa() {
    CENARIO_ENV=(); CENARIO_STDIN=$'s\ns\ns\ns\ns\ns\n'
    roda_demo sem_pausa janela ncap/demo_ccrs.sh --sem-pausa; CENARIO_STDIN=""
    [[ "$(rc_de sem_pausa)" == 0 ]] && ! saida_tem sem_pausa "ENTER para continuar" && ! ordem sem_pausa | grep -qx down
}
cen_pausa_desce() {
    CENARIO_ENV=(); CENARIO_STDIN=$'\n\n\n\ns\n'
    roda_demo pausa_desce janela ncap/demo_ccrs.sh; CENARIO_STDIN=""
    [[ "$(rc_de pausa_desce)" == 0 ]] && [[ "$(ordem pausa_desce | tail -n 1)" == down ]] \
        && [[ $(grep -o "ENTER para continuar" "$(sb pausa_desce)/saida.txt" | wc -l) -eq 4 ]]
}
cen_sudo_falha() {
    CENARIO_ENV=(FAKE_SUDO_FALHA=1); roda_demo sudo_falha sem_janela ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de sudo_falha)" == 1 ]] && [[ "$(ordem sudo_falha)" == "sudo -v" ]]
}
cen_modo_errado() {
    CENARIO_ENV=(FAKE_UP_MODO_ERRADO=1); roda_demo modo_errado nenhum ncap/demo_ccrs.sh --sem-pausa
    [[ "$(rc_de modo_errado)" == 1 ]] && [[ "$(ordem modo_errado)" == "$(printf '%s\n' "sudo -v" "up JANELA=1")" ]] \
        && saida_tem modo_errado "depois da troca"
}
cen_matriz_troca() {
    CENARIO_ENV=(); roda_demo matriz_troca janela ncap/demo_matriz.sh --sem-pausa 20 50
    local esperado; esperado=$(printf '%s\n' "sudo -v" "down" "up JANELA=0" \
        "python -m ncap.matriz --saida saida/matriz-a --velocidades 20 50")
    [[ "$(rc_de matriz_troca)" == 0 ]] && [[ "$(ordem matriz_troca)" == "${esperado}" ]] \
        && saida_tem matriz_troca "Sem tela" && saida_tem matriz_troca "saida/matriz-a/matriz.html"
}
cen_matriz_comparar() {
    CENARIO_ENV=(); roda_demo matriz_comparar sem_janela ncap/demo_matriz.sh --comparar --sem-pausa
    local esperado; esperado=$(printf '%s\n' "python -m ncap.matriz --saida saida/matriz-a" \
        "python -m ncap.matriz --saida saida/matriz-b" "python -m ncap.matriz --comparar saida/matriz-a saida/matriz-b --anotar")
    [[ "$(rc_de matriz_comparar)" == 0 ]] && [[ "$(ordem matriz_comparar)" == "${esperado}" ]]
}
cen_matriz_comparar_difere() {
    CENARIO_ENV=(FAKE_RC_COMPARAR=1); roda_demo comparar_difere sem_janela ncap/demo_matriz.sh --comparar --sem-pausa
    [[ "$(rc_de comparar_difere)" == 1 ]] && saida_tem comparar_difere "as duas execuções diferem"
}
cen_matriz_visual() {
    CENARIO_ENV=(); roda_demo matriz_visual sem_janela ncap/demo_matriz.sh --visual --sem-pausa
    local v l esperado; esperado=$(printf '%s\n' "sudo -v" "down" "up JANELA=1"
        for v in 20 50 75; do
            echo "python -m ncap.run --cenario ccrs --velocidade ${v} --ecu software --visual --json saida/ccrs-${v}kmh-ecu-software.json --ecu-saida saida/ccrs-${v}kmh-ecu-software_ecu"
        done)
    [[ "$(rc_de matriz_visual)" == 0 ]] && [[ "$(ordem matriz_visual)" == "${esperado}" ]] || return 1
    l=$(sed -n '/Resumo/,$p' "$(sb matriz_visual)/saida.txt")
    grep -q "ccrs-20kmh-ecu-software .*esperado" <<< "${l}" && grep -q "ccrs-50kmh-ecu-software .*esperado" <<< "${l}" \
        && grep -q "ccrs-75kmh-ecu-software .*limite da bancada" <<< "${l}"
}
cen_xdg_com_tela() {
    CENARIO_ENV=(DISPLAY=:99); roda_demo xdg sem_janela ncap/demo_matriz.sh --sem-pausa 50
    local i; for i in $(seq 20); do ordem xdg | grep -q "^xdg-open" && break; /usr/bin/sleep 0.05; done
    [[ "$(rc_de xdg)" == 0 ]] && ordem xdg | grep -qx "xdg-open saida/matriz-a/matriz.html"
}
cen_visual_comparar() {
    CENARIO_ENV=(); roda_demo vis_comp janela ncap/demo_matriz.sh --visual --comparar --sem-pausa
    [[ "$(rc_de vis_comp)" == 1 ]] && [[ ! -s "$(sb vis_comp)/ordem.log" ]]
}
# --- o executor da seção do CARLA (validacao/demos_executar.sh), com demos falsas ---
cat > "${WORK}/demo_falsa.sh" <<'STUB'
#!/bin/bash
# demo falsa: registra e deixa o servidor no modo que a demo real deixaria
# (FAKE_DEMO_MODO_ERRADO=ccrs: a demo ccrs deixa o servidor SEM janela)
nome=ccrs; [[ "$(basename "$0")" == demo_matriz.sh ]] && nome=matriz
echo "demo ${nome} $*" >> "${ORDEM_LOG}"
modo=janela; [[ " $* " == *" --comparar "* ]] && modo=sem_janela
[[ "${FAKE_DEMO_MODO_ERRADO:-}" == "${nome}" ]] && modo=sem_janela
if [[ ${modo} == janela ]]; then echo "${LINHA_JANELA}" > "${PROC_TABLE}"; else echo "${LINHA_SEM_JANELA}" > "${PROC_TABLE}"; fi
exit 0
STUB
roda_executor() {
    local tag=$1; shift
    CENARIO_ENV=("$@")
    montar_sb "${tag}" sem_janela
    cp "${WORK}/demo_falsa.sh" "$(sb "${tag}")/ncap/demo_ccrs.sh"; cp "${WORK}/demo_falsa.sh" "$(sb "${tag}")/ncap/demo_matriz.sh"
    executar_sb "${tag}" validacao/demos_executar.sh "$(sb "${tag}")/carla"
}
cen_executor_ok() {
    roda_executor exec_ok
    local esperado; esperado=$(printf '%s\n' "sudo -v" "sudo -n -v" "demo ccrs --sem-pausa" "sudo -n -v" \
        "demo matriz --visual --sem-pausa" "sudo -n -v" "demo matriz --comparar --sem-pausa")
    [[ "$(rc_de exec_ok)" == 0 ]] && [[ "$(ordem exec_ok)" == "${esperado}" ]] \
        && [[ $(grep -c "^\[demo\] .* rc=0 " "$(sb exec_ok)/saida.txt") -eq 3 ]]
}
cen_executor_expirou() {
    roda_executor exec_expirou FAKE_SUDO_N_FALHA=2
    local esperado; esperado=$(printf '%s\n' "sudo -v" "sudo -n -v" "demo ccrs --sem-pausa" "sudo -n -v")
    [[ "$(rc_de exec_expirou)" == 1 ]] && [[ "$(ordem exec_expirou)" == "${esperado}" ]] \
        && saida_tem exec_expirou "a senha do sudo expirou; rode de novo"
}
cen_executor_sudo_falha() {
    roda_executor exec_sudo FAKE_SUDO_FALHA=1
    [[ "$(rc_de exec_sudo)" == 1 ]] && [[ "$(ordem exec_sudo)" == "sudo -v" ]]
}
cen_executor_modo_errado() {
    roda_executor exec_modo FAKE_DEMO_MODO_ERRADO=ccrs
    [[ "$(rc_de exec_modo)" == 1 ]] && ! ordem exec_modo | grep -q "demo matriz" \
        && saida_tem exec_modo "esperado janela"
}

CENARIOS=(sem_conda sem_radar ccrs_troca ccrs_reaproveita ccrs_nenhum ccrs_75 ccrs_rc13 ccrs_falha sem_pausa
          pausa_desce sudo_falha modo_errado matriz_troca matriz_comparar matriz_comparar_difere matriz_visual
          xdg_com_tela visual_comparar executor_ok executor_expirou executor_sudo_falha executor_modo_errado)
declare -A DESCRICAO=(
    [sem_conda]="sem o n4s_env: rc 1, nada roda (nem sudo)"
    [sem_radar]="sem o radar.dbc: rc 10 com a mensagem do código 10, nada roda"
    [ccrs_troca]="demo_ccrs com o servidor SEM janela: sudo -v, down, up com janela, sem ECU, com ECU, replay; tabela no fim"
    [ccrs_reaproveita]="demo_ccrs com o servidor COM janela: reaproveitado (sem sudo, sem down/up)"
    [ccrs_nenhum]="demo_ccrs sem servidor: sudo -v e up com janela (sem down)"
    [ccrs_75]="demo_ccrs a 75 km/h: rc 8 é limite da bancada (explicado), não erro; replay roda"
    [ccrs_rc13]="código inesperado (13): a demo para com o significado do código, sem o replay"
    [ccrs_falha]="situação 'falha' (rc 8 por outro motivo): a demo para com rc 1"
    [sem_pausa]="--sem-pausa: não espera ENTER nem pergunta se desce"
    [pausa_desce]="sem --sem-pausa: 4 pausas e, com 's', desce o servidor no fim"
    [sudo_falha]="sudo -v recusado: rc 1, nenhum down/up"
    [modo_errado]="servidor no modo errado depois do up: rc 1, nenhum ncap.run"
    [matriz_troca]="demo_matriz com o servidor COM janela: sudo -v, down, up SEM janela, ncap.matriz --velocidades; sem tela, só o caminho"
    [matriz_comparar]="demo_matriz --comparar: matriz A, matriz B e --comparar --anotar"
    [matriz_comparar_difere]="demo_matriz --comparar com execuções diferentes: rc 1 e o aviso"
    [matriz_visual]="demo_matriz --visual: servidor com janela, 3 CCRs com a ECU (20 50 75), sem ncap.matriz; 75 = limite da bancada"
    [xdg_com_tela]="demo_matriz com tela: abre o matriz.html com o xdg-open"
    [visual_comparar]="--visual --comparar juntos: recusado (rc 1), nada roda"
    [executor_ok]="executor: sudo -v uma vez, sudo -n -v antes de cada demo, as 3 demos com --sem-pausa"
    [executor_expirou]="executor: senha expirada antes da 2ª demo: rc 1, 'a senha do sudo expirou; rode de novo', nada depois"
    [executor_sudo_falha]="executor: sudo -v recusado: rc 1, nenhuma demo"
    [executor_modo_errado]="executor: servidor no modo errado depois de uma demo: para (rc 1)"
)
# rodar_cenarios: roda todos e imprime os que falharam (um por linha)
rodar_cenarios() {
    local c
    for c in "${CENARIOS[@]}"; do "cen_${c}" > /dev/null 2>&1 || echo "${c}"; done
}

FALHARAM=$(rodar_cenarios)
for c in "${CENARIOS[@]}"; do
    if grep -qx "${c}" <<< "${FALHARAM}"; then
        falha "${DESCRICAO[${c}]} (veja ${EVID}/sandbox_*.txt)"
    else
        ok "${DESCRICAO[${c}]}"
    fi
done
# guarda a saída de cada sandbox nas evidências
for d in "${WORK}"/sb_*; do
    [[ -f "${d}/saida.txt" ]] && { cat "${d}/saida.txt"; echo "rc=$(cat "${d}/rc" 2>/dev/null)"; echo "--- ordem:"; cat "${d}/ordem.log"; } \
        > "${EVID}/sandbox_${d##*/sb_}.txt"
done

# negativo_sh NOME "ESPERADOS" VAR=arquivo...: com o mutante, falham EXATAMENTE os cenários ESPERADOS
negativo_sh() {
    local nome=$1 esperados=$2; shift 2
    local falharam
    falharam=$( (for a in "$@"; do export "${a?}"; done; rodar_cenarios) | sort | tr '\n' ' ')
    local alvo; alvo=$(tr ' ' '\n' <<< "${esperados}" | grep -v '^$' | sort | tr '\n' ' ')
    if [[ -z "${falharam// /}" ]]; then
        falha "negativo: '${nome}' passou no caso errado (os cenários não detectam o erro)"
    elif [[ "${falharam}" == "${alvo}" ]]; then
        ok "negativo: '${nome}' falha exatamente em: ${falharam}"
    else
        falha "negativo: '${nome}' falhou em '${falharam}', esperado '${alvo}'"
    fi
}

echo; echo "== 3. mutantes das demos (cada um reprova exatamente nos cenários esperados)"
mutante ncap/demo_ccrs.sh "${WORK}/ccrs_sem_janela.sh" 'preparar_servidor janela' 'preparar_servidor sem_janela'
negativo_sh "a Demo 1 troca para o servidor COM janela (mutante: pede sem janela)" \
    "ccrs_troca ccrs_reaproveita ccrs_nenhum sem_pausa sudo_falha modo_errado" \
    DEMO_CCRS_SRC="${WORK}/ccrs_sem_janela.sh"

mutante ncap/demo_matriz.sh "${WORK}/matriz_com_janela.sh" 'preparar_servidor sem_janela' 'preparar_servidor janela'
negativo_sh "a matriz roda SEM janela (mutante: com janela)" \
    "matriz_troca matriz_comparar" DEMO_MATRIZ_SRC="${WORK}/matriz_com_janela.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_rc8_erro.sh" '        0|7|8) ;;' '        0|7) ;;'
negativo_sh "rc 8 (limite da bancada) não é erro (mutante: rc 8 para a demo)" \
    "ccrs_75 ccrs_falha matriz_visual" LIB_DEMO_SRC="${WORK}/lib_rc8_erro.sh"

mutante ncap/demo_ccrs.sh "${WORK}/ccrs_sem_ecu.sh" \
    '--velocidade "${V}" --ecu software --visual --gravar "${COM}"' '--velocidade "${V}" --visual --gravar "${COM}"'
negativo_sh "o passo 2 da Demo 1 é com a ECU (mutante: sem --ecu software)" \
    "ccrs_troca ccrs_reaproveita ccrs_nenhum ccrs_rc13 sem_pausa pausa_desce" DEMO_CCRS_SRC="${WORK}/ccrs_sem_ecu.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_nao_para.sh" '           exit "${rc}" ;;' '           ;;'
negativo_sh "código inesperado para a demo (mutante: segue)" "ccrs_rc13" LIB_DEMO_SRC="${WORK}/lib_nao_para.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_pausa_sempre.sh" '    [[ "${SEM_PAUSA}" == 1 ]] && return 0' '    [[ "${SEM_PAUSA}" == 2 ]] && return 0'
negativo_sh "--sem-pausa não espera ENTER (mutante: espera sempre)" "sem_pausa" LIB_DEMO_SRC="${WORK}/lib_pausa_sempre.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_sem_conda.sh" \
    '    if [[ "${CONDA_DEFAULT_ENV:-}" != "${CONDA_ENV_NAME}" || ! -x "${CONDA_PREFIX:-}/bin/python" ]]; then' \
    '    if [[ ! -x "${CONDA_PREFIX:-}/bin/python" ]]; then'
negativo_sh "o n4s_env é conferido (mutante: não confere)" "sem_conda" LIB_DEMO_SRC="${WORK}/lib_sem_conda.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_sem_sudo_v.sh" '    if ! sudo -v; then' '    if false; then'
negativo_sh "sudo -v antes de qualquer down/up (mutante: sem o sudo -v)" \
    "ccrs_troca ccrs_nenhum sudo_falha modo_errado matriz_troca matriz_visual" LIB_DEMO_SRC="${WORK}/lib_sem_sudo_v.sh"

mutante ncap/lib_demo.sh "${WORK}/lib_sem_conferir_modo.sh" '    if [[ "${atual}" != "${pedido}" ]]; then' '    if false; then'
negativo_sh "o modo do servidor é conferido depois da troca (mutante: não confere)" "modo_errado" \
    LIB_DEMO_SRC="${WORK}/lib_sem_conferir_modo.sh"

mutante validacao/demos_executar.sh "${WORK}/executar_sem_renovar.sh" '    if ! sudo -n -v 2> /dev/null; then' '    if false; then'
negativo_sh "senha expirada para a rodada antes da demo (mutante: não renova)" \
    "executor_ok executor_expirou" EXECUTAR_SRC="${WORK}/executar_sem_renovar.sh"

mutante validacao/demos_executar.sh "${WORK}/executar_sem_modo.sh" \
    '    if [[ ${rc} -ne 0 || "${modo}" != "${modo_esperado}" ]]; then' '    if [[ ${rc} -ne 0 ]]; then'
negativo_sh "o executor confere o modo do servidor depois de cada demo (mutante: não confere)" \
    "executor_modo_errado" EXECUTAR_SRC="${WORK}/executar_sem_modo.sh"

# =============================================================================
echo; echo "== 4. as 3 demos com o CARLA (sem pausa)"
if [[ "${SEM_CARLA:-0}" == 1 ]]; then
    pulado "SEM_CARLA=1: a seção do CARLA não roda"
fi
if [[ "${SEM_CARLA:-0}" != 1 ]]; then
    CARLA_EVID="${EVID}/carla"
    [[ "${CARLA_EVID}" == "${EVID}"/carla ]] && rm -rf "${CARLA_EVID}"
    INICIO=$(date +%s)
    bash validacao/demos_executar.sh "${CARLA_EVID}"
    rc_exec=$?
    echo "tempo total das 3 demos: $(( $(date +%s) - INICIO )) s"
    esperar "as 3 demos rodaram até o fim (rc=${rc_exec})" test "${rc_exec}" -eq 0

    chk_ref_ccrs() {
        "${PY}" - <<'PYEOF'
import json
from ncap import repeticoes
g = "validacao/evidencias/gravacoes/"
sem = json.load(open(g + "demo-sem-ecu-50.json", encoding="utf-8"))
com = json.load(open(g + "demo-com-ecu-50.json", encoding="utf-8"))
imp = sem["ccrs"]["impacto"]
a_com = repeticoes.assinatura(com)
print("  sem a ECU: %s, impacto %r km/h no passo %s" % (sem["ccrs"]["veredito"], imp["v_impacto_kmh"], imp["passo"]))
print("  com a ECU: %s, 1º pedido no passo %s, assinatura %s" % (
    com["ccrs"]["veredito"], com["ecu"]["freio"]["primeiro_pedido_passo"], a_com))
ok = (imp["v_impacto_kmh"] == 50.4897519399514 and imp["passo"] == 1283
      and com["ccrs"]["veredito"] == "aprovado" and com["ecu"]["freio"]["primeiro_pedido_passo"] == 1083
      and a_com == "874b761ef7ac48d8")
raise SystemExit(0 if ok else 1)
PYEOF
    }
    esperar "Demo 1: CCRs 50 sem a ECU = 50,4897519399514 km/h no passo 1283; com a ECU = freio no passo 1083, assinatura 874b761ef7ac48d8" chk_ref_ccrs

    chk_visual() {
        "${PY}" - "${CARLA_EVID}/visual" <<'PYEOF'
import json, sys
from ncap import matriz, run
ok = True
for v, esperado in ((20, "esperado"), (50, "esperado"), (75, "limite_bancada")):
    r = json.load(open("%s/ccrs-%dkmh-ecu-software.json" % (sys.argv[1], v), encoding="utf-8"))
    rc = run.CODIGO_VEREDITO[r["ccrs"]["veredito"]]
    sit, motivo = matriz.situacao(float(v), "software", rc, r)
    print("  %d km/h: %s, %s (%s)" % (v, r["ccrs"]["veredito"], sit, motivo))
    ok = ok and sit == esperado
raise SystemExit(0 if ok else 1)
PYEOF
    }
    esperar "Demo 2: 20 e 50 km/h esperado, 75 km/h limite da bancada" chk_visual

    chk_comparar() {
        "${PY}" - "${CARLA_EVID}/comparar" <<'PYEOF'
import json, sys
for d in ("matriz-a", "matriz-b"):
    m = json.load(open("%s/%s/matriz.json" % (sys.argv[1], d), encoding="utf-8"))
    r, rep = m["resumo"], m.get("reprodutibilidade") or {}
    print("  %s: %d casos, %d evitadas com a ECU, %d limite da bancada, falhas %s; idênticas: %s (%s de %s)" % (
        d, r["casos"], r["com_ecu"]["evitadas"], len(r["limite_bancada"]), r["falhas"],
        rep.get("identicas"), rep.get("casos_iguais"), rep.get("casos")))
    if not (r["ok"] and r["casos"] == 30 and rep.get("identicas") and rep.get("casos_iguais") == 30):
        raise SystemExit(1)
PYEOF
    }
    esperar "Demo 3: as duas matrizes (30 casos) sem falha e idênticas bit a bit, anotadas" chk_comparar
    esperar "no fim, o servidor fica SEM janela (pronto para medir)" \
        bash -c 'pgrep -af CarlaUE4-Linux-Shipping | grep -q -- " -RenderOffScreen"'
fi

echo
if [[ ${FALHAS} -eq 0 ]]; then
    echo "RESULTADO: tudo certo"
else
    echo "RESULTADO: ${FALHAS} falha(s)"
fi
exit $(( FALHAS > 0 ))
