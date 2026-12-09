"""Relatório HTML da matriz do CCRs (Etapa 7): o documento que o cliente recebe.

Autocontido: CSS inline, sem JavaScript, sem fontes nem imagens externas (abre offline e imprime).
Só a referência ao protocolo, sem logo nem identidade visual do Euro NCAP: o resultado não é
oficial.

Cores dos selos (com texto sempre, nunca só a cor): verde = aprovado, vermelho = reprovado,
âmbar = inválido por limite da bancada, cinza-escuro = falha da bancada. A D1 (critério do laço)
fica numa seção à parte, em cinza, só como informação: no modo livre o relógio não muda o
resultado, então ela nunca aparece em vermelho.
"""
from html import escape

from ncap import config

# paleta (status e duas séries categóricas da referência do dataviz, modo claro)
COR = {"aprovado": "#0aac23", "reprovado": "#dc3c3d", "limite": "#fbb315", "falha": "#4a4a4a",
       "serie_sem": "#257de0", "serie_com": "#f47230", "texto": "#191919", "texto2": "#666666",
       "grade": "#e6e6e6", "fundo": "#ffffff"}

ROTULO = {"nenhuma": "sem a ECU", "software": "com a ECU", "externa": "com a ECU externa"}

CSS = """
*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:%(texto)s;
 background:#f6f6f4;margin:0;line-height:1.45;font-size:14px}
main{max-width:1180px;margin:24px auto;background:%(fundo)s;padding:32px 40px;border-radius:8px;
 box-shadow:0 1px 3px rgba(0,0,0,.08)}
h1{font-size:22px;margin:0 0 4px}
h2{font-size:16px;margin:28px 0 10px;padding-bottom:4px;border-bottom:1px solid %(grade)s}
.sub{color:%(texto2)s;margin:0 0 18px}
dl.meta{display:grid;grid-template-columns:max-content 1fr max-content 1fr;gap:4px 16px;margin:0;font-size:13px}
dl.meta dt{color:%(texto2)s}
dl.meta dd{margin:0}
.cards{display:flex;gap:14px;flex-wrap:wrap;margin:18px 0 4px}
.card{flex:1 1 200px;border:1px solid %(grade)s;border-radius:8px;padding:12px 16px}
.card .n{font-size:26px;font-weight:600}
.card .l{color:%(texto2)s;font-size:12.5px}
table{border-collapse:collapse;width:100%%;font-size:13px}
th,td{padding:6px 8px;text-align:left;border-bottom:1px solid %(grade)s;vertical-align:top}
th{font-weight:600;color:%(texto2)s;font-size:12px;background:#fafafa}
thead tr.grupo th{text-align:center;color:%(texto)s;font-size:12.5px;border-bottom:2px solid %(grade)s}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.v{font-weight:600;white-space:nowrap}
td.sep,th.sep{border-left:2px solid %(grade)s}
.selo{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600;color:#fff;
 white-space:nowrap}
.selo.aprovado{background:%(aprovado)s}
.selo.reprovado{background:%(reprovado)s}
.selo.limite{background:%(limite)s;color:#0b0b0b}
.selo.falha{background:%(falha)s}
.nota{color:%(texto2)s;font-size:12px}
.tol{white-space:nowrap;font-size:12.5px}
.tol .ok{color:#006c10}
.tol .nok{color:#b3261e;font-weight:600}
.info td,.info th{color:%(texto2)s}
.legenda{display:flex;gap:18px;font-size:12.5px;color:%(texto2)s;margin:6px 0}
.legenda i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-1px}
ul.limites li{margin-bottom:6px}
details summary{cursor:pointer;margin:4px 0}
footer{margin-top:28px;color:%(texto2)s;font-size:12px}
@media print{body{background:#fff}main{box-shadow:none;margin:0;max-width:none;padding:0}
 h2{break-after:avoid}tr{break-inside:avoid}}
""" % COR


def _f(x, casas=1, unidade=""):
    if x is None:
        return "—"
    s = ("%." + str(casas) + "f") % x
    return s.replace(".", ",") + unidade.replace(" ", "\u00a0").replace("/", "/\u2060")   # sem quebra na unidade


