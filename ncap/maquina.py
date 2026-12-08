"""Estado da máquina que influencia o desempenho de um notebook.

Tomada ou bateria, governor e EPP da CPU, perfil de energia. Vai para o JSON
e o resumo de cada medição: os números só são reprodutíveis com o mesmo estado.
Tudo é opcional: o que não estiver disponível fica None.
"""
import platform
import subprocess
from pathlib import Path

# o que entra na comparação início x fim (a carga da bateria muda sempre)
CHAVES_ESTADO = ("fonte", "governor", "driver", "epp", "platform_profile", "perfil")


def _ler(caminho):
    try:
        texto = Path(caminho).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return texto or None


def _perfil(comando):
    if not comando:
        return None
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def energia(raiz="/", comando_perfil=("powerprofilesctl", "get")):
    raiz = Path(raiz)
    fontes, baterias = [], []
    ps = raiz / "sys" / "class" / "power_supply"
    if ps.is_dir():
        for d in sorted(ps.iterdir()):
            # scope=Device: bateria de mouse/teclado (ex.: hidpp_battery_0), não do notebook
            if _ler(d / "scope") == "Device":
                continue
            tipo = _ler(d / "type")
            if tipo in ("Mains", "USB"):
                fontes.append(_ler(d / "online") == "1")
            elif tipo == "Battery":
                cap = _ler(d / "capacity")
                baterias.append({
                    "nome": d.name,
                    "status": _ler(d / "status"),
                    "capacidade_pct": int(cap) if cap and cap.isdigit() else None,
                })
    if any(fontes):
        fonte = "tomada"
    elif baterias:
        fonte = "bateria"
    else:
        fonte = "desconhecida"
    cpufreq = raiz / "sys" / "devices" / "system" / "cpu" / "cpu0" / "cpufreq"
    return {
        "fonte": fonte,
        "baterias": baterias,
        "governor": _ler(cpufreq / "scaling_governor"),
        "driver": _ler(cpufreq / "scaling_driver"),
        "epp": _ler(cpufreq / "energy_performance_preference"),
        "platform_profile": _ler(raiz / "sys" / "firmware" / "acpi" / "platform_profile"),
        "perfil": _perfil(comando_perfil),
    }


def sistema(raiz="/"):
    cpu = None
    info = _ler(Path(raiz) / "proc" / "cpuinfo") or ""
    for linha in info.splitlines():
        if linha.startswith("model name"):
            cpu = linha.split(":", 1)[1].strip()
            break
    return {"kernel": platform.release(), "cpu": cpu}


def estado(raiz="/", comando_perfil=("powerprofilesctl", "get")):
    e = energia(raiz, comando_perfil)
    e.update(sistema(raiz))
    return e


def mudancas(antes, depois):
    """Chaves de estado que mudaram entre duas leituras: [(chave, antes, depois)]."""
    return [(k, antes.get(k), depois.get(k)) for k in CHAVES_ESTADO if antes.get(k) != depois.get(k)]


def descrever(e):
    """Uma linha legível para o resumo."""
    partes = [e.get("fonte") or "fonte ?"]
    for b in e.get("baterias") or []:
        partes.append("bateria %s%% %s" % (b.get("capacidade_pct"), b.get("status")))
    cpu = "governor %s" % e.get("governor")
    extras = [x for x in (e.get("driver"), e.get("epp") and "epp %s" % e.get("epp")) if x]
    if extras:
        cpu += " (%s)" % ", ".join(extras)
    partes.append(cpu)
    partes.append("perfil %s" % (e.get("perfil") or e.get("platform_profile")))
    return " | ".join(partes)
