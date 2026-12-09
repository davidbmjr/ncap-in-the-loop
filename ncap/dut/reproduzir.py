"""Reproduz um log com o canplayer contra a ECU de AEB, sem o CARLA (Etapa 5, "Pronto quando").

Uso:  python -m ncap.dut.reproduzir --json-run JSON_DO_RUN --saida DIR
      python -m ncap.dut.reproduzir --sintetico 80 [--perder-a 1.0] [--picos] [--sem-alvo] --saida DIR
      python -m ncap.dut.reproduzir --latencia 5000 --saida DIR

Passos:
  1. gera o log (ncap/dut/log_ccrs.py) e a verdade (TTC real por passo);
  2. confere que o vcan0 e o vcan2 existem e estão em silêncio (nenhum outro processo
     publicando: a análise conta os quadros);
  3. sobe um `candump -ta any` (um socket só: timestamps do kernel nos dois barramentos) e a
     ECU (`python -m ncap.dut.aeb_ecu`, em processo próprio), e espera o "ECU pronta";
  4. `canplayer -I LOG` (tempo real: ~13 s num CCRs a 50 km/h);
  5. pede a parada da ECU (SIGTERM, handler idempotente) e do candump (SIGINT): são os
     processos que este script criou;
  6. analisa a captura (ncap/dut/latencia.py) e o log jsonl da ECU (a lista usada em cada
     0x110 tem que ser a última com j <= o do 0x110).

--latencia N: log sintético com N quadros 0x110 e o alvo parado a distância constante (sem
frenagem), para medir a latência da ECU com a carga do radar; grava o estado da máquina
(ncap/maquina.py: só vale na tomada).

AEB_ECU_PATH=arquivo.py roda essa cópia da ECU no lugar do ncap.dut.aeb_ecu (negativos).

Códigos: 0 tudo certo; 1 algum item reprovado; 3 vcan0/vcan2 ausente; 4 barramento ocupado;
5 a ECU não ficou pronta; 10 radar.dbc ausente.
"""
import argparse
import json
import os
import select
import signal
import subprocess
import sys
import time

import can

from ncap import config, maquina
from ncap import ponte as ponte_mod
from ncap import radar as radar_mod
from ncap.dut import aeb_ecu, latencia, log_ccrs

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OK, REPROVADO, VCAN_AUSENTE, OCUPADO, ECU_NAO_PRONTA, RADAR_DBC_AUSENTE = 0, 1, 3, 4, 5, 10
CANAIS = config.BARRAMENTOS["vcan"]


class Falha(RuntimeError):
    def __init__(self, codigo, texto):
        super().__init__(texto)
        self.codigo = codigo


def vcan_existe(canal):
    return os.path.exists("/sys/class/net/%s" % canal)


def em_silencio(canais, segundos=0.3):
    """Nenhum quadro em `segundos` nos canais (outro processo publicando estragaria a contagem)."""
    buses = [can.Bus(interface="socketcan", channel=c) for c in canais]
    try:
        fim = time.monotonic() + segundos
        while time.monotonic() < fim:
            for b in buses:
                if b.recv(timeout=0.02) is not None:
                    return False
        return True
    finally:
        for b in buses:
            try:
                b.shutdown()
            except Exception:  # noqa: BLE001
                pass


def esperar_linha(proc, prefixo, timeout):
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        if proc.poll() is not None:
            return False
        pronto, _, _ = select.select([proc.stdout], [], [], 0.1)
        if pronto:
            linha = proc.stdout.readline()
            if linha.startswith(prefixo):
                return True
    return False


def comando_ecu(pasta, python):
    caminho = os.environ.get("AEB_ECU_PATH")
    base = [python, caminho] if caminho else [python, "-m", "ncap.dut.aeb_ecu"]
    return base + ["--log", os.path.join(pasta, "ecu.jsonl"), "--json", os.path.join(pasta, "ecu_resumo.json")]


def conferir_lista_usada(arq_jsonl, verdade):
    """A lista usada em cada 0x110 é a última com j <= o j daquele 0x110? (lado da ECU)"""
    por_j = sorted((j, int(meas)) for meas, j in verdade["listas"].items())
    j_110 = verdade["j_0x110"]
    erradas, n, exemplos = 0, 0, []
    with open(arq_jsonl, encoding="utf-8") as f:
        for linha in f:
            e = json.loads(linha)
            if e["n"] - 1 >= len(j_110):
                break
            j = j_110[e["n"] - 1]
            anteriores = [m for jl, m in por_j if jl <= j]
            esperado = anteriores[-1] if anteriores else None
            n += 1
            if e["meas_usada"] != esperado:
                erradas += 1
                if len(exemplos) < 5:
                    exemplos.append({"n": e["n"], "j": j, "meas_usada": e["meas_usada"], "esperada": esperado})
    return {"conferidos": n, "erradas": erradas, "exemplos": exemplos}


