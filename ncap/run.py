"""Mede o laço de cada passo em modo síncrono e publica o estado do ego no CAN (Etapas 1 e 2).

Uso:  python -m ncap.run [--cenario parado|andando] [--passos N] [--realtime]
                         [--bus vcan|valuecan] [--passo S] [--sem-ponte] [--json ARQ]

O ncap/run.py é o ÚNICO cliente que avança a simulação. Ele:
  1. guarda as configurações do mundo e recusa um servidor que já esteja em
     modo síncrono (outro cliente avançando, ou sessão anterior travada);
  2. confere o mapa (Town04): se for outro, recusa (código 9) sem load_world, porque o
     up_ncap já sobe no mapa e trocar = reiniciar o servidor. --carregar-mapa faz o
     load_world (com a estabilização); o mapa NÃO volta ao anterior no fim;
  3. liga o modo síncrono com o passo do config.py e no_rendering_mode=True;
  4. cria só o ego (role_name "hero"), parado ou andando com limite de velocidade
     (ncap/piloto.py; --velocidade-max 0 = acelerador constante), e um sensor de
     colisão nele; recusa (código 5) se o mapa não tem reta para a execução inteira;
     colisão reprova a execução (código 6);
  5. roda N passos e mede cada tick e o laço inteiro; com --realtime, espera o
     prazo de cada passo no relógio e conta os atrasos (overruns);
     a ponte (ncap/ponte.py, Etapa 2; desligada com --sem-ponte) publica o estado
     no barramento do veículo. Ordem de cada passo (plano da Etapa 2, D2):
       [prazo] -> envia os quadros pendentes -> tick -> lê o estado e codifica
     (a espera pelo 0x0A0 da ECU entra entre o envio e o tick, na Etapa 6);
  6. no finally (também no Ctrl+C e no SIGTERM): destrói o ego e restaura as
     configurações originais, com os sinais ignorados durante a limpeza.

Códigos de saída: 0 ok; 1 erro; 2 --bus não implementado; 3 servidor já
síncrono; 4 barramento CAN indisponível; 5 reta insuficiente para o "andando";
6 colisão (execução reprovada; o JSON é gravado); 9 mapa errado;
130 interrompido (depois da limpeza).
"""
import argparse
import datetime
import json
import math
import signal
import sys
import time

import carla

from ncap import barramento, config, estatisticas, estabilizacao, maquina, piloto, reta
from ncap import ponte as ponte_mod
from ncap.ponte import Ponte
from ncap import servidor as servidor_local
from ncap.tempo_real import RelogioTempoReal

OK, ERRO, BUS_NAO_IMPLEMENTADO, SERVIDOR_SINCRONO, BUS_INDISPONIVEL, INTERROMPIDO = 0, 1, 2, 3, 4, 130
RETA_INSUFICIENTE, COLISAO, MAPA_ERRADO = 5, 6, 9


class ServidorSincrono(RuntimeError):
    """O servidor já está em modo síncrono antes de começarmos."""


class MapaErrado(RuntimeError):
    """O servidor está em outro mapa (sem --carregar-mapa, o run.py não troca)."""


class RetaInsuficiente(RuntimeError):
    """O mapa não tem reta para o "andando" inteiro: ele sairia da pista e bateria."""


def limite_kmh(op):
    """Limite de velocidade do ego (km/h) ou None (parado, ou --velocidade-max 0)."""
    return op.velocidade_max if op.cenario == "andando" and op.velocidade_max > 0 else None


def reta_exigida_m(op):
    """Reta à frente do spawn: a distância máxima da execução (limite x tempo) + margem."""
    v = limite_kmh(op)
    if v is None:
        return config.RETA_DISTANCIA_M
    return max(config.RETA_DISTANCIA_M, v / 3.6 * op.passos * op.passo + config.RETA_MARGEM_M)


def _sigterm_handler(signum, frame):
    # Idempotente (CLAUDE.md, Etapa 0): um SIGTERM repetido não interrompe a limpeza.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise KeyboardInterrupt("SIGTERM")


def _nome_mapa(world):
    return world.get_map().name.split("/")[-1]


