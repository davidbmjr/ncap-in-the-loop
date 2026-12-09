"""Latência da ECU sob carga (Etapa 6, orçamento de tempo real): a mesma medição da Etapa 5
(`python -m ncap.dut.reproduzir --latencia N`, 0x110 -> 0x0A0 pelos timestamps do kernel), em
três condições, gravadas lado a lado:
  - ociosa: como na Etapa 5;
  - cpu: com carga de CPU em todos os núcleos (stress-ng, ou processos Python sem ele; o
    relatório diz qual);
  - carla: com o servidor do CARLA trabalhando (um `ncap.run --cenario andando --realtime
    --sem-ponte --sem-radar` ao mesmo tempo, sem tráfego no vcan: o reproduzir exige silêncio).

Uso:  python -m ncap.dut.latencia_carga --saida DIR [--n 5000] [--condicoes ociosa,cpu,carla]
                                       [--carga auto|stress-ng|python]

Sucesso de uma condição = a latência medida com o pareamento completo (todos os 0x110, um
0x0A0 por 0x110, eco certo). Os outros itens do reproduzir ficam no resumo como informação:
em malha aberta (canplayer), uma ECU atrasada mais de um passo pode usar a lista do passo
SEGUINTE, que já chegou (visto com carga de CPU, 2026-12-09: 1 em 5000, no 0x0A0 de 11,7 ms).
No passo travado da Etapa 6 isso não acontece: a bancada só envia o passo seguinte depois do 0x0A0.

O resumo traz a diferença de cada condição para a ociosa e as referências da Etapa 5
(rodada completa: média 0,28 / p99 0,64 / máx 1,54 ms; desenvolvimento: 0,57 / 0,99 / 2,54).
A bancada é tempo real brando: são números estatísticos, sem garantia de pior caso.

Códigos: 0 todas as condições medidas; 1 alguma falhou; 2 condição desconhecida.
"""
import argparse
import json
import os
import subprocess
import sys
import time

from ncap import config, maquina
from ncap.dut import processo
from ncap.dut.carga import CargaCPU

CONDICOES = ("ociosa", "cpu", "carla")
REFERENCIA_ETAPA_5_MS = {"rodada completa (2026-12-09)": (0.28, 0.64, 1.54),
                         "desenvolvimento (2026-12-09)": (0.57, 0.99, 2.54)}
VELOCIDADE_CARGA_KMH = 15.0     # o "andando" da carga: 15 km/h cabem na reta por ~70 s


def comando_reproduzir(n, pasta):
    return [sys.executable, "-m", "ncap.dut.reproduzir", "--latencia", str(n), "--saida", pasta]


def comando_carla(n, pasta):
    passos = n + 2000            # cobre o canplayer (n x 10 ms) e a subida da ECU
    # -u: o "medindo" tem que chegar pelo pipe na hora (com buffer, só chega quando o run termina)
    return [sys.executable, "-u", "-m", "ncap.run", "--cenario", "andando", "--velocidade-max", "%g" % VELOCIDADE_CARGA_KMH,
            "--passos", str(passos), "--realtime", "--sem-ponte", "--sem-radar",
            "--json", os.path.join(pasta, "run_carga.json")]


ESSENCIAIS = ("todos os 0x110 capturados", "um 0x0A0 por 0x110", "nenhum eco errado")


