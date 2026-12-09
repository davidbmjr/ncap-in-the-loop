"""Reproduz uma gravação do ncap.run --gravar com a câmera seguindo o ego (feat/gravacao-replay).

Uso:  python -m ncap.replay ARQ [--json ARQ.json] [--fator F] [--a-partir inicio|t0]

ARQ é a gravação (o mesmo caminho do --gravar; um nome sem diretório é procurado em
validacao/evidencias/gravacoes/). O relatório do run.py (ARQ.json, ou --json) dá o id do ego
na gravação, o frame em que ela começou e os passos do T0 e do impacto.

  1. recusa um servidor síncrono (código 3): o replay não avança a simulação, quem avança é o
     próprio servidor (assíncrono); um síncrono indica outro cliente ou sessão travada;
  2. lê o mapa da gravação (show_recorder_file_info) e recusa (código 12) se for diferente do
     mapa do servidor: o replay_file faria um load_world, que já derrubou o CARLA 0.9.15;
  3. replay_file com follow_id = o ego (a câmera do replayer segue o ego); --fator muda a
     velocidade (set_replayer_time_factor) e --a-partir t0 começa 1 s antes do T0;
  4. acompanha o tempo do replay pelos ticks do servidor e marca o T0 e o impacto (terminal e
     texto no mundo, sobre o ego do replay) e mede o FPS do servidor (informação);
     sobre o ego, o texto amarelo do --visual (velocidade, DistLong e TTC), refeito do JSON pelo
     textos_do_painel (feat/replay-painel): os desenhos do --visual não ficam na gravação. O
     valor troca a cada VISUAL_TEXTO_PASSOS; o texto é redesenhado a cada tick do servidor, na
     posição atual do ego, com a vida padrão do CARLA (1 quadro). As marcas também são
     redesenhadas no ego, por REPLAY_MARCA_S (3 s de relógio), 1 m acima do painel. Um tick do
     servidor cobre 1 ou 2 passos: o valor pode trocar até ~1 passo deslocado;
  5. no finally (também no Ctrl+C e no SIGTERM, com os sinais ignorados): stop_replayer(False)
     e confere, como os etapa-N.sh, que o servidor está assíncrono e sem vehicle.*/sensor.*.
     Medido no 0.9.15: quando o replay chega ao fim sozinho, o stop_replayer(False) NÃO remove
     os atores do replay (sobraram os dois carros). Por isso os vehicle.*/sensor.* que não
     existiam antes do replay são destruídos pelo id (apply_batch_sync) antes da conferência.
     Recusa começar (código 1) se já houver vehicle.*/sensor.* no mundo.

Códigos: 0 ok; 1 erro (gravação/relatório ausente, ou sobras no fim); 3 servidor síncrono;
12 mapa da gravação diferente do servidor; 130 interrompido (depois da limpeza).
"""
import argparse
import json
import os
import re
import signal
import sys
import time

import can

import carla

from ncap import config
from ncap import ponte as ponte_mod
from ncap import radar as radar_mod
from ncap import visual as visual_mod

OK, ERRO, SERVIDOR_SINCRONO, MAPA_DA_GRAVACAO, INTERROMPIDO = 0, 1, 3, 12, 130


class ServidorSincrono(RuntimeError):
    pass


class MapaDiferente(RuntimeError):
    pass


class GravacaoInvalida(RuntimeError):
    pass


def caminho(arq):
    if not os.path.dirname(arq):
        arq = os.path.join(config.GRAVACOES_DIR, arq)
    return os.path.abspath(arq)


def ler_relatorio(arq_gravacao, arq_json=None):
    arq_json = arq_json or arq_gravacao + ".json"
    if not os.path.exists(arq_gravacao):
        raise GravacaoInvalida("gravação não encontrada: %s" % arq_gravacao)
    if not os.path.exists(arq_json):
        raise GravacaoInvalida("relatório da gravação não encontrado: %s (use --json)" % arq_json)
    with open(arq_json, encoding="utf-8") as f:
        r = json.load(f)
    g = r.get("gravacao")
    if not g or g.get("ego_id") is None or g.get("frame_inicio") is None:
        raise GravacaoInvalida("o relatório %s não tem os dados da gravação (rode o run.py com --gravar)" % arq_json)
    return r


def mapa_da_gravacao(info):
    """Nome do mapa no texto do show_recorder_file_info (ex.: "Map: Town04"), ou None."""
    m = re.search(r"^\s*Map:\s*(\S+)", info or "", re.MULTILINE)
    return m.group(1).split("/")[-1].split(".")[0] if m else None


