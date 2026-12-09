"""Repete o CCRs N vezes e confere o "mesmo resultado" (Pronto quando da Etapa 3).

Uso:  python -m ncap.repeticoes [--velocidade 50] [--n 5] [--saida DIR] [--ecu nenhuma|software|externa]
                               [-- ARGS DO run.py]

Cada repetição é um processo novo do ncap.run (--cenario ccrs), um depois do outro.
Antes de cada um, confere que não sobrou nenhum vehicle.* nem sensor.* no mundo
(sobra = a limpeza da execução anterior falhou, e o resultado não vale).

Critério (PROPOSTA, config.REPETICAO_*):
  consistente: o mesmo veredito em todas; V_impact a até REPETICAO_TOL_KMH da mediana
               e o passo do impacto a até REPETICAO_TOL_PASSOS da mediana;
  pronto:      consistente, N execuções, todas "reprovado" e com o impacto em
               velocidade cheia (V_impact em [v, v + 1], §8.4.2).
  com a ECU (Etapa 6, --ecu): consistente também no passo do 1º pedido de freio e, sem
               impacto, no passo da parada, e o resultado BIT A BIT idêntico: a mesma
               assinatura (hash da série de velocidade do CCRs e da distância final ao alvo).
               Com o passo travado e o controle por apply_batch_sync, nada pode variar (no
               experimento de 2026-12-09, com o apply_control assíncrono, 7 séries distintas
               em 10 passavam no critério antigo). pronto = todas "aprovado" (parou sem
               contato) ou todas "reprovado" com redução (V_impact abaixo de v); cada execução
               sobe uma ECU nova.

Grava validacao/evidencias/etapa-3/repeticoes-ccrs-<v>kmh.json e sai com 0 se pronto,
1 se não.
"""
import argparse
import datetime
import hashlib
import json
import os
import statistics
import subprocess
import sys

from ncap import config
from ncap import servidor as servidor_local

CODIGOS_DO_RUN = (0, 7, 8)          # aprovado, reprovado, inválido (ncap/run.py)


def _impacto(r):
    return (r or {}).get("ccrs", {}).get("impacto")


def _perto_da_mediana(valores, tol, nome, problemas):
    if not valores:
        return None
    med = statistics.median(valores)
    for i, x in enumerate(valores):
        if abs(x - med) > tol:
            problemas.append("%s %s a mais de %s da mediana %g (execução %d)" % (nome, x, tol, med, i))
    return med


def assinatura(r):
    """Etapa 6: hash da série de velocidade do CCRs e da distância final ao alvo (None sem a série)."""
    s = (r.get("ccrs") or {}).get("serie")
    if not s or not s.get("v_kmh") or not s.get("gap_m"):
        return None
    return hashlib.sha256(json.dumps([s["v_kmh"], s["gap_m"][-1]]).encode("utf-8")).hexdigest()[:16]


def _primeira_diferenca(a, b):
    k = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), None)
    return k if k is not None else min(len(a), len(b))


def _bit_a_bit(validos, problemas, extra):
    assin = [assinatura(r) for r in validos]
    extra["assinaturas"] = assin
    extra["gap_final_m"] = [((r["ccrs"].get("serie") or {}).get("gap_m") or [None])[-1] for r in validos]
    if any(a is None for a in assin):
        problemas.append("execução sem a série do CCRs: não dá para conferir o resultado bit a bit")
        return
    ref = max(set(assin), key=assin.count)
    v_ref = validos[assin.index(ref)]["ccrs"]["serie"]["v_kmh"]
    diferentes = ["execução %d (velocidade diverge a partir do passo %d; distância final %.4f m)" % (
        i, _primeira_diferenca(r["ccrs"]["serie"]["v_kmh"], v_ref), extra["gap_final_m"][i])
        for i, (r, a) in enumerate(zip(validos, assin)) if a != ref]
    if diferentes:
        problemas.append("resultado não idêntico bit a bit à série mais comum (distância final %.4f m): %s" % (
            extra["gap_final_m"][assin.index(ref)], "; ".join(diferentes)))


