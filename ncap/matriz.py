"""Matriz do CCRs (Etapa 7): as velocidades do protocolo, sem a ECU e com a ECU, com relatório.

Uso:  python -m ncap.matriz [--saida DIR] [--velocidades 10 50 80] [--ecus nenhuma software]
                            [-- ARGS DO run.py]
      python -m ncap.matriz --comparar DIR_A DIR_B

Cada caso é um processo novo do ncap.run (--cenario ccrs --velocidade V [--ecu software]), um
depois do outro. Antes de cada caso, confere que não sobrou nenhum vehicle.* nem sensor.* no mundo
(sobra = a limpeza do caso anterior falhou: a matriz para).

Situação de cada caso (a coluna do relatório):
  esperado         sem a ECU: reprovado em velocidade cheia (V_impact em [v, v + 1], §8.4.2);
                   com a ECU: aprovado (parou sem contato) ou reprovado com redução (V_impact < v),
                   freio no máximo 1 passo depois do pedido;
  limite_bancada   inválido SÓ pelas tolerâncias de config.MATRIZ_TOLERANCIAS_DA_BANCADA (lateral e
                   guinada: o ego anda com steer = 0, sem controle lateral). Nunca vira aprovado;
  falha            todo o resto (outro motivo de inválido, resultado fora do esperado, código do
                   run.py fora de 0/7/8, sem relatório, timeout).
A D1 (critério do laço) vai para o relatório só como informação: no modo livre o relógio não muda
o resultado (Etapa 3), e ela não entra na situação nem no código de saída.

Grava DIR/matriz.json, DIR/matriz.csv e DIR/matriz.html (mais o JSON e a saída de cada caso).
Sai com 0 se todos os casos forem "esperado" ou "limite_bancada"; 1 se não.

--comparar: os mesmos casos, os mesmos vereditos e o resultado bit a bit (a assinatura do
ncap.repeticoes: hash da série de velocidade e da distância final). 0 iguais; 1 diferentes.
"""
import argparse
import csv
import datetime
import json
import os
import signal
import subprocess
import sys

from ncap import config
from ncap import maquina
from ncap import repeticoes
from ncap import servidor as servidor_local

ESPERADO, LIMITE_BANCADA, FALHA = "esperado", "limite_bancada", "falha"
SITUACOES_OK = (ESPERADO, LIMITE_BANCADA)


def nome_caso(v_kmh, ecu):
    return "ccrs-%gkmh-%s" % (v_kmh, "sem-ecu" if ecu == "nenhuma" else "ecu-%s" % ecu)


# --- classificação (pura) -------------------------------------------------------------------

def tolerancias_da_bancada(c):
    """Nomes das tolerâncias reprovadas, se TODAS as reprovações (e todos os motivos) forem da bancada."""
    tol = c.get("tolerancias") or {}
    falhas = [n for n, t in tol.items() if not t.get("ok", True)]
    if not falhas or any(n not in config.MATRIZ_TOLERANCIAS_DA_BANCADA for n in falhas):
        return None
    # cada tolerância reprovada soma exatamente 1 motivo (ccrs.avaliar); um motivo a mais é outra coisa
    if len(c.get("motivos") or []) != len(falhas):
        return None
    return falhas


