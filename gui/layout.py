"""Cálculos de visualização sem CARLA nem pygame (testáveis em tests/test_layout.py).

- tamanho_janela: janela = monitor escolhido × escala, mantendo a proporção dele.
  Antes, as janelas usavam metade da área de trabalho TOTAL (tk winfo_screen*):
  com dois monitores lado a lado (1920x1200 + 1920x1080 = 3840x1200) a janela
  ficava 1920x600, larga demais, e o CARLA (FOV horizontal) perdia o vertical.
- escala_env / monitor_env: leem CARLA_WIN_SCALE, CONTROLS_WIN_SCALE,
  CARLA_WIN_DISPLAY e CONTROLS_WIN_DISPLAY, voltando ao padrão se inválidas.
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