def reproduzir(g, verdade, pasta, python=None, espera_freio=True, timeout_pronta=15.0, log=print):
    os.makedirs(pasta, exist_ok=True)
    for c in CANAIS.values():
        if not vcan_existe(c):
            raise Falha(VCAN_AUSENTE, "%s não existe (o up_ncap cria o vcan0 e o vcan2)" % c)
    if not em_silencio(CANAIS.values()):
        raise Falha(OCUPADO, "há tráfego no vcan0/vcan2: pare o outro processo (ncap.run, canplayer) e repita")
    arq_log = os.path.join(pasta, "reproduzido.log")
    log_ccrs.gravar(g, verdade, arq_log, os.path.join(pasta, "verdade.json"))
    python = python or sys.executable
    cap = os.path.join(pasta, "captura.txt")
    env = dict(os.environ, PYTHONPATH=REPO + os.pathsep + os.environ.get("PYTHONPATH", ""))
    f_cap = open(cap, "w", encoding="utf-8")
    f_ecu_err = open(os.path.join(pasta, "ecu_stderr.txt"), "w", encoding="utf-8")
    candump = subprocess.Popen(["stdbuf", "-oL", "candump", "-ta", "any"], stdout=f_cap,
                               stderr=subprocess.STDOUT, cwd=REPO)
    ecu = subprocess.Popen(comando_ecu(pasta, python), stdout=subprocess.PIPE, stderr=f_ecu_err,
                           text=True, cwd=REPO, env=env)
    saida_ecu = ""
    try:
        if not esperar_linha(ecu, "ECU pronta", timeout_pronta):
            raise Falha(ECU_NAO_PRONTA, "a ECU não ficou pronta em %.0f s (veja %s/ecu_stderr.txt)"
                        % (timeout_pronta, pasta))
        time.sleep(0.3)                         # o candump já está escutando
        t0 = time.monotonic()
        player = subprocess.run(["canplayer", "-I", arq_log], cwd=REPO, capture_output=True, text=True)
        duracao = time.monotonic() - t0
        time.sleep(0.3)                         # as últimas respostas da ECU
        if player.returncode != 0:
            raise Falha(REPROVADO, "canplayer saiu com %d: %s" % (player.returncode, player.stderr.strip()))
    finally:
        if ecu.poll() is None:
            ecu.send_signal(signal.SIGTERM)
        try:
            saida_ecu, _ = ecu.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            ecu.kill()
            saida_ecu, _ = ecu.communicate()
        if candump.poll() is None:
            candump.send_signal(signal.SIGINT)
        try:
            candump.wait(timeout=5)
        except subprocess.TimeoutExpired:
            candump.kill()
            candump.wait()
        f_cap.close()
        f_ecu_err.close()
    with open(os.path.join(pasta, "ecu_stdout.txt"), "w", encoding="utf-8") as f:
        f.write(saida_ecu or "")
    with open(cap, encoding="utf-8") as f:
        quadros = latencia.ler(f)
    db_v, db_r, db_d = ponte_mod.carregar_dbc(), radar_mod.carregar_dbc(), aeb_ecu.carregar_dbc()
    lim = aeb_ecu.limiares_dos_dbcs(db_v)
    r = latencia.analisar(quadros, verdade, db_v, db_r, db_d, lim, CANAIS)
    r["info"] = verdade["info"]
    r["canplayer_s"] = duracao
    r["ecu_rc"] = ecu.returncode
    r["lista_usada"] = conferir_lista_usada(os.path.join(pasta, "ecu.jsonl"), verdade)
    itens = latencia.conferir(r, espera_freio=espera_freio)
    itens["ECU saiu com 0 depois do SIGTERM"] = ecu.returncode == 0
    itens["ECU usou, em cada 0x110, a última lista com j <= o do 0x110"] = (
        r["lista_usada"]["erradas"] == 0 and r["lista_usada"]["conferidos"] > 0)
    r["itens"] = itens
    r["ok"] = all(itens.values())
    return r


