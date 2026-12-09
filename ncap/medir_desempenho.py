"""Medição das Etapas 1 e 2: 4 execuções do ncap/run.py, a regra do passo e o critério do laço.

Uso:  python -m ncap.medir_desempenho [--passos 5000] [--passo 0.010] [--saida DIR] [--sem-ponte]
                                     [--sem-radar] [--ecu nenhuma|software|externa]

Roda {parado, andando} x {livre, tempo real}, com a ponte publicando o estado no
vcan0 (Etapa 2) e o radar emulado publicando a lista de objetos no vcan2 (Etapa 4),
grava um JSON por execução e o relatório (relatorio.json +
resumo.txt) em validacao/evidencias/etapa-2/.
  - Regra do passo (Etapa 1, PROPOSTA, config.REGRA_PASSO): o MAIOR p99 do tick.
    Se a regra der 20 ms e a medição foi com 10 ms, mede de novo com 20 ms e
    decide por essa segunda medição.
  - Critério do laço (Etapa 2, PROPOSTA, config.CRITERIO_LACO): em CADA execução,
    p99, laços acima do passo, máximo e, no tempo real, overruns e atraso máximo.
    Vale para o laço SEM a ECU; repetir na Etapa 6, com a espera pelo 0x0A0.
  - Etapa 6 (--ecu software): cada execução sobe uma ECU nova (ncap.dut.aeb_ecu, processo
    filho) e espera o 0x0A0 a cada passo, como o run.py --ecu software. O resumo traz o laço
    por parcela (tick, radar, ponte, espera pela ECU, resto) e a atribuição dos laços acima
    do passo à parcela dominante: um estouro do tick não vai para a conta da ECU.

O estado de energia da máquina (tomada/bateria, governor, EPP, perfil) é lido
no início e no fim; se mudou no meio, o resumo avisa.

Códigos de saída: 0 passo escolhido e critério do laço cumprido; 5 nenhum passo
cabe ou o laço não cabe (parar e decidir); 6 alguma execução teve colisão
(reprovada); 1 erro (inclusive reta insuficiente no "andando"); os demais como
no ncap/run.py.
"""
import argparse
import datetime
import json
import os
import signal
import sys

import carla

from ncap import barramento, config, estatisticas, maquina, run
from ncap import elo_ecu
from ncap import radar as radar_mod
from ncap import servidor as servidor_local
from ncap.dut import processo as processo_ecu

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


def tabela_laco(resultados):
    """Laço completo, tick e o que a ponte soma (laço − tick), em ms; saturações de cada execução."""
    linhas = ["%-26s %9s %9s %9s %9s %8s %11s %11s  %s" % (
        "execução", "tick p99", "laço méd", "laço p99", "laço máx", "> passo", "ponte p99", "ponte máx",
        "saturações")]
    for r in resultados:
        t, l, d = r["tick"], r["laco"], r["laco_menos_tick"]
        linhas.append("%-26s %9.2f %9.2f %9.2f %9.2f %8d %11.3f %11.3f  %s" % (
            nome_execucao(r), t["p99_ms"], l["media_ms"], l["p99_ms"], l["max_ms"], r["laco_acima_do_passo"],
            d["p99_ms"], d["max_ms"], _saturacoes(r)))
    return linhas


def _saturacoes(r):
    s = (r.get("ponte") or {}).get("saturacoes") or {}
    return ",".join("%s:%d" % kv for kv in sorted(s.items())) or "0"


