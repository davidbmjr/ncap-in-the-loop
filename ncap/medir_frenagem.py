"""Matriz de frenagem do ego no CARLA (Etapa 6): de onde vêm a DECEL_MAX_CARLA e a FREIO_DECEL_TABELA.

Uso:  python -m ncap.medir_frenagem [--saida DIR] [--matriz "50:0.25,50:1,..."]

Para cada (velocidade, pedal) de config.FRENAGEM_MATRIZ, roda
  python -m ncap.run --cenario frenagem --velocidade V --freio B --sem-ponte --sem-radar --json ...
(no mesmo processo, pelo run.main: um cliente que avança a simulação por vez) e grava em
validacao/evidencias/etapa-6/frenagem/ um JSON por execução, o resumo.json e o resumo.txt com:
  - a desaceleração na faixa crível (de 0,8 v0 até 25 km/h) de cada ponto, a MFDD (UNECE R13-H,
    só informativa: inclui o artefato do CARLA abaixo de ~20 km/h), o pico, a distância e o
    tempo de parada e a subida;
  - a PROPOSTA de tabela (pedal, faixa crível) a 50 km/h e a DECEL_MAX_CARLA (a do pedal 1 a
    50 km/h). A tabela tem que crescer no pedal e na desaceleração (arbitragem.validar_tabela);
  - o aviso se a DECEL_MAX_CARLA ficar abaixo de DECEL_MAX_MINIMA (rever os TTCs da Etapa 5);
  - a conferência da tabela proposta: o pedal que ela dá para FRENAGEM_CONFERENCIA_DECEL (7 m/s²),
    a FRENAGEM_CONFERENCIA_KMH, tem que produzir essa desaceleração (faixa crível) a
    ± FRENAGEM_CONFERENCIA_TOL_REL;
  - o mesmo para o AEB_DECEL_PARCIAL (4 m/s²), só como informação: no CARLA ele fica abaixo do
    piso do acelerador zero (~4,7 m/s²) e sai mais forte que o pedido (otimista).
O config.py não é alterado: a decisão é de quem lê o resumo.

Medições que decidem: num servidor recém-iniciado e na tomada (CLAUDE.md).

Códigos: 0 matriz completa, tabela válida e conferida; 5 a tabela não cresce, a DECEL_MAX_CARLA
ficou abaixo do mínimo ou a conferência saiu da tolerância (parar e decidir); 1 alguma execução falhou; os do run.py se ele recusar
antes de rodar (3 síncrono, 9 mapa errado...).
"""
import argparse
import datetime
import json
import os
import sys

from ncap import arbitragem, config, maquina, run
from ncap import servidor as servidor_local

DECIDIR = 5


def ler_matriz(texto):
    pontos = []
    for item in texto.split(","):
        v, b = item.split(":")
        pontos.append((float(v), float(b)))
    return tuple(pontos)


def nome(v, b):
    return "frenagem_%02.0fkmh_pedal%03.0f" % (v, b * 100)


def proposta(resultados):
    """Tabela (pedal, faixa crível) a 50 km/h e a DECEL_MAX_CARLA; None se faltar o ponto do pedal 1."""
    pontos = sorted((r["freio"], r["decel_faixa_m_s2"]) for r in resultados
                    if r.get("ok") and r["velocidade_kmh"] == 50.0 and r.get("decel_faixa_m_s2") is not None)
    tabela = ((0.0, 0.0),) + tuple((round(b, 3), round(d, 3)) for b, d in pontos)
    decel_max = dict(pontos).get(1.0)
    try:
        arbitragem.validar_tabela(tabela)
        valida, erro = True, None
    except ValueError as e:
        valida, erro = False, str(e)
    return {"tabela": [list(p) for p in tabela], "valida": valida, "erro": erro, "decel_max_carla": decel_max,
            "abaixo_do_minimo": decel_max is not None and decel_max < config.DECEL_MAX_MINIMA,
            "decel_max_minima": config.DECEL_MAX_MINIMA}


