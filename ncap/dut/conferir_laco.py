"""Confere a malha fechada pelo CAN (Etapa 6): uma captura `candump -ta any` feita durante um
`python -m ncap.run --ecu ...`, cruzada com o JSON desse run.

Uso:  python -m ncap.dut.conferir_laco CAPTURA.txt RUN.json [--saida RESULTADO.json]

Tudo pelos timestamps do kernel (um socket só para os dois barramentos), independente do
perf_counter do run.py:
  - ordem: listas do radar que chegaram DEPOIS do 0x110 do mesmo passo (pedido do usuário:
    tem que dar 0). O j de cada lista vem do radar.historico do JSON; o 0x110 sai em toda
    transmissão j (ponte.transmissoes);
  - pareamento: exatamente um 0x0A0 por 0x110, com o eco certo (0 sem resposta, 0 eco errado,
    0x0A0 capturados = 0x110 capturados: nenhum duplicado);
  - latência da ECU com o CARLA rodando (0x110 -> 0x0A0);
  - atraso do freio pelo CAN: o 0x0A0 com o 1º AEB_BrakeRequest ecoa a transmissão j e vale
    no tick j (passo travado); o 0x140 da transmissão j + 1 leva o get_control lido depois do
    tick j. atraso = (k do 1º 0x140 com BrakePedalPos >= freio da ECU) - (j + 1). No máximo 1
    ("Pronto quando"); o esperado é 0.

Códigos: 0 tudo certo; 1 algum item reprovado; 2 arquivo inválido.
"""
import argparse
import json
import sys

from ncap import estatisticas
from ncap import ponte as ponte_mod
from ncap import radar as radar_mod
from ncap.dut import aeb_ecu, latencia

CANAIS = {"veiculo": "vcan0", "radar": "vcan2"}
ID_PEDAIS = 0x140


def verdade_do_run(r):
    return {"j_0x110": list(range(r["ponte"]["quadros"]["0x110"])),
            "listas": {str(h["meas"]): h["j"] for h in (r.get("radar") or {}).get("historico", [])}}


def atraso_pelo_0x140(quadros, pares, m_pedais, freio_ecu, canal):
    """(j do 1º pedido, k do 1º 0x140 com o freio da ECU, atraso em passos) ou Nones."""
    j_pedido = next((n for n, _, _, d in pares if d["AEB_BrakeRequest"] == 1), None)
    if j_pedido is None or freio_ecu is None:
        return {"j_pedido": j_pedido, "k_0x140": None, "atraso_passos": None}
    lsb = m_pedais.get_signal_by_name("BrakePedalPos").scale
    alvo = freio_ecu * 100.0 - lsb / 2.0
    k = 0
    for _, c, fid, dados in quadros:
        if c != canal or fid != ID_PEDAIS:
            continue
        if k > j_pedido and m_pedais.decode(dados, decode_choices=False)["BrakePedalPos"] >= alvo:
            return {"j_pedido": j_pedido, "k_0x140": k, "atraso_passos": k - (j_pedido + 1),
                    "freio_ecu_pct": freio_ecu * 100.0}
        k += 1
    return {"j_pedido": j_pedido, "k_0x140": None, "atraso_passos": None, "freio_ecu_pct": freio_ecu * 100.0}


def analisar(quadros, r, db_veiculo=None, db_radar=None, db_dut=None):
    db_veiculo = db_veiculo or ponte_mod.carregar_dbc()
    db_radar = db_radar or radar_mod.carregar_dbc()
    db_dut = db_dut or aeb_ecu.carregar_dbc()
    m_vel = db_veiculo.get_message_by_frame_id(latencia.ID_VELOCIDADE)
    m_pedido = db_dut.get_message_by_frame_id(latencia.ID_PEDIDO)
    m_lista = db_radar.get_message_by_frame_id(latencia.ID_LISTA)
    verdade = verdade_do_run(r)
    pares, eco_errado, sem_resposta, n110 = latencia.parear(quadros, m_vel, m_pedido, CANAIS["veiculo"])
    n0a0 = sum(1 for _, c, fid, _ in quadros if c == CANAIS["veiculo"] and fid == latencia.ID_PEDIDO)
    lat = [t2 - t1 for _, t1, t2, _ in pares]
    freio = ((r.get("ecu") or {}).get("freio") or {})
    return {
        "quadros_0x110": n110, "esperados_0x110": len(verdade["j_0x110"]),
        "quadros_0x0a0": n0a0, "respostas": len(pares), "eco_errado": eco_errado, "sem_resposta": sem_resposta,
        "latencia_us": None if not lat else {k.replace("_ms", "_us"): (v * 1000.0 if k.endswith("_ms") else v)
                                              for k, v in estatisticas.resumo(lat).items()},
        "ordem": latencia.ordem_das_listas(quadros, verdade, m_lista, CANAIS["veiculo"], CANAIS["radar"]),
        "freio_pelo_can": atraso_pelo_0x140(quadros, pares, db_veiculo.get_message_by_frame_id(ID_PEDAIS),
                                            freio.get("freio_ecu_no_pedido"), CANAIS["veiculo"]),
        "freio_pelo_run": {"primeiro_pedido_passo": freio.get("primeiro_pedido_passo"),
                           "atraso_passos": freio.get("atraso_passos")},
    }