def comparar(resultados, v_teste_kmh, n_exigido=None, tol_kmh=None, tol_passos=None, com_ecu=False):
    """resultados: os JSON do run.py (None = execução sem relatório)."""
    tol_kmh = config.REPETICAO_TOL_KMH if tol_kmh is None else tol_kmh
    tol_passos = config.REPETICAO_TOL_PASSOS if tol_passos is None else tol_passos
    n_exigido = config.REPETICOES_N if n_exigido is None else n_exigido
    problemas = []
    faltando = [i for i, r in enumerate(resultados) if not r or "ccrs" not in r]
    if faltando:
        problemas.append("execuções sem relatório: %s" % faltando)
    validos = [r for r in resultados if r and "ccrs" in r]
    vereditos = [r["ccrs"]["veredito"] for r in validos]
    if len(set(vereditos)) > 1:
        problemas.append("veredito diferente entre as execuções: %s" % vereditos)

    v_imp = [_impacto(r)["v_impacto_kmh"] for r in validos if _impacto(r)]
    passos = [_impacto(r)["passo"] for r in validos if _impacto(r)]
    med_v = statistics.median(v_imp) if v_imp else None
    med_p = statistics.median(passos) if passos else None
    if v_imp and len(v_imp) != len(validos):
        problemas.append("impacto em só %d de %d execuções" % (len(v_imp), len(validos)))
    for i, v in enumerate(v_imp):
        if abs(v - med_v) > tol_kmh + 1e-9:
            problemas.append("V_impact %.2f km/h a mais de %.2f km/h da mediana %.2f (execução %d)"
                             % (v, tol_kmh, med_v, i))
    for i, p in enumerate(passos):
        if abs(p - med_p) > tol_passos:
            problemas.append("passo do impacto %d a mais de %d da mediana %g (execução %d)"
                             % (p, tol_passos, med_p, i))
    extra = {}
    if com_ecu:
        pedidos = [((r.get("ecu") or {}).get("freio") or {}).get("primeiro_pedido_passo") for r in validos]
        if any(p is None for p in pedidos) and validos:
            problemas.append("execução sem pedido de freio da ECU: %s" % pedidos)
        extra["primeiro_pedido_passo"] = pedidos
        extra["mediana_primeiro_pedido"] = _perto_da_mediana(
            [p for p in pedidos if p is not None], tol_passos, "1º pedido de freio no passo", problemas)
        paradas = [r["passos"] for r in validos if not _impacto(r)]
        extra["passos_parada"] = paradas
        extra["mediana_parada"] = _perto_da_mediana(paradas, tol_passos, "parada no passo", problemas)
        _bit_a_bit(validos, problemas, extra)
    consistente = not problemas

    pronto = consistente and len(validos) >= n_exigido
    if len(validos) < n_exigido:
        problemas.append("%d execuções válidas; o critério pede %d" % (len(validos), n_exigido))
    if com_ecu:
        bons = [r["ccrs"]["veredito"] == "aprovado" or (
            r["ccrs"]["veredito"] == "reprovado" and _impacto(r) and _impacto(r)["v_impacto_kmh"] < v_teste_kmh)
            for r in validos]
        if validos and not all(bons):
            pronto = False
            problemas.append("com a ECU, o esperado é evitar ou reduzir o impacto em todas (%s)" % vereditos)
        return dict({"consistente": consistente, "pronto": pronto, "problemas": problemas, "com_ecu": True,
                     "vereditos": vereditos, "v_impacto_kmh": v_imp, "passos_impacto": passos,
                     "mediana_v_impacto_kmh": med_v, "mediana_passo": med_p, "v_teste_kmh": v_teste_kmh}, **extra)
    if validos and any(v != "reprovado" for v in vereditos):
        pronto = False
        problemas.append("sem ECU, o esperado é reprovado em todas (%s)" % sorted(set(vereditos)))
    cheias = [bool(r["ccrs"].get("impacto_velocidade_cheia")) for r in validos]
    if validos and not all(cheias):
        pronto = False
        problemas.append("impacto fora da velocidade cheia [v, v + 1] em %d de %d execuções"
                         % (cheias.count(False), len(cheias)))
    return {"consistente": consistente, "pronto": pronto, "problemas": problemas,
            "vereditos": vereditos, "v_impacto_kmh": v_imp, "passos_impacto": passos,
            "mediana_v_impacto_kmh": med_v, "mediana_passo": med_p, "v_teste_kmh": v_teste_kmh}


def comando_run(v_kmh, arq, extra=()):
    return [sys.executable, "-m", "ncap.run", "--cenario", "ccrs", "--velocidade", "%g" % v_kmh,
            "--json", arq] + list(extra)


def sobras_no_mundo(host=config.HOST, porta=config.PORTA):
    """vehicle.* e sensor.* no mundo (sem tick: só leitura)."""
    import carla
    client = carla.Client(host, porta)
    client.set_timeout(config.TIMEOUT_S)
    world = client.get_world()
    try:
        world.wait_for_tick(2.0)      # o snapshot atrasa 1 frame depois de uma destruição
    except RuntimeError:
        pass                          # servidor síncrono (preso): a lista sai como está
    atores = world.get_actors()
    return ["%s (id %d)" % (a.type_id, a.id) for a in atores
            if a.type_id.startswith("vehicle.") or a.type_id.startswith("sensor.")]


