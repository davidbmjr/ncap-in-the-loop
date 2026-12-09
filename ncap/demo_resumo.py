"""Parte em Python das demonstrações guiadas (ncap/demo_ccrs.sh e ncap/demo_matriz.sh, feat/demos).

Uso:  python -m ncap.demo_resumo situacao V ECU RC JSON
      python -m ncap.demo_resumo tabela V:ECU:RC:JSON [...]
      python -m ncap.demo_resumo codigo RC

situacao  imprime "situação<TAB>motivo" de um caso (esperado, limite_bancada ou falha), com a
          MESMA classificação da matriz (ncap.matriz.situacao): a demo não tem regra própria.
tabela    a tabela curta do fim da demo (veredito, situação, V_impact ou distância de parada,
          1º pedido de freio), a partir de ncap.matriz.linha_do_caso.
codigo    o que o código de saída quer dizer e o que fazer (a tabela "Códigos de saída" do
          README; um teste confere que as duas têm os mesmos códigos).

Sempre sai com 0 (a decisão fica com o script), salvo argumentos errados (2).
"""
import json
import sys

from ncap import matriz

# código -> (significado, o que fazer). Mesmos códigos da tabela "Códigos de saída" do README.
CODIGOS = {
    0: ("OK (no CCRs: aprovado)", ""),
    1: ("erro (no ncap.run: erro de execução; na matriz: algum caso com falha; no --comparar: "
        "execuções diferentes; no replay: gravação ausente ou sobras no fim)",
        "veja a mensagem acima e o log"),
    2: ("--bus valuecan ainda não implementado", ""),
    3: ("o servidor já estava em modo síncrono",
        "outro cliente está rodando ou uma sessão travou: ./ncap/down_ncap.sh && ./ncap/up_ncap.sh"),
    4: ("barramento CAN indisponível", "./ncap/up_ncap.sh; não rode junto com outro teste"),
    5: ("sem reta suficiente para o cenário", "veja o relatório"),
    6: ("colisão inesperada no cenário de medição", "veja o relatório"),
    7: ("CCRs reprovado (houve contato com o alvo)", "esperado sem a ECU"),
    8: ("CCRs inválido (tolerância do protocolo violada, T0 não alcançado, mais de uma ECU no "
         "barramento etc.)", "veja os motivos no relatório"),
    9: ("servidor em outro mapa", "suba pelo ./ncap/up_ncap.sh, que já abre no Town04"),
    10: ("ncap/dbc/radar.dbc não encontrado", "copie o arquivo à mão (README, Instalação)"),
    11: ("medição recusada: servidor com janela", "./ncap/down_ncap.sh && ./ncap/up_ncap.sh"),
    12: ("replay recusado: a gravação é de outro mapa", ""),
    13: ("ECU sem resposta (timeout de 30 ms)", "confira se a ECU está no ar"),
    14: ("a ECU em software não ficou pronta", "veja o log da ECU (logs/ecu/)"),
    15: ("outra ECU já respondendo no vcan0", "./ncap/down_ncap.sh encerra ECUs soltas"),
    16: ("o controle do carro não foi aplicado pelo servidor", "reinicie o servidor"),
    130: ("interrompido (Ctrl+C), depois da limpeza", ""),
}


def _num(v, fmt):
    return "—" if v is None else (fmt % v).replace(".", ",")


def _rc(texto):
    try:
        return int(texto)
    except (TypeError, ValueError):
        return None


def _ler(arq):
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def situacao(v_kmh, ecu, rc, arq):
    """(situação, motivo) de um caso, pela classificação da matriz."""
    return matriz.situacao(v_kmh, ecu, rc, _ler(arq))


def explicar_codigo(rc):
    rc = _rc(rc) if not isinstance(rc, int) else rc
    if rc not in CODIGOS:
        return "código %s: inesperado (veja a mensagem acima)" % rc
    sig, fazer = CODIGOS[rc]
    return "código %d: %s%s" % (rc, sig, " — o que fazer: %s" % fazer if fazer else "")


def resultado(linha):
    """V_impact (houve contato) ou a distância de parada (sem contato)."""
    if not linha.get("veredito"):
        return "sem relatório"
    if linha.get("v_impacto_kmh") is not None:
        return "impacto a %s km/h" % _num(linha["v_impacto_kmh"], "%.2f")
    return "parou a %s m do alvo" % _num(linha.get("distancia_final_m"), "%.2f")


def freio(linha):
    if linha["ecu"] == "nenhuma":
        return "—"
    if linha.get("freio_passo") is None:
        return "sem pedido"
    return "passo %d (TTC %s s)" % (linha["freio_passo"], _num(linha.get("freio_ttc_s"), "%.2f"))


ROTULO = {matriz.ESPERADO: "esperado", matriz.LIMITE_BANCADA: "limite da bancada", matriz.FALHA: "FALHA"}


def linhas_da_tabela(casos):
    """casos: [(v, ecu, rc, arq)] -> [linha de matriz.linha_do_caso]."""
    return [matriz.linha_do_caso(v, ecu, rc, _ler(arq), arq) for v, ecu, rc, arq in casos]


def tabela(casos):
    cab = ("caso", "veredito", "situação", "resultado", "1º pedido de freio")
    linhas = [cab]
    for l in linhas_da_tabela(casos):
        linhas.append((l["caso"], (l.get("veredito") or "-").upper(), ROTULO[l["situacao"]],
                       resultado(l), freio(l)))
    largura = [max(len(x[i]) for x in linhas) for i in range(len(cab))]
    fmt = lambda x: "  ".join(c.ljust(largura[i]) for i, c in enumerate(x)).rstrip()  # noqa: E731
    return "\n".join([fmt(linhas[0]), "  ".join("-" * n for n in largura)] + [fmt(x) for x in linhas[1:]])


def _caso(texto):
    v, ecu, rc, arq = texto.split(":", 3)
    return float(v), ecu, _rc(rc), arq


def main(argv=None, saida=print):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[0] == "situacao" and len(argv) == 5:
            sit, motivo = situacao(float(argv[1]), argv[2], _rc(argv[3]), argv[4])
            saida("%s\t%s" % (sit, motivo))
        elif argv[0] == "tabela" and len(argv) >= 2:
            saida(tabela([_caso(a) for a in argv[1:]]))
        elif argv[0] == "codigo" and len(argv) == 2:
            saida(explicar_codigo(argv[1]))
        else:
            raise ValueError
    except (IndexError, ValueError):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