def texto_resumo(resumo):
    linhas = ["Frenagem do ego no CARLA (Etapa 6) — %s" % resumo["data"],
              "máquina (início): %s" % maquina.descrever(resumo["maquina_inicio"]),
              "máquina (fim):    %s" % maquina.descrever(resumo["maquina_fim"]),
              "servidor (início): %s" % servidor_local.descrever_uso(resumo["servidor_inicio"].get("uso") or {}),
              "", "%-8s %-6s %-11s %-11s %-9s %-9s %-10s %-9s %-8s %s" % (
                  "v (km/h)", "pedal", "faixa", "MFDD info", "90-10 %", "pico", "parada m", "parada s", "subida",
                  "rc")]
    for p in resumo["pontos"]:
        f = p.get("frenagem") or {}
        if f.get("ok"):
            faixa = f.get("decel_faixa_m_s2")
            linhas.append("%-8.0f %-6.2f %-11s %-11.2f %-9.2f %-9.2f %-10.1f %-9.2f %-8.2f %d" % (
                p["velocidade_kmh"], p["freio"], "%.2f" % faixa if faixa is not None else "—",
                f["mfdd_m_s2"], f["decel_media_90_10_m_s2"],
                f["decel_pico_100ms_m_s2"], f["distancia_parada_m"], f["tempo_parada_s"],
                f["subida_ate_metade_s"] or float("nan"), p["rc"]))
        else:
            linhas.append("%-8.0f %-6.2f FALHOU (rc %d): %s" % (p["velocidade_kmh"], p["freio"], p["rc"],
                                                                 f.get("motivo")))
    pr = resumo["proposta"]
    linhas += ["", "faixa = desaceleração na faixa crível, de 0,8 v0 até %.0f km/h, pela distância (é a da "
               "tabela)." % config.FRENAGEM_FAIXA_FIM_KMH,
               "MFDD info = UNECE R13-H (0,8 v0 a 0,1 v0): só informativa. Abaixo de ~20 km/h o CARLA 0.9.15 "
               "freia a 20-26 m/s² (artefato da física do veículo), e o MFDD inclui essa cauda.",
               "", "PROPOSTA (não aplicada ao config.py):",
               "  FREIO_DECEL_TABELA = %s" % (tuple(tuple(x) for x in pr["tabela"]),),
               "  DECEL_MAX_CARLA = %s m/s² (faixa crível do pedal 1 a 50 km/h)" % (
                   "%.2f" % pr["decel_max_carla"] if pr["decel_max_carla"] is not None else "?"),
               "  tabela %s%s" % ("válida" if pr["valida"] else "INVÁLIDA", "" if pr["valida"] else ": " + pr["erro"])]
    if pr["abaixo_do_minimo"]:
        linhas.append("  ATENÇÃO: DECEL_MAX_CARLA < %.1f m/s² (DECEL_MAX_MINIMA): rever os TTCs da Etapa 5 antes "
                      "de seguir" % pr["decel_max_minima"])
    cf = resumo.get("conferencia")
    pi = resumo.get("parcial_informativo")
    if pi:
        linhas.append("pedido parcial da ECU (informativo): %.2f m/s² -> pedal %.4f -> faixa crível %s m/s²%s" % (
            pi["pedido_m_s2"], pi["pedal"], "%.2f" % pi["obtida_m_s2"] if pi["obtida_m_s2"] is not None else "?",
            " (%+.1f %%%s)" % (100 * pi["desvio_rel"], "" if pi["ok"] else
                               ": abaixo do piso do acelerador zero, o CARLA freia mais que o pedido (otimista)")
            if pi["desvio_rel"] is not None else ""))
    if cf:
        linhas.append("conferência da tabela: pedido %.2f m/s² a %.0f km/h -> pedal %.4f -> faixa crível %s m/s² "
                      "(limites %.2f a %.2f): %s" % (
                          cf["pedido_m_s2"], cf["velocidade_kmh"], cf["pedal"],
                          "%.2f" % cf["obtida_m_s2"] if cf["obtida_m_s2"] is not None else "?",
                          cf["limites"][0], cf["limites"][1], "ok" if cf["ok"] else "FORA (rc %s)" % cf["rc"]))
    linhas.append("RESULTADO: %s" % resumo["resultado"])
    return "\n".join(linhas) + "\n"


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.medir_frenagem", description=__doc__.split("\n")[0])
    p.add_argument("--saida", default=os.path.join(config.EVIDENCIAS_ETAPA_6, "frenagem"))
    p.add_argument("--matriz", type=ler_matriz, default=config.FRENAGEM_MATRIZ,
                   help='pontos "v:pedal,v:pedal" (padrão: config.FRENAGEM_MATRIZ)')
    return p.parse_args(argv)