def custo_da_ponte(resultados):
    """Tempos da ponte (leitura, codificação, envio e cada get_*) da 1ª execução com ponte, em µs."""
    r = next((r for r in resultados if r.get("ponte")), None)
    if r is None:
        return ["ponte desligada (--sem-ponte): sem custo a mostrar"]
    p = r["ponte"]
    linhas = ["custo da ponte em %s (µs; média / p99 / máx):" % nome_execucao(r)]
    for nome in ("leitura", "codificacao", "envio"):
        e = p[nome]
        linhas.append("  %-22s %8.1f %8.1f %8.1f" % (nome, e["media_ms"] * 1e3, e["p99_ms"] * 1e3, e["max_ms"] * 1e3))
    for nome, e in p["getters"].items():
        if e:
            linhas.append("  %-22s %8.1f %8.1f %8.1f  (n=%d)" % (
                nome, e["media_ms"] * 1e3, e["p99_ms"] * 1e3, e["max_ms"] * 1e3, e["n"]))
    linhas.append("  quadros %s | saturações %s | erros de envio %d" % (
        " ".join("%s:%d" % kv for kv in p["quadros"].items()), p["saturacoes"] or "nenhuma", p["erros_envio"]))
    return linhas


def custo_do_radar(resultados):
    """Tempos do radar (leitura e codificação por ciclo, envio, cada get_*) da 1ª execução com radar, em µs."""
    r = next((r for r in resultados if r.get("radar")), None)
    if r is None:
        return ["radar desligado (--sem-radar): sem custo a mostrar"]
    rd = r["radar"]
    linhas = ["custo do radar em %s (µs; média / p99 / máx; só nos passos em que ele publica):" % nome_execucao(r)]
    for nome in ("leitura", "codificacao", "envio"):
        e = rd.get(nome)
        if e:
            linhas.append("  %-22s %8.1f %8.1f %8.1f  (n=%d)" % (
                nome, e["media_ms"] * 1e3, e["p99_ms"] * 1e3, e["max_ms"] * 1e3, e["n"]))
    for nome, e in rd["getters"].items():
        if e:
            linhas.append("  %-22s %8.1f %8.1f %8.1f  (n=%d)" % (
                nome, e["media_ms"] * 1e3, e["p99_ms"] * 1e3, e["max_ms"] * 1e3, e["n"]))
    linhas.append("  quadros %s | ciclos %d | até %d objetos | saturações %s | erros de envio %d" % (
        " ".join("%s:%d" % kv for kv in rd["quadros"].items()), rd["ciclos_objetos"], rd["objetos_max"],
        rd["saturacoes"] or "nenhuma", rd["erros_envio"]))
    return linhas


def colisoes(resultados):
    """{execução: resumo das colisões} só das execuções que bateram (cada uma está reprovada)."""
    return {nome_execucao(r): r["colisoes"] for r in resultados if (r.get("colisoes") or {}).get("n")}


def texto_colisoes(por_execucao):
    if not por_execucao:
        return ["colisões: nenhuma"]
    return ["COLISÃO: %s (%d eventos, 1º no passo %s com %s): execução REPROVADA" % (
        nome, c["n"], c["primeira"]["passo"], c["primeira"]["outro"]) for nome, c in por_execucao.items()]


def tabela_parcelas(resultados):
    """Etapa 6: o laço por parcela (p99 / máx em ms) e quem estourou o passo em cada execução."""
    nomes = ("tick", "radar", "ponte", "espera_ecu", "resto")
    linhas = ["%-26s %s  %s" % ("execução", " ".join("%-15s" % ("%s p99/máx" % n) for n in nomes),
                                 "laços > passo por parcela")]
    for r in resultados:
        p = r.get("parcelas")
        if not p:
            continue
        cel = []
        for n in nomes:
            e = p["series"].get(n)
            cel.append("%-15s" % ("%.3f/%.2f" % (e["p99_ms"], e["max_ms"]) if e else "-"))
        acima = p["laco_acima_do_passo_por_parcela"]
        linhas.append("%-26s %s  %s" % (nome_execucao(r), " ".join(cel),
                                         " ".join("%s:%d" % (n, acima[n]) for n in nomes if acima[n]) or "nenhum"))
    return linhas