def ler_relatorio(pasta):
    try:
        with open(os.path.join(pasta, "relatorio.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def medir(condicao, n, pasta, carga="auto", rodar=subprocess.call, popen=subprocess.Popen, log=print):
    os.makedirs(pasta, exist_ok=True)
    info = {"condicao": condicao, "latencia_us": None}
    if condicao == "ociosa":
        info["rc"] = rodar(comando_reproduzir(n, pasta), cwd=processo.REPO, env=processo.ambiente())
    elif condicao == "cpu":
        c = CargaCPU(metodo=carga)
        info["carga"] = c.descricao
        with c:
            time.sleep(1.0)
            info["rc"] = rodar(comando_reproduzir(n, pasta), cwd=processo.REPO, env=processo.ambiente())
            info["carga_viva_no_fim"] = c.vivos()
    elif condicao == "carla":
        with open(os.path.join(pasta, "run_carga.txt"), "w", encoding="utf-8") as saida:
            p = popen(comando_carla(n, pasta), stdout=subprocess.PIPE, stderr=saida, text=True,
                      cwd=processo.REPO, env=processo.ambiente())
            try:
                if not processo.esperar_linha(p, "medindo", 60.0):
                    info["rc"] = 1
                    info["erro"] = "o ncap.run da carga não começou a medir (veja run_carga.txt)"
                    return info
                info["carga"] = "ncap.run --cenario andando --realtime --sem-ponte --sem-radar (servidor do CARLA)"
                info["rc"] = rodar(comando_reproduzir(n, pasta), cwd=processo.REPO, env=processo.ambiente())
            finally:
                resto, _ = p.communicate(timeout=300)
                info["rc_carla"] = p.returncode
                with open(os.path.join(pasta, "run_carga_stdout.txt"), "w", encoding="utf-8") as f:
                    f.write(resto or "")
    else:
        raise ValueError("condição desconhecida: %s" % condicao)
    r = ler_relatorio(pasta)
    info["latencia_us"] = r.get("latencia_us")
    itens = r.get("itens") or {}
    info["itens_reproduzir"] = itens
    info["ok"] = bool(info["latencia_us"]) and bool(itens) and all(itens.get(k) for k in ESSENCIAIS)
    info["avisos"] = ["%s (informativo%s)" % (k, "; %s" % (r.get("lista_usada") or {}).get("exemplos")
                                               if "lista" in k else "")
                      for k, v in itens.items() if not v and k not in ESSENCIAIS]
    log("%s: rc %s, latência %s" % (condicao, info["rc"], info["latencia_us"]))
    return info


def comparar(medidas):
    base = next((m["latencia_us"] for m in medidas if m["condicao"] == "ociosa" and m["latencia_us"]), None)
    for m in medidas:
        l = m["latencia_us"]
        m["diferenca_para_ociosa_us"] = None if not (l and base) else {
            k: l[k] - base[k] for k in ("media_us", "p99_us", "max_us")}
    return medidas


def texto(resumo):
    linhas = ["Latência da ECU sob carga (Etapa 6) — %s" % resumo["data"],
              "máquina (início): %s" % maquina.descrever(resumo["maquina_inicio"]),
              "máquina (fim):    %s" % maquina.descrever(resumo["maquina_fim"]),
              "n = %d quadros 0x110 por condição; µs, 0x110 -> 0x0A0 (timestamps do kernel)" % resumo["n"], "",
              "%-8s %9s %9s %9s %9s   %-26s %s" % ("condição", "média", "p50", "p99", "máx", "dif. p/ ociosa (méd/p99/máx)",
                                                   "carga")]
    for m in resumo["medidas"]:
        l, d = m["latencia_us"] or {}, m["diferenca_para_ociosa_us"]
        linhas.append("%-8s %9.1f %9.1f %9.1f %9.1f   %-26s %s%s" % (
            m["condicao"], l.get("media_us", float("nan")), l.get("p50_us", float("nan")),
            l.get("p99_us", float("nan")), l.get("max_us", float("nan")),
            "-" if not d else "%+.1f / %+.1f / %+.1f" % (d["media_us"], d["p99_us"], d["max_us"]),
            m.get("carga", "-"), "" if m.get("ok") else "  (FALHOU: rc %s%s)" % (
                m.get("rc"), "; " + m["erro"] if m.get("erro") else "")))
        for a in m.get("avisos") or []:
            linhas.append("         aviso do reproduzir: %s" % a)
    linhas += ["", "referência da Etapa 5 (ociosa, ms: média / p99 / máx):"]
    linhas += ["  %s: %.2f / %.2f / %.2f" % ((k,) + v) for k, v in REFERENCIA_ETAPA_5_MS.items()]
    linhas += ["", "timeout de falha da ECU (não é o orçamento): %.0f ms; tempo real brando (Linux + Python, sem "
               "garantia de pior caso)." % (config.ECU_TIMEOUT_S * 1000), "RESULTADO: %s" % resumo["resultado"]]
    return "\n".join(linhas) + "\n"


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.dut.latencia_carga", description=__doc__.split("\n")[0])
    p.add_argument("--saida", required=True)
    p.add_argument("--n", type=int, default=5000)
    p.add_argument("--condicoes", default=",".join(CONDICOES))
    p.add_argument("--carga", choices=("auto", "stress-ng", "python"), default="auto")
    op = p.parse_args(argv)
    op.condicoes = [c.strip() for c in op.condicoes.split(",") if c.strip()]
    for c in op.condicoes:
        if c not in CONDICOES:
            p.error("condição desconhecida: %s (opções: %s)" % (c, ", ".join(CONDICOES)))
    return op


def main(argv=None, rodar=subprocess.call, popen=subprocess.Popen):
    op = argumentos(argv)
    os.makedirs(op.saida, exist_ok=True)
    resumo = {"data": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "n": op.n, "maquina_inicio": maquina.estado()}
    medidas = [medir(c, op.n, os.path.join(op.saida, c), op.carga, rodar=rodar, popen=popen) for c in op.condicoes]
    resumo["maquina_fim"] = maquina.estado()
    resumo["medidas"] = comparar(medidas)
    ok = all(m.get("ok") for m in medidas)
    resumo["resultado"] = "todas as condições medidas" if ok else "alguma condição falhou"
    with open(os.path.join(op.saida, "resumo.json"), "w", encoding="utf-8") as f:
        json.dump(resumo, f, ensure_ascii=False, indent=1)
    t = texto(resumo)
    with open(os.path.join(op.saida, "resumo.txt"), "w", encoding="utf-8") as f:
        f.write(t)
    print(t, end="")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
