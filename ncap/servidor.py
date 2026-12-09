"""Processo do servidor do CARLA nesta máquina: argumentos e avisos.

O up_ncap.sh reaproveita qualquer CarlaUE4 que já esteja rodando (com janela,
em qualidade Epic...). Os números de desempenho só valem com o servidor sem
janela e em Low: o relatório registra a linha do processo e avisa se não for.

Cada servidor aparece em 2 linhas do "pgrep -af CarlaUE4": o CarlaUE4.sh e o
binário (CarlaUE4-Linux-Shipping). Só as linhas do binário contam.

Etapa 3: o desempenho do servidor cai com o tempo de uso (57 min no ar e o
etapa-2.sh inteiro: p99 do laço de 1,9 para ~8 ms). O estado traz também há
quanto tempo o binário está no ar e a CPU dele (ps -o etimes,pcpu,cputimes).

feat/gravacao-replay: o servidor pode subir COM janela (UP_NCAP_JANELA=1 no up_ncap) para o
--visual e o replay. Nesse caso a falta do -RenderOffScreen é esperada (janela_esperada=True:
vira informação, não aviso); as medições (medir_desempenho, etapa-N.sh) continuam exigindo o
servidor sem janela e usam com_janela() para recusar.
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


def avisos(linhas, porta=PORTA_PADRAO, janela_esperada=False):
    binarios = linhas_binario(linhas)
    if not binarios:
        return ["servidor do CARLA não encontrado nesta máquina (pgrep -af CarlaUE4): "
                "argumentos não conferidos"]
    lista = []
    if len(binarios) > 1:
        lista.append("%d servidores do CARLA rodando nesta máquina" % len(binarios))
    args = binarios[0].split()
    if "-RenderOffScreen" not in args:
        if not janela_esperada:
            lista.append("servidor sem -RenderOffScreen (com janela)")
    qualidade = _valor(args, "-quality-level")
    if (qualidade or "").lower() != "low":
        lista.append("servidor com -quality-level=%s (esperado Low)" % (qualidade or "padrão (Epic)"))
    porta_srv = _valor(args, "-carla-rpc-port")
    if int(porta_srv or PORTA_PADRAO) != porta:
        lista.append("servidor na porta %s, cliente na %d" % (porta_srv or PORTA_PADRAO, porta))
    return lista


def _ps(pid):
    return ["ps", "-o", "etimes=,pcpu=,cputimes=", "-p", str(pid)]


def uso(pid, comando=None):
    """{"pid", "no_ar_s", "cpu_media_pct" (desde a subida), "cpu_s"} ou None."""
    if pid is None:
        return None
    if comando is None:
        comando = _ps(pid)
    elif callable(comando):
        comando = comando(pid)
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=5)
        no_ar, cpu, cpu_s = r.stdout.split()[:3]
        if r.returncode != 0:
            return None
        return {"pid": int(pid), "no_ar_s": int(no_ar), "cpu_media_pct": float(cpu), "cpu_s": int(cpu_s)}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def descrever_uso(u):
    if not u:
        return "tempo no ar desconhecido"
    return ("no ar há %d s (%s min), CPU média %.0f %% desde a subida"
            % (u["no_ar_s"], ("%.1f" % (u["no_ar_s"] / 60.0)).replace(".", ","), u["cpu_media_pct"]))


def com_janela(estado_servidor):
    """True: o binário do servidor local está sem -RenderOffScreen (com janela); False: sem
    janela; None: não deu para conferir (servidor remoto ou não encontrado)."""
    linha = (estado_servidor or {}).get("linha")
    if not linha:
        return None
    return "-RenderOffScreen" not in linha.split()[1:]


def estado(host="localhost", porta=PORTA_PADRAO, comando=("pgrep", "-af", "CarlaUE4"), comando_ps=None,
           janela_esperada=False):
    if host not in LOCAIS:
        return {"processos": [], "linha": None,
                "avisos": ["servidor remoto (%s): argumentos não conferidos" % host], "uso": None}
    linhas = processos(comando)
    binarios = linhas_binario(linhas)
    pid = int(binarios[0].split()[0]) if binarios else None
    return {"processos": linhas, "linha": binarios[0] if binarios else None,
            "avisos": avisos(linhas, porta, janela_esperada), "uso": uso(pid, comando_ps)}