def texto_ecu(resultados):
    """Etapa 6: a espera pelo 0x0A0 (o orçamento de tempo real; o timeout é outra coisa)."""
    linhas = []
    for r in resultados:
        e = r.get("ecu")
        if not e:
            continue
        esp = e["espera"] or {}
        linhas.append("  %-26s ECU %s: %d respostas, espera média %.3f / p99 %.3f / máx %.3f ms, duplicados %d%s" % (
            nome_execucao(r), e["modo"], e["respondidos"], esp.get("media_ms", float("nan")),
            esp.get("p99_ms", float("nan")), esp.get("max_ms", float("nan")), e["ecos_duplicados"],
            " | SEM RESPOSTA: %s" % e["sem_resposta"]["mensagem"] if e["sem_resposta"] else ""))
    if linhas:
        linhas.insert(0, "espera pelo 0x0A0 (timeout de falha: %.0f ms; não é o orçamento):" % (
            config.ECU_TIMEOUT_S * 1000))
    return linhas


def falhas_da_ecu(resultados):
    return {nome_execucao(r): {"sem_resposta": r["ecu"]["sem_resposta"], "ecos_duplicados": r["ecu"]["ecos_duplicados"]}
            for r in resultados if r.get("ecu") and (r["ecu"]["sem_resposta"] or r["ecu"]["ecos_duplicados"])}


def codigo_saida(rel):
    """0 ok; 5 (NENHUM_PASSO) passo ou laço não cabem; 6 (run.COLISAO) alguma execução bateu;
    13/8 a ECU não respondeu / respondeu a mais (Etapa 6)."""
    falhas = rel.get("falhas_ecu") or {}
    if any(f["sem_resposta"] for f in falhas.values()):
        return run.ECU_SEM_RESPOSTA
    if falhas:
        return run.CCRS_INVALIDO
    if rel["decisao"]["passo_escolhido_s"] is None or not rel["criterio_laco"]["ok"]:
        return NENHUM_PASSO
    return run.COLISAO if rel.get("colisoes") else run.OK


def criterio_laco(resultados, criterio=None):
    """Critério do laço em cada execução; ok só se todas passarem."""
    por_execucao = {nome_execucao(r): estatisticas.avaliar_laco(r, criterio) for r in resultados}
    return {"execucoes": por_execucao, "ok": all(a["ok"] for a in por_execucao.values())}


def texto_criterio(rel):
    c = rel["criterio_laco"]
    lim = rel["criterio_laco_limites"]
    passo_ms = rel["decisao"].get("passo_medido_s", rel["medicoes"][-1]["passo_s"]) * 1000.0
    linhas = ["", "critério do laço (PROPOSTA, Etapa 2 D1; laço SEM a ECU, repetir na Etapa 6): "
              "p99 < %.0f ms; > passo <= %.1f%%; máx < %.0f ms; no tempo real, overruns <= %.1f%% e "
              "atraso máx < %.0f ms" % (lim["p99_max_s"] * 1000, lim["fracao_acima_do_passo_max"] * 100,
                                        lim["max_em_passos"] * passo_ms, lim["fracao_overruns_max"] * 100,
                                        lim["atraso_max_em_passos"] * passo_ms)]
    for nome, a in c["execucoes"].items():
        partes = ["%s %s/%s %s" % (item, _num(v["valor"]), _num(v["limite"]), "ok" if v["ok"] else "REPROVADO")
                  for item, v in a["itens"].items()]
        linhas.append("  %-26s %s" % (nome, " | ".join(partes)))
    if c["ok"] and rel["decisao"]["passo_escolhido_s"] is not None:
        linhas.append("LAÇO: passo de %.0f ms confirmado (critério do laço cumprido em todas as execuções)."
                      % (rel["decisao"]["passo_escolhido_s"] * 1000))
    else:
        fora = ["%s: %s" % (nome, ", ".join(k for k, v in a["itens"].items() if not v["ok"]))
                for nome, a in c["execucoes"].items() if not a["ok"]]
        linhas.append("LAÇO NÃO CABE: %s. Parar e decidir com o grupo." % ("; ".join(fora) or "nenhum passo cabe"))
    return linhas


def _num(v):
    return "%d" % v if isinstance(v, int) else "%.2f" % v