def criar_ego(world, op, log):
    mapa = world.get_map()
    bp = world.get_blueprint_library().find(op.blueprint)
    bp.set_attribute("role_name", config.EGO_ROLE_NAME)
    pontos = mapa.get_spawn_points()
    distancia = reta_exigida_m(op)
    waypoint_de = lambda p: mapa.get_waypoint(p.location)   # noqa: E731
    if op.spawn is None:
        indice, desvios = reta.escolher_ponto_reto(pontos, waypoint_de, distancia, config.RETA_PASSO_M)
        desvio = desvios[indice]
        log("spawn automático: ponto %d (desvio de guinada %.2f° em %.0f m)" % (indice, desvio, distancia))
    else:
        indice = op.spawn
        desvio = reta.desvio_max(waypoint_de(pontos[indice]), distancia, config.RETA_PASSO_M)
    if desvio > config.RETA_DESVIO_MAX_GRAUS:
        raise RetaInsuficiente(
            "o cenário %s com %d passos (limite %s) precisa de %.0f m de reta, e a melhor do mapa "
            "(ponto %d) desvia %.2f° (máx %.1f°): o ego sairia da pista. Reduza --passos ou "
            "--velocidade-max." % (op.cenario, op.passos, "%.0f km/h" % limite_kmh(op) if limite_kmh(op)
                                   else "nenhum", distancia, indice, desvio, config.RETA_DESVIO_MAX_GRAUS))
    ego = world.try_spawn_actor(bp, pontos[indice])
    if ego is None:
        raise RuntimeError("não foi possível criar o ego no ponto %d (ocupado?)" % indice)
    return ego, indice


def limpar(world, original, atores, configurou, log):
    """Destrói os atores e restaura as configurações; cada passo no seu try.

    SIGINT e SIGTERM ficam ignorados durante a limpeza: um segundo Ctrl+C não
    pode deixar o servidor preso no modo síncrono.
    """
    anteriores = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in anteriores:
        signal.signal(s, signal.SIG_IGN)
    try:
        for ator in reversed(atores):
            try:
                if getattr(ator, "is_listening", False):
                    ator.stop()        # sensor: para de ouvir antes de destruir
                ator.destroy()
            except Exception as erro:  # noqa: BLE001
                log("ERRO ao destruir o ator %s: %s" % (getattr(ator, "id", "?"), erro))
        if configurou:
            try:
                world.apply_settings(original)
                log("configurações do mundo restauradas (síncrono=%s)" % original.synchronous_mode)
            except Exception as erro:  # noqa: BLE001
                log("ERRO ao restaurar as configurações: %s. Se o servidor travou, reinicie-o." % erro)
    finally:
        for s, h in anteriores.items():
            signal.signal(s, h)


