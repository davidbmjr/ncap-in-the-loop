#!/bin/bash
# =============================================================================
# validacao/visualizacao.sh — verificações do branch feat/visualizacao (sem sudo,
# sem CARLA, sem tela).
#
# Cada verificação positiva tem a negativa, que TEM que falhar:
#   - cópias com mutação dos cálculos puros (gui/layout.py etc.);
#   - a versão do arquivo logo antes do commit da mudança (achada pela mensagem).
#
# Uso:   conda activate n4s_env && bash validacao/visualizacao.sh
# Saída: validacao/evidencias/visualizacao/  (código de saída != 0 se algo falhar)
# =============================================================================
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVID="${REPO}/validacao/evidencias/visualizacao"
mkdir -p "${EVID}"
cd "${REPO}" || exit 2

WORK="$(mktemp -d)"
work_seguro() { [[ -n "${WORK:-}" && -d "${WORK}" && "${WORK}" == /tmp/tmp.* ]]; }
limpar_tudo() {
    if work_seguro; then rm -rf "${WORK}"
    else echo "[aviso] WORK='${WORK:-}' não parece do mktemp; rm -rf não executado"; fi
}
trap limpar_tudo EXIT

FALHAS=0
exec > >(tee "${EVID}/resumo.txt") 2>&1

ok()    { echo "[OK]    $*"; }
falha() { echo "[FALHA] $*"; FALHAS=$((FALHAS + 1)); }
esperar() { local nome=$1; shift; if "$@"; then ok "${nome}"; else falha "${nome}"; fi; }
negativo() {
    local nome=$1; shift
    if "$@"; then falha "negativo: '${nome}' passou no caso errado (a verificação não detecta o erro)"
    else ok "negativo: '${nome}' falha no caso errado, como esperado"; fi
}

echo "== Visualização: $(date -Iseconds) | branch $(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD)"

PY="${PYTHON:-${CONDA_PREFIX:-}/bin/python}"
PY_VER="$("${PY}" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if [[ "${PY_VER}" != "3.9" && "${PY_VER}" != "3.10" ]]; then
    echo "[FALHA] Python ${PY_VER:-desconhecido} em ${PY}: o projeto precisa do 3.9 ou 3.10 (carla 0.9.15)."
    echo "        Ative o n4s_env: conda activate n4s_env  (ou PYTHON=/caminho/python3.9)"
    exit 2
fi
echo "Python: ${PY} ($("${PY}" --version 2>&1))"

# versao_antes "MENSAGEM" ARQUIVO DESTINO: o ARQUIVO como era logo antes do commit
# com essa mensagem (antes de o commit existir: o HEAD). Imprime o commit usado.
versao_antes() {
    local ref; ref="$(git log --format=%H -1 --grep="$1")"
    ref="${ref:+${ref}^}"; ref="${ref:-HEAD}"
    git show "${ref}:$2" > "$3" 2>/dev/null || : > "$3"
    git log --format=%h -1 "${ref}"
}

# mutante ORIGEM DESTINO "TRECHO" "TROCA": cópia com uma mutação (o TRECHO tem
# que aparecer exatamente uma vez; senão a mutação é inválida e conta como falha).
mutante() {
    "${PY}" - "$1" "$2" "$3" "$4" <<'EOF'
import sys
origem, destino, trecho, troca = sys.argv[1:5]
s = open(origem, encoding="utf-8").read()
if s.count(trecho) != 1:
    sys.exit("mutação inválida: trecho aparece %d vez(es)" % s.count(trecho))
open(destino, "w", encoding="utf-8").write(s.replace(trecho, troca))
EOF
}

# pytest_com ARQUIVO_DE_TESTE TAG [VAR=valor ...]
pytest_com() {
    local teste=$1 tag=$2; shift 2
    env "$@" "${PY}" -B -m pytest -p no:cacheprovider "${teste}" -v > "${EVID}/pytest_${tag}.txt" 2>&1
}

# =============================================================================
echo; echo "== 0. pytest tests/"
"${PY}" -B -m pytest -p no:cacheprovider tests/ -v > "${EVID}/pytest.txt" 2>&1
rc=$?; tail -1 "${EVID}/pytest.txt"
esperar "pytest tests/ passa" test ${rc} -eq 0

echo; echo "== 1. tamanho das janelas (monitor principal × escala)"
esperar "tamanho_janela/escala_env/monitor_env" pytest_com tests/fork_ajustes/test_layout.py layout
mutante gui/layout.py "${WORK}/layout_area_total.py" \
    "    largura, altura = tamanhos_monitores[monitor]" \
    "    largura, altura = sum(w for w, _ in tamanhos_monitores), max(h for _, h in tamanhos_monitores)"
