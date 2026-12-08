"""Medição da Etapa 1: 4 execuções do ncap/run.py e a decisão do passo.

Uso:  python -m ncap.medir_desempenho [--passos 1000] [--passo 0.010] [--saida DIR]

Roda {parado, andando} x {livre, tempo real}, grava um JSON por execução e o
relatório (relatorio.json + resumo.txt) em validacao/evidencias/etapa-1/.
A regra do passo (PROPOSTA, config.REGRA_PASSO) usa o MAIOR p99 das execuções.
Se a regra der 20 ms e a medição foi com 10 ms, mede de novo com 20 ms e decide
por essa segunda medição.

O estado de energia da máquina (tomada/bateria, governor, EPP, perfil) é lido
no início e no fim; se mudou no meio, o resumo avisa.

Códigos de saída: 0 passo escolhido; 5 nenhum passo cabe (parar e decidir);
os demais como no ncap/run.py.
"""
import argparse
import datetime
import json
import os
import signal
import sys

import carla

from ncap import barramento, config, estatisticas, maquina, run
from ncap import servidor as servidor_local

NENHUM_PASSO = 5
COMBINACOES = (("parado", False), ("andando", False), ("parado", True), ("andando", True))


def nome_execucao(r):
    return "%s_%s_%dms" % (r["cenario"], r["modo"], round(r["passo_s"] * 1000))


def consolidar(resultados, regra=None):
    """Decisão da regra pelo pior p99 entre as execuções."""
    pior = max(resultados, key=lambda r: r["tick"]["p99_ms"])
    return {
        "p99_pior_ms": pior["tick"]["p99_ms"],
        "media_pior_ms": pior["tick"]["media_ms"],
        "execucao_pior": nome_execucao(pior),
        "passo_escolhido_s": estatisticas.escolher_passo(pior["tick"]["p99_ms"] / 1000.0, regra),
    }


def decisao_final(medicoes):
    """A decisão vale para o passo com que a ÚLTIMA medição foi feita.

    - a regra pede o passo medido: fica com ele;
    - pede um passo menor que o medido (ex.: mediu 20 ms porque a 1ª medição
      pediu 20, e agora deu p99 < 7 ms): fica com o medido, o conservador;
    - pede um passo maior que o medido, ou nenhum: não fecha (None).
    """
    d = dict(medicoes[-1]["decisao"])
    medido, pedido = medicoes[-1]["passo_s"], d["passo_escolhido_s"]
    d["passo_escolhido_s"] = None if pedido is None or pedido > medido else medido
    return d


def tabela(resultados):
    linhas = ["%-26s %7s %7s %7s %7s %7s %8s %9s" % (
        "execução", "média", "p50", "p95", "p99", "máx", "> passo", "overruns")]
    for r in resultados:
        t = r["tick"]
        ov = "-"
        if r.get("tempo_real"):
            ov = "%d/%d" % (r["tempo_real"]["overruns_apos_aquecimento"], t["n"])
        linhas.append("%-26s %7.2f %7.2f %7.2f %7.2f %7.2f %8d %9s" % (
            nome_execucao(r), t["media_ms"], t["p50_ms"], t["p95_ms"], t["p99_ms"], t["max_ms"],
            r["acima_do_passo"], ov))
    return linhas


def texto_resumo(rel):
    regra = ", ".join("p99 < %.0f ms -> %.0f ms" % (lim * 1000, p * 1000) for lim, p in rel["regra_passo"])
    linhas = [
        "Etapa 1 — desempenho do tick (ncap/medir_desempenho.py)",
        "data: %s" % rel["data"],
        "mapa: %s | passos por execução: %d (os %d primeiros fora das estatísticas) | servidor %s"
        % (rel["mapa"], rel["passos"], rel["aquecimento"], rel["servidor"]),
        "máquina (início): %s" % maquina.descrever(rel["maquina"]["inicio"]),
        "máquina (fim):    %s" % maquina.descrever(rel["maquina"]["fim"]),
        "cpu: %s | kernel %s" % (rel["maquina"]["inicio"].get("cpu"), rel["maquina"]["inicio"].get("kernel")),
        "servidor: %s" % (rel["servidor_processo"]["linha"] or "?"),
    ]
    for aviso in rel["servidor_processo"]["avisos"]:
        linhas.append("AVISO (servidor): %s" % aviso)
    if rel["maquina"]["mudancas"]:
        linhas.append("AVISO: o estado da máquina mudou durante a medição: %s" % "; ".join(
            "%s %s -> %s" % m for m in rel["maquina"]["mudancas"]))
    for medicao in rel["medicoes"]:
        linhas += ["", "passo %.0f ms (tempos do world.tick() em ms; '> passo' = ticks com tick > passo; "
                   "overruns = após o aquecimento/n):"
                   % (medicao["passo_s"] * 1000)]
        linhas += tabela(medicao["resultados"])
        d = medicao["decisao"]
        linhas.append("pior p99: %.2f ms (%s)" % (d["p99_pior_ms"], d["execucao_pior"]))
    d = rel["decisao"]
    linhas += ["", "regra (PROPOSTA): %s; senão parar e decidir." % regra]
    if d["passo_escolhido_s"] is None:
        linhas.append("DECISÃO: nenhum passo cabe (pior p99 %.2f ms). Parar e decidir com o grupo." % d["p99_pior_ms"])
    else:
        linhas.append("DECISÃO: passo de %.0f ms (pior p99 %.2f ms, média %.2f ms)."
                      % (d["passo_escolhido_s"] * 1000, d["p99_pior_ms"], d["media_pior_ms"]))
    return "\n".join(linhas) + "\n"