def executar(client, op, relogio=time.perf_counter, dormir=time.sleep, log=print, bus=None, ao_passo=None):
    """Uma medição. Devolve o dicionário do relatório.

    bus: barramento do veículo; com ele (e sem --sem-ponte), a ponte publica o estado.
    ao_passo(j, ego): chamado logo depois de a ponte ler o estado da transmissão j
    (j = 0 antes do 1º passo); fora do tempo medido. Para os testes.
    """
    world = client.get_world()
    original = world.get_settings()
    if original.synchronous_mode:
        raise ServidorSincrono(
            "o servidor já está em modo síncrono: outro cliente pode estar avançando a "
            "simulação, ou uma sessão anterior travou. Reinicie o servidor do CARLA.")
    if _nome_mapa(world) != op.mapa and not op.carregar_mapa:
        # Etapa 3: só confere. O up_ncap já sobe no mapa (Engine.ini no HOME do servidor);
        # trocar de mapa = reiniciar o servidor (o load_world já derrubou o CARLA 0.9.15).
        raise MapaErrado(
            "o servidor está no %s, e o teste pede o %s. Reinicie o servidor no mapa certo: "
            "./ncap/down_ncap.sh && UP_NCAP_MAPA=%s ./ncap/up_ncap.sh  (ou --carregar-mapa, "
            "com o risco de queda do load_world)" % (_nome_mapa(world), op.mapa, op.mapa))
    atores, configurou, carregou = [], False, False
    try:
        if _nome_mapa(world) != op.mapa:      # só com --carregar-mapa
            log("carregando o mapa %s (estava %s)..." % (op.mapa, _nome_mapa(world)))
            log("AVISO: troca de mapa (load_world). No CARLA 0.9.15 ela já derrubou o servidor "
                "(problema conhecido), nas duas vezes depois de outras execuções do run.py; "
                "num servidor que já rodou o run.py, prefira reiniciar: "
                "./ncap/down_ncap.sh && ./ncap/up_ncap.sh.")
            world = client.load_world(op.mapa)
            carregou = True
        ajustes = world.get_settings()
        ajustes.synchronous_mode = True
        ajustes.fixed_delta_seconds = op.passo
        ajustes.no_rendering_mode = True
        configurou = True      # antes do apply: se ele falhar no meio, restaura igual
        world.apply_settings(ajustes)

        ego, indice = criar_ego(world, op, log)
        atores.append(ego)
        # colisão em qualquer execução reprova (o "andando" antigo terminava no guard-rail)
        colisoes = []
        sensor = world.spawn_actor(world.get_blueprint_library().find("sensor.other.collision"),
                                   carla.Transform(), attach_to=ego)
        atores.append(sensor)
        sensor.listen(lambda e: colisoes.append((e.frame, e.other_actor.type_id)))
        world.tick()           # o ego passa a existir na simulação
        estab = None
        if carregou:
            # depois de um load_world: ticks descartados (com o ego já no mundo)
            estab = estabilizacao.estabilizar(
                world, config.ESTABILIZACAO_APOS_MAPA_PASSOS, config.ESTABILIZACAO_APOS_MAPA_S,
                config.ESTABILIZACAO_TETO_PASSOS, relogio=relogio)
            log("estabilização depois do mapa: %d ticks em %.1f s (máx %.2f ms)%s" % (
                estab["n"], estab["segundos"], estab["max_ms"], " TETO ATINGIDO" if estab["teto_atingido"] else ""))
        ponte = None
        if bus is not None and not op.sem_ponte:
            ponte = Ponte(bus, op.passo, relogio=relogio)
            ponte.preparar(ego)
        limite = limite_kmh(op)
        pi, controle = None, None
        if op.cenario == "andando":
            if limite is None:     # --velocidade-max 0: acelerador constante (teste de velocidade)
                ego.apply_control(carla.VehicleControl(throttle=op.acelerador, steer=0.0, brake=0.0))
            else:                  # o piloto PI segura o limite (acelerador até --acelerador)
                pi = piloto.PilotoPI(limite, op.passo, acel_max=op.acelerador)
                controle = _pilotar(ego, pi, controle)
        inicio = ego.get_location()
        if ponte:
            ponte.atualizar(ego)       # quadros da 1ª transmissão: o estado de agora
            if ao_passo:
                ao_passo(0, ego)

        log("medindo %d passos de %.0f ms (%s, %s, %s)..." % (
            op.passos, op.passo * 1000, op.cenario, "tempo real" if op.realtime else "livre",
            "ponte no %s" % getattr(bus, "channel_info", "barramento do veículo") if ponte else "sem ponte"))
        tempos, lacos, atrasos = [], [], []
        rt = RelogioTempoReal(op.passo, relogio=relogio, dormir=dormir) if op.realtime else None
        if rt:
            rt.iniciar()
        frame0 = None
        for i in range(op.passos):
            inicio_laco = relogio()
            if ponte:
                ponte.enviar()         # logo depois do prazo: o jitter fica só no despertar
            t0 = relogio()
            frame = world.tick()
            tempos.append(relogio() - t0)
            if i == 0:
                frame0 = frame
            if ponte:
                ponte.atualizar(ego)
            if pi is not None:         # piloto PI (ncap/piloto.py)
                controle = _pilotar(ego, pi, controle)
            lacos.append(relogio() - inicio_laco)
            if ao_passo:
                ao_passo(i + 1, ego)
            if rt:
                atrasos.append(rt.esperar_proximo())

        v = ego.get_velocity()
        fim = ego.get_location()
        r = relatorio(client, world, op, tempos, atrasos, rt, indice,
                      math.sqrt(v.x ** 2 + v.y ** 2 + v.z ** 2), fim.distance(inicio), lacos, ponte)
        r["mapa_carregado"] = carregou
        r["estabilizacao_mapa"] = estab
        r["ego"]["velocidade_max_kmh"] = limite
        r["ego"]["reta_exigida_m"] = reta_exigida_m(op)
        r["colisoes"] = resumo_colisoes(list(colisoes), frame0)
        r["veredito"] = ("REPROVADA: colisão (%d eventos)" % r["colisoes"]["n"]) if r["colisoes"]["n"] else "ok"
        return r
    finally:
        limpar(world, original, atores, configurou, log)


