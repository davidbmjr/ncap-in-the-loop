"""Análise de uma captura `candump -ta any` da ECU de AEB (Etapa 5), sem a ECU no meio.

Tudo sai da captura (timestamps do kernel, um socket só para os dois barramentos) e da
"verdade" do log reproduzido (ncap/dut/log_ccrs.py), nunca da função de decisão:
  - pareamento: cada 0x110 com o 0x0A0 cujo AEB_Echo = o contador dele. Conta os 0x110 sem
    resposta e os 0x0A0 com eco que não bate com nenhum 0x110 pendente;
  - latência da ECU: t(0x0A0) - t(0x110) do par (receber, drenar o radar, decodificar,
    decidir, codificar e enviar);
  - 1º pedido de freio (e de frenagem total): o j do 0x110 que o 1º 0x0A0 com
    AEB_BrakeRequest = 1 (AEB_Stage = 3) ecoa;
  - instante esperado: o 1º j em que o TTC real da verdade <= limiar, com a tolerância
    derivada das resoluções do radar.dbc (tolerancia_passos);
  - pedido mantido: depois do 1º pedido, todo 0x0A0 tem AEB_BrakeRequest = 1;
  - ordem de chegada (ajuste 2 da aprovação): as listas do radar (0x60A e os 0x60B dela) cujo
    timestamp é POSTERIOR ao do 0x110 do mesmo passo. Tem que dar 0.
"""
import math

from ncap import estatisticas
from ncap.periodos import LINHA

ID_VELOCIDADE, ID_PEDIDO = 0x110, 0x0A0
ID_LISTA, ID_OBJETO = 0x60A, 0x60B


def ler(linhas):
    """[(t, canal, id, bytes)] na ordem da captura (candump -ta, qualquer interface)."""
    quadros = []
    for linha in linhas:
        m = LINHA.match(linha.rstrip("\n"))
        if m:
            t, canal, ident, _dlc, dados = m.groups()
            quadros.append((float(t), canal, int(ident, 16), bytes.fromhex(dados.replace(" ", ""))))
    return quadros


def tolerancia_passos(ttc_s, v_m_s, passo_s, lsb_dist, lsb_vrel):
    """Passos de tolerância no instante de um limiar de TTC: o erro de arredondamento (meio LSB)
    da distância e da velocidade relativa no TTC = d / v, em tempo, mais 1 passo (o instante
    real cai entre dois passos)."""
    erro_s = (ttc_s * (lsb_vrel / 2.0) + lsb_dist / 2.0) / v_m_s
    return int(math.ceil(erro_s / passo_s - 1e-9)) + 1


def esperado(verdade, limiar_s):
    """O 1º j em que o TTC real <= limiar (e a velocidade nesse j), ou (None, None)."""
    for p in verdade["passos"]:
        if p["ttc_s"] is not None and p["ttc_s"] <= limiar_s:
            return p["j"], p["v_kmh"] / 3.6
    return None, None


def parear(quadros, m_velocidade, m_pedido, canal_veiculo):
    """Pares (n do 0x110, t_110, t_0A0, saída decodificada) e as contagens de erro."""
    pendentes = []        # [(n, contador, t)]
    pares, eco_errado, sem_resposta = [], 0, 0
    n = 0
    for t, canal, fid, dados in quadros:
        if canal != canal_veiculo:
            continue
        if fid == ID_VELOCIDADE:
            c = m_velocidade.decode(dados, decode_choices=False)[m_velocidade.name + "_Counter"]
            pendentes.append((n, int(c), t))
            n += 1
        elif fid == ID_PEDIDO:
            d = m_pedido.decode(dados, decode_choices=False)
            eco = int(d["AEB_Echo"])
            idx = next((i for i, p in enumerate(pendentes) if p[1] == eco), None)
            if idx is None:
                eco_errado += 1
                continue
            sem_resposta += idx                 # os mais velhos ficaram sem resposta
            n110, _, t110 = pendentes[idx]
            pendentes = pendentes[idx + 1:]
            pares.append((n110, t110, t, d))
    sem_resposta += len(pendentes)
    return pares, eco_errado, sem_resposta, n