def texto_resumo(rel):
    regra = ", ".join("p99 < %.0f ms -> %.0f ms" % (lim * 1000, p * 1000) for lim, p in rel["regra_passo"])
    linhas = [
        "Etapas 1 e 2 — desempenho do tick e do laço com a ponte CAN (ncap/medir_desempenho.py)",
        "data: %s" % rel["data"],
        "mapa: %s | passos por execução: %d (os %d primeiros fora das estatísticas) | servidor %s"
        % (rel["mapa"], rel["passos"], rel["aquecimento"], rel["servidor"]),
        "renderização: %s (no_rendering_mode %s)" % (
            rel.get("renderizacao", "desligar"),
            "não alterado" if rel.get("renderizacao") == "manter" else "ligado durante as execuções"),
        "máquina (início): %s" % maquina.descrever(rel["maquina"]["inicio"]),
        "máquina (fim):    %s" % maquina.descrever(rel["maquina"]["fim"]),
        "cpu: %s | kernel %s" % (rel["maquina"]["inicio"].get("cpu"), rel["maquina"]["inicio"].get("kernel")),
        "servidor: %s" % (rel["servidor_processo"]["linha"] or "?"),
        "servidor (início): %s" % servidor_local.descrever_uso(rel["servidor_processo"].get("uso")),
    ]
    if "servidor_uso_fim" in rel:
        linhas.append("servidor (fim):    %s" % servidor_local.descrever_uso(rel["servidor_uso_fim"]))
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
        if all(r.get("laco") and r.get("laco_menos_tick") for r in medicao["resultados"]):
            linhas += ["", "laço completo (envio + tick + leitura + codificação; ponte = laço − tick; ms):"]
            linhas += tabela_laco(medicao["resultados"])
            linhas += custo_da_ponte(medicao["resultados"])
            linhas += custo_do_radar(medicao["resultados"])
            if any(r.get("parcelas") for r in medicao["resultados"]):
                linhas += ["", "laço por parcela (Etapa 6; ms; cada laço > passo vai para a parcela dominante):"]
                linhas += tabela_parcelas(medicao["resultados"])
            linhas += texto_ecu(medicao["resultados"])
    d = rel["decisao"]
    linhas += ["", "regra (PROPOSTA): %s; senão parar e decidir." % regra]
    if d["passo_escolhido_s"] is None:
        linhas.append("DECISÃO: nenhum passo cabe (pior p99 %.2f ms). Parar e decidir com o grupo." % d["p99_pior_ms"])
    else:
        linhas.append("DECISÃO: passo de %.0f ms (pior p99 %.2f ms, média %.2f ms)."
                      % (d["passo_escolhido_s"] * 1000, d["p99_pior_ms"], d["media_pior_ms"]))
    if rel.get("criterio_laco"):
        linhas += texto_criterio(rel)
    if "colisoes" in rel:
        linhas += [""] + texto_colisoes(rel["colisoes"])
    for nome, f in (rel.get("falhas_ecu") or {}).items():
        linhas.append("ECU: %s: %s" % (nome, f["sem_resposta"]["mensagem"] if f["sem_resposta"] else
                                       "%d 0x0A0 a mais (inválido)" % f["ecos_duplicados"]))
    return "\n".join(linhas) + "\n"


