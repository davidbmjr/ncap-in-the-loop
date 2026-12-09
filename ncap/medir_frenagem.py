"""Matriz de frenagem do ego no CARLA (Etapa 6): de onde vêm a DECEL_MAX_CARLA e a FREIO_DECEL_TABELA.

Uso:  python -m ncap.medir_frenagem [--saida DIR] [--matriz "50:0.25,50:1,..."]

Para cada (velocidade, pedal) de config.FRENAGEM_MATRIZ, roda
  python -m ncap.run --cenario frenagem --velocidade V --freio B --sem-ponte --sem-radar --json ...
(no mesmo processo, pelo run.main: um cliente que avança a simulação por vez) e grava em
validacao/evidencias/etapa-6/frenagem/ um JSON por execução, o resumo.json e o resumo.txt com:
  - a MFDD (UNECE R13-H) de cada ponto, o pico, a distância e o tempo de parada e a subida;
  - a PROPOSTA de tabela (pedal, MFDD) a 50 km/h e a DECEL_MAX_CARLA (a do pedal 1 a 50 km/h).
    A tabela tem que crescer no pedal e na desaceleração (arbitragem.validar_tabela);
  - o aviso se a DECEL_MAX_CARLA ficar abaixo de DECEL_MAX_MINIMA (rever os TTCs da Etapa 5).
O config.py não é alterado: a decisão é de quem lê o resumo.

Medições que decidem: num servidor recém-iniciado e na tomada (CLAUDE.md).

Códigos: 0 matriz completa e tabela válida; 5 a tabela não cresce ou a DECEL_MAX_CARLA ficou
abaixo do mínimo (parar e decidir); 1 alguma execução falhou; os do run.py se ele recusar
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
    """Tabela (pedal, MFDD) a 50 km/h e a DECEL_MAX_CARLA; None se faltar o ponto do pedal 1."""
    pontos = sorted((r["freio"], r["mfdd_m_s2"]) for r in resultados if r.get("ok") and r["velocidade_kmh"] == 50.0)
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
              "", "%-8s %-6s %-9s %-9s %-9s %-10s %-9s %-8s %s" % (
                  "v (km/h)", "pedal", "MFDD", "90-10 %", "pico", "parada m", "parada s", "subida", "rc")]
    for p in resumo["pontos"]:
        f = p.get("frenagem") or {}
        if f.get("ok"):
            linhas.append("%-8.0f %-6.2f %-9.2f %-9.2f %-9.2f %-10.1f %-9.2f %-8.2f %d" % (
                p["velocidade_kmh"], p["freio"], f["mfdd_m_s2"], f["decel_media_90_10_m_s2"],
                f["decel_pico_100ms_m_s2"], f["distancia_parada_m"], f["tempo_parada_s"],
                f["subida_ate_metade_s"] or float("nan"), p["rc"]))
        else:
            linhas.append("%-8.0f %-6.2f FALHOU (rc %d): %s" % (p["velocidade_kmh"], p["freio"], p["rc"],
                                                                 f.get("motivo")))
    pr = resumo["proposta"]
    linhas += ["", "PROPOSTA (não aplicada ao config.py):",
               "  FREIO_DECEL_TABELA = %s" % (tuple(tuple(x) for x in pr["tabela"]),),
               "  DECEL_MAX_CARLA = %s m/s² (MFDD do pedal 1 a 50 km/h)" % (
                   "%.2f" % pr["decel_max_carla"] if pr["decel_max_carla"] is not None else "?"),
               "  tabela %s%s" % ("válida" if pr["valida"] else "INVÁLIDA", "" if pr["valida"] else ": " + pr["erro"])]
    if pr["abaixo_do_minimo"]:
        linhas.append("  ATENÇÃO: DECEL_MAX_CARLA < %.1f m/s² (DECEL_MAX_MINIMA): rever os TTCs da Etapa 5 antes "
                      "de seguir" % pr["decel_max_minima"])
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
    resumo["maquina_fim"] = maquina.estado()
    resumo["proposta"] = pr = proposta([dict(p["frenagem"], velocidade_kmh=p["velocidade_kmh"])
                                        for p in resumo["pontos"] if p.get("frenagem")])
    if falhou:
        resumo["resultado"], codigo = "alguma execução falhou", 1
    elif not pr["valida"] or pr["decel_max_carla"] is None or pr["abaixo_do_minimo"]:
        resumo["resultado"], codigo = "PARAR E DECIDIR (tabela inválida ou desaceleração abaixo do mínimo)", DECIDIR
    else:
        resumo["resultado"], codigo = "matriz completa; proposta válida", 0
    _gravar(op.saida, resumo)
    return codigo


def _gravar(saida, resumo):
    with open(os.path.join(saida, "resumo.json"), "w", encoding="utf-8") as f:
        json.dump(resumo, f, ensure_ascii=False, indent=1)
    texto = texto_resumo(resumo)
    with open(os.path.join(saida, "resumo.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    print(texto, end="")


if __name__ == "__main__":
    sys.exit(main())