def duracao_da_gravacao(info):
    m = re.search(r"Duration:\s*([0-9.]+)", info or "")
    return float(m.group(1)) if m else None


def tempo_do_passo(g, passo):
    """Tempo (s) do replay em que o passo medido `passo` acontece. O frame do passo p é
    frame0 + p; a gravação começa no tick seguinte ao frame_inicio."""
    return (g["frame0"] + passo - g["frame_inicio"] - 1) * g["passo_s"]


def marcas(g):
    lista = []
    if g.get("t0_passo") is not None:
        lista.append((tempo_do_passo(g, g["t0_passo"]), "T0 (passo %d, TTC 4 s)" % g["t0_passo"]))
    if g.get("impacto_passo") is not None:
        v = g.get("impacto_v_kmh")
        lista.append((tempo_do_passo(g, g["impacto_passo"]), "IMPACTO (passo %d%s)" % (
            g["impacto_passo"], ", %.2f km/h" % v if v is not None else "")))
    return sorted(lista)


def inicio_do_replay(g, a_partir):
    if a_partir == "t0" and g.get("t0_passo") is not None:
        return max(0.0, tempo_do_passo(g, g["t0_passo"]) - config.REPLAY_ANTES_DO_T0_S)
    return 0.0


def textos_do_painel(r, db_veiculo=None, db_radar=None):
    """O texto amarelo do --visual em cada passo (feat/replay-painel), refeito a partir do JSON.

    Os desenhos do --visual não ficam na gravação. Aqui, os quadros que o CAN levou são
    refeitos pelo MESMO código do laço (Ponte.codificar e Radar.quadros_objetos: quantização e
    saturação do DBC) e decodificados pelo MESMO visual.Painel, na ordem das transmissões:
      - transmissão j = i (enviada antes do tick i) leva o estado lido depois do tick i-1:
        velocidade = ccrs.serie.v_kmh[i-1] (o atraso de 1 passo que a ECU vê); no passo 0, o
        estado de antes do laço não está no JSON e a velocidade fica "—";
      - lista do radar: o item do radar.historico com esse j; entre dois ciclos, o Painel
        continua com a última lista, como no CAN;
      - só com a ECU no laço (r["ecu"], Etapa 6): o 0x0A0 que respondeu a transmissão i,
        refeito da ecu.serie (estagio, decel, freio_pedido) com o dut.dbc. O replay não roda a
        ECU. Sem r["ecu"], o texto é o de antes (sem o segmento "AEB").
    Limite: a série e o histórico estão arredondados em 4 casas antes da quantização (um valor
    na fronteira de um LSB pode sair 1 LSB diferente; o teste com o CARLA mede).

    Devolve (textos, info): textos[i] é o que o vis.passo(i) desenharia (lista vazia se não houver
    nada para mostrar); info = {"velocidade", "radar", "avisos"}.
    """
    g = r.get("gravacao") or {}
    passo_s = g.get("passo_s") or r.get("passo_s") or config.PASSO_S
    serie = ((r.get("ccrs") or {}).get("serie") or {}).get("v_kmh")
    historico = (r.get("radar") or {}).get("historico")
    serie_ecu = (r.get("ecu") or {}).get("serie")
    info = {"velocidade": bool(serie), "radar": False, "avisos": []}
    if r.get("ecu") is not None:
        info["ecu"] = bool(serie_ecu and serie_ecu.get("eco"))
        if not info["ecu"]:
            info["avisos"].append("sem ecu.serie no JSON: o pedido da ECU aparece como —")
    if not serie:
        info["avisos"].append("sem ccrs.serie no JSON: a velocidade aparece como —")
    if historico is None:
        info["avisos"].append("sem radar.historico no JSON (--sem-radar?): DistLong e TTC aparecem como —")
    elif db_radar is None and not radar_mod.dbc_existe():
        info["avisos"].append("%s: DistLong e TTC aparecem como —" % radar_mod.mensagem_dbc_ausente())
    else:
        db_radar = db_radar or radar_mod.carregar_dbc()
        info["radar"] = True
    if not (info["velocidade"] or info["radar"]):
        return [], info
    db_veiculo = db_veiculo or ponte_mod.carregar_dbc()
    ponte = ponte_mod.Ponte(None, passo_s, db=db_veiculo)
    radar = radar_mod.Radar(None, passo_s, db=db_radar) if info["radar"] else None
    com_ecu = r.get("ecu") is not None
    painel = visual_mod.Painel(None, None, db_veiculo=db_veiculo, db_radar=db_radar, ecu=com_ecu)
    pedidos = quadros_0x0a0(serie_ecu, painel.db_dut) if info.get("ecu") else []
    listas = {h["j"]: h for h in historico} if info["radar"] else {}
    n = len(serie) if serie else int(r.get("passos") or 0)
    textos = []
    for i in range(n):
        if serie and i >= 1:
            quadros = ponte.codificar({"VehicleSpeed": serie[i - 1]}, {visual_mod.ID_VELOCIDADE})
            for msg in quadros:
                painel.processar(msg)
        h = listas.get(i)
        if h is not None:
            radar.meas = h["meas"]
            quadros = radar.quadros_objetos([dict(o) for o in h["objetos"]])
            for msg in quadros:
                painel.processar(msg)
        if i < len(pedidos):          # no timeout, a série da ECU acaba antes
            painel.processar(pedidos[i])
        textos.append(painel.texto())
    return textos, info