def medir(client, passo, passos, saida, log):
    resultados = []
    for cenario, tempo_real in COMBINACOES:
        argv = ["--cenario", cenario, "--passos", str(passos), "--passo", str(passo)]
        if tempo_real:
            argv.append("--realtime")
        r = run.executar(client, run.argumentos(argv), log=log)
        r["maquina_execucao"] = r.pop("maquina")
        with open(os.path.join(saida, "desempenho_%s.json" % nome_execucao(r)), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        log(run.descrever(r))
        resultados.append(r)
    return {"passo_s": passo, "resultados": resultados, "decisao": consolidar(resultados)}


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.medir_desempenho", description=__doc__.split("\n")[0])
    p.add_argument("--passos", type=int, default=config.PASSOS_MEDICAO)
    p.add_argument("--passo", type=float, default=config.PASSO_S)
    p.add_argument("--saida", default=config.EVIDENCIAS_ETAPA_1)
    p.add_argument("--bus", choices=barramento.opcoes(), default=config.BUS_PADRAO)
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    return p.parse_args(argv)


def main(argv=None):
    op = argumentos(argv)
    os.makedirs(op.saida, exist_ok=True)
    signal.signal(signal.SIGTERM, run._sigterm_handler)
    try:
        barramentos = barramento.abrir(op.bus)
    except barramento.NaoImplementado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.BUS_NAO_IMPLEMENTADO
    except OSError as erro:
        print("ERRO: barramento %s indisponível (%s)" % (op.bus, erro), file=sys.stderr)
        return run.BUS_INDISPONIVEL
    try:
        client = carla.Client(op.host, op.porta)
        client.set_timeout(config.TIMEOUT_S)
        inicio = maquina.estado()
        processo = servidor_local.estado(op.host, op.porta)
        print("servidor: %s" % (processo["linha"] or "?"))
        for aviso in processo["avisos"]:
            print("AVISO (servidor): %s" % aviso)
        print("máquina: %s" % maquina.descrever(inicio))
        medicoes = [medir(client, op.passo, op.passos, op.saida, print)]
        escolhido = medicoes[0]["decisao"]["passo_escolhido_s"]
        if escolhido is not None and escolhido > op.passo:
            print("a regra pede %.0f ms: medindo de novo com esse passo..." % (escolhido * 1000))
            medicoes.append(medir(client, escolhido, op.passos, op.saida, print))
        fim = maquina.estado()
    except run.ServidorSincrono as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.SERVIDOR_SINCRONO
    except KeyboardInterrupt:
        print("interrompido; servidor restaurado.", file=sys.stderr)
        return run.INTERROMPIDO
    except RuntimeError as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.ERRO
    finally:
        barramento.fechar(barramentos)

    decisao = decisao_final(medicoes)
    primeiro = medicoes[0]["resultados"][0]
    rel = {
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mapa": primeiro["mapa"],
        "passos": op.passos,
        "aquecimento": primeiro["aquecimento"],
        "servidor": primeiro["servidor"]["versao"],
        "servidor_processo": processo,
        "regra_passo": [list(x) for x in config.REGRA_PASSO],
        "maquina": {"inicio": inicio, "fim": fim, "mudancas": maquina.mudancas(inicio, fim)},
        "medicoes": [{"passo_s": m["passo_s"], "decisao": m["decisao"],
                      "execucoes": [nome_execucao(r) for r in m["resultados"]],
                      "resultados": [{k: v for k, v in r.items() if k != "amostras_ms"} for r in m["resultados"]]}
                     for m in medicoes],
        "decisao": decisao,
    }
    with open(os.path.join(op.saida, "relatorio.json"), "w", encoding="utf-8") as f:
        json.dump(rel, f, ensure_ascii=False, indent=1)
    texto = texto_resumo(rel)
    with open(os.path.join(op.saida, "resumo.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    print()
    print(texto, end="")
    print("relatório: %s/relatorio.json e resumo.txt" % op.saida)
    return run.OK if decisao["passo_escolhido_s"] is not None else NENHUM_PASSO


if __name__ == "__main__":
    sys.exit(main())
