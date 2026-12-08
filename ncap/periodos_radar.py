"""Períodos, ordem e contador do radar emulado (vcan2) a partir de um candump -ta (Etapa 4).

Uso:  candump -ta vcan2 > captura.txt          (durante um ncap.run --realtime)
      python -m ncap.periodos_radar captura.txt [--passo S] [--json ARQ]

Lê os quadros NA ORDEM em que chegaram (a ordem entre IDs é parte do teste) e confere
(config.TOL_RADAR e config.TOL_PERIODO, PROPOSTA):
  - lista de objetos (§10, Fig. 25): cada intervalo do 0x60A em [70 - jitter, 80 + jitter] ms,
    o intervalo nominal (arredondado ao passo) em [70, 80] ms, a média = ciclo nominal ± 1 %;
  - ordem: em cada ciclo, o 0x60A e depois exatamente NofObjects quadros 0x60B; nenhum 0x60B
    fora de um ciclo (antes do 1º 0x60A ou além do NofObjects);
  - Obj_MeasCounter: +1 (mod 65536) a cada ciclo, nenhum salto (Tab. 40);
  - estado (§7, Fig. 8): o 0x201 a cada 1000 ms (média ± 1 %, p1/p99 ± 10 %, máx < 2 ciclos,
    como na Etapa 2), e o 0x700 logo depois de cada 0x201.
Vale só no --realtime: no modo livre os quadros saem no ritmo do tick.

Código de saída: 0 tudo dentro; 1 algum item fora; 2 arquivo sem quadros do radar.
"""
import argparse
import json
import sys

import numpy as np

from ncap import config, periodos
from ncap import radar as radar_mod

ID_ESTADO, ID_VERSAO, ID_STATUS, ID_GERAL = radar_mod.ID_ESTADO, radar_mod.ID_VERSAO, radar_mod.ID_STATUS, radar_mod.ID_GERAL


def ler_em_ordem(linhas):
    """[(t_s, id, bytes)] na ordem do arquivo; linhas fora do formato são ignoradas."""
    quadros = []
    for linha in linhas:
        m = periodos.LINHA.match(linha.rstrip("\n"))
        if m:
            t, _canal, ident, _dlc, dados = m.groups()
            quadros.append((float(t), int(ident, 16), bytes.fromhex(dados.replace(" ", ""))))
    return quadros


def _estat(intervalos_ms):
    a = np.asarray(intervalos_ms, dtype=float)
    if a.size == 0:
        return {"n": 0, "media_ms": None, "p1_ms": None, "p99_ms": None, "min_ms": None, "max_ms": None}
    p1, p99 = np.percentile(a, [1, 99])
    return {"n": int(a.size), "media_ms": float(a.mean()), "p1_ms": float(p1), "p99_ms": float(p99),
            "min_ms": float(a.min()), "max_ms": float(a.max())}


def ciclos_de_objetos(quadros, db):
    """[{t, meas, n, gerais}] e os erros de ordem (0x60B fora de ciclo, contagem errada)."""
    status, geral = db.get_message_by_frame_id(ID_STATUS), db.get_message_by_frame_id(ID_GERAL)
    ciclos, erros = [], []
    for t, fid, dados in quadros:
        if fid == ID_STATUS:
            d = status.decode(dados, decode_choices=False)
            ciclos.append({"t": t, "meas": d["Obj_MeasCounter"], "n": d["Obj_NofObjects"], "gerais": 0})
        elif fid == ID_GERAL:
            geral.decode(dados, decode_choices=False)
            if not ciclos:
                erros.append("0x60B em %.6f antes do 1º 0x60A" % t)
            elif ciclos[-1]["gerais"] >= ciclos[-1]["n"]:
                erros.append("0x60B em %.6f além do NofObjects (%d) do ciclo %d" % (t, ciclos[-1]["n"], ciclos[-1]["meas"]))
            else:
                ciclos[-1]["gerais"] += 1
    for c in ciclos:
        if c["gerais"] != c["n"]:
            erros.append("ciclo %d: %d quadros 0x60B, NofObjects = %d" % (c["meas"], c["gerais"], c["n"]))
    return ciclos, erros


