"""Estatísticas do tempo por passo e a regra que escolhe o passo (PROPOSTA)."""
import numpy as np

from ncap import config


def resumo(amostras_s):
    """Média, p50, p95, p99 e máximo em ms (percentil linear do numpy)."""
    a = np.asarray(list(amostras_s), dtype=float) * 1000.0
    if a.size == 0:
        raise ValueError("nenhuma amostra")
    p50, p95, p99 = np.percentile(a, [50, 95, 99])
    return {
        "n": int(a.size),
        "media_ms": float(a.mean()),
        "p50_ms": float(p50),
        "p95_ms": float(p95),
        "p99_ms": float(p99),
        "max_ms": float(a.max()),
    }


def escolher_passo(p99_s, regra=None):
    """Primeiro passo da regra cujo limite fica ACIMA do p99; None se nenhum cabe.

    Com a REGRA_PASSO do config: p99 < 7 ms -> 0,010 s; p99 < 14 ms -> 0,020 s;
    senão None (parar e mostrar os números antes de decidir).
    """
    regra = config.REGRA_PASSO if regra is None else regra
    for limite, passo in regra:
        if p99_s < limite:
            return passo
    return None


def avaliar_laco(r, criterio=None):
    """Critério do laço completo (PROPOSTA, config.CRITERIO_LACO; plano da Etapa 2, D1).

    r é o relatório de uma execução do ncap/run.py. Devolve {item: {valor, limite, ok}}
    e "ok" geral. Os itens de tempo real só entram nas execuções com --realtime.
    """
    c = config.CRITERIO_LACO if criterio is None else criterio
    passo_ms = r["passo_s"] * 1000.0
    laco = r["laco"]
    n = laco["n"]
    itens = {
        "p99": {"valor": laco["p99_ms"], "limite": c["p99_max_s"] * 1000.0,
                "ok": laco["p99_ms"] < c["p99_max_s"] * 1000.0},
        "acima_do_passo": {"valor": r["laco_acima_do_passo"], "limite": c["fracao_acima_do_passo_max"] * n,
                           "ok": r["laco_acima_do_passo"] <= c["fracao_acima_do_passo_max"] * n},
        "maximo": {"valor": laco["max_ms"], "limite": c["max_em_passos"] * passo_ms,
                   "ok": laco["max_ms"] < c["max_em_passos"] * passo_ms},
    }
    tr = r.get("tempo_real")
    if tr:
        ov = tr["overruns_apos_aquecimento"]
        atraso = tr.get("atraso_max_apos_aquecimento_ms", tr["atraso_max_ms"])
        itens["overruns"] = {"valor": ov, "limite": c["fracao_overruns_max"] * n,
                             "ok": ov <= c["fracao_overruns_max"] * n}
        itens["atraso_max"] = {"valor": atraso, "limite": c["atraso_max_em_passos"] * passo_ms,
                               "ok": atraso < c["atraso_max_em_passos"] * passo_ms}
    return {"itens": itens, "ok": all(i["ok"] for i in itens.values())}


PARCELAS = ("tick", "radar", "ponte", "espera_ecu", "resto")


def parcelas(por_passo, tempos, lacos, aquecimento, passo_s):
    """O laço por parcela (Etapa 6, orçamento de tempo real): tick, radar (envio + leitura),
    ponte (envio + leitura + codificação), espera pela ECU (0x0A0 + aplicar o controle) e o
    resto (piloto, cenário). Cada laço acima do passo é atribuído à parcela DOMINANTE naquele
    passo: um estouro que veio do tick não é posto na conta da ECU.

    por_passo: {"radar": [s], "ponte": [s], "espera_ecu": [s]}; tempos = tick; lacos = total.
    """
    n = min(len(tempos), len(lacos), *(len(v) for v in por_passo.values()))
    series = {"tick": list(tempos[:n])}
    for nome in ("radar", "ponte", "espera_ecu"):
        series[nome] = list(por_passo[nome][:n])
    series["resto"] = [lacos[k] - sum(series[p][k] for p in PARCELAS[:-1]) for k in range(n)]
    acima = {p: 0 for p in PARCELAS}
    for k in range(aquecimento, n):
        if lacos[k] > passo_s:
            acima[max(PARCELAS, key=lambda p: series[p][k])] += 1
    return {
        "series": {p: resumo(series[p][aquecimento:]) if n > aquecimento else None for p in PARCELAS},
        "laco_acima_do_passo_por_parcela": acima,
        "nota": "laço = tick + radar + ponte + espera_ecu + resto; cada laço > passo vai para a parcela dominante",
    }