def texto(r):
    l = r.get("latencia_us") or {}
    linhas = ["origem: %s" % json.dumps(r["info"], ensure_ascii=False),
              "0x110: %d capturados (%d no log); 0x0A0 pareados: %d; sem resposta: %d; eco errado: %d" % (
                  r["quadros_0x110"], r["esperados_0x110"], r["respostas"], r["sem_resposta"], r["eco_errado"]),
              "latência da ECU (µs, 0x110 -> 0x0A0): média %.1f, p50 %.1f, p99 %.1f, máx %.1f (n=%d)" % (
                  l.get("media_us", float("nan")), l.get("p50_us", float("nan")), l.get("p99_us", float("nan")),
                  l.get("max_us", float("nan")), l.get("n", 0))]
    for nome, i in r["instantes"].items():
        if i["j_esperado"] is None and i["j_ecu"] is None:
            linhas.append("frenagem %s (TTC <= %.1f s): o TTC real não chega ao limiar, e a ECU não pediu" % (
                nome, i["limiar_ttc_s"]))
            continue
        linhas.append("frenagem %s (TTC <= %.1f s): esperado j=%s ± %s, ECU j=%s (diferença %s) -> %s" % (
            nome, i["limiar_ttc_s"], i["j_esperado"], i["tolerancia_passos"], i["j_ecu"], i["diferenca_passos"],
            "ok" if i["ok"] else "FORA"))
    o = r["ordem"]
    linhas.append("ordem: %d listas comparadas, %d chegaram DEPOIS do 0x110 do mesmo passo%s" % (
        o["comparadas"], o["depois_do_0x110"], (" (ex.: %s)" % o["exemplos"]) if o["exemplos"] else ""))
    u = r["lista_usada"]
    linhas.append("lado da ECU: %d quadros 0x110 conferidos, %d com a lista errada" % (u["conferidos"], u["erradas"]))
    linhas.append("pedido mantido até o fim: %s (soltou em j=%s)" % (r["freio_mantido"], r["soltou_em_j"]))
    for item, ok in r["itens"].items():
        linhas.append("  [%s] %s" % ("ok" if ok else "FALHA", item))
    linhas.append("RESULTADO: %s" % ("tudo certo" if r["ok"] else "REPROVADO"))
    return "\n".join(linhas)


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.dut.reproduzir", description=__doc__.split("\n")[0])
    fonte = p.add_mutually_exclusive_group(required=True)
    fonte.add_argument("--json-run", help="JSON de um ncap.run --cenario ccrs com o radar")
    fonte.add_argument("--sintetico", type=float, metavar="KMH")
    fonte.add_argument("--latencia", type=int, metavar="N", help="N quadros 0x110 sem frenagem")
    p.add_argument("--perder-a", type=float)
    p.add_argument("--picos", action="store_true")
    p.add_argument("--sem-alvo", action="store_true")
    p.add_argument("--saida", required=True)
    return p.parse_args(argv)


def main(argv=None):
    op = argumentos(argv)
    if not radar_mod.dbc_existe():
        print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
        return RADAR_DBC_AUSENTE
    espera_freio = True
    if op.json_run:
        with open(op.json_run, encoding="utf-8") as f:
            g, verdade = log_ccrs.do_run(json.load(f))
    elif op.sintetico is not None:
        g, verdade = log_ccrs.sintetico(op.sintetico, perder_a=op.perder_a, picos=op.picos, sem_alvo=op.sem_alvo)
        espera_freio = not op.sem_alvo
    else:
        g, verdade = log_ccrs.sintetico(30.0, d0=60.0, passos=op.latencia, picos=op.picos)
        espera_freio = False
    maq_ini = maquina.estado()
    try:
        r = reproduzir(g, verdade, op.saida, espera_freio=espera_freio)
    except Falha as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return erro.codigo
    maq_fim = maquina.estado()
    r["maquina"] = {"inicio": maq_ini, "fim": maq_fim, "mudancas": maquina.mudancas(maq_ini, maq_fim)}
    with open(os.path.join(op.saida, "relatorio.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    t = "máquina (início): %s\n%s" % (maquina.descrever(maq_ini), texto(r))
    if r["maquina"]["mudancas"]:
        t += "\nAVISO: o estado da máquina mudou durante a medição: %s" % r["maquina"]["mudancas"]
    with open(os.path.join(op.saida, "relatorio.txt"), "w", encoding="utf-8") as f:
        f.write(t + "\n")
    print(t)
    return OK if r["ok"] else REPROVADO


if __name__ == "__main__":
    sys.exit(main())