def analisar(linhas, db=None, passo_s=None, tol=None, tol_estado=None):
    db = db or radar_mod.carregar_dbc()
    passo_s = passo_s or config.PASSO_S
    tol = tol or config.TOL_RADAR
    tol_estado = tol_estado or config.TOL_PERIODO
    quadros = ler_em_ordem(linhas)
    do_radar = [q for q in quadros if q[1] in (ID_ESTADO, ID_VERSAO, ID_STATUS, ID_GERAL)]

    ciclos, erros_ordem = ciclos_de_objetos(do_radar, db)
    t = [c["t"] for c in ciclos]
    intervalos = [(b - a) * 1000.0 for a, b in zip(t, t[1:])]
    passo_ms = passo_s * 1000.0
    nominais = sorted({round(round(i / passo_ms) * passo_ms, 6) for i in intervalos})
    lo, hi = config.RADAR_CICLO_OBJETOS_FAIXA_MS
    j = tol["jitter_ms"]
    ciclo = float(config.RADAR_CICLO_OBJETOS_MS)
    meas = [c["meas"] for c in ciclos]
    saltos = periodos.saltos_de_contador(meas, config.RADAR_MEAS_COUNTER_MODULO)
    e = _estat(intervalos)
    fora = [round(i, 3) for i in intervalos if not lo - j <= i <= hi + j]
    objetos = {
        "ciclo_nominal_ms": ciclo, "faixa_ms": [lo, hi], "jitter_ms": j, "ciclos": len(ciclos),
        "intervalos": e, "intervalos_nominais_ms": nominais, "fora_da_faixa": fora[:20], "n_fora_da_faixa": len(fora),
        "saltos_meas_counter": saltos, "erros_ordem": erros_ordem[:20], "n_erros_ordem": len(erros_ordem),
        "objetos_por_ciclo": sorted({c["n"] for c in ciclos}),
    }
    objetos["itens"] = {
        "ciclos": len(ciclos) >= 2,
        "faixa": e["n"] > 0 and not fora,
        "nominal": bool(nominais) and all(lo <= n <= hi for n in nominais),
        "media": e["media_ms"] is not None and abs(e["media_ms"] - ciclo) <= ciclo * tol["media_rel"],
        "meas_counter": saltos == 0,
        "ordem": not erros_ordem,
    }
    objetos["ok"] = all(objetos["itens"].values())

    t201 = [q[0] for q in do_radar if q[1] == ID_ESTADO]
    sem_0x700 = sum(1 for k, q in enumerate(do_radar) if q[1] == ID_ESTADO
                    and (k + 1 >= len(do_radar) or do_radar[k + 1][1] != ID_VERSAO))
    p = _estat([(b - a) * 1000.0 for a, b in zip(t201, t201[1:])])
    c201 = float(config.RADAR_CICLO_ESTADO_MS)
    estado = {"ciclo_ms": c201, "n": len(t201), "periodos": p, "sem_0x700_logo_depois": sem_0x700}
    estado["itens"] = {
        "periodos": p["n"] > 0,
        "media": p["media_ms"] is not None and abs(p["media_ms"] - c201) <= c201 * tol_estado["media_rel"],
        "p1": p["p1_ms"] is not None and p["p1_ms"] >= c201 * (1.0 - tol_estado["p1_p99_rel"]),
        "p99": p["p99_ms"] is not None and p["p99_ms"] <= c201 * (1.0 + tol_estado["p1_p99_rel"]),
        "maximo": p["max_ms"] is not None and p["max_ms"] < c201 * tol_estado["max_em_ciclos"],
        "0x700": sem_0x700 == 0,
    }
    estado["ok"] = all(estado["itens"].values())
    return {
        "tolerancia": {"objetos": dict(tol), "estado": dict(tol_estado)},
        "passo_s": passo_s,
        "objetos": objetos,
        "estado": estado,
        "outros_ids": sorted({"0x%03X" % q[1] for q in quadros} - {"0x%03X" % i for i in (ID_ESTADO, ID_VERSAO, ID_STATUS, ID_GERAL)}),
        "total_quadros": len(do_radar),
        "ok": objetos["ok"] and estado["ok"],
    }


def texto(rel):
    o, s = rel["objetos"], rel["estado"]
    e = o["intervalos"]
    fmt = lambda v: "%.3f" % v if v is not None else "-"   # noqa: E731
    linhas = [
        "radar no vcan2 (candump -ta; PROPOSTA: intervalo do 0x60A em [%g - %g, %g + %g] ms, média = %g ms ± %.0f %%)" % (
            o["faixa_ms"][0], o["jitter_ms"], o["faixa_ms"][1], o["jitter_ms"], o["ciclo_nominal_ms"],
            rel["tolerancia"]["objetos"]["media_rel"] * 100),
        "0x60A: %d ciclos | intervalo média %s, p1 %s, p99 %s, mín %s, máx %s ms | nominais %s ms | fora da faixa %d" % (
            o["ciclos"], fmt(e["media_ms"]), fmt(e["p1_ms"]), fmt(e["p99_ms"]), fmt(e["min_ms"]), fmt(e["max_ms"]),
            o["intervalos_nominais_ms"], o["n_fora_da_faixa"]),
        "       MeasCounter: %d saltos | ordem 0x60A -> 0x60B: %d erros | objetos por ciclo %s | %s" % (
            o["saltos_meas_counter"], o["n_erros_ordem"], o["objetos_por_ciclo"],
            "ok" if o["ok"] else "FORA: " + ", ".join(k for k, v in o["itens"].items() if not v)),
        "0x201: %d quadros | período média %s, p1 %s, p99 %s, máx %s ms | sem 0x700 logo depois: %d | %s" % (
            s["n"], fmt(s["periodos"]["media_ms"]), fmt(s["periodos"]["p1_ms"]), fmt(s["periodos"]["p99_ms"]),
            fmt(s["periodos"]["max_ms"]), s["sem_0x700_logo_depois"],
            "ok" if s["ok"] else "FORA: " + ", ".join(k for k, v in s["itens"].items() if not v)),
    ]
    for erro in o["erros_ordem"]:
        linhas.append("  erro de ordem: %s" % erro)
    if rel["outros_ids"]:
        linhas.append("outros IDs no barramento (ignorados): %s" % ", ".join(rel["outros_ids"]))
    linhas.append("RESULTADO: %s" % ("radar dentro da tolerância" if rel["ok"] else "radar FORA da tolerância"))
    return "\n".join(linhas) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.periodos_radar", description=__doc__.split("\n")[0])
    p.add_argument("captura", help="saída do candump -ta vcan2")
    p.add_argument("--passo", type=float, default=config.PASSO_S)
    p.add_argument("--json", help="grava a análise neste arquivo")
    op = p.parse_args(argv)
    with open(op.captura, encoding="utf-8", errors="replace") as f:
        rel = analisar(f, passo_s=op.passo)
    print(texto(rel), end="")
    if op.json:
        with open(op.json, "w", encoding="utf-8") as f:
            json.dump(rel, f, ensure_ascii=False, indent=1)
    if rel["total_quadros"] == 0:
        return 2
    return 0 if rel["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