def conferir(a, espera_freio=True):
    itens = {
        "todos os 0x110 capturados": a["quadros_0x110"] == a["esperados_0x110"] > 0,
        "um 0x0A0 por 0x110 (sem resposta 0, eco errado 0, nenhum a mais)":
            a["respostas"] == a["quadros_0x110"] == a["quadros_0x0a0"] and a["sem_resposta"] == 0
            and a["eco_errado"] == 0,
        "nenhuma lista do radar depois do 0x110 do mesmo passo":
            a["ordem"]["depois_do_0x110"] == 0 and a["ordem"]["comparadas"] > 0,
    }
    if espera_freio:
        can_, run_ = a["freio_pelo_can"], a["freio_pelo_run"]
        itens["1º pedido de freio: o mesmo passo no CAN e no run.py"] = (
            can_["j_pedido"] is not None and can_["j_pedido"] == run_["primeiro_pedido_passo"])
        itens["freio aplicado no máximo 1 passo depois do pedido (pelo 0x140)"] = (
            can_["atraso_passos"] is not None and 0 <= can_["atraso_passos"] <= 1)
        itens["freio aplicado no máximo 1 passo depois do pedido (pelo run.py)"] = (
            run_["atraso_passos"] is not None and 0 <= run_["atraso_passos"] <= 1)
    return itens


def texto(a, itens):
    l = a["latencia_us"] or {}
    o, f = a["ordem"], a["freio_pelo_can"]
    linhas = [
        "0x110: %d capturados (%d no run); 0x0A0: %d; pareados %d; sem resposta %d; eco errado %d" % (
            a["quadros_0x110"], a["esperados_0x110"], a["quadros_0x0a0"], a["respostas"], a["sem_resposta"],
            a["eco_errado"]),
        "latência da ECU com o CARLA (µs, 0x110 -> 0x0A0): média %.1f, p50 %.1f, p99 %.1f, máx %.1f (n=%d)" % (
            l.get("media_us", float("nan")), l.get("p50_us", float("nan")), l.get("p99_us", float("nan")),
            l.get("max_us", float("nan")), l.get("n", 0)),
        "ordem: %d listas comparadas, %d depois do 0x110 do mesmo passo%s" % (
            o["comparadas"], o["depois_do_0x110"], " (ex.: %s)" % o["exemplos"][:2] if o["exemplos"] else ""),
        "freio: 1º pedido no passo %s; 0x140 com o freio na transmissão %s; atraso pelo CAN %s passo(s); "
        "pelo run.py %s" % (f["j_pedido"], f["k_0x140"], f["atraso_passos"], a["freio_pelo_run"]["atraso_passos"]),
    ]
    linhas += ["  [%s] %s" % ("OK" if ok else "FALHA", nome) for nome, ok in itens.items()]
    return "\n".join(linhas)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.dut.conferir_laco", description=__doc__.split("\n")[0])
    p.add_argument("captura")
    p.add_argument("json_run")
    p.add_argument("--saida")
    p.add_argument("--sem-freio", action="store_true", help="o run não chega a pedir freio (só ordem e eco)")
    op = p.parse_args(argv)
    try:
        with open(op.captura, encoding="utf-8") as f:
            quadros = latencia.ler(f)
        with open(op.json_run, encoding="utf-8") as f:
            r = json.load(f)
        a = analisar(quadros, r)
    except (OSError, ValueError, KeyError) as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return 2
    itens = conferir(a, espera_freio=not op.sem_freio)
    a["itens"], a["ok"] = itens, all(itens.values())
    print(texto(a, itens))
    if op.saida:
        with open(op.saida, "w", encoding="utf-8") as f:
            json.dump(a, f, ensure_ascii=False, indent=1)
    return 0 if a["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