def quadros_0x0a0(serie_ecu, db_dut):
    """Os 0x0A0 aceitos em cada passo, codificados de novo pelo dut.dbc (a decel da série já é
    o valor decodificado do CAN, em 3 casas: múltiplo do LSB de 0,001 m/s2)."""
    m = db_dut.get_message_by_frame_id(visual_mod.ID_PEDIDO_AEB)
    quadros = []
    for k, eco in enumerate(serie_ecu["eco"]):
        dados = m.encode({"AEB_Request_CRC": 0, "AEB_Request_Counter": 0, "AEB_Echo": eco,
                          "AEB_BrakeRequest": serie_ecu["freio_pedido"][k], "AEB_WarningRequest": 0,
                          "AEB_Stage": serie_ecu["estagio"][k], "AEB_DecelRequest": serie_ecu["decel"][k]},
                         strict=True)
        quadros.append(can.Message(arbitration_id=m.frame_id, data=dados, is_extended_id=False))
    return quadros


def sobras(world):
    return ["%s (id %d)" % (a.type_id, a.id) for a in world.get_actors()
            if a.type_id.startswith("vehicle.") or a.type_id.startswith("sensor.")]


def _hero(world):
    for a in world.get_actors():
        if a.type_id.startswith("vehicle.") and a.attributes.get("role_name") == config.EGO_ROLE_NAME:
            return a
    return None


def _marcar(world, cache, texto):
    """A marca (T0 ou impacto) sobre o ego, acima do painel, com vida de 1 quadro: o reproduzir
    a redesenha a cada tick durante REPLAY_MARCA_S. Desenhada uma vez com vida longa, ela ficava
    no ponto do mundo e o ego (a ~14 m/s) a deixava para trás antes de dar para ler (680M)."""
    if cache.get("hero") is None:
        cache["hero"] = _hero(world)
        if cache["hero"] is None:
            return False
    loc = cache["hero"].get_transform().location
    z = loc.z + config.VISUAL_TEXTO_ALTURA_M + config.REPLAY_MARCA_ACIMA_M     # acima do painel
    world.debug.draw_string(carla.Location(x=loc.x, y=loc.y, z=z),
                            texto, draw_shadow=True, color=carla.Color(255, 64, 64))   # 1 quadro
    return True


def _escrever_painel(world, cache, texto):
    """O texto do painel sobre o ego do replay, em amarelo, como o --visual (Visual._escrever)."""
    if cache.get("hero") is None:
        cache["hero"] = _hero(world)
        if cache["hero"] is None:
            return False
    loc = cache["hero"].get_transform().location
    world.debug.draw_string(carla.Location(x=loc.x, y=loc.y, z=loc.z + config.VISUAL_TEXTO_ALTURA_M),
                            texto, draw_shadow=True, color=carla.Color(255, 255, 0))   # sem life_time: 1 quadro
    return True


def _ids(world):
    return {a.id for a in world.get_actors()
            if a.type_id.startswith("vehicle.") or a.type_id.startswith("sensor.")}