def ordem_das_listas(quadros, verdade, m_lista, canal_veiculo, canal_radar):
    """Listas que chegaram DEPOIS do 0x110 do mesmo passo (pelo timestamp do kernel)."""
    t_110 = [t for t, canal, fid, _ in quadros if canal == canal_veiculo and fid == ID_VELOCIDADE]
    j_110 = verdade["j_0x110"]
    t_por_j = {j: t for j, t in zip(j_110, t_110)}
    listas_j = {int(k): j for k, j in verdade["listas"].items()}
    ultimo_t = {}          # meas -> timestamp do último quadro da lista
    meas = None
    for t, canal, fid, dados in quadros:
        if canal != canal_radar:
            continue
        if fid == ID_LISTA:
            meas = int(m_lista.decode(dados, decode_choices=False)["Obj_MeasCounter"])
            ultimo_t[meas] = t
        elif fid == ID_OBJETO and meas is not None:
            ultimo_t[meas] = t
    depois, comparadas, exemplos = 0, 0, []
    for meas, t_lista in sorted(ultimo_t.items()):
        j = listas_j.get(meas)
        if j is None or j not in t_por_j:
            continue                    # a lista do passo 0 (sem 0x110) ou fora do log
        comparadas += 1
        if t_lista > t_por_j[j]:
            depois += 1
            if len(exemplos) < 5:
                exemplos.append({"meas": meas, "j": j, "t_lista": t_lista, "t_0x110": t_por_j[j]})
    return {"comparadas": comparadas, "depois_do_0x110": depois, "exemplos": exemplos,
            "listas_capturadas": len(ultimo_t)}


def analisar(quadros, verdade, db_veiculo, db_radar, db_dut, lim, canais):
    m_velocidade = db_veiculo.get_message_by_frame_id(ID_VELOCIDADE)
    m_pedido = db_dut.get_message_by_frame_id(ID_PEDIDO)
    m_lista = db_radar.get_message_by_frame_id(ID_LISTA)
    m_objeto = db_radar.get_message_by_frame_id(ID_OBJETO)
    pares, eco_errado, sem_resposta, n110 = parear(quadros, m_velocidade, m_pedido, canais["veiculo"])
    j_110 = verdade["j_0x110"]
    lat = [t2 - t1 for _, t1, t2, _ in pares]
    r = {"quadros_0x110": n110, "esperados_0x110": len(j_110), "respostas": len(pares),
         "eco_errado": eco_errado, "sem_resposta": sem_resposta,
         "latencia": estatisticas.resumo(lat) if lat else None}
    r["latencia_us"] = None if not lat else {
        k.replace("_ms", "_us"): (v * 1000.0 if k.endswith("_ms") else v) for k, v in r["latencia"].items()}

    def primeiro(cond):
        for n, _, _, d in pares:
            if cond(d):
                return j_110[n] if n < len(j_110) else None, n
        return None, None
    j_freio, n_freio = primeiro(lambda d: d["AEB_BrakeRequest"] == 1)
    j_total, _ = primeiro(lambda d: d["AEB_Stage"] == 3)
    r["freio_mantido"] = None if n_freio is None else all(
        d["AEB_BrakeRequest"] == 1 for n, _, _, d in pares if n >= n_freio)
    r["soltou_em_j"] = None if n_freio is None else next(
        (j_110[n] for n, _, _, d in pares if n >= n_freio and d["AEB_BrakeRequest"] != 1), None)
    lsb_dist = m_objeto.get_signal_by_name("Obj_DistLong").scale
    lsb_vrel = m_objeto.get_signal_by_name("Obj_VrelLong").scale
    instantes = {}
    for nome, limiar, j_ecu in (("parcial", lim.ttc_parcial, j_freio), ("total", lim.ttc_total, j_total)):
        j_esp, v = esperado(verdade, limiar)
        tol = None if j_esp is None else tolerancia_passos(limiar, v, lim.passo_s, lsb_dist, lsb_vrel)
        ok = j_esp is not None and j_ecu is not None and abs(j_ecu - j_esp) <= tol
        instantes[nome] = {"limiar_ttc_s": limiar, "j_esperado": j_esp, "tolerancia_passos": tol,
                           "j_ecu": j_ecu, "ok": ok,
                           "diferenca_passos": None if j_ecu is None or j_esp is None else j_ecu - j_esp}
    r["instantes"] = instantes
    r["ordem"] = ordem_das_listas(quadros, verdade, m_lista, canais["veiculo"], canais["radar"])
    return r


def conferir(r, espera_freio=True):
    """Itens do "Pronto quando" e da interface; devolve {item: ok}."""
    itens = {
        "todos os 0x110 capturados": r["quadros_0x110"] == r["esperados_0x110"],
        "um 0x0A0 por 0x110": r["respostas"] == r["quadros_0x110"] and r["sem_resposta"] == 0,
        "nenhum eco errado": r["eco_errado"] == 0,
        "nenhuma lista depois do 0x110 do mesmo passo": r["ordem"]["depois_do_0x110"] == 0
        and r["ordem"]["comparadas"] > 0,
    }
    if espera_freio:
        itens["1º pedido de freio no instante esperado (TTC parcial)"] = r["instantes"]["parcial"]["ok"]
        itens["frenagem total no instante esperado (TTC total)"] = r["instantes"]["total"]["ok"]
        itens["pedido mantido até o fim do log"] = r["freio_mantido"] is True
    else:
        itens["nenhum pedido de freio"] = r["instantes"]["parcial"]["j_ecu"] is None
    return itens