negativo "janela pelo monitor principal (mutante: área total dos monitores)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_area_total LAYOUT_PATH="${WORK}/layout_area_total.py"
mutante gui/layout.py "${WORK}/layout_sem_faixa.py" \
    "    if not 0.0 < valor <= 1.0:" "    if False:"
negativo "escala fora de (0, 1] volta ao padrão (mutante: sem a checagem)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_sem_faixa LAYOUT_PATH="${WORK}/layout_sem_faixa.py"

chk_janelas_usam_layout() { # CLIENTE CONTROLES: sem tk.winfo_screen*, com tamanho_janela
    ! grep -q "winfo_screen" "$1" "$2" \
        && grep -q "tamanho_janela(" "$1" && grep -q "tamanho_janela(" "$2" \
        && grep -q "CARLA_WIN_SCALE" "$1" && grep -q "CONTROLS_WIN_SCALE" "$2"
}
MSG_JANELAS='feat: janelas no tamanho do monitor principal'
REF_J=$(versao_antes "${MSG_JANELAS}" CARLA_client_module.py "${WORK}/ccm_antes_janelas.py")
versao_antes "${MSG_JANELAS}" vehicle_controls_module.py "${WORK}/vcm_antes_janelas.py" > /dev/null
esperar "cliente e controles medem o monitor (sem tk.winfo_screen*)" \
    chk_janelas_usam_layout CARLA_client_module.py vehicle_controls_module.py
negativo "janelas pelo monitor (contra ${REF_J})" \
    chk_janelas_usam_layout "${WORK}/ccm_antes_janelas.py" "${WORK}/vcm_antes_janelas.py"

echo; echo "== 2. F1/F2/F3: 100% -> 75% -> 50% -> oculto -> 100%, com notificação"
mutante gui/layout.py "${WORK}/layout_sem_oculto.py" \
    "    ESTADOS = (1.0, 0.75, 0.5, 0.0)" "    ESTADOS = (1.0, 0.75, 0.5)"
negativo "ciclo dos painéis passa pelo oculto (mutante: sem o estado oculto)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_sem_oculto LAYOUT_PATH="${WORK}/layout_sem_oculto.py"
esperar "F1/F2/F3 percorrem os estados e a notificação não é apagada no quadro seguinte" \
    pytest_com tests/fork_ajustes/test_teclas_visualizacao.py teclas
MSG_PAINEIS='feat: F1/F2/F3 percorrem 100/75/50%/oculto'
REF_P=$(versao_antes "${MSG_PAINEIS}" gui/keyboard_control.py "${WORK}/kctrl_antes_paineis.py")
negativo "teclas F1/F2/F3 e notificação (contra ${REF_P})" \
    pytest_com tests/fork_ajustes/test_teclas_visualizacao.py teclas_antes_paineis KCTRL_PATH="${WORK}/kctrl_antes_paineis.py"

echo; echo "== 3. F4: FOV da câmera principal 90 -> 110 -> 130 -> 90, na mesma posição"
esperar "CicloFOV" pytest_com tests/fork_ajustes/test_layout.py layout_fov
mutante gui/layout.py "${WORK}/layout_fov_sem_volta.py" \
    "    VALORES = (90, 110, 130)" "    VALORES = (90, 110, 130, 150)"
negativo "FOV volta a 90 depois de 130 (mutante: um valor a mais)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_fov_sem_volta LAYOUT_PATH="${WORK}/layout_fov_sem_volta.py"
esperar "CameraManager recria o sensor com o novo FOV na mesma posição" \
    pytest_com tests/fork_ajustes/test_camera_fov.py camera_fov
mutante gui/camera_manager.py "${WORK}/cammgr_sem_respawn.py" \
    "            self.set_sensor(self.index, notify=False, force_respawn=True)
        self.hud.notification(self.ciclo_fov.notificacao())" \
    "            pass  # mutante: não recria o sensor
        self.hud.notification(self.ciclo_fov.notificacao())"
negativo "F4 recria o sensor (mutante: só muda o blueprint)" \
    pytest_com tests/fork_ajustes/test_camera_fov.py camera_fov_sem_respawn CAMMGR_PATH="${WORK}/cammgr_sem_respawn.py"
MSG_FOV='feat: F4 percorre o FOV da câmera principal'
REF_F=$(versao_antes "${MSG_FOV}" gui/camera_manager.py "${WORK}/cammgr_antes_fov.py")
versao_antes "${MSG_FOV}" gui/keyboard_control.py "${WORK}/kctrl_antes_fov.py" > /dev/null
negativo "CameraManager com FOV (contra ${REF_F})" \
    pytest_com tests/fork_ajustes/test_camera_fov.py camera_fov_antes CAMMGR_PATH="${WORK}/cammgr_antes_fov.py"