def encerrar(client, world, log, antes=frozenset()):
    """stop_replayer(False), destrói o que o replay deixou e confere o fim; cada passo no seu
    try, sinais ignorados."""
    anteriores = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in anteriores:
        signal.signal(s, signal.SIG_IGN)
    fim = {"parado": False, "sincrono": None, "sobras": None, "destruidos_pelo_id": []}
    try:
        try:
            client.stop_replayer(False)      # keep_actors=False: remove os atores do replay
            fim["parado"] = True
        except Exception as erro:  # noqa: BLE001
            log("ERRO ao parar o replay: %s" % erro)
        try:
            world.wait_for_tick(config.TIMEOUT_S)   # o snapshot atrasa 1 frame depois de destruir
        except Exception:  # noqa: BLE001
            pass
        try:
            novos = sorted(_ids(world) - set(antes))
            if novos:
                log("o replay deixou %d atores no mundo (ids %s): destruindo pelo id" % (len(novos), novos))
                for resposta in client.apply_batch_sync([carla.command.DestroyActor(i) for i in novos]):
                    if resposta.error:
                        log("ERRO ao destruir pelo id: %s" % resposta.error)
                fim["destruidos_pelo_id"] = novos
                world.wait_for_tick(config.TIMEOUT_S)
        except Exception as erro:  # noqa: BLE001
            log("ERRO ao destruir os atores do replay: %s" % erro)
        try:
            fim["sincrono"] = world.get_settings().synchronous_mode
            fim["sobras"] = sobras(world)
        except Exception as erro:  # noqa: BLE001
            log("ERRO ao conferir o servidor no fim: %s" % erro)
    finally:
        for s, h in anteriores.items():
            signal.signal(s, h)
    return fim


def reproduzir(client, op, log=print, relogio=time.monotonic):
    """Devolve o dicionário do resultado (marcas vistas, FPS, conferência do fim)."""
    world = client.get_world()
    if world.get_settings().synchronous_mode:
        raise ServidorSincrono("o servidor está em modo síncrono: outro cliente está avançando a simulação "
                               "ou uma sessão travou. O replay precisa do servidor assíncrono.")
    r = ler_relatorio(op.arq, op.json)
    g = r["gravacao"]
    info = client.show_recorder_file_info(op.arq, False)
    mapa = mapa_da_gravacao(info)
    if mapa is None:
        raise GravacaoInvalida("o servidor não leu a gravação %s: %s" % (op.arq, (info or "").strip()[:200]))
    atual = world.get_map().name.split("/")[-1]
    if mapa != atual:
        raise MapaDiferente(
            "a gravação é do %s e o servidor está no %s: o replay_file faria um load_world (já derrubou o "
            "CARLA 0.9.15). Reinicie o servidor no mapa da gravação: ./ncap/down_ncap.sh && "
            "UP_NCAP_MAPA=%s ./ncap/up_ncap.sh" % (mapa, atual, mapa))
    antes = _ids(world)
    if antes:
        raise GravacaoInvalida("já há vehicle/sensor no mundo antes do replay (ids %s): outro cliente ou "
                               "sobras de uma sessão anterior; o replay não começa" % sorted(antes))
    duracao = duracao_da_gravacao(info)
    inicio = inicio_do_replay(g, op.a_partir)
    pendentes = marcas(g)
    log("replay de %s (%s, %s s; ego id %d na gravação; veredito gravado: %s)" % (
        op.arq, mapa, duracao, g["ego_id"], g.get("veredito")))
    for t, texto in pendentes:
        log("  marca em %.2f s do replay: %s" % (t, texto))
    resultado = {"arquivo": op.arq, "mapa": mapa, "duracao_s": duracao, "inicio_s": inicio, "fator": op.fator,
                 "marcas": [{"t_s": t, "texto": x, "vista": False, "no_mundo": False} for t, x in pendentes]}
    # painel (o texto amarelo do --visual): o VALOR troca a cada VISUAL_TEXTO_PASSOS do tempo da
    # gravação (o texto do 1º passo do bloco, como no --visual), mas o texto é redesenhado a cada
    # tick do servidor, na posição atual do ego, com a vida padrão do CARLA (sem life_time: 1
    # quadro). O draw_string fica no ponto do mundo: com vida de 1,5 bloco ou mesmo de 2 quadros,
    # o texto anterior ficava atrás do ego (visto na 680M: dois textos, um um pouco abaixo do outro).
    # Com 1 quadro, um texto só e sem piscar (visto na 680M, 2026-12-09)
    textos, info_painel = textos_do_painel(r)
    for aviso in info_painel["avisos"]:
        log("  aviso (painel): %s" % aviso)
    resultado["painel"] = dict(info_painel, textos=len(textos), textos_desenhados=0, blocos=0)
    desloc = g["frame0"] - g["frame_inicio"] - 1          # o inverso do tempo_do_passo
    bloco_mostrado, cache = None, {}
    try:
        client.set_replayer_time_factor(op.fator)
        resposta = client.replay_file(op.arq, inicio, 0.0, g["ego_id"])
        log("servidor: %s" % (resposta or "").strip().split("\n")[0])
        fim_s = (duracao or 0.0) + 0.5
        snap = world.wait_for_tick(config.TIMEOUT_S)
        e0, w0, ticks = snap.timestamp.elapsed_seconds, relogio(), 0
        t = inicio
        while t < fim_s:
            snap = world.wait_for_tick(config.TIMEOUT_S)
            ticks += 1
            t = inicio + (snap.timestamp.elapsed_seconds - e0) * op.fator
            p = int(round(t / g["passo_s"])) - desloc
            if 0 <= p < len(textos):
                bloco = p // config.VISUAL_TEXTO_PASSOS
                if _escrever_painel(world, cache, textos[bloco * config.VISUAL_TEXTO_PASSOS]):
                    resultado["painel"]["textos_desenhados"] += 1
                    if bloco != bloco_mostrado:
                        bloco_mostrado = bloco
                        resultado["painel"]["blocos"] += 1
            agora = snap.timestamp.elapsed_seconds
            for m in resultado["marcas"]:
                if not m["vista"] and t >= m["t_s"]:
                    m["vista"], m["ate_s"] = True, agora + config.REPLAY_MARCA_S
                    log("  >> %s" % m["texto"])
                if m["vista"] and agora < m["ate_s"]:      # redesenhada no ego por REPLAY_MARCA_S
                    if _marcar(world, cache, m["texto"]):
                        m["no_mundo"] = True
                        m["desenhos"] = m.get("desenhos", 0) + 1
        segundos = relogio() - w0
        resultado["fps_servidor"] = ticks / segundos if segundos > 0 else None
        resultado["ticks"] = ticks
        log("fim do replay: %d ticks do servidor em %.1f s (%.1f FPS); painel: %d desenhos, %d valores" % (
            ticks, segundos, resultado["fps_servidor"] or 0.0, resultado["painel"]["textos_desenhados"],
            resultado["painel"]["blocos"]))
    finally:
        resultado["fim"] = encerrar(client, world, log, antes)
    return resultado