def velocidade_kmh(ego):
    """A velocidade do 0x110: projeção de get_velocity() no eixo x do ego, em km/h."""
    return ponte_mod.velocidade_longitudinal_kmh(ego.get_velocity(), ego.get_transform().get_forward_vector())


def _pilotar(ego, pi, anterior):
    """Um passo do piloto PI; o controle só é enviado quando muda. Devolve o controle atual."""
    controle = pi.passo(velocidade_kmh(ego))
    if controle != anterior:
        acel, freio = controle
        ego.apply_control(carla.VehicleControl(throttle=acel, steer=0.0, brake=freio))
    return controle


def resumo_colisoes(eventos, frame0):
    """eventos: [(frame, type_id do outro ator)]; passo = frame - frame do 1º passo medido."""
    if not eventos:
        return {"n": 0, "primeira": None, "outros": []}
    frame, outro = eventos[0]
    passo = frame - frame0 if isinstance(frame, int) and isinstance(frame0, int) else None
    return {"n": len(eventos), "primeira": {"passo": passo, "frame": frame, "outro": outro},
            "outros": sorted({o for _, o in eventos})}


def relatorio(client, world, op, tempos, atrasos, rt, indice, velocidade, distancia, lacos=None, ponte=None):
    aq = op.aquecimento
    lacos = lacos if lacos else tempos
    r = {
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mapa": _nome_mapa(world),
        "passo_s": op.passo,
        "cenario": op.cenario,
        "modo": "tempo_real" if op.realtime else "livre",
        "passos": op.passos,
        "aquecimento": aq,
        "tick": estatisticas.resumo(tempos[aq:]),
        "tick_aquecimento_max_ms": max(tempos[:aq]) * 1000.0 if aq else None,
        # ticks que, sozinhos, já passaram do passo (no tempo real seriam atraso certo)
        "acima_do_passo": sum(1 for t in tempos[aq:] if t > op.passo),
        "acima_do_passo_aquecimento": sum(1 for t in tempos[:aq] if t > op.passo),
        # laço completo (envio + tick + leitura + codificação): o que o critério da Etapa 2 olha
        "laco": estatisticas.resumo(lacos[aq:]),
        "laco_acima_do_passo": sum(1 for t in lacos[aq:] if t > op.passo),
        # o que a ponte soma ao tick em cada passo (envio + leitura + codificação)
        "laco_menos_tick": estatisticas.resumo([l - t for l, t in zip(lacos[aq:], tempos[aq:])]),
        "ponte": ponte.resumo(aq) if ponte else None,
        "tempo_real": None,
        "ego": {"blueprint": op.blueprint, "spawn_indice": indice,
                "velocidade_final_m_s": velocidade, "distancia_m": distancia},
        "servidor": dict(servidor_local.estado(op.host, op.porta),
                         versao=_seguro(client.get_server_version),
                         cliente=_seguro(client.get_client_version)),
        "bus": op.bus,
        "maquina": maquina.estado(),
        "amostras_ms": [round(t * 1000.0, 4) for t in tempos],
        "amostras_laco_ms": [round(t * 1000.0, 4) for t in lacos],
    }
    if rt:
        r["tempo_real"] = dict(
            rt.resumo(),
            overruns_apos_aquecimento=sum(1 for a in atrasos[aq:] if a > 0),
            atraso_max_apos_aquecimento_ms=max(atrasos[aq:]) * 1000.0 if atrasos[aq:] else 0.0,
            periodo=estatisticas.resumo(rt.periodos[aq:]),
        )
    return r


def _seguro(f):
    try:
        return f()
    except Exception:  # noqa: BLE001
        return None