def situacao(v_kmh, ecu, rc, r):
    """(situação, motivo) de um caso, a partir do código e do JSON do run.py."""
    if not r or "ccrs" not in r:
        return FALHA, "sem relatório do run.py (código %s)" % rc
    if rc not in repeticoes.CODIGOS_DO_RUN:
        return FALHA, "o run.py saiu com o código %s" % rc
    c = r["ccrs"]
    veredito = c["veredito"]
    if veredito == "inválido":
        bancada = tolerancias_da_bancada(c)
        if bancada:
            return LIMITE_BANCADA, "inválido só pela %s (ego sem controle lateral, steer = 0)" % " e ".join(bancada)
        return FALHA, "inválido: %s" % "; ".join(c.get("motivos") or ["?"])
    imp = c.get("impacto")
    if ecu == "nenhuma":
        if veredito == "reprovado" and c.get("impacto_velocidade_cheia"):
            return ESPERADO, "sem a ECU, bate em velocidade cheia"
        return FALHA, "sem a ECU, o esperado é bater em velocidade cheia (veredito %s)" % veredito
    freio = ((r.get("ecu") or {}).get("freio") or {})
    atraso = freio.get("atraso_passos")
    if atraso is None or atraso > 1:
        return FALHA, "freio da ECU não aplicado em até 1 passo do pedido (atraso %s)" % atraso
    if veredito == "aprovado":
        return ESPERADO, "com a ECU, parou sem contato"
    if veredito == "reprovado" and imp and imp.get("v_impacto_kmh") is not None and imp["v_impacto_kmh"] < v_kmh:
        return ESPERADO, "com a ECU, impacto com redução de velocidade"
    return FALHA, "com a ECU, o esperado é evitar ou reduzir o impacto (veredito %s)" % veredito


def _serie_no_passo(c, passo):
    s = c.get("serie") or {}
    passos = s.get("passo") or []
    if passo is None or passo not in passos:
        return None
    k = passos.index(passo)
    return {chave: (s.get(chave) or [None] * (k + 1))[k] for chave in ("v_kmh", "gap_m")}


def linha_do_caso(v_kmh, ecu, rc, r, arquivo=None):
    """Uma linha da matriz (dicionário plano: vai igual para o CSV)."""
    sit, motivo = situacao(v_kmh, ecu, rc, r)
    linha = {"caso": nome_caso(v_kmh, ecu), "velocidade_kmh": v_kmh, "ecu": ecu, "rc": rc,
             "situacao": sit, "motivo_situacao": motivo, "json": arquivo}
    c = (r or {}).get("ccrs")
    if not c:
        return linha
    imp = c.get("impacto") or {}
    t0 = c.get("t0") or {}
    serie = c.get("serie") or {}
    tol = c.get("tolerancias") or {}
    passo_s = r.get("passo_s") or config.PASSO_S
    linha.update({
        "veredito": c["veredito"],
        "motivos": "; ".join(c.get("motivos") or []),
        "fim": c.get("fim"),
        "v_impacto_kmh": imp.get("v_impacto_kmh"),
        "reducao_kmh": c.get("reducao_kmh"),
        "impacto_velocidade_cheia": bool(c.get("impacto_velocidade_cheia")),
        "distancia_final_m": (serie.get("gap_m") or [None])[-1],
        "t0_passo": t0.get("passo"),
        "passos": r.get("passos"),
        "assinatura": repeticoes.assinatura(r),
    })
    parada = c.get("parada")
    linha["parada_resiste_artefato"] = parada.get("resiste") if parada else None
    linha["parada_extra_m"] = parada.get("extra_m") if parada else None
    for nome in ("velocidade", "lateral", "guinada", "velocidade_alvo"):
        t = tol.get(nome) or {}
        linha["tol_%s_ok" % nome] = t.get("ok")
        linha["tol_%s_min" % nome] = t.get("min")
        linha["tol_%s_max" % nome] = t.get("max")
    if ecu != "nenhuma":
        e = r.get("ecu") or {}
        freio = e.get("freio") or {}
        p = freio.get("primeiro_pedido_passo")
        linha["freio_passo"] = p
        linha["freio_atraso_passos"] = freio.get("atraso_passos")
        # o estado que a ECU viu no pedido do passo p: o lido depois do tick p - 1
        visto = _serie_no_passo(c, p - 1) if p is not None else None
        if visto and visto["v_kmh"] and visto["v_kmh"] > 0:
            linha["freio_v_kmh"] = visto["v_kmh"]
            linha["freio_ttc_s"] = visto["gap_m"] / (visto["v_kmh"] / 3.6)
        else:
            linha["freio_v_kmh"] = linha["freio_ttc_s"] = None
        linha["freio_apos_t0_s"] = (p - t0["passo"]) * passo_s if p is not None and t0.get("passo") is not None else None
        linha["ecu_espera_p99_ms"] = (e.get("espera") or {}).get("p99_ms") if isinstance(e.get("espera"), dict) else None
    # D1: só informação (fora da situação e do código de saída)
    d1 = c.get("criterio_laco") or r.get("criterio_laco") or {}
    laco = r.get("laco") or {}
    linha["d1_aplica"] = d1.get("aplica", True) if d1 else None
    linha["d1_ok"] = d1.get("ok")
    linha["laco_p99_ms"] = laco.get("p99_ms")
    linha["laco_max_ms"] = laco.get("max_ms")
    linha["servidor_no_ar_s"] = (((r.get("servidor") or {}).get("uso")) or {}).get("no_ar_s")
    return linha