def repetir(v_kmh, n, saida, executar, sobras, log=print, uso_servidor=None, ecu="nenhuma"):
    os.makedirs(saida, exist_ok=True)
    uso_inicio = uso_servidor() if uso_servidor else None
    if uso_inicio:
        log("servidor: %s" % servidor_local.descrever_uso(uso_inicio))
    base = "repeticoes-ccrs-%gkmh" % v_kmh + ("" if ecu == "nenhuma" else "-ecu-%s" % ecu)
    resultados, codigos, erro = [], [], None
    for i in range(n):
        restos = sobras()
        if restos:
            erro = "sobraram atores antes da repetição %d: %s" % (i, restos)
            break
        arq = os.path.join(saida, "%s-%d.json" % (base, i))
        if os.path.exists(arq):
            os.remove(arq)
        rc = executar(i, arq)
        codigos.append(rc)
        if rc not in CODIGOS_DO_RUN:
            erro = "o run.py saiu com %d na repetição %d" % (rc, i)
            break
        try:
            with open(arq, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            r = None
        resultados.append(r)
        c = (r or {}).get("ccrs", {})
        imp = c.get("impacto") or {}
        freio = (((r or {}).get("ecu") or {}).get("freio") or {})
        log("repetição %d: %s, V_impact %s km/h, passo %s%s" % (
            i, c.get("veredito"), imp.get("v_impacto_kmh"), imp.get("passo"),
            "" if ecu == "nenhuma" else ", 1º pedido de freio no passo %s, %d passos" % (
                freio.get("primeiro_pedido_passo"), (r or {}).get("passos") or 0)))

    comp = comparar(resultados, v_kmh, n_exigido=n, com_ecu=ecu != "nenhuma")
    if erro:
        comp["consistente"] = comp["pronto"] = False
        comp["problemas"].insert(0, erro)
    resumo = dict(comp, data=datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                  n=n, codigos_run=codigos,
                  servidor_uso={"inicio": uso_inicio, "fim": uso_servidor() if uso_servidor else None},
                  criterio={"tol_kmh": config.REPETICAO_TOL_KMH, "tol_passos": config.REPETICAO_TOL_PASSOS,
                            "faixa_vut_kmh": [v_kmh + config.CCRS_TOL_VUT_KMH[0],
                                              v_kmh + config.CCRS_TOL_VUT_KMH[1]]},
                  execucoes=[os.path.basename(os.path.join(saida, "%s-%d.json" % (base, i)))
                             for i in range(len(resultados))])
    with open(os.path.join(saida, base + ".json"), "w", encoding="utf-8") as f:
        json.dump(resumo, f, ensure_ascii=False, indent=1)
    log("consistente: %s | pronto: %s" % ("sim" if comp["consistente"] else "NÃO",
                                         "sim" if comp["pronto"] else "NÃO"))
    for p in comp["problemas"]:
        log("  - %s" % p)
    return 0 if comp["pronto"] else 1


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.repeticoes", description=__doc__.split("\n")[0])
    p.add_argument("--velocidade", type=float, default=config.CCRS_VELOCIDADE_PADRAO_KMH)
    p.add_argument("--n", type=int, default=config.REPETICOES_N)
    p.add_argument("--saida", default=None,
                   help="padrão: %s (sem ECU) ou %s (com --ecu)" % (config.EVIDENCIAS_ETAPA_3, config.EVIDENCIAS_ETAPA_6))
    p.add_argument("--ecu", choices=("nenhuma", "software", "externa"), default="nenhuma",
                   help="Etapa 6: repassado ao run.py; o critério de pronto passa a ser o com a ECU")
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    p.add_argument("extra", nargs="*", help="argumentos repassados ao run.py (depois de --)")
    op = p.parse_args(argv)
    if op.n < 2:
        p.error("--n tem que ser pelo menos 2")
    if op.saida is None:
        op.saida = config.EVIDENCIAS_ETAPA_3 if op.ecu == "nenhuma" else config.EVIDENCIAS_ETAPA_6
    return op


def main(argv=None):
    op = argumentos(argv)
    extra = list(op.extra) + ["--host", op.host, "--porta", str(op.porta), "--ecu", op.ecu]

    def executar(i, arq):
        return subprocess.call(comando_run(op.velocidade, arq, extra), stdout=subprocess.DEVNULL)

    return repetir(op.velocidade, op.n, op.saida, executar,
                   lambda: sobras_no_mundo(op.host, op.porta),
                   uso_servidor=lambda: servidor_local.estado(op.host, op.porta).get("uso"), ecu=op.ecu)


if __name__ == "__main__":
    sys.exit(main())