def classe_selo(linha):
    """Classe CSS do selo do caso (o teste confere: inválido nunca é verde)."""
    if linha.get("situacao") == "limite_bancada":
        return "limite"
    if linha.get("situacao") == "falha" and linha.get("veredito") not in ("aprovado", "reprovado"):
        return "falha"
    v = linha.get("veredito")
    if v == "aprovado":
        return "aprovado"
    if v == "reprovado":
        return "reprovado"
    return "falha"


def texto_selo(linha):
    sit, v = linha.get("situacao"), linha.get("veredito")
    if sit == "limite_bancada":
        return "Inválido · limite da bancada"
    if v == "aprovado":
        return "Aprovado"
    if v == "reprovado":
        return "Reprovado"
    if v == "inválido":
        return "Inválido"
    return "Sem resultado"


def selo(linha):
    titulo = linha.get("motivo_situacao") or ""
    return '<span class="selo %s" title="%s">%s</span>' % (classe_selo(linha), escape(titulo), escape(texto_selo(linha)))


def resultado(linha):
    """V_impact (com a redução) ou a distância em que parou; no limite da bancada, só informativo."""
    s = _resultado(linha)
    if linha.get("situacao") == "limite_bancada":
        s += ' <span class="nota">(informativo)</span>'
    return s


def _resultado(linha):
    if linha.get("veredito") is None:
        return '<span class="nota">%s</span>' % escape(linha.get("motivo_situacao") or "")
    if linha.get("v_impacto_kmh") is not None:
        s = "impacto a %s" % _f(linha["v_impacto_kmh"], 1, " km/h")
        red = linha.get("reducao_kmh")
        if red is not None and red > config.CCRS_RESOLUCAO_KMH:
            s += ' <span class="nota">(−%s)</span>' % _f(red, 1, " km/h")
        return s
    if linha.get("fim") == "parou" and linha.get("distancia_final_m") is not None:
        s = "parou a %s do alvo" % _f(linha["distancia_final_m"], 2, " m")
        if linha.get("parada_resiste_artefato") is False:
            s += ' <span class="nota">(otimista: ver limites)</span>'
        return s
    return escape(linha.get("fim") or "—")


def tolerancias(linha):
    if linha.get("veredito") is None:
        return "—"
    partes = []
    for nome, rotulo, casas, un in (("velocidade", "v", 1, " km/h"), ("lateral", "y", 3, " m"),
                                    ("guinada", "ψ̇", 2, " °/s"), ("velocidade_alvo", "alvo", 1, " km/h")):
        ok = linha.get("tol_%s_ok" % nome)
        faixa = "%s a %s" % (_f(linha.get("tol_%s_min" % nome), casas, un), _f(linha.get("tol_%s_max" % nome), casas, un))
        if ok is None:
            continue
        partes.append('<span class="%s" title="%s: %s">%s %s</span>' % (
            "ok" if ok else "nok", escape(rotulo), escape(faixa), escape(rotulo), "✓" if ok else "✗"))
    return '<span class="tol">%s</span>' % " ".join(partes)


def freio(linha):
    if linha.get("freio_passo") is None:
        return "—"
    s = "%s após o T0" % _f(linha.get("freio_apos_t0_s"), 2, " s")
    if linha.get("freio_ttc_s") is not None:
        s += "<br><span class=\"nota\">TTC %s, %s</span>" % (_f(linha["freio_ttc_s"], 2, " s"),
                                                            _f(linha.get("freio_v_kmh"), 1, " km/h"))
    return s


