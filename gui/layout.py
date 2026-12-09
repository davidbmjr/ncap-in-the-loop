"""Cálculos de visualização sem CARLA nem pygame (testáveis em tests/fork_ajustes/test_layout.py).

- tamanho_janela: janela = monitor escolhido × escala, mantendo a proporção dele.
  Antes, as janelas usavam metade da área de trabalho TOTAL (tk winfo_screen*):
  com dois monitores lado a lado (1920x1200 + 1920x1080 = 3840x1200) a janela
  ficava 1920x600, larga demais, e o CARLA (FOV horizontal) perdia o vertical.
- escala_env / monitor_env: leem CARLA_WIN_SCALE, CONTROLS_WIN_SCALE,
  CARLA_WIN_DISPLAY e CONTROLS_WIN_DISPLAY, voltando ao padrão se inválidas.
- CicloPainel: F1/F2/F3 percorrem 100% -> 75% -> 50% -> oculto -> 100%.
- CicloFOV: F4 percorre o FOV da câmera principal 90 -> 110 -> 130 -> 90 graus.
- posicoes_camera_veiculo: posições que o TAB percorre num veículo.
"""
import os


def escala_env(nome, padrao, environ=None):
    """Escala (0 < x <= 1) lida da variável de ambiente NOME; senão, PADRAO."""
    environ = os.environ if environ is None else environ
    bruto = environ.get(nome)
    if bruto is None or bruto.strip() == "":
        return padrao
    try:
        valor = float(bruto.replace(",", "."))
    except ValueError:
        print(f"[layout] {nome}={bruto!r} inválido; usando {padrao}")
        return padrao
    if not 0.0 < valor <= 1.0:
        print(f"[layout] {nome}={bruto!r} fora de (0, 1]; usando {padrao}")
        return padrao
    return valor


def monitor_env(nome, n_monitores, padrao=0, environ=None):
    """Índice do monitor (0..n-1) lido da variável NOME; senão, PADRAO."""
    environ = os.environ if environ is None else environ
    bruto = environ.get(nome)
    if bruto is None or bruto.strip() == "":
        return padrao
    try:
        valor = int(bruto)
    except ValueError:
        print(f"[layout] {nome}={bruto!r} inválido; usando o monitor {padrao}")
        return padrao
    if not 0 <= valor < n_monitores:
        print(f"[layout] {nome}={valor}: só há {n_monitores} monitor(es); usando o monitor {padrao}")
        return padrao
    return valor


def tamanho_janela(tamanhos_monitores, escala, monitor=0):
    """(largura, altura) da janela: o monitor escolhido × escala.

    tamanhos_monitores: lista de (largura, altura), como a de
    pygame.display.get_desktop_sizes(); o índice 0 é o monitor principal.
    """
    if not tamanhos_monitores:
        raise ValueError("nenhum monitor informado")
    if not 0 <= monitor < len(tamanhos_monitores):
        monitor = 0
    largura, altura = tamanhos_monitores[monitor]
    return max(1, int(round(largura * escala))), max(1, int(round(altura * escala)))


class CicloPainel:
    """Estados de um painel: 100% -> 75% -> 50% -> oculto -> 100%."""

    ESTADOS = (1.0, 0.75, 0.5, 0.0)

    def __init__(self, nome):
        self.nome = nome
        self._indice = 0

    @property
    def escala(self):
        return self.ESTADOS[self._indice]

    @property
    def visivel(self):
        return self.escala > 0.0

    @property
    def rotulo(self):
        return "oculto" if not self.visivel else f"{int(round(self.escala * 100))}%"

    def avancar(self):
        self._indice = (self._indice + 1) % len(self.ESTADOS)
        return self.escala

    def notificacao(self):
        return f"{self.nome}: {self.rotulo}"


class CicloFOV:
    """FOV horizontal da câmera principal, em graus: 90 -> 110 -> 130 -> 90."""

    VALORES = (90, 110, 130)

    def __init__(self):
        self._indice = 0

    @property
    def fov(self):
        return self.VALORES[self._indice]

    def avancar(self):
        self._indice = (self._indice + 1) % len(self.VALORES)
        return self.fov

    def notificacao(self):
        return f"FOV da câmera: {self.fov}°"


def posicoes_camera_veiculo(bound_x, bound_y, bound_z):
    """Posições da câmera principal num veículo, na ordem do TAB.

    bound_* = 0,5 m + meia dimensão da caixa do veículo. Devolve tuplas
    (x, y, z, pitch, anexo) em metros e graus; anexo é o nome do
    carla.AttachmentType. Eixos do CARLA: X para a frente, Z para cima.
    """
    return [
        (-2.0 * bound_x, 0.0, 2.0 * bound_z, 8.0, "SpringArmGhost"),     # perseguição
        (-4.5 * bound_x, 0.0, 3.0 * bound_z, -10.0, "SpringArmGhost"),   # perseguição afastada e alta
        (+0.8 * bound_x, 0.0, 1.3 * bound_z, 0.0, "Rigid"),              # capô
        (+1.9 * bound_x, 1.0 * bound_y, 1.2 * bound_z, 0.0, "SpringArmGhost"),
        (-2.8 * bound_x, 0.0, 4.6 * bound_z, 6.0, "SpringArmGhost"),
        (-1.0, -1.0 * bound_y, 0.4 * bound_z, 0.0, "Rigid"),
    ]
