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