COLUNAS_CSV = (
    "caso", "velocidade_kmh", "ecu", "situacao", "motivo_situacao", "veredito", "motivos", "fim",
    "v_impacto_kmh", "reducao_kmh", "impacto_velocidade_cheia", "distancia_final_m",
    "parada_resiste_artefato", "parada_extra_m", "t0_passo", "freio_passo", "freio_apos_t0_s",
    "freio_v_kmh", "freio_ttc_s", "freio_atraso_passos",
    "tol_velocidade_ok", "tol_velocidade_min", "tol_velocidade_max",
    "tol_lateral_ok", "tol_lateral_min", "tol_lateral_max",
    "tol_guinada_ok", "tol_guinada_min", "tol_guinada_max",
    "tol_velocidade_alvo_ok", "tol_velocidade_alvo_min", "tol_velocidade_alvo_max",
    "passos", "assinatura", "rc", "d1_ok", "laco_p99_ms", "laco_max_ms", "servidor_no_ar_s", "json")


def resumo(linhas, velocidades=None, ecus=None):
    """Contagens para o topo do relatório e o código de saída."""
    velocidades = list(velocidades if velocidades is not None else sorted({l["velocidade_kmh"] for l in linhas}))
    ecus = list(ecus if ecus is not None else config.MATRIZ_ECUS)
    por = {(l["velocidade_kmh"], l["ecu"]): l for l in linhas}
    faltando = [nome_caso(v, e) for v in velocidades for e in ecus if (v, e) not in por]
    sem = [l for l in linhas if l["ecu"] == "nenhuma"]
    com = [l for l in linhas if l["ecu"] != "nenhuma"]
    validas = [v for v in velocidades
               if all((v, e) in por and por[(v, e)].get("veredito") in ("aprovado", "reprovado") for e in ecus)]
    falhas = [l["caso"] for l in linhas if l["situacao"] not in SITUACOES_OK]
    return {
        "casos": len(linhas), "casos_previstos": len(velocidades) * len(ecus), "faltando": faltando,
        "velocidades": velocidades, "ecus": ecus,
        "sem_ecu": {"n": len(sem), "batidas_velocidade_cheia": sum(1 for l in sem if l["situacao"] == ESPERADO),
                    "limite_bancada": sum(1 for l in sem if l["situacao"] == LIMITE_BANCADA)},
        "com_ecu": {"n": len(com),
                    "evitadas": sum(1 for l in com if l["situacao"] == ESPERADO and l.get("veredito") == "aprovado"),
                    "reduzidas": sum(1 for l in com if l["situacao"] == ESPERADO and l.get("veredito") == "reprovado"),
                    "limite_bancada": sum(1 for l in com if l["situacao"] == LIMITE_BANCADA)},
        "velocidades_validas": validas,
        "limite_bancada": [l["caso"] for l in linhas if l["situacao"] == LIMITE_BANCADA],
        "falhas": falhas,
        "ok": not falhas and not faltando,
    }


# --- execução -------------------------------------------------------------------------------