def main(argv=None, rodar=None):
    op = argumentos(argv)
    rodar = rodar or run.main
    os.makedirs(op.saida, exist_ok=True)
    resumo = {"data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "maquina_inicio": maquina.estado(),
              "servidor_inicio": servidor_local.estado(config.HOST, config.PORTA), "pontos": []}
    falhou = False
    for v, b in op.matriz:
        arq = os.path.join(op.saida, nome(v, b) + ".json")
        if os.path.exists(arq):
            os.remove(arq)
        rc = rodar(["--cenario", "frenagem", "--velocidade", "%g" % v, "--freio", "%g" % b,
                    "--sem-ponte", "--sem-radar", "--json", arq])
        ponto = {"velocidade_kmh": v, "freio": b, "rc": rc, "json": arq}
        if os.path.exists(arq):
            with open(arq, encoding="utf-8") as f:
                ponto["frenagem"] = json.load(f).get("frenagem")
        resumo["pontos"].append(ponto)
        if rc != 0:
            falhou = True
            if not os.path.exists(arq):          # o run.py recusou antes de rodar: não adianta seguir
                print("ERRO: o run.py saiu com %d em %s; matriz interrompida" % (rc, nome(v, b)), file=sys.stderr)
                resumo["maquina_fim"] = maquina.estado()
                resumo["proposta"] = proposta([])
                resumo["resultado"] = "interrompida (rc %d)" % rc
                _gravar(op.saida, resumo)
                return rc
    resumo["proposta"] = pr = proposta([dict(p["frenagem"], velocidade_kmh=p["velocidade_kmh"])
                                        for p in resumo["pontos"] if p.get("frenagem")])
    if falhou:
        resumo["resultado"], codigo = "alguma execução falhou", 1
    elif not pr["valida"] or pr["decel_max_carla"] is None or pr["abaixo_do_minimo"]:
        resumo["resultado"], codigo = "PARAR E DECIDIR (tabela inválida ou desaceleração abaixo do mínimo)", DECIDIR
    else:
        resumo["conferencia"] = cf = conferir(pr["tabela"], op.saida, rodar, config.FRENAGEM_CONFERENCIA_DECEL)
        resumo["parcial_informativo"] = conferir(pr["tabela"], op.saida, rodar, config.AEB_DECEL_PARCIAL)
        if cf["ok"]:
            resumo["resultado"], codigo = "matriz completa; proposta válida e conferida", 0
        else:
            resumo["resultado"], codigo = "PARAR E DECIDIR (conferência da tabela fora da tolerância)", DECIDIR
    resumo["maquina_fim"] = maquina.estado()
    _gravar(op.saida, resumo)
    return codigo


def conferir(tabela, saida, rodar, pedido):
    """Pede `pedido` (m/s²) pela tabela proposta e mede a faixa crível obtida."""
    v = config.FRENAGEM_CONFERENCIA_KMH
    pedal = round(arbitragem.freio_do_pedido(pedido, [tuple(p) for p in tabela]), 4)
    arq = os.path.join(saida, "conferencia_%02.0fkmh_%.2fms2.json" % (v, pedido))
    if os.path.exists(arq):
        os.remove(arq)
    rc = rodar(["--cenario", "frenagem", "--velocidade", "%g" % v, "--freio", "%.4f" % pedal,
                "--sem-ponte", "--sem-radar", "--json", arq])
    f = {}
    if os.path.exists(arq):
        with open(arq, encoding="utf-8") as fh:
            f = json.load(fh).get("frenagem") or {}
    obtida = f.get("decel_faixa_m_s2") if f.get("ok") else None
    tol = config.FRENAGEM_CONFERENCIA_TOL_REL
    lim = (pedido * (1 - tol), pedido * (1 + tol))
    return {"pedido_m_s2": pedido, "velocidade_kmh": v, "pedal": pedal, "rc": rc, "json": arq,
            "obtida_m_s2": obtida, "tol_rel": tol, "limites": list(lim),
            "desvio_rel": (obtida - pedido) / pedido if obtida is not None else None,
            "ok": rc == 0 and obtida is not None and lim[0] <= obtida <= lim[1]}


def _gravar(saida, resumo):
    with open(os.path.join(saida, "resumo.json"), "w", encoding="utf-8") as f:
        json.dump(resumo, f, ensure_ascii=False, indent=1)
    texto = texto_resumo(resumo)
    with open(os.path.join(saida, "resumo.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    print(texto, end="")


if __name__ == "__main__":
    sys.exit(main())