negativo "tecla F4 (contra ${REF_F})" \
    pytest_com tests/fork_ajustes/test_teclas_visualizacao.py teclas_antes_fov KCTRL_PATH="${WORK}/kctrl_antes_fov.py"

echo; echo "== 4. TAB: perseguição afastada e alta logo depois da perseguição"
esperar "posicoes_camera_veiculo" pytest_com tests/fork_ajustes/test_layout.py layout_tab
mutante gui/layout.py "${WORK}/layout_tab_perto.py" \
    "(-4.5 * bound_x, 0.0, 3.0 * bound_z, -10.0," "(-1.5 * bound_x, 0.0, 3.0 * bound_z, -10.0,"
negativo "nova posição mais atrás (mutante: x mais perto que a perseguição)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_tab_perto LAYOUT_PATH="${WORK}/layout_tab_perto.py"
mutante gui/layout.py "${WORK}/layout_tab_baixa.py" \
    "(-4.5 * bound_x, 0.0, 3.0 * bound_z, -10.0," "(-4.5 * bound_x, 0.0, 1.0 * bound_z, -10.0,"
negativo "nova posição mais alta (mutante: z abaixo da perseguição)" \
    pytest_com tests/fork_ajustes/test_layout.py layout_tab_baixa LAYOUT_PATH="${WORK}/layout_tab_baixa.py"
esperar "CameraManager usa as 6 posições no TAB" pytest_com tests/fork_ajustes/test_camera_fov.py camera_tab
MSG_TAB='feat: TAB com câmera de perseguição afastada e alta'
REF_T=$(versao_antes "${MSG_TAB}" gui/layout.py "${WORK}/layout_antes_tab.py")
versao_antes "${MSG_TAB}" gui/camera_manager.py "${WORK}/cammgr_antes_tab.py" > /dev/null
negativo "posições do TAB (layout contra ${REF_T})" \
    pytest_com tests/fork_ajustes/test_layout.py layout_antes_tab LAYOUT_PATH="${WORK}/layout_antes_tab.py"
negativo "posições do TAB (CameraManager contra ${REF_T})" \
    pytest_com tests/fork_ajustes/test_camera_fov.py camera_antes_tab CAMMGR_PATH="${WORK}/cammgr_antes_tab.py"

echo; echo "== 5. sudo dos módulos repassa as variáveis de janela"
# chk_sudo_env_janelas ARQUIVO: o SUDO_ENV calculado pelo script (as linhas SUDO_ENV=
# e SUDO_ENV+= executadas num bash à parte) tem as 4 variáveis, e os dois módulos
# sobem com "sudo ${SUDO_ENV}".
chk_sudo_env_janelas() {
    local lista v
    lista=$(bash -c "$(grep -E '^SUDO_ENV\+?=' "$1")"'; echo "${SUDO_ENV}"' 2>/dev/null)
    lista=${lista#--preserve-env=}
    [[ -n "${lista}" ]] || return 1
    for v in CARLA_WIN_SCALE CARLA_WIN_DISPLAY CONTROLS_WIN_SCALE CONTROLS_WIN_DISPLAY; do
        [[ ",${lista}," == *",${v},"* ]] || return 1
    done
    grep -E 'sudo \$\{SUDO_ENV\} .*CARLA_client_module\.py' "$1" > /dev/null \
        && grep -E 'sudo \$\{SUDO_ENV\} .*vehicle_controls_module\.py' "$1" > /dev/null
}
esperar "SUDO_ENV tem CARLA_WIN_SCALE/DISPLAY e CONTROLS_WIN_SCALE/DISPLAY" chk_sudo_env_janelas 1_up_environment.sh
mutante 1_up_environment.sh "${WORK}/1_up_sem_display.sh" ",CONTROLS_WIN_DISPLAY\"" "\""
negativo "SUDO_ENV com as 4 variáveis (mutante: sem CONTROLS_WIN_DISPLAY)" \
    chk_sudo_env_janelas "${WORK}/1_up_sem_display.sh"
MSG_SUDO='fix: SUDO_ENV repassa as variáveis de janela'
REF_S=$(versao_antes "${MSG_SUDO}" 1_up_environment.sh "${WORK}/1_up_antes_sudo.sh")
negativo "SUDO_ENV com as variáveis de janela (contra ${REF_S})" \
    chk_sudo_env_janelas "${WORK}/1_up_antes_sudo.sh"

echo
if [[ ${FALHAS} -eq 0 ]]; then echo "== RESULTADO: tudo passou (evidências em validacao/evidencias/visualizacao/)"
else echo "== RESULTADO: ${FALHAS} falha(s) (evidências em validacao/evidencias/visualizacao/)"; fi
exit $(( FALHAS > 0 ? 1 : 0 ))
