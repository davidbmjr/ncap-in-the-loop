"""Estabilização do servidor depois de carregar um mapa (ticks descartados).

Na Etapa 1, a 1ª execução depois de um load_world teve picos de até 6,6 ms nos
primeiros ~131 passos (1,3 s simulados, ~0,16 s de relógio no modo livre). Não
se sabe se o servidor estabiliza por ticks ou por tempo de relógio, então o
critério exige as DUAS condições: pelo menos `passos_min` ticks E pelo menos
`segundos_min` de relógio. O teto (`teto_passos`) impede um laço sem fim.

Usada pelo ncap/run.py; a Etapa 3 (cenários) também carrega o mapa.
"""
import time

import numpy as np


def estabilizar(world, passos_min, segundos_min, teto_passos, relogio=time.perf_counter):
    """Roda world.tick() até cumprir as duas condições (ou o teto).

    Devolve {n, segundos, teto_atingido, p99_ms, max_ms} dos ticks descartados.
    """
    inicio = relogio()
    tempos = []
    while (len(tempos) < passos_min or relogio() - inicio < segundos_min) and len(tempos) < teto_passos:
        t0 = relogio()
        world.tick()
        tempos.append(relogio() - t0)
    cumpriu = len(tempos) >= passos_min and relogio() - inicio >= segundos_min
    ms = np.asarray(tempos, dtype=float) * 1000.0
    return {
        "n": len(tempos),
        "segundos": relogio() - inicio,
        "teto_atingido": not cumpriu,
        "p99_ms": float(np.percentile(ms, 99)) if len(ms) else None,
        "max_ms": float(ms.max()) if len(ms) else None,
    }
