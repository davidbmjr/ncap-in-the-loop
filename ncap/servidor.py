"""Processo do servidor do CARLA nesta máquina: argumentos e avisos.

O up_ncap.sh reaproveita qualquer CarlaUE4 que já esteja rodando (com janela,
em qualidade Epic...). Os números de desempenho só valem com o servidor sem
janela e em Low: o relatório registra a linha do processo e avisa se não for.

Cada servidor aparece em 2 linhas do "pgrep -af CarlaUE4": o CarlaUE4.sh e o
binário (CarlaUE4-Linux-Shipping). Só as linhas do binário contam.
"""
import os
import subprocess

BINARIO = "CarlaUE4-Linux-Shipping"
PORTA_PADRAO = 2000           # padrão do CARLA quando não há -carla-rpc-port
LOCAIS = ("localhost", "127.0.0.1", "::1")


def processos(comando=("pgrep", "-af", "CarlaUE4")):
    """Linhas "PID linha de comando" (lista vazia se não houver servidor)."""
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return [l for l in r.stdout.splitlines() if _tipo(l)]


def _tipo(linha):
    """"binario", "script" ou None, pelo EXECUTÁVEL da linha "PID argv0 argv1 ...".

    Não basta o texto aparecer na linha: um shell, editor ou grep com
    "CarlaUE4" nos argumentos não é um servidor.
    """
    partes = linha.split()
    if len(partes) < 2:
        return None
    exe = os.path.basename(partes[1])
    if exe == BINARIO:
        return "binario"
    if exe == "CarlaUE4.sh" or (exe in ("sh", "bash", "dash") and len(partes) > 2
                                and os.path.basename(partes[2]) == "CarlaUE4.sh"):
        return "script"
    return None


def linhas_binario(linhas):
    return [l for l in linhas if _tipo(l) == "binario"]


def _valor(args, opcao):
    valores = [a.split("=", 1)[1] for a in args if a.lower().startswith(opcao.lower() + "=")]
    return valores[-1] if valores else None


def avisos(linhas, porta=PORTA_PADRAO):
    binarios = linhas_binario(linhas)
    if not binarios:
        return ["servidor do CARLA não encontrado nesta máquina (pgrep -af CarlaUE4): "
                "argumentos não conferidos"]
    lista = []
    if len(binarios) > 1:
        lista.append("%d servidores do CARLA rodando nesta máquina" % len(binarios))
    args = binarios[0].split()
    if "-RenderOffScreen" not in args:
        lista.append("servidor sem -RenderOffScreen (com janela)")
    qualidade = _valor(args, "-quality-level")
    if (qualidade or "").lower() != "low":
        lista.append("servidor com -quality-level=%s (esperado Low)" % (qualidade or "padrão (Epic)"))
    porta_srv = _valor(args, "-carla-rpc-port")
    if int(porta_srv or PORTA_PADRAO) != porta:
        lista.append("servidor na porta %s, cliente na %d" % (porta_srv or PORTA_PADRAO, porta))
    return lista


def estado(host="localhost", porta=PORTA_PADRAO, comando=("pgrep", "-af", "CarlaUE4")):
    if host not in LOCAIS:
        return {"processos": [], "linha": None,
                "avisos": ["servidor remoto (%s): argumentos não conferidos" % host]}
    linhas = processos(comando)
    binarios = linhas_binario(linhas)
    return {"processos": linhas, "linha": binarios[0] if binarios else None,
            "avisos": avisos(linhas, porta)}