def medir(client, passo, passos, saida, log, bus=None, sem_ponte=False, renderizacao="desligar",
          bus_radar=None, sem_radar=False, ecu="nenhuma", bus_ecu=None, fabrica_ecu=None):
    resultados = []
    for cenario, tempo_real in COMBINACOES:
        argv = ["--cenario", cenario, "--passos", str(passos), "--passo", str(passo),
                "--renderizacao", renderizacao]
        if tempo_real:
            argv.append("--realtime")
        if sem_ponte:
            argv.append("--sem-ponte")
        if sem_radar:
            argv.append("--sem-radar")
        argv += ["--ecu", ecu]
        op_run = run.argumentos(argv)
        if op_run.visual or op_run.gravar:
            # nunca medir com o visual (renderização) ou o gravador (escreve a cada frame)
            raise ValueError("o medir_desempenho não aceita --visual nem --gravar")
        filha = None
        if ecu == "software":          # uma ECU nova por execução (estado zerado), como o run.py
            pasta = os.path.join(saida, "ecu_%s_%s" % (cenario, "tempo_real" if tempo_real else "livre"))
            os.makedirs(pasta, exist_ok=True)
            filha = (fabrica_ecu or processo_ecu.EcuFilha)(
                log=os.path.join(pasta, "ecu.jsonl"), resumo=os.path.join(pasta, "ecu_resumo.json"),
                stderr=os.path.join(pasta, "ecu_stderr.txt"), timeout_pronta=config.ECU_PRONTA_TIMEOUT_S)
            filha.subir()
        try:
            com_ecu = {"bus_ecu": bus_ecu} if ecu != "nenhuma" else {}
            r = run.executar(client, op_run, log=log, bus=bus, bus_radar=bus_radar, **com_ecu)
        finally:
            if filha is not None:
                filha.parar()
        r["maquina_execucao"] = r.pop("maquina")
        r["criterio_laco"] = estatisticas.avaliar_laco(r)
        with open(os.path.join(saida, "desempenho_%s.json" % nome_execucao(r)), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        log(run.descrever(r))
        resultados.append(r)
    return {"passo_s": passo, "resultados": resultados, "decisao": consolidar(resultados)}


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.medir_desempenho", description=__doc__.split("\n")[0])
    p.add_argument("--passos", type=int, default=config.PASSOS_MEDICAO)
    p.add_argument("--passo", type=float, default=config.PASSO_S)
    p.add_argument("--saida", default=config.EVIDENCIAS_ETAPA_2)
    p.add_argument("--sem-ponte", action="store_true", help="mede sem publicar no CAN (como na Etapa 1)")
    p.add_argument("--sem-radar", action="store_true", help="mede sem o radar emulado no vcan2 (Etapa 4)")
    p.add_argument("--bus", choices=barramento.opcoes(), default=config.BUS_PADRAO)
    p.add_argument("--renderizacao", choices=("desligar", "manter"), default="desligar",
                   help="repassado ao run.py (Etapa 3: medir os dois modos)")
    p.add_argument("--ecu", choices=("nenhuma", "software", "externa"), default="nenhuma",
                   help="Etapa 6: D1 com a espera pelo 0x0A0 (software: uma ECU nova por execução)")
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    op = p.parse_args(argv)
    if op.ecu != "nenhuma" and op.sem_ponte:
        p.error("--ecu precisa da ponte (o 0x110): não combina com --sem-ponte")
    return op


def main(argv=None, fabrica_bus=None, fabrica_cliente=None, fabrica_ecu=None):
    op = argumentos(argv)
    fab = {"fabrica": fabrica_bus} if fabrica_bus else {}
    bus_ecu = None
    os.makedirs(op.saida, exist_ok=True)
    signal.signal(signal.SIGTERM, run._sigterm_handler)
    try:
        barramentos = barramento.abrir(op.bus, **fab)
    except barramento.NaoImplementado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.BUS_NAO_IMPLEMENTADO
    except OSError as erro:
        print("ERRO: barramento %s indisponível (%s)" % (op.bus, erro), file=sys.stderr)
        return run.BUS_INDISPONIVEL
    try:
        if not op.sem_radar and not radar_mod.dbc_existe():
            print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
            return run.RADAR_DBC_AUSENTE
        if op.ecu != "nenhuma":
            bus_ecu = barramento.abrir_papel(op.bus, "veiculo", **fab)
            vistos = elo_ecu.silencio(bus_ecu, config.ECU_SILENCIO_S)
            if vistos:
                print("ERRO: outra ECU respondendo no barramento do veículo (%d quadros 0x0A0 antes de começar)"
                      % vistos, file=sys.stderr)
                return run.OUTRA_ECU
        client = (fabrica_cliente or carla.Client)(op.host, op.porta)
        client.set_timeout(config.TIMEOUT_S)
        inicio = maquina.estado()
        processo = servidor_local.estado(op.host, op.porta)
        if servidor_local.com_janela(processo):
            # feat/gravacao-replay: com janela, o tick mede a renderização, não o laço
            print("ERRO: servidor com janela (sem -RenderOffScreen): os números de desempenho não valem. "
                  "Suba sem janela: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh (sem UP_NCAP_JANELA)",
                  file=sys.stderr)
            return run.SERVIDOR_COM_JANELA
        print("servidor: %s" % (processo["linha"] or "?"))
        print("servidor: %s" % servidor_local.descrever_uso(processo.get("uso")))
        for aviso in processo["avisos"]:
            print("AVISO (servidor): %s" % aviso)
        print("máquina: %s" % maquina.descrever(inicio))
        bus, bus_radar = barramentos.get("veiculo"), barramentos.get("radar")
        medicoes = [medir(client, op.passo, op.passos, op.saida, print, bus, op.sem_ponte, op.renderizacao,
                          bus_radar, op.sem_radar, op.ecu, bus_ecu, fabrica_ecu)]
        escolhido = medicoes[0]["decisao"]["passo_escolhido_s"]
        if escolhido is not None and escolhido > op.passo:
            print("a regra pede %.0f ms: medindo de novo com esse passo..." % (escolhido * 1000))
            medicoes.append(medir(client, escolhido, op.passos, op.saida, print, bus, op.sem_ponte,
                                     op.renderizacao, bus_radar, op.sem_radar, op.ecu, bus_ecu, fabrica_ecu))
        fim = maquina.estado()
        uso_fim = servidor_local.estado(op.host, op.porta).get("uso")
    except run.ServidorSincrono as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.SERVIDOR_SINCRONO
    except run.MapaErrado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.MAPA_ERRADO
    except processo_ecu.EcuNaoPronta as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.ECU_NAO_PRONTA
    except KeyboardInterrupt:
        print("interrompido; servidor restaurado.", file=sys.stderr)
        return run.INTERROMPIDO
    except RuntimeError as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return run.ERRO
    finally:
        barramento.fechar(barramentos)
        barramento.fechar({"ecu": bus_ecu} if bus_ecu is not None else None)

    decisao = decisao_final(medicoes)
    primeiro = medicoes[0]["resultados"][0]
    rel = {
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mapa": primeiro["mapa"],
        "renderizacao": op.renderizacao,
        "passos": op.passos,
        "aquecimento": primeiro["aquecimento"],
        "servidor": primeiro["servidor"]["versao"],
        "servidor_processo": processo,
        "servidor_uso_fim": uso_fim,
        "regra_passo": [list(x) for x in config.REGRA_PASSO],
        "maquina": {"inicio": inicio, "fim": fim, "mudancas": maquina.mudancas(inicio, fim)},
        "medicoes": [{"passo_s": m["passo_s"], "decisao": m["decisao"],
                      "execucoes": [nome_execucao(r) for r in m["resultados"]],
                      "resultados": [{k: v for k, v in r.items() if k not in ("amostras_ms", "amostras_laco_ms")}
                                     for r in m["resultados"]]}
                     for m in medicoes],
        "decisao": dict(decisao, passo_medido_s=medicoes[-1]["passo_s"]),
        "criterio_laco_limites": dict(config.CRITERIO_LACO),
        "criterio_laco": criterio_laco(medicoes[-1]["resultados"]),
        "colisoes": colisoes([r for m in medicoes for r in m["resultados"]]),
        "ecu": op.ecu,
        "falhas_ecu": falhas_da_ecu([r for m in medicoes for r in m["resultados"]]),
    }
    with open(os.path.join(op.saida, "relatorio.json"), "w", encoding="utf-8") as f:
        json.dump(rel, f, ensure_ascii=False, indent=1)
    texto = texto_resumo(rel)
    with open(os.path.join(op.saida, "resumo.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    print()
    print(texto, end="")
    print("relatório: %s/relatorio.json e resumo.txt" % op.saida)
    return codigo_saida(rel)


if __name__ == "__main__":
    sys.exit(main())