def descrever(r):
    t = r["tick"]
    linha = ("%s/%s %s passo %.0f ms: média %.2f | p50 %.2f | p95 %.2f | p99 %.2f | máx %.2f ms (n=%d)"
             % (r["cenario"], r["modo"], r["mapa"], r["passo_s"] * 1000, t["media_ms"], t["p50_ms"],
                t["p95_ms"], t["p99_ms"], t["max_ms"], t["n"]))
    linha += " | > passo: %d" % r["acima_do_passo"]
    if r.get("laco"):
        linha += " | laço: p99 %.2f, máx %.2f ms, > passo %d" % (
            r["laco"]["p99_ms"], r["laco"]["max_ms"], r["laco_acima_do_passo"])
    if r.get("ponte"):
        p = r["ponte"]
        linha += " | ponte: %d transmissões, %d erros de envio, saturações %s" % (
            p["transmissoes"], p["erros_envio"], p["saturacoes"] or "nenhuma")
    c = r.get("colisoes")
    if c and c["n"]:
        linha += " | COLISÃO: %d eventos (1º no passo %s, com %s): execução REPROVADA" % (
            c["n"], c["primeira"]["passo"], c["primeira"]["outro"])
    if r["tempo_real"]:
        linha += " | overruns %d (%d após o aquecimento), atraso máx %.2f ms" % (
            r["tempo_real"]["overruns"], r["tempo_real"]["overruns_apos_aquecimento"],
            r["tempo_real"]["atraso_max_ms"])
    return linha


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.run", description=__doc__.split("\n")[0])
    p.add_argument("--cenario", choices=("parado", "andando"), default="parado")
    p.add_argument("--passos", type=int, default=config.PASSOS_MEDICAO)
    p.add_argument("--aquecimento", type=int, default=config.AQUECIMENTO_PASSOS)
    p.add_argument("--realtime", action="store_true",
                   help="espera o prazo de cada passo no relógio real e conta os overruns")
    p.add_argument("--bus", choices=barramento.opcoes(), default=config.BUS_PADRAO,
                   help="vcan (vcan0 + vcan2) ou valuecan (ainda não implementado)")
    p.add_argument("--passo", type=float, default=config.PASSO_S, help="passo fixo em s")
    p.add_argument("--sem-ponte", action="store_true",
                   help="não publica o estado do ego no CAN (mede só o tick, como na Etapa 1)")
    p.add_argument("--mapa", default=config.MAPA)
    p.add_argument("--carregar-mapa", action="store_true",
                   help="faz load_world se o servidor estiver em outro mapa (padrão: recusa; "
                        "o load_world já derrubou o CARLA 0.9.15)")
    p.add_argument("--host", default=config.HOST)
    p.add_argument("--porta", type=int, default=config.PORTA)
    p.add_argument("--blueprint", default=config.EGO_BLUEPRINT)
    p.add_argument("--acelerador", type=float, default=config.ACELERADOR_ANDANDO,
                   help="acelerador máximo do cenário andando")
    p.add_argument("--velocidade-max", type=float, default=config.VELOCIDADE_ANDANDO_KMH,
                   help="limite de velocidade do andando em km/h (0 = sem limite, acelerador constante)")
    p.add_argument("--spawn", type=int, default=config.SPAWN_INDICE,
                   help="índice do ponto de spawn (padrão: o da estrada mais reta)")
    p.add_argument("--json", help="grava o relatório neste arquivo")
    op = p.parse_args(argv)
    if op.passos <= op.aquecimento:
        p.error("--passos tem que ser maior que --aquecimento (%d)" % op.aquecimento)
    if op.passo <= 0:
        p.error("--passo tem que ser positivo")
    return op


def main(argv=None, fabrica_cliente=None, fabrica_bus=None):
    op = argumentos(argv)
    signal.signal(signal.SIGTERM, _sigterm_handler)
    # o barramento primeiro: --bus valuecan sai antes de encostar no servidor
    try:
        barramentos = barramento.abrir(op.bus, **({"fabrica": fabrica_bus} if fabrica_bus else {}))
    except barramento.NaoImplementado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return BUS_NAO_IMPLEMENTADO
    except OSError as erro:
        print("ERRO: barramento %s indisponível (%s). Os barramentos estão no ar? "
              "(ncap/up_ncap.sh)" % (op.bus, erro), file=sys.stderr)
        return BUS_INDISPONIVEL
    try:
        client = (fabrica_cliente or carla.Client)(op.host, op.porta)
        client.set_timeout(config.TIMEOUT_S)
        r = executar(client, op, bus=barramentos.get("veiculo"))
    except ServidorSincrono as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return SERVIDOR_SINCRONO
    except RetaInsuficiente as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return RETA_INSUFICIENTE
    except MapaErrado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return MAPA_ERRADO
    except KeyboardInterrupt:
        print("interrompido; servidor restaurado.", file=sys.stderr)
        return INTERROMPIDO
    except RuntimeError as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return ERRO
    finally:
        barramento.fechar(barramentos)
    print(descrever(r))
    if op.json:
        with open(op.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print("relatório: %s" % op.json)
    return COLISAO if r.get("colisoes", {}).get("n") else OK


if __name__ == "__main__":
    sys.exit(main())