def executar_run(v_kmh, ecu, arq, saida, extra=(), timeout_s=None, popen=subprocess.Popen):
    """Um processo do ncap.run; a saída vai para ARQ.txt. Devolve o código (None no timeout)."""
    timeout_s = config.MATRIZ_TIMEOUT_CASO_S if timeout_s is None else timeout_s
    base = os.path.splitext(arq)[0]
    cmd = repeticoes.comando_run(v_kmh, arq, list(extra) + [
        "--ecu", ecu, "--ecu-saida", base + "_ecu"])
    with open(base + ".txt", "w", encoding="utf-8") as saida_txt:
        p = popen(cmd, stdout=saida_txt, stderr=subprocess.STDOUT)
        try:
            return p.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            # SIGINT: o run.py limpa (destrói os atores e devolve o servidor ao modo assíncrono)
            p.send_signal(signal.SIGINT)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            return None


def rodar_caso(v_kmh, ecu, saida, executar, sobras=None, log=print):
    """Roda um caso e devolve a linha da matriz. executar(v, ecu, arq) -> código do run.py."""
    os.makedirs(saida, exist_ok=True)
    arq = os.path.join(saida, nome_caso(v_kmh, ecu) + ".json")
    if sobras is not None:
        restos = sobras()
        if restos:
            linha = linha_do_caso(v_kmh, ecu, None, None, os.path.basename(arq))
            linha["motivo_situacao"] = "sobraram atores antes do caso (o resultado não vale): %s" % restos
            linha["abortar"] = True
            return linha
    if os.path.exists(arq):
        os.remove(arq)
    rc = executar(v_kmh, ecu, arq)
    try:
        with open(arq, encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        r = None
    linha = linha_do_caso(v_kmh, ecu, rc, r, os.path.basename(arq))
    if rc is None:
        linha["motivo_situacao"] = "timeout de %.0f s (o run.py recebeu SIGINT)" % config.MATRIZ_TIMEOUT_CASO_S
        linha["situacao"] = FALHA
    log("%-24s %-10s %-15s %s" % (linha["caso"], linha.get("veredito") or "-", linha["situacao"],
                                  linha["motivo_situacao"]))
    return linha


def commit(repo=None):
    """(hash curto, modificado?) do repositório; (None, None) fora do git."""
    repo = repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        h = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"], capture_output=True,
                           text=True, timeout=10)
        s = subprocess.run(["git", "-C", repo, "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, None
    if h.returncode != 0:
        return None, None
    return h.stdout.strip(), bool(s.stdout.strip())


def metadados(linhas, saida, inicio=None, fim=None):
    """Cabeçalho do relatório: data, protocolo, commit, bancada e máquina."""
    h, sujo = commit()
    primeiro = None
    for l in linhas:
        if l.get("json") and os.path.exists(os.path.join(saida, l["json"])):
            try:
                with open(os.path.join(saida, l["json"]), encoding="utf-8") as f:
                    primeiro = json.load(f)
                break
            except (OSError, ValueError):
                continue
    srv = (primeiro or {}).get("servidor") or {}
    return {
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "protocolo": dict(config.PROTOCOLO),
        "ensaio": "CCRs (Car-to-Car Rear stationary), sobreposição 100 %",
        "commit": h, "commit_modificado": sujo,
        "dut": "ECU de AEB em software (ncap/dut/aeb_ecu.py)",
        "bancada": {"simulador": "CARLA %s" % (srv.get("versao") or "0.9.15"),
                    "mapa": (primeiro or {}).get("mapa") or config.MAPA,
                    "passo_ms": ((primeiro or {}).get("passo_s") or config.PASSO_S) * 1000.0,
                    "modo": "livre, passo travado (a bancada espera o 0x0A0 de cada passo antes do tick)",
                    "barramentos": "vcan0 (veículo) e vcan2 (radar ARS408 emulado)"},
        "maquina": {"inicio": inicio, "fim": fim},
    }


def gravar(saida, linhas, meta):
    """matriz.json, matriz.csv e matriz.html em SAIDA. Devolve o resumo."""
    from ncap import relatorio_html
    os.makedirs(saida, exist_ok=True)
    res = resumo(linhas, meta.get("velocidades"), meta.get("ecus"))
    dados = dict(meta, resumo=res, linhas=linhas)
    with open(os.path.join(saida, "matriz.json"), "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    with open(os.path.join(saida, "matriz.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS_CSV, extrasaction="ignore")
        w.writeheader()
        for l in sorted(linhas, key=lambda x: (x["velocidade_kmh"], x["ecu"] != "nenhuma")):
            w.writerow({k: ("" if l.get(k) is None else l.get(k)) for k in COLUNAS_CSV})
    with open(os.path.join(saida, "matriz.html"), "w", encoding="utf-8") as f:
        f.write(relatorio_html.gerar(dados))
    return res


def rodar_matriz(velocidades, ecus, saida, executar, sobras=None, log=print, uso_servidor=None,
                 estado_maquina=maquina.estado):
    os.makedirs(saida, exist_ok=True)
    m_inicio = estado_maquina() if estado_maquina else None
    u_inicio = uso_servidor() if uso_servidor else None
    if u_inicio:
        log("servidor: %s" % servidor_local.descrever_uso(u_inicio))
    linhas = []
    for v in velocidades:
        for ecu in ecus:
            linha = rodar_caso(v, ecu, saida, executar, sobras, log)
            linhas.append(linha)
            if linha.pop("abortar", False):
                log("matriz interrompida: %s" % linha["motivo_situacao"])
                break
        else:
            continue
        break
    meta = metadados(linhas, saida, m_inicio, estado_maquina() if estado_maquina else None)
    meta.update(velocidades=list(velocidades), ecus=list(ecus),
                servidor_uso={"inicio": u_inicio, "fim": uso_servidor() if uso_servidor else None})
    res = gravar(saida, linhas, meta)
    log("sem a ECU: %d de %d batem em velocidade cheia | com a ECU: %d evitadas, %d reduzidas | "
        "limite da bancada: %d | falhas: %d" % (
            res["sem_ecu"]["batidas_velocidade_cheia"], res["sem_ecu"]["n"], res["com_ecu"]["evitadas"],
            res["com_ecu"]["reduzidas"], len(res["limite_bancada"]), len(res["falhas"])))
    log("matriz válida em %d de %d velocidades | relatório: %s" % (
        len(res["velocidades_validas"]), len(velocidades), os.path.join(saida, "matriz.html")))
    for f in res["falhas"]:
        log("  FALHA: %s" % f)
    for f in res["faltando"]:
        log("  FALTANDO: %s" % f)
    return 0 if res["ok"] else 1


# --- comparação de duas execuções -----------------------------------------------------------

def carregar(dir_ou_arq):
    arq = dir_ou_arq if dir_ou_arq.endswith(".json") else os.path.join(dir_ou_arq, "matriz.json")
    with open(arq, encoding="utf-8") as f:
        return json.load(f)


def _primeira_divergencia(dir_a, dir_b, caso):
    try:
        ra = json.load(open(os.path.join(dir_a, caso + ".json"), encoding="utf-8"))
        rb = json.load(open(os.path.join(dir_b, caso + ".json"), encoding="utf-8"))
        va, vb = ra["ccrs"]["serie"]["v_kmh"], rb["ccrs"]["serie"]["v_kmh"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return repeticoes._primeira_diferenca(va, vb)


def comparar(a, b, dir_a=None, dir_b=None):
    """a, b: os matriz.json. Mesmos casos, mesmos vereditos e mesma assinatura (bit a bit)."""
    la = {l["caso"]: l for l in a["linhas"]}
    lb = {l["caso"]: l for l in b["linhas"]}
    problemas, iguais = [], []
    for caso in sorted(set(la) | set(lb)):
        if caso not in la or caso not in lb:
            problemas.append("%s: só na execução %s" % (caso, "A" if caso in la else "B"))
            continue
        x, y = la[caso], lb[caso]
        if x.get("veredito") != y.get("veredito"):
            problemas.append("%s: veredito %s x %s" % (caso, x.get("veredito"), y.get("veredito")))
            continue
        if x.get("assinatura") is None or x.get("assinatura") != y.get("assinatura"):
            k = _primeira_divergencia(dir_a, dir_b, caso) if dir_a and dir_b else None
            problemas.append("%s: resultado não idêntico bit a bit (assinatura %s x %s%s; distância final %s x %s)" % (
                caso, x.get("assinatura"), y.get("assinatura"),
                "" if k is None else ", velocidade diverge a partir do passo %d" % k,
                x.get("distancia_final_m"), y.get("distancia_final_m")))
            continue
        iguais.append(caso)
    return {"iguais": len(problemas) == 0 and len(iguais) > 0, "casos_iguais": iguais, "problemas": problemas}


def anotar(dir_saida, comparacao, outro):
    """Grava no matriz.json de DIR a reprodutibilidade (--comparar --anotar) e refaz o HTML."""
    from ncap import relatorio_html
    dados = carregar(dir_saida)
    n = len({l["caso"] for l in dados["linhas"]})
    dados["reprodutibilidade"] = {
        "execucoes": 2, "identicas": comparacao["iguais"], "casos": n,
        "casos_iguais": len(comparacao["casos_iguais"]), "casos_diferentes": len(comparacao["problemas"]),
        "comparado_com": os.path.basename(os.path.normpath(outro)),
        "criterio": "mesmo veredito e mesma assinatura (hash da série de velocidade e da distância final)",
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    with open(os.path.join(dir_saida, "matriz.json"), "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    with open(os.path.join(dir_saida, "matriz.html"), "w", encoding="utf-8") as f:
        f.write(relatorio_html.gerar(dados))


# --- linha de comando -----------------------------------------------------------------------

def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.matriz", description=__doc__.split("\n")[0])
    p.add_argument("--saida", default=os.path.join(config.EVIDENCIAS_ETAPA_7, "matriz"))
    p.add_argument("--velocidades", type=float, nargs="+", default=list(config.MATRIZ_VELOCIDADES))
    p.add_argument("--ecus", nargs="+", choices=("nenhuma", "software", "externa"), default=list(config.MATRIZ_ECUS))
    p.add_argument("--comparar", nargs=2, metavar=("DIR_A", "DIR_B"),
                   help="compara duas execuções (vereditos e resultado bit a bit) e sai")
    p.add_argument("--anotar", action="store_true",
                   help="com --comparar: grava a reprodutibilidade no matriz.json/html das duas execuções")
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    p.add_argument("extra", nargs="*", help="argumentos repassados ao run.py (depois de --)")
    return p.parse_args(argv)


def main(argv=None, log=print):
    op = argumentos(argv)
    if op.comparar:
        da, db = op.comparar
        c = comparar(carregar(da), carregar(db), da, db)
        log("%d casos iguais (veredito e bit a bit)" % len(c["casos_iguais"]))
        for pr in c["problemas"]:
            log("  DIFERENTE: %s" % pr)
        log("RESULTADO: %s" % ("as duas execuções são idênticas" if c["iguais"] else "as execuções diferem"))
        if op.anotar:
            anotar(da, c, db)
            anotar(db, c, da)
            log("reprodutibilidade gravada nos relatórios de %s e %s" % (da, db))
        return 0 if c["iguais"] else 1
    extra = list(op.extra) + ["--host", op.host, "--porta", str(op.porta)]
    saida = os.path.abspath(op.saida)

    def executar(v, ecu, arq):
        return executar_run(v, ecu, arq, saida, extra)

    return rodar_matriz(op.velocidades, op.ecus, saida, executar,
                        lambda: repeticoes.sobras_no_mundo(op.host, op.porta), log=log,
                        uso_servidor=lambda: servidor_local.estado(op.host, op.porta).get("uso"))


if __name__ == "__main__":
    sys.exit(main())
