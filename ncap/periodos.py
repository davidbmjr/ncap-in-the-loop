"""Períodos e contadores no barramento do veículo a partir de um candump -ta (Etapa 2).

Uso:  candump -ta vcan0 > captura.txt          (durante um ncap.run --realtime)
      python -m ncap.periodos captura.txt [--passos N] [--passo S] [--json ARQ]

Um único candump com timestamp absoluto; aqui os quadros são separados por ID
(o -td mede o intervalo até o quadro anterior de QUALQUER ID). Para cada ID do
ncap/dbc/veiculo.dbc, confere com a TOL_PERIODO (PROPOSTA, config.py):
  - média do período = ciclo ± media_rel;
  - p1 e p99 = ciclo ± p1_p99_rel;
  - máximo < max_em_ciclos × ciclo (nenhum quadro perdido);
  - contador: +1 (mod 15) a cada quadro, nenhum salto;
  - quadros >= o esperado pela agenda da ponte (com --passos).
Vale só no --realtime: no modo livre os quadros saem no ritmo do tick.

Código de saída: 0 tudo dentro; 1 algum item fora; 2 arquivo sem quadros.
"""
import argparse
import json
import re
import sys

import numpy as np

from ncap import config, ponte

LINHA = re.compile(r"^\s*\((\d+\.\d+)\)\s+(\S+)\s+([0-9A-Fa-f]{1,8})\s+\[(\d+)\]\s*((?:[0-9A-Fa-f]{2}\s*)*)$")


def ler_candump(linhas):
    """{id: [(t_s, bytes)]} das linhas do candump -ta; linhas fora do formato são ignoradas."""
    quadros = {}
    for linha in linhas:
        m = LINHA.match(linha.rstrip("\n"))
        if not m:
            continue
        t, _canal, ident, _dlc, dados = m.groups()
        quadros.setdefault(int(ident, 16), []).append((float(t), bytes.fromhex(dados.replace(" ", ""))))
    return quadros


def esperados(db, passos, passo_s):
    return {m.frame_id: sum(1 for j in range(passos) if ponte.agenda(j, passo_s, m.cycle_time))
            for m in db.messages}


def saltos_de_contador(contadores, modulo):
    return sum(1 for a, b in zip(contadores, contadores[1:]) if (b - a) % modulo != 1)


def analisar_id(mensagem, amostras, tol, esperado=None):
    ciclo = float(mensagem.cycle_time)
    tempos = np.array([t for t, _ in amostras])
    periodos = np.diff(tempos) * 1000.0
    contadores = [mensagem.decode(d)[mensagem.name + "_Counter"] for _, d in amostras]
    r = {"nome": mensagem.name, "ciclo_ms": ciclo, "n": len(amostras), "esperado": esperado,
         "saltos_contador": saltos_de_contador(contadores, config.CONTADOR_MAX + 1)}
    if periodos.size == 0:
        r.update(media_ms=None, p1_ms=None, p99_ms=None, min_ms=None, max_ms=None)
        r["itens"] = {"periodos": False}
        r["ok"] = False
        return r
    p1, p99 = np.percentile(periodos, [1, 99])
    r.update(media_ms=float(periodos.mean()), p1_ms=float(p1), p99_ms=float(p99),
             min_ms=float(periodos.min()), max_ms=float(periodos.max()))
    itens = {
        "media": abs(r["media_ms"] - ciclo) <= ciclo * tol["media_rel"],
        "p1": r["p1_ms"] >= ciclo * (1.0 - tol["p1_p99_rel"]),
        "p99": r["p99_ms"] <= ciclo * (1.0 + tol["p1_p99_rel"]),
        "maximo": r["max_ms"] < ciclo * tol["max_em_ciclos"],
        "contador": r["saltos_contador"] == 0,
    }
    if esperado is not None:
        itens["quadros"] = r["n"] >= esperado
    r["itens"] = itens
    r["ok"] = all(itens.values())
    return r


def analisar(linhas, db=None, passos=None, passo_s=None, tol=None):
    db = db or ponte.carregar_dbc()
    tol = tol or config.TOL_PERIODO
    passo_s = passo_s or config.PASSO_S
    quadros = ler_candump(linhas)
    esp = esperados(db, passos, passo_s) if passos else {}
    ids = {}
    for m in sorted(db.messages, key=lambda m: m.frame_id):
        ids["0x%03X" % m.frame_id] = analisar_id(m, quadros.get(m.frame_id, []), tol, esp.get(m.frame_id))
    conhecidos = {m.frame_id for m in db.messages}
    return {
        "tolerancia": dict(tol),
        "passos": passos,
        "passo_s": passo_s,
        "ids": ids,
        "outros_ids": sorted("0x%03X" % i for i in quadros if i not in conhecidos),
        "total_quadros": sum(len(v) for v in quadros.values()),
        "ok": all(r["ok"] for r in ids.values()),
    }


def texto(rel):
    t = rel["tolerancia"]
    linhas = ["períodos no vcan0 (candump -ta; tolerância PROPOSTA: média ±%.0f%%, p1/p99 ±%.0f%%, "
              "máx < %.0f ciclos, 0 saltos de contador)" % (t["media_rel"] * 100, t["p1_p99_rel"] * 100,
                                                          t["max_em_ciclos"]),
              "%-6s %-13s %6s %6s %6s %8s %8s %8s %8s %7s  %s" % (
                  "ID", "mensagem", "ciclo", "n", "esper.", "média", "p1", "p99", "máx", "saltos", "resultado")]
    for ident, r in rel["ids"].items():
        fora = [k for k, v in r["itens"].items() if not v]
        fmt = lambda v: "%8.3f" % v if v is not None else "%8s" % "-"   # noqa: E731
        linhas.append("%-6s %-13s %6.0f %6d %6s %s %s %s %s %7d  %s" % (
            ident, r["nome"], r["ciclo_ms"], r["n"], r["esperado"] if r["esperado"] is not None else "-",
            fmt(r["media_ms"]), fmt(r["p1_ms"]), fmt(r["p99_ms"]), fmt(r["max_ms"]), r["saltos_contador"],
            "ok" if r["ok"] else "FORA: " + ", ".join(fora)))
    if rel["outros_ids"]:
        linhas.append("outros IDs no barramento (ignorados): %s" % ", ".join(rel["outros_ids"]))
    linhas.append("RESULTADO: %s" % ("todos os IDs dentro da tolerância" if rel["ok"] else "há IDs FORA da tolerância"))
    return "\n".join(linhas) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.periodos", description=__doc__.split("\n")[0])
    p.add_argument("captura", help="saída do candump -ta")
    p.add_argument("--passos", type=int, help="passos do ncap.run (confere o número de quadros)")
    p.add_argument("--passo", type=float, default=config.PASSO_S)
    p.add_argument("--json", help="grava a análise neste arquivo")
    op = p.parse_args(argv)
    with open(op.captura, encoding="utf-8", errors="replace") as f:
        rel = analisar(f, passos=op.passos, passo_s=op.passo)
    print(texto(rel), end="")
    if op.json:
        with open(op.json, "w", encoding="utf-8") as f:
            json.dump(rel, f, ensure_ascii=False, indent=1)
    if rel["total_quadros"] == 0:
        return 2
    return 0 if rel["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