def grafico(linhas, velocidades):
    """Barras agrupadas: velocidade de impacto sem e com a ECU (0 = evitou). <title> = tooltip."""
    por = {(l["velocidade_kmh"], l["ecu"] != "nenhuma"): l for l in linhas}
    w, h, m_esq, m_inf, m_sup = 1000, 280, 44, 34, 30
    largura = (w - m_esq - 10) / max(1, len(velocidades))
    vmax = max([config.CCRS_VELOCIDADE_MAX_KMH] + [l.get("v_impacto_kmh") or 0 for l in linhas])
    topo = 10 * (int(vmax) // 10 + 1)
    esc = (h - m_inf - m_sup) / topo
    y0 = h - m_inf
    el = ['<svg viewBox="0 0 %d %d" width="100%%" role="img" aria-label="Velocidade de impacto por velocidade de '
          'teste, sem e com a ECU" style="font-size:11px;font-family:inherit">' % (w, h)]
    for t in range(0, topo + 1, 20):
        y = y0 - t * esc
        el.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s"/>' % (m_esq, w - 10, y, y, COR["grade"]))
        el.append('<text x="%d" y="%.1f" text-anchor="end" fill="%s">%d</text>' % (m_esq - 6, y + 4, COR["texto2"], t))
    el.append('<text x="10" y="%d" fill="%s" transform="rotate(-90 10 %d)" text-anchor="middle">km/h no impacto</text>'
              % ((y0 + m_sup) // 2, COR["texto2"], (y0 + m_sup) // 2))
    el.append('<defs><pattern id="hachura" width="6" height="6" patternUnits="userSpaceOnUse" '
              'patternTransform="rotate(45)"><rect width="6" height="6" fill="#ffffff"/>'
              '<line x1="0" y1="0" x2="0" y2="6" stroke="#9a9a9a" stroke-width="2"/></pattern></defs>')
    barra = min(16.0, largura / 2 - 3)
    for i, v in enumerate(velocidades):
        cx = m_esq + largura * (i + 0.5)
        limite_v = any((por.get((v, c)) or {}).get("situacao") == "limite_bancada" for c in (False, True))
        if limite_v:   # a marca sobre o grupo: o resultado não vale
            el.append('<text class="marca-limite" x="%.1f" y="%d" text-anchor="middle" fill="%s" font-size="9">'
                      'limite da</text><text x="%.1f" y="%d" text-anchor="middle" fill="%s" font-size="9">bancada</text>'
                      % (cx, m_sup - 16, COR["texto2"], cx, m_sup - 6, COR["texto2"]))
        for j, com in enumerate((False, True)):
            l = por.get((v, com))
            x = cx - barra - 1 if j == 0 else cx + 1
            cor = COR["serie_com"] if com else COR["serie_sem"]
            rot = "com a ECU" if com else "sem a ECU"
            if l is None:
                continue
            vi = l.get("v_impacto_kmh")
            invalido = l.get("situacao") == "limite_bancada"
            # limite da bancada: só o contorno na cor da série, preenchido com a hachura e esmaecido
            pint = ('class="limite-bancada" fill="url(#hachura)" stroke="%s" stroke-width="1.5" opacity="0.6"' % cor
                    if invalido else 'fill="%s"' % cor)
            if vi is None:
                desc = "%g km/h %s: %s" % (v, rot, texto_selo(l) + ("" if l.get("distancia_final_m") is None
                                                                     else ", parou a %.2f m" % l["distancia_final_m"]))
                el.append('<g><title>%s</title><rect x="%.1f" y="%.1f" width="%.1f" height="3" rx="1" %s/>'
                          '<text x="%.1f" y="%.1f" text-anchor="middle" fill="%s" font-size="9">0</text></g>' % (
                              escape(desc), x, y0 - 3, barra, pint, x + barra / 2, y0 - 6, COR["texto2"]))
                continue
            alt = max(1.0, vi * esc)
            desc = "%g km/h %s: %s, impacto a %.1f km/h" % (v, rot, texto_selo(l), vi)
            el.append('<g><title>%s</title><rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="2" %s/></g>'
                      % (escape(desc + (" (inválido: limite da bancada)" if invalido else "")), x, y0 - alt, barra,
                         alt, pint))
        el.append('<text x="%.1f" y="%d" text-anchor="middle" fill="%s">%g</text>' % (cx, y0 + 16, COR["texto2"], v))
    el.append('<line x1="%d" x2="%d" y1="%d" y2="%d" stroke="#999"/>' % (m_esq, w - 10, y0, y0))
    el.append('<text x="%d" y="%d" text-anchor="middle" fill="%s">velocidade de teste (km/h)</text>' % (
        (w + m_esq) // 2, h - 2, COR["texto2"]))
    el.append("</svg>")
    return "".join(el)


def data_legivel(iso):
    """'2026-12-09T13:16:05-03:00' -> '09/12/2026, 13:16' (o texto original se não for ISO)."""
    import datetime
    try:
        d = datetime.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or "—"
    return d.strftime("%d/%m/%Y, %H:%M")


def faixas(velocidades):
    """[70, 75, 80] -> '70–80 km/h'; [10, 70, 75] -> '10 e 70–75 km/h' (passo do protocolo)."""
    vs = sorted(velocidades)
    grupos = []
    for v in vs:
        if grupos and abs(v - grupos[-1][-1] - config.CCRS_VELOCIDADE_PASSO_KMH) < 1e-9:
            grupos[-1].append(v)
        else:
            grupos.append([v])
    partes = ["%g" % g[0] if len(g) == 1 else "%g–%g" % (g[0], g[-1]) for g in grupos]
    texto = partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]
    return texto + "\u00a0km/h"     # sem quebra antes da unidade


def cartoes(linhas, res):
    """[(número, rótulo)] do topo. Os denominadores são as velocidades VÁLIDAS (as duas colunas
    aprovado/reprovado); as do limite da bancada ganham um cartão próprio."""
    validas = set(res.get("velocidades_validas") or [])
    com = [l for l in linhas if l["ecu"] != "nenhuma" and l["velocidade_kmh"] in validas]
    sem = [l for l in linhas if l["ecu"] == "nenhuma" and l["velocidade_kmh"] in validas]
    ok = lambda l: l.get("situacao") == "esperado"
    evitadas = sum(1 for l in com if ok(l) and l.get("veredito") == "aprovado")
    reduzidas = sum(1 for l in com if ok(l) and l.get("veredito") == "reprovado")
    batidas = sum(1 for l in sem if ok(l))
    c = [("%d de %d" % (evitadas, len(com)), "colisões evitadas com a ECU (velocidades válidas)")]
    if reduzidas:
        c.append(("%d de %d" % (reduzidas, len(com)), "com a ECU, impacto com redução de velocidade (velocidades válidas)"))
    c.append(("%d de %d" % (batidas, len(sem)), "batidas em velocidade cheia sem a ECU (referência)"))
    limite = sorted({l["velocidade_kmh"] for l in linhas if l.get("situacao") == "limite_bancada"} - validas)
    if limite:
        c.append(("%d" % len(limite), "velocidade%s fora da validade: limite da bancada (%s)" % (
            "" if len(limite) == 1 else "s", faixas(limite))))
    return c


def resumo_d1(linhas):
    """Uma linha: a faixa do p99 do laço e o máximo de todos os casos (só informação)."""
    p99 = [l["laco_p99_ms"] for l in linhas if l.get("laco_p99_ms") is not None]
    mx = [l["laco_max_ms"] for l in linhas if l.get("laco_max_ms") is not None]
    if not p99:
        return "sem medição do laço"
    fora = sum(1 for l in linhas if l.get("d1_ok") is False)
    return "p99 do laço de %s a %s; máximo de %s em %d casos%s." % (
        _f(min(p99), 2, " ms"), _f(max(p99), 2, " ms"), _f(max(mx), 2, " ms") if mx else "—", len(p99),
        "" if not fora else "; %d fora do critério (informativo)" % fora)


def texto_reprodutibilidade(r):
    if not r:
        return "não conferida neste relatório"
    if r.get("identicas"):
        return "%d execuções independentes, resultado idêntico bit a bit (%d de %d casos)" % (
            r.get("execucoes", 2), r.get("casos_iguais", 0), r.get("casos", 0))
    return "%d execuções independentes: %d de %d casos diferentes (veredito ou resultado bit a bit)" % (
        r.get("execucoes", 2), r.get("casos_diferentes", 0), r.get("casos", 0))


def _uso(u):
    if not u:
        return "—"
    return "%s min" % _f(u.get("no_ar_s", 0) / 60.0, 1)


def gerar(dados):
    """dados: o matriz.json (metadados + resumo + linhas). Devolve o HTML."""
    linhas = dados.get("linhas") or []
    res = dados.get("resumo") or {}
    velocidades = res.get("velocidades") or sorted({l["velocidade_kmh"] for l in linhas})
    por = {(l["velocidade_kmh"], l["ecu"] != "nenhuma"): l for l in linhas}
    prot = dados.get("protocolo") or config.PROTOCOLO
    banc = dados.get("bancada") or {}
    maq = (dados.get("maquina") or {}).get("inicio") or {}
    uso = dados.get("servidor_uso") or {}
    commit = dados.get("commit") or "desconhecido"
    if dados.get("commit_modificado"):
        commit += " (com modificações locais)"

    o = ['<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width, initial-scale=1">',
         "<title>Relatório de ensaio — AEB CCRs</title><style>%s</style></head><body><main>" % CSS]
    o.append("<h1>Relatório de ensaio — AEB Car-to-Car Rear stationary (CCRs)</h1>")
    o.append('<p class="sub">Ensaio em malha fechada (hardware-in-the-loop virtual) baseado no %s, versão %s (%s). '
             "Resultado de bancada, não oficial.</p>" % (escape(prot.get("nome", "")), escape(prot.get("versao", "")),
                                                         escape(prot.get("data", ""))))
    o.append('<dl class="meta">')
    for dt, dd in (("Data", data_legivel(dados.get("data"))), ("Protocolo", "v%s (%s)" % (prot.get("versao"), prot.get("data"))),
                   ("Equipamento sob teste", dados.get("dut")), ("Versão (commit)", commit),
                   ("Ensaio", dados.get("ensaio")), ("Simulador", "%s, %s" % (banc.get("simulador"), banc.get("mapa"))),
                   ("Passo", "%s, %s" % (_f(banc.get("passo_ms"), 0, " ms"), banc.get("modo") or "")),
                   ("Barramentos", banc.get("barramentos")),
                   ("Máquina", maq.get("fonte") or "—"),
                   ("Servidor no ar", "%s → %s" % (_uso(uso.get("inicio")), _uso(uso.get("fim")))),
                   ("Reprodutibilidade", texto_reprodutibilidade(dados.get("reprodutibilidade")))):
        o.append("<dt>%s</dt><dd>%s</dd>" % (escape(dt), escape(str(dd if dd is not None else "—"))))
    o.append("</dl>")

    o.append('<div class="cards">')
    for n, l in cartoes(linhas, res):
        o.append('<div class="card"><div class="n">%s</div><div class="l">%s</div></div>' % (escape(n), escape(l)))
    o.append("</div>")
    if res.get("falhas") or res.get("faltando"):
        o.append('<p><span class="selo falha">Atenção</span> casos com falha da bancada: %s</p>'
                 % escape(", ".join((res.get("falhas") or []) + (res.get("faltando") or []))))

    o.append("<h2>Resultados por velocidade</h2>")
    o.append('<table><thead><tr class="grupo"><th></th><th colspan="3">Sem a ECU (referência)</th>'
             '<th colspan="5" class="sep">Com a ECU de AEB</th></tr><tr>'
             '<th class="num">Velocidade</th><th>Veredito</th><th>Resultado</th><th>Tolerâncias</th>'
             '<th class="sep">Veredito</th><th>Resultado</th><th>1º pedido de freio</th>'
             '<th class="num">Atraso do freio</th><th>Tolerâncias</th></tr></thead><tbody>')
    for v in velocidades:
        a, b = por.get((v, False)), por.get((v, True))
        o.append('<tr><td class="num v">%s km/h</td>' % _f(v, 0))
        for k, l in enumerate((a, b)):
            sep = ' class="sep"' if k == 1 else ""
            if l is None:
                o.append("<td%s>—</td><td>—</td>%s<td>—</td>" % (sep, "<td>—</td><td>—</td>" if k == 1 else ""))
                continue
            o.append("<td%s>%s</td><td>%s</td>" % (sep, selo(l), resultado(l)))
            if k == 1:
                at = l.get("freio_atraso_passos")
                o.append('<td>%s</td><td class="num">%s</td>' % (
                    freio(l), "—" if at is None else "%d passo%s" % (at, "" if at == 1 else "s")))
            o.append("<td>%s</td>" % tolerancias(l))
        o.append("</tr>")
    o.append("</tbody></table>")
    o.append('<p class="nota">Tolerâncias de T0 (TTC 4 s) ao fim da janela (§8.4.2): v = VUT em [v, v + 1] km/h; '
             "y = desvio lateral 0 ± 0,05 m; ψ̇ = guinada ± 1 °/s (proposta da bancada); alvo = GVT ± 1 km/h. "
             "Com a ECU, a janela termina no 1º pedido de freio. Passe o mouse sobre ✓/✗ para ver os valores. "
             "O TTC do pedido é o do último estado que a ECU recebeu.</p>")

    o.append("<h2>Velocidade de impacto</h2>")
    o.append('<div class="legenda"><span><i style="background:%s"></i>sem a ECU</span>'
             '<span><i style="background:%s"></i>com a ECU</span><span>0 = parou sem contato</span>'
             '<span><i style="background:repeating-linear-gradient(45deg,#fff 0 2px,#9a9a9a 2px 4px);'
             'border:1px solid #9a9a9a"></i>hachurado = limite da bancada (inválido, só informativo)</span></div>'
             % (COR["serie_sem"], COR["serie_com"]))
    o.append(grafico(linhas, velocidades))

    if res.get("limite_bancada"):
        o.append("<h2>Casos no limite da bancada</h2><p>Estes casos saíram <b>inválidos</b> só pela tolerância "
                 "lateral ou de guinada: o veículo de teste anda com o volante fixo (sem controle lateral) e deriva "
                 "mais que 0,05 m nas velocidades altas. O resultado de impacto ou parada aparece na tabela só como "
                 "informação, e não conta como aprovado.</p><ul>%s</ul>" % "".join(
                     "<li>%s km/h, %s: %s</li>" % (_f(l["velocidade_kmh"], 0), escape(ROTULO.get(l["ecu"], l["ecu"])),
                                                  escape(l.get("motivo_situacao") or ""))
                     for l in sorted(linhas, key=lambda x: (x["velocidade_kmh"], x["ecu"] != "nenhuma"))
                     if l.get("situacao") == "limite_bancada"))

    o.append("<h2>Limites da bancada</h2><ul class=\"limites\">")
    for t in ("Resultado de simulação (CARLA 0.9.15), não oficial: segue o procedimento do protocolo citado, mas não "
              "substitui o ensaio em pista nem a avaliação de um laboratório credenciado.",
              "Abaixo de ~20 km/h, o veículo do simulador freia mais forte que um carro real (20–26 m/s²). "
              "Cada parada é conferida contra um carro real a 8 m/s²; as que não resistem aparecem como "
              "\"otimista\".",
              "Com o acelerador em zero, o veículo do simulador já desacelera ~4,7 m/s². O estágio de frenagem "
              "parcial da ECU (4 m/s²) sai mais forte que o pedido, e o resultado fica otimista.",
              "Sem controle lateral: o volante fica fixo, e a deriva pode passar da tolerância nas velocidades "
              "altas (casos \"limite da bancada\").",
              "Bancada de tempo real brando (Linux + Python). No modo do ensaio (passo travado), o tempo de relógio "
              "não muda o resultado: duas execuções dão o mesmo resultado, bit a bit."):
        o.append("<li>%s</li>" % escape(t))
    o.append("</ul>")

    o.append("<h2>Informação técnica: tempo do laço (D1)</h2>")
    o.append('<p class="nota">Só informação. No modo do ensaio, o relógio não muda o veredito. O critério da '
             "bancada para o tempo real é um p99 do laço abaixo de 7 ms.</p>")
    o.append("<p>%s</p>" % escape(resumo_d1(linhas)))
    o.append('<details><summary class="nota">Tabela por caso</summary>')
    o.append('<table class="info"><thead><tr><th>Caso</th><th class="num">p99 do laço</th><th class="num">Máximo</th>'
             '<th>D1</th><th class="num">Servidor no ar</th></tr></thead><tbody>')
    for l in sorted(linhas, key=lambda x: (x["velocidade_kmh"], x["ecu"] != "nenhuma")):
        d1 = l.get("d1_ok")
        o.append('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td><td>%s</td><td class="num">%s</td></tr>' % (
            escape(l["caso"]), _f(l.get("laco_p99_ms"), 2, " ms"), _f(l.get("laco_max_ms"), 2, " ms"),
            "—" if d1 is None else ("dentro" if d1 else "fora (informativo)"),
            "—" if l.get("servidor_no_ar_s") is None else _f(l["servidor_no_ar_s"] / 60.0, 1, " min")))
    o.append("</tbody></table></details>")
    o.append("<footer>Gerado por ncap-in-the-loop (python -m ncap.matriz). Os dados completos estão em matriz.json e "
             "matriz.csv, e o relatório de cada caso no JSON do caso.</footer>")
    o.append("</main></body></html>")
    return "\n".join(o)