def _sigterm(signum, frame):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise KeyboardInterrupt("SIGTERM")


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.replay", description=__doc__.split("\n")[0])
    p.add_argument("arq", help="gravação do ncap.run --gravar (um nome sem diretório: em %s/)" % config.GRAVACOES_DIR)
    p.add_argument("--json", help="relatório do run.py (padrão: ARQ.json)")
    p.add_argument("--fator", type=float, default=1.0, help="velocidade do replay (0.5 = câmera lenta)")
    p.add_argument("--a-partir", choices=("inicio", "t0"), default="inicio",
                   help="t0: começa %.0f s antes do T0" % config.REPLAY_ANTES_DO_T0_S)
    p.add_argument("--saida", help="grava o resultado (marcas, FPS, conferência do fim) neste JSON")
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    op = p.parse_args(argv)
    if op.fator <= 0:
        p.error("--fator tem que ser positivo")
    op.arq = caminho(op.arq)
    return op


def main(argv=None, fabrica_cliente=None):
    op = argumentos(argv)
    signal.signal(signal.SIGTERM, _sigterm)
    try:
        client = (fabrica_cliente or carla.Client)(op.host, op.porta)
        client.set_timeout(config.TIMEOUT_S)
        res = reproduzir(client, op)
    except ServidorSincrono as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return SERVIDOR_SINCRONO
    except MapaDiferente as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return MAPA_DA_GRAVACAO
    except GravacaoInvalida as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return ERRO
    except KeyboardInterrupt:
        print("interrompido; replay parado.", file=sys.stderr)
        return INTERROMPIDO
    except RuntimeError as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return ERRO
    if op.saida:
        with open(op.saida, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    fim = res["fim"]
    if fim["sincrono"] or fim["sobras"] or not fim["parado"]:
        print("ERRO: o servidor não ficou limpo depois do replay: síncrono=%s, sobras=%s" % (
            fim["sincrono"], fim["sobras"]), file=sys.stderr)
        return ERRO
    print("servidor limpo: assíncrono e sem vehicle/sensor")
    return OK


if __name__ == "__main__":
    sys.exit(main())
