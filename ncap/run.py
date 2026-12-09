"""Mede o laço de cada passo em modo síncrono e publica o estado do ego no CAN (Etapas 1, 2 e 4).

Uso:  python -m ncap.run [--cenario parado|andando] [--passos N] [--realtime]
                         [--bus vcan|valuecan] [--passo S] [--sem-ponte] [--sem-radar] [--json ARQ]
                         [--visual] [--gravar ARQ]

O ncap/run.py é o ÚNICO cliente que avança a simulação. Ele:
  1. guarda as configurações do mundo e recusa um servidor que já esteja em
     modo síncrono (outro cliente avançando, ou sessão anterior travada);
  2. confere o mapa (Town04): se for outro, recusa (código 9) sem load_world, porque o
     up_ncap já sobe no mapa e trocar = reiniciar o servidor. --carregar-mapa faz o
     load_world (com a estabilização); o mapa NÃO volta ao anterior no fim;
  3. liga o modo síncrono com o passo do config.py e no_rendering_mode=True
     (--renderizacao manter: não mexe nele);
  4. cria só o ego (role_name "hero"), parado ou andando com limite de velocidade
     (ncap/piloto.py; --velocidade-max 0 = acelerador constante), e um sensor de
     colisão nele; recusa (código 5) se o mapa não tem reta para a execução inteira;
     colisão reprova a execução (código 6);
  5. roda N passos e mede cada tick e o laço inteiro; com --realtime, espera o
     prazo de cada passo no relógio e conta os atrasos (overruns);
     a ponte (ncap/ponte.py, Etapa 2; desligada com --sem-ponte) publica o estado
     no barramento do veículo, e o radar ARS408 emulado (ncap/radar.py, Etapa 4;
     desligado com --sem-radar) publica a lista de objetos no barramento do radar.
     Ordem de cada passo (plano da Etapa 2, D2):
       [prazo] -> envia os pendentes (radar, depois a ponte) -> tick -> lê o estado e codifica
     A lista do radar sai ANTES do 0x110 do mesmo passo (Etapa 6, A2): o 0x110 fecha o passo, e
     a ECU drena o radar ao recebê-lo (a espera pelo 0x0A0 entra entre o envio e o tick);
  6. no finally (também no Ctrl+C e no SIGTERM): destrói o ego e restaura as
     configurações originais, com os sinais ignorados durante a limpeza.

Validação visual (feat/gravacao-replay; não muda a simulação):
  --gravar ARQ: client.start_recorder (caminho ABSOLUTO; um nome sem diretório vai para
     validacao/evidencias/gravacoes/) antes de criar o ego, e stop_recorder no finally;
     sem --json, o relatório vai para ARQ.json (o python -m ncap.replay lê dele o ego);
  --visual: renderização ligada (--renderizacao manter), sem --realtime; câmera seguindo o
     ego e texto no mundo com o que a ECU vai ver no CAN (ncap/visual.py). A D1 não se aplica.

Códigos de saída: 0 ok; 1 erro; 2 --bus não implementado; 3 servidor já
síncrono; 4 barramento CAN indisponível; 5 reta insuficiente para o "andando";
6 colisão (execução reprovada; o JSON é gravado); 7 CCRs reprovado; 8 CCRs
inválido (no CCRs, 0 = aprovado); 9 mapa errado; 10 radar.dbc ausente (o radar
ligado precisa do ncap/dbc/radar.dbc, que fica fora do git; --sem-radar desliga);
11 servidor com janela (só o medir_desempenho recusa); 12 mapa da gravação diferente
do servidor (só o ncap.replay); 13 ECU sem resposta (timeout; o teste reprova e o JSON é
gravado); 14 a ECU filha não ficou pronta; 15 outra ECU respondendo no vcan0 antes de começar;
130 interrompido (depois da limpeza).

Malha fechada (Etapa 6, --ecu nenhuma|software|externa; padrão nenhuma = Etapas 1 a 4):
  - antes de tocar no servidor, nenhum 0x0A0 pode aparecer por ECU_SILENCIO_S (senão, 15);
  - software: sobe a ECU (python -m ncap.dut.aeb_ecu --pai-pid <este>) e espera "ECU pronta"
    (senão, 14); no fim, SIGTERM nela (ela também sai sozinha se este processo morrer);
  - externa: só espera o 0x0A0 (a ECU física da Etapa 11, ou uma ECU que você subiu);
  - a cada passo, depois do 0x110: espera o 0x0A0 com o eco dele (ECU_TIMEOUT_S; senão, 13),
    aplica freio = max(piloto, ECU) com o acelerador cortado e só então faz o tick (ncap/malha.py);
  - qualquer 0x0A0 a mais (eco repetido ou de passo já respondido) deixa o teste inválido (8);
  - no CCRs, a janela das tolerâncias termina no 1º pedido de freio.
"""
import argparse
import datetime
import json
import math
import os
import signal
import sys
import time

import carla

from ncap import barramento, ccrs, config, controle as controle_mod, elo_ecu, estatisticas, estabilizacao, maquina, piloto, reta
from ncap import frenagem as frenagem_mod
from ncap import malha as malha_mod
from ncap import ponte as ponte_mod
from ncap.ponte import Ponte
from ncap import radar as radar_mod
from ncap import servidor as servidor_local
from ncap import visual as visual_mod
from ncap.dut import processo as processo_ecu
from ncap.tempo_real import RelogioTempoReal

OK, ERRO, BUS_NAO_IMPLEMENTADO, SERVIDOR_SINCRONO, BUS_INDISPONIVEL, INTERROMPIDO = 0, 1, 2, 3, 4, 130
RETA_INSUFICIENTE, COLISAO, MAPA_ERRADO = 5, 6, 9
RADAR_DBC_AUSENTE = 10
SERVIDOR_COM_JANELA, MAPA_DA_GRAVACAO = 11, 12   # medir_desempenho e ncap.replay
CCRS_REPROVADO, CCRS_INVALIDO = 7, 8          # CCRs: 0 aprovado, 7 reprovado, 8 inválido
ECU_SEM_RESPOSTA, ECU_NAO_PRONTA, OUTRA_ECU = 13, 14, 15   # Etapa 6
FALHA_CONTROLE = 16   # Etapa 6: o servidor não confirmou o controle do ego (apply_batch_sync)
CODIGO_VEREDITO = {"aprovado": OK, "reprovado": CCRS_REPROVADO, "inválido": CCRS_INVALIDO}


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
    """Reta à frente do spawn: a distância máxima da execução (limite x tempo) + margem;
    no CCRs, até o alvo (aceleração + TTC 4 s + folga) + margem (ncap/ccrs.py)."""
    if op.cenario == "ccrs":
        return ccrs.reta_exigida_m(op.velocidade)
    if op.cenario == "frenagem":
        return frenagem_mod.reta_exigida_m(op.velocidade, op.freio)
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
        if op.cenario in ("ccrs", "frenagem"):
            pedido, saida = "a %.0f km/h" % op.velocidade, "Reduza --velocidade (ou use outro mapa)."
        else:
            pedido = "com %d passos (limite %s)" % (
                op.passos, "%.0f km/h" % limite_kmh(op) if limite_kmh(op) else "nenhum")
            saida = "Reduza --passos ou --velocidade-max."
        raise RetaInsuficiente(
            "o cenário %s %s precisa de %.0f m de reta, e a melhor do mapa (ponto %d) desvia %.2f° "
            "(máx %.1f°): o ego sairia da pista. %s" % (
                op.cenario, pedido, distancia, indice, desvio, config.RETA_DESVIO_MAX_GRAUS, saida))
    ego = world.try_spawn_actor(bp, pontos[indice])
    if ego is None:
        raise RuntimeError("não foi possível criar o ego no ponto %d (ocupado?)" % indice)
    return ego, indice, waypoint_de(pontos[indice])


def caminho_gravacao(arq):
    """Caminho ABSOLUTO da gravação: o servidor roda com o HOME do up_ncap, e um caminho
    relativo iria parar no .carla_home/. Um nome sem diretório vai para GRAVACOES_DIR."""
    if not os.path.dirname(arq):
        arq = os.path.join(config.GRAVACOES_DIR, arq)
    return os.path.abspath(arq)


def parar_gravacao(client, gravacao, log):
    """stop_recorder e o tamanho do arquivo; num try próprio (nunca impede a limpeza)."""
    try:
        client.stop_recorder()
        caminho = gravacao["arquivo"]
        gravacao["tamanho_bytes"] = os.path.getsize(caminho) if os.path.exists(caminho) else None
        log("gravação encerrada: %s (%s bytes)" % (caminho, gravacao["tamanho_bytes"]))
    except Exception as erro:  # noqa: BLE001
        log("ERRO ao encerrar a gravação: %s" % erro)


def limpar(world, original, atores, configurou, log, client=None, gravacao=None):
    """Destrói os atores e restaura as configurações; cada passo no seu try.

    A gravação (--gravar) é encerrada primeiro: o replay termina na cena do fim do teste.

    SIGINT e SIGTERM ficam ignorados durante a limpeza: um segundo Ctrl+C não
    pode deixar o servidor preso no modo síncrono.
    """
    anteriores = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in anteriores:
        signal.signal(s, signal.SIG_IGN)
    try:
        if gravacao is not None and client is not None:
            parar_gravacao(client, gravacao, log)
        for ator in reversed(atores):
            try:
                if getattr(ator, "is_listening", False):
                    ator.stop()        # sensor: para de ouvir antes de destruir
                if ator.destroy() is False and client is not None:
                    # CARLA: ator criado no modo síncrono e ainda sem tick -> "already dead",
                    # mas ele continua no mundo. Pelo id, o pedido vai direto ao servidor.
                    for resposta in client.apply_batch_sync([carla.command.DestroyActor(ator.id)]):
                        if resposta.error:
                            log("ERRO ao destruir o ator %s pelo id: %s" % (ator.id, resposta.error))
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


def executar(client, op, relogio=time.perf_counter, dormir=time.sleep, log=print, bus=None, ao_passo=None,
             bus_radar=None, buses_painel=None, bus_ecu=None):
    """Uma medição. Devolve o dicionário do relatório.

    bus: barramento do veículo; com ele (e sem --sem-ponte), a ponte publica o estado.
    bus_radar: barramento do radar; com ele (e sem --sem-radar), o radar publica os objetos.
    ao_passo(j, ego): chamado logo depois de a ponte e o radar lerem o estado da transmissão j
    (j = 0 antes do 1º passo); fora do tempo medido. Para os testes.
    buses_painel: {"veiculo", "radar"} só para o --visual (sockets próprios: o que a ECU vê).
    bus_ecu: socket próprio no barramento do veículo para o 0x0A0 (--ecu software|externa; o
    main passa pelo op.bus_ecu).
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
    gravacao = None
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
        if op.renderizacao == "desligar":
            ajustes.no_rendering_mode = True
        configurou = True      # antes do apply: se ele falhar no meio, restaura igual
        world.apply_settings(ajustes)
        if op.visual:
            _avisar_sem_janela(op, log)
        if op.gravar:              # antes do ego: o spawn fica na gravação
            gravacao = {"arquivo": caminho_gravacao(op.gravar), "mapa": _nome_mapa(world), "passo_s": op.passo}
            os.makedirs(os.path.dirname(gravacao["arquivo"]), exist_ok=True)
            client.start_recorder(gravacao["arquivo"])
            gravacao["frame_inicio"] = world.get_snapshot().frame
            log("gravando em %s" % gravacao["arquivo"])

        ego, indice, wp_ego = criar_ego(world, op, log)
        atores.append(ego)
        # Etapa 6: todo controle do ego vai por client.apply_batch_sync (o servidor confirma
        # antes do tick; o apply_control assíncrono às vezes entrava um tick depois)
        ego_ctl = controle_mod.ControleSincrono(client, ego)
        # colisão em qualquer execução reprova (o "andando" antigo terminava no guard-rail);
        # no CCRs, quem decide é o cenário (o contato com o alvo é o impacto)
        colisoes = []
        sensor = world.spawn_actor(world.get_blueprint_library().find("sensor.other.collision"),
                                   carla.Transform(), attach_to=ego)
        atores.append(sensor)
        sensor.listen(lambda e: colisoes.append((e.frame, e.other_actor.id, e.other_actor.type_id)))
        cenario = None
        if op.cenario == "ccrs":
            cenario = ccrs.CenarioCCRs(world, ego, wp_ego, op, log=log,   # cria o alvo
                                       z_spawn=world.get_map().get_spawn_points()[indice].location.z)
            atores.append(cenario.alvo)
        world.tick()           # o ego passa a existir na simulação
        if cenario:
            cenario.preparar()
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
        radar = None
        if bus_radar is not None and not op.sem_radar:
            radar = radar_mod.Radar(bus_radar, op.passo, relogio=relogio)
            radar.preparar(world, ego)
        malha = None
        if op.ecu != "nenhuma":        # Etapa 6: a ECU no laço (passo travado)
            bus_ecu = bus_ecu or getattr(op, "bus_ecu", None)
            if ponte is None or bus_ecu is None:
                raise RuntimeError("--ecu %s precisa da ponte (o 0x110) e do barramento da ECU" % op.ecu)
            malha = malha_mod.Malha(ego_ctl, elo_ecu.EsperaEcu(bus_ecu, config.ECU_TIMEOUT_S, relogio=relogio),
                                    config.FREIO_DECEL_TABELA, carla.VehicleControl)
        limite = limite_kmh(op)
        pi, controle = None, None
        if op.cenario == "andando":
            if limite is None:     # --velocidade-max 0: acelerador constante (teste de velocidade)
                ego_ctl.apply_control(carla.VehicleControl(throttle=op.acelerador, steer=0.0, brake=0.0))
                if malha:
                    malha.piloto = malha.aplicado = (op.acelerador, 0.0)
            else:                  # o piloto PI segura o limite (acelerador até --acelerador)
                pi = piloto.PilotoPI(limite, op.passo, acel_max=op.acelerador)
                controle = _pilotar(ego_ctl, pi, controle, malha)
        elif cenario:              # CCRs: o PI mira o meio da faixa [v, v + 1] do protocolo
            pi = piloto.PilotoPI(op.velocidade + config.CCRS_SETPOINT_ACIMA_KMH, op.passo)
            controle = _pilotar(ego_ctl, pi, controle, malha)
        frenagem = None
        if op.cenario == "frenagem":   # Etapa 6: o "piloto" acelera, segura e freia com --freio fixo
            frenagem = pi = frenagem_mod.CenarioFrenagem(op.velocidade, op.freio, op.passo)
            controle = _pilotar(ego_ctl, pi, controle, malha)
        inicio = ego.get_location()
        if radar:
            radar.atualizar()          # quadros da 1ª transmissão: 0x201, 0x700 e a 1ª lista de objetos
        if ponte:
            ponte.atualizar(ego)       # idem: o estado de agora
        if (ponte or radar) and ao_passo:
            ao_passo(0, ego)
        vis = None
        if op.visual:              # fora do tempo medido; não muda a simulação
            buses_painel = buses_painel or getattr(op, "buses_painel", None) or {}
            painel = visual_mod.Painel(buses_painel.get("veiculo"),
                                       None if op.sem_radar else buses_painel.get("radar"),
                                       ecu=malha is not None)    # a linha do 0x0A0 só com a ECU
            vis = visual_mod.Visual(world, ego, painel, carla, log=log)
            vis.seguir()

        n_passos = cenario.teto if cenario else op.passos
        if frenagem:
            n_passos = frenagem_mod.teto_passos(op.velocidade, op.freio, op.passo)
        log("medindo %s%d passos de %.0f ms (%s, %s, %s)..." % (
            "até o fim do teste, no máximo " if cenario else "", n_passos, op.passo * 1000, op.cenario, "tempo real" if op.realtime else "livre",
            "ponte no %s" % getattr(bus, "channel_info", "barramento do veículo") if ponte else "sem ponte")
            + (", radar no %s" % getattr(bus_radar, "channel_info", "barramento do radar") if radar else ", sem radar")
            + (", ECU %s no laço (timeout %.0f ms)" % (op.ecu, config.ECU_TIMEOUT_S * 1000) if malha else ""))
        tempos, lacos, atrasos = [], [], []
        parcelas = {"radar": [], "ponte": [], "espera_ecu": []}   # o resto do laço: tick + piloto + cenário
        sem_resposta = None
        rt = RelogioTempoReal(op.passo, relogio=relogio, dormir=dormir) if op.realtime else None
        if rt:
            rt.iniciar()
        frame0 = None
        for i in range(n_passos):
            inicio_laco = relogio()
            # a lista do radar ANTES do 0x110 (Etapa 6, A2): o 0x110 fecha o passo
            if radar:
                radar.enviar()
            t_radar = relogio()
            if ponte:
                ponte.enviar()         # logo depois do prazo: o jitter fica só no despertar
            t_ponte = relogio()
            if malha:                  # Etapa 6: espera o 0x0A0 deste 0x110, arbitra e aplica
                try:
                    malha.antes_do_tick(i, ponte.contador_0x110)
                except elo_ecu.EcuSemResposta as erro:
                    sem_resposta = erro
                    break
            t0 = relogio()
            frame = world.tick()
            t1 = relogio()
            tempos.append(t1 - t0)
            if malha:
                malha.tick_feito()     # o controle em vigor no tick que acabou de rodar
            if i == 0:
                frame0 = frame
            if ponte:
                ponte.atualizar(ego)
            t2 = relogio()
            if radar:
                radar.atualizar()      # só lê os atores nos passos em que publica
            t3 = relogio()
            parcelas["radar"].append((t_radar - inicio_laco) + (t3 - t2))
            parcelas["ponte"].append((t_ponte - t_radar) + (t2 - t1))
            parcelas["espera_ecu"].append(t0 - t_ponte)
            if pi is not None:         # piloto PI (ncap/piloto.py)
                controle = _pilotar(ego_ctl, pi, controle, malha)
            terminou = False
            if cenario:
                cenario.registrar(i, frame)
                terminou = cenario.terminou(colisoes)
            if frenagem:
                terminou = frenagem.registrar(i, velocidade_kmh(ego), ego.get_location())
            lacos.append(relogio() - inicio_laco)
            if vis:
                vis.passo(i)
            if ao_passo:
                ao_passo(i + 1, ego)
            if terminou:
                break
            if rt:
                atrasos.append(rt.esperar_proximo())

        v = ego.get_velocity()
        fim = ego.get_location()
        r = relatorio(client, world, op, tempos, atrasos, rt, indice,
                      math.sqrt(v.x ** 2 + v.y ** 2 + v.z ** 2), fim.distance(inicio), lacos, ponte, radar)
        r["mapa_carregado"] = carregou
        r["estabilizacao_mapa"] = estab
        r["ego"]["velocidade_max_kmh"] = limite
        r["ego"]["reta_exigida_m"] = reta_exigida_m(op)
        r["colisoes"] = resumo_colisoes(list(colisoes), frame0)
        r["parcelas"] = estatisticas.parcelas(parcelas, tempos, lacos, op.aquecimento, op.passo)
        r["controle"] = ego_ctl.resumo()
        if malha:
            malha.espera.drenar(len(tempos), segundos=config.ECU_DRENO_FINAL_S)   # 0x0A0 atrasados
            r["ecu"] = dict(malha.resumo(op.aquecimento), modo=op.ecu, sem_resposta=None if sem_resposta is None else {
                "passo": sem_resposta.passo, "contador": sem_resposta.contador,
                "espera_ms": sem_resposta.espera_s * 1000.0, "mensagem": str(sem_resposta)})
        if cenario:
            r["passos"] = len(tempos)
            # Etapa 6: a janela das tolerâncias termina no 1º pedido de freio da ECU
            r["ccrs"] = cenario.avaliar(list(colisoes), fim_janela=malha.primeiro_pedido if malha else None)
            r["veredito"] = r["ccrs"]["veredito"]
            # D1 do laço só no JSON: no modo livre, o relógio não muda o resultado (Etapa 3)
            r["criterio_laco"] = estatisticas.avaliar_laco(r) if r["laco"] else {
                "aplica": False, "motivo": "laço sem amostras depois do aquecimento (a ECU não respondeu)"}
        else:
            r["veredito"] = ("REPROVADA: colisão (%d eventos)" % r["colisoes"]["n"]) if r["colisoes"]["n"] else "ok"
        if frenagem:
            r["passos"] = len(tempos)
            r["frenagem"] = frenagem.avaliar(teto_atingido=len(tempos) >= n_passos)
            if r["colisoes"]["n"]:
                r["frenagem"].update(ok=False, motivo="colisão durante a frenagem")
            r["veredito"] = "ok" if r["frenagem"]["ok"] else "FALHA: %s" % r["frenagem"]["motivo"]
        if malha:
            _veredito_da_ecu(r)
        if gravacao is not None:
            imp = (r.get("ccrs") or {}).get("impacto") or {}
            t0 = (r.get("ccrs") or {}).get("t0") or {}
            gravacao.update(frame0=frame0, ego_id=ego.id, alvo_id=cenario.alvo.id if cenario else None,
                            t0_passo=t0.get("passo"), impacto_passo=imp.get("passo"),
                            impacto_v_kmh=imp.get("v_impacto_kmh"), veredito=r["veredito"])
            r["gravacao"] = gravacao       # tamanho_bytes: preenchido no stop_recorder (limpar)
        if vis:
            r["criterio_laco"] = {"aplica": False, "motivo": "--visual: renderização ligada (~20 ms/tick)"}
            r["visual"] = visual_mod.resumo(vis)
            r["visual"]["ticks_extras_no_fim"] = vis.fim(r["veredito"])
        return r
    finally:
        limpar(world, original, atores, configurou, log, client=client, gravacao=gravacao)


def _veredito_da_ecu(r):
    """ECU sem resposta reprova (código 13); 0x0A0 a mais invalida (código 8)."""
    e = r["ecu"]
    if e["sem_resposta"]:
        veredito, motivo = "reprovado", e["sem_resposta"]["mensagem"]
    elif e["ecos_duplicados"]:
        veredito, motivo = "inválido", ("%d 0x0A0 de passo já respondido: mais de uma ECU no barramento?"
                                        % e["ecos_duplicados"])
    else:
        return
    if r.get("ccrs"):
        r["ccrs"]["veredito"] = veredito
        r["ccrs"]["motivos"].append(motivo)
        r["veredito"] = veredito
    else:
        r["veredito"] = "%s: %s" % (veredito.upper(), motivo)


def codigo_de_saida(r):
    e = r.get("ecu")
    if e and e["sem_resposta"]:
        return ECU_SEM_RESPOSTA
    if e and e["ecos_duplicados"]:
        return CCRS_INVALIDO
    if r.get("ccrs"):
        veredito = r["ccrs"]["veredito"]
        return CODIGO_VEREDITO[veredito]
    if r.get("frenagem") and not r["frenagem"]["ok"]:
        return COLISAO if r.get("colisoes", {}).get("n") else ERRO
    return COLISAO if r.get("colisoes", {}).get("n") else OK


def _avisar_sem_janela(op, log):
    janela = servidor_local.com_janela(servidor_local.estado(op.host, op.porta, janela_esperada=True))
    if janela is False:
        log("AVISO: --visual com o servidor SEM janela (-RenderOffScreen): não haverá nada para ver. "
            "Para ver: ./ncap/down_ncap.sh && UP_NCAP_JANELA=1 ./ncap/up_ncap.sh")
    elif janela is None:
        log("AVISO: --visual: não consegui conferir se o servidor tem janela")


def velocidade_kmh(ego):
    """A velocidade do 0x110: projeção de get_velocity() no eixo x do ego, em km/h."""
    return ponte_mod.velocidade_longitudinal_kmh(ego.get_velocity(), ego.get_transform().get_forward_vector())


def _pilotar(ego, pi, anterior, malha=None):
    """Um passo do piloto PI; o controle só é enviado quando muda. Devolve o controle atual.
    Com a ECU (Etapa 6), quem aplica é a malha, antes do próximo tick (arbitragem)."""
    controle = pi.passo(velocidade_kmh(ego))
    if malha is not None:
        malha.piloto = controle
    elif controle != anterior:
        acel, freio = controle
        ego.apply_control(carla.VehicleControl(throttle=acel, steer=0.0, brake=freio))
    return controle


def resumo_colisoes(eventos, frame0):
    """eventos: [(frame, id, type_id do outro ator)]; passo = frame - frame do 1º passo medido."""
    if not eventos:
        return {"n": 0, "primeira": None, "outros": []}
    frame, _, outro = eventos[0]
    passo = frame - frame0 if isinstance(frame, int) and isinstance(frame0, int) else None
    return {"n": len(eventos), "primeira": {"passo": passo, "frame": frame, "outro": outro},
            "outros": sorted({o for _, _, o in eventos})}


def relatorio(client, world, op, tempos, atrasos, rt, indice, velocidade, distancia, lacos=None, ponte=None,
              radar=None):
    aq = op.aquecimento
    lacos = lacos if lacos else tempos
    r = {
        "data": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mapa": _nome_mapa(world),
        "passo_s": op.passo,
        "cenario": op.cenario,
        "modo": "tempo_real" if op.realtime else "livre",
        "renderizacao": op.renderizacao,
        "visual": op.visual,
        "passos": op.passos,
        "aquecimento": aq,
        "tick": _resumo(tempos[aq:]),
        "tick_aquecimento_max_ms": max(tempos[:aq]) * 1000.0 if aq and tempos else None,
        # ticks que, sozinhos, já passaram do passo (no tempo real seriam atraso certo)
        "acima_do_passo": sum(1 for t in tempos[aq:] if t > op.passo),
        "acima_do_passo_aquecimento": sum(1 for t in tempos[:aq] if t > op.passo),
        # laço completo (envio + tick + leitura + codificação): o que o critério da Etapa 2 olha
        "laco": _resumo(lacos[aq:]),
        "laco_acima_do_passo": sum(1 for t in lacos[aq:] if t > op.passo),
        # o que a ponte soma ao tick em cada passo (envio + leitura + codificação)
        "laco_menos_tick": _resumo([l - t for l, t in zip(lacos[aq:], tempos[aq:])]),
        "ponte": ponte.resumo(aq) if ponte else None,
        "radar": radar.resumo(aq) if radar else None,
        "tempo_real": None,
        "ego": {"blueprint": op.blueprint, "spawn_indice": indice,
                "velocidade_final_m_s": velocidade, "distancia_m": distancia},
        "servidor": _servidor_no_relatorio(op, client),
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
            periodo=_resumo(rt.periodos[aq:]),
        )
    return r


def _resumo(amostras):
    """None sem amostras (Etapa 6: a ECU que não responde já no aquecimento encerra o laço)."""
    return estatisticas.resumo(amostras) if len(amostras) else None


def _servidor_no_relatorio(op, client):
    """Processo do servidor (avisos), versões e se ele tem janela (esperado só no --visual)."""
    e = servidor_local.estado(op.host, op.porta, janela_esperada=op.visual)
    return dict(e, versao=_seguro(client.get_server_version), cliente=_seguro(client.get_client_version),
                janela=servidor_local.com_janela(e))


def _seguro(f):
    try:
        return f()
    except Exception:  # noqa: BLE001
        return None


def descrever(r):
    t = r["tick"] or dict(dict.fromkeys(("media_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms"), float("nan")), n=0)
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
    if r.get("radar"):
        rd = r["radar"]
        leitura = rd["leitura"]["p99_ms"] if rd.get("leitura") else 0.0
        linha += " | radar: %d ciclos, até %d objetos, leitura p99 %.3f ms, %d erros de envio" % (
            rd["ciclos_objetos"], rd["objetos_max"], leitura, rd["erros_envio"])
    c = r.get("colisoes")
    f = r.get("frenagem")
    if f:
        if f["ok"]:
            faixa = f.get("decel_faixa_m_s2")
            linha += (" | frenagem %.0f km/h, pedal %.2f: faixa crível %s m/s², MFDD %.2f (informativo; "
                      "90-10 %%: %.2f), pico %.2f m/s², parada em %.1f m e %.2f s, subida até a metade %.2f s" % (
                          f["velocidade_kmh"], f["freio"], "%.2f" % faixa if faixa is not None else "—",
                          f["mfdd_m_s2"], f["decel_media_90_10_m_s2"],
                          f["decel_pico_100ms_m_s2"],
                          f["distancia_parada_m"], f["tempo_parada_s"], f["subida_ate_metade_s"] or float("nan")))
        else:
            linha += " | frenagem: FALHA (%s)" % f["motivo"]
    if r.get("ccrs"):
        linha += " | " + descrever_ccrs(r["ccrs"])
    elif c and c["n"]:
        linha += " | COLISÃO: %d eventos (1º no passo %s, com %s): execução REPROVADA" % (
            c["n"], c["primeira"]["passo"], c["primeira"]["outro"])
    if r["tempo_real"]:
        linha += " | overruns %d (%d após o aquecimento), atraso máx %.2f ms" % (
            r["tempo_real"]["overruns"], r["tempo_real"]["overruns_apos_aquecimento"],
            r["tempo_real"]["atraso_max_ms"])
    e = r.get("ecu")
    if e:
        esp = e["espera"] or {}
        linha += " | ECU %s: %d respostas, espera p99 %.3f ms, máx %.3f ms, duplicados %d" % (
            e["modo"], e["respondidos"], esp.get("p99_ms", float("nan")), esp.get("max_ms", float("nan")),
            e["ecos_duplicados"])
        if e["freio"]["primeiro_pedido_passo"] is not None:
            linha += ", 1º pedido de freio no passo %d (atraso %s passo)" % (
                e["freio"]["primeiro_pedido_passo"], e["freio"]["atraso_passos"])
        if e["sem_resposta"]:
            linha += " | %s" % e["sem_resposta"]["mensagem"]
    d1 = r.get("criterio_laco")
    if isinstance(d1, dict) and d1.get("aplica") is False:
        linha += " | D1 não se aplica (%s)" % d1["motivo"].split(":")[0]
    if r.get("gravacao"):
        linha += " | gravação: %s" % r["gravacao"]["arquivo"]
    uso = (r.get("servidor") or {}).get("uso")
    if uso:
        linha += " | servidor " + servidor_local.descrever_uso(uso)
    return linha


def descrever_ccrs(c):
    imp = c["impacto"]
    texto = "CCRs %.0f km/h: %s" % (c["velocidade_kmh"], c["veredito"].upper())
    if c["t0"]:
        texto += ", T0 no passo %d a %.2f km/h" % (c["t0"]["passo"], c["t0"]["v_kmh"])
    if imp:
        texto += ", impacto no passo %s a %.2f km/h (%s; redução %.2f km/h%s)" % (
            imp["passo"], imp["v_impacto_kmh"], imp["outro"], c["reducao_kmh"],
            ", velocidade cheia" if c["impacto_velocidade_cheia"] else "")
    else:
        texto += ", sem impacto (fim: %s)" % c["fim"]
    pa = c.get("parada")
    if pa:
        texto += (", parou a %.2f m do alvo (abaixo de %.0f km/h: CARLA %.2f m, carro real a %.0f m/s² %.2f m; "
                  "extra %.2f m: %s)" % (pa["gap_final_m"], pa["limite_kmh"], pa["distancia_carla_m"],
                                          pa["decel_carro_real_m_s2"], pa["distancia_carro_real_m"], pa["extra_m"],
                                          "resiste ao artefato" if pa["resiste"] else "OTIMISTA"))
    if c["motivos"]:
        texto += " | motivos: " + "; ".join(c["motivos"])
    return texto


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.run", description=__doc__.split("\n")[0])
    p.add_argument("--cenario", choices=("parado", "andando", "ccrs", "frenagem"), default="parado",
                   help="ccrs: alvo parado na mesma faixa (Euro NCAP AEB C2C v4.3.1); o teste termina "
                        "no contato, com o ego parado ou passando o alvo (--passos não vale)")
    p.add_argument("--velocidade", type=float, default=config.CCRS_VELOCIDADE_PADRAO_KMH,
                   help="CCRs: velocidade de teste do ego em km/h (%g a %g)" % (
                       config.CCRS_VELOCIDADE_MIN_KMH, config.CCRS_VELOCIDADE_MAX_KMH))
    p.add_argument("--freio", type=float, default=1.0,
                   help="frenagem (Etapa 6): pedal de freio fixo, de 0 a 1, depois de chegar a --velocidade")
    p.add_argument("--sobreposicao", type=int, default=100,
                   help="CCRs: sobreposição em %% (só 100 nesta etapa; a matriz é da Etapa 7)")
    p.add_argument("--alvo-lateral", type=float, default=0.0,
                   help="CCRs, só para testes negativos: desloca o alvo em m (ISO, + à esquerda)")
    p.add_argument("--passos", type=int, default=config.PASSOS_MEDICAO)
    p.add_argument("--aquecimento", type=int, default=config.AQUECIMENTO_PASSOS)
    p.add_argument("--realtime", action="store_true",
                   help="espera o prazo de cada passo no relógio real e conta os overruns")
    p.add_argument("--bus", choices=barramento.opcoes(), default=config.BUS_PADRAO,
                   help="vcan (vcan0 + vcan2) ou valuecan (ainda não implementado)")
    p.add_argument("--passo", type=float, default=config.PASSO_S, help="passo fixo em s")
    p.add_argument("--sem-ponte", action="store_true",
                   help="não publica o estado do ego no CAN (mede só o tick, como na Etapa 1)")
    p.add_argument("--sem-radar", action="store_true",
                   help="não emula o radar ARS408 no barramento do radar (Etapa 4)")
    p.add_argument("--renderizacao", choices=("desligar", "manter"), default=None,
                   help="desligar: no_rendering_mode=True durante a execução (padrão); "
                        "manter: não mexe no no_rendering_mode do servidor (o padrão do --visual)")
    p.add_argument("--visual", action="store_true",
                   help="câmera seguindo o ego e texto no mundo (velocidade, DistLong e TTC lidos do "
                        "CAN); renderização ligada, sem --realtime; a D1 não se aplica. Precisa do "
                        "servidor com janela (UP_NCAP_JANELA=1 ./ncap/up_ncap.sh)")
    p.add_argument("--gravar", metavar="ARQ",
                   help="grava a execução com o recorder do CARLA (caminho absoluto; um nome sem "
                        "diretório vai para %s/); reproduza com python -m ncap.replay ARQ" % config.GRAVACOES_DIR)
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
    p.add_argument("--ecu", choices=("nenhuma", "software", "externa"), default="nenhuma",
                   help="Etapa 6: software = sobe a ECU de AEB (ncap.dut.aeb_ecu) e espera o 0x0A0 a cada "
                        "passo; externa = só espera o 0x0A0 (ECU física ou subida à parte)")
    p.add_argument("--ecu-saida", default=config.ECU_SAIDA_DIR,
                   help="--ecu software: pasta do log, do resumo e do stderr da ECU (padrão %(default)s)")
    op = p.parse_args(argv)
    if op.visual:
        if op.realtime:
            p.error("--visual não combina com --realtime: com renderização, o tick vai a ~20 ms "
                    "(a simulação síncrona fica mais lenta que o tempo real, com o mesmo resultado)")
        if op.renderizacao == "desligar":
            p.error("--visual precisa da renderização: não combina com --renderizacao desligar")
        op.renderizacao = "manter"
    elif op.renderizacao is None:
        op.renderizacao = "desligar"
    if op.cenario == "frenagem":
        if not 0.0 < op.freio <= 1.0:
            p.error("--freio tem que estar em (0, 1]")
        if not config.CCRS_VELOCIDADE_MIN_KMH <= op.velocidade <= config.CCRS_VELOCIDADE_MAX_KMH:
            p.error("--velocidade da frenagem: de %g a %g km/h" % (config.CCRS_VELOCIDADE_MIN_KMH,
                                                                  config.CCRS_VELOCIDADE_MAX_KMH))
        if op.ecu != "nenhuma":
            p.error("a frenagem mede o CARLA sem a ECU: não combina com --ecu")
    if op.ecu != "nenhuma" and op.sem_ponte:
        p.error("--ecu %s precisa da ponte (o 0x110 fecha o passo): não combina com --sem-ponte" % op.ecu)
    if op.passos <= op.aquecimento:
        p.error("--passos tem que ser maior que --aquecimento (%d)" % op.aquecimento)
    if op.passo <= 0:
        p.error("--passo tem que ser positivo")
    if op.cenario == "ccrs":
        if not config.CCRS_VELOCIDADE_MIN_KMH <= op.velocidade <= config.CCRS_VELOCIDADE_MAX_KMH:
            p.error("--velocidade fora da faixa do CCRs (%g a %g km/h, §8.2.2.1)" % (
                config.CCRS_VELOCIDADE_MIN_KMH, config.CCRS_VELOCIDADE_MAX_KMH))
        if op.sobreposicao != 100:
            p.error("--sobreposicao: só 100 nesta etapa (a matriz de sobreposições é da Etapa 7)")
    return op


def main(argv=None, fabrica_cliente=None, fabrica_bus=None, fabrica_ecu=None):
    op = argumentos(argv)
    signal.signal(signal.SIGTERM, _sigterm_handler)
    barramentos_painel = None
    bus_ecu, ecu_filha = None, None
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
        if not op.sem_radar and not radar_mod.dbc_existe():
            # antes de tocar no servidor: o radar.dbc fica fora do git
            print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
            return RADAR_DBC_AUSENTE
        if op.ecu != "nenhuma":
            # Etapa 6, antes de tocar no servidor: ninguém respondendo 0x0A0 (uma ECU esquecida)
            bus_ecu = op.bus_ecu = barramento.abrir_papel(
                op.bus, "veiculo", **({"fabrica": fabrica_bus} if fabrica_bus else {}))
            vistos = elo_ecu.silencio(bus_ecu, config.ECU_SILENCIO_S)
            if vistos:
                print("ERRO: outra ECU respondendo no %s: %d quadros 0x0A0 em %.0f ms antes de começar. "
                      "Encerre a outra ECU (python -m ncap.dut.aeb_ecu) e repita." % (
                          config.BARRAMENTOS[op.bus]["veiculo"], vistos, config.ECU_SILENCIO_S * 1000),
                      file=sys.stderr)
                return OUTRA_ECU
            if op.ecu == "software":
                if not radar_mod.dbc_existe():
                    print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
                    return RADAR_DBC_AUSENTE
                os.makedirs(op.ecu_saida, exist_ok=True)
                ecu_filha = (fabrica_ecu or processo_ecu.EcuFilha)(
                    log=os.path.join(op.ecu_saida, "ecu.jsonl"), resumo=os.path.join(op.ecu_saida, "ecu_resumo.json"),
                    stderr=os.path.join(op.ecu_saida, "ecu_stderr.txt"), timeout_pronta=config.ECU_PRONTA_TIMEOUT_S)
                ecu_filha.subir()
        client = (fabrica_cliente or carla.Client)(op.host, op.porta)
        client.set_timeout(config.TIMEOUT_S)
        if op.visual:          # sockets próprios do painel (o que a ECU vê no CAN); o executar lê do op
            barramentos_painel = op.buses_painel = barramento.abrir(
                op.bus, **({"fabrica": fabrica_bus} if fabrica_bus else {}))
        r = executar(client, op, bus=barramentos.get("veiculo"), bus_radar=barramentos.get("radar"))
    except ServidorSincrono as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return SERVIDOR_SINCRONO
    except RetaInsuficiente as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return RETA_INSUFICIENTE
    except MapaErrado as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return MAPA_ERRADO
    except processo_ecu.EcuNaoPronta as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return ECU_NAO_PRONTA
    except controle_mod.FalhaControle as erro:
        print("ERRO: %s (o teste não vale: o controle do ego se perdeu)" % erro, file=sys.stderr)
        return FALHA_CONTROLE
    except KeyboardInterrupt:
        print("interrompido; servidor restaurado.", file=sys.stderr)
        return INTERROMPIDO
    except RuntimeError as erro:
        print("ERRO: %s" % erro, file=sys.stderr)
        return ERRO
    finally:
        if ecu_filha is not None:
            _parar_ecu(ecu_filha, op)
        barramento.fechar(barramentos)
        barramento.fechar(barramentos_painel)
        barramento.fechar({"ecu": bus_ecu} if bus_ecu is not None else None)
    if r.get("gravacao") and os.path.exists(r["gravacao"]["arquivo"]):
        # o stop_recorder volta antes de o servidor terminar de escrever: o tamanho final, aqui
        r["gravacao"]["tamanho_bytes"] = os.path.getsize(r["gravacao"]["arquivo"])
    if r.get("ecu") is not None and ecu_filha is not None:
        r["ecu"]["processo"] = _resumo_da_ecu_filha(op)
    print(descrever(r))
    arq_json = op.json or (r["gravacao"]["arquivo"] + ".json" if r.get("gravacao") else None)
    if arq_json:
        with open(arq_json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print("relatório: %s" % arq_json)
    if r.get("ccrs") and not r.get("ecu"):
        return CODIGO_VEREDITO[r["ccrs"]["veredito"]]
    return codigo_de_saida(r)


def _resumo_da_ecu_filha(op):
    """O que a ECU filha disse ao sair (rc e o resumo dela, em ecu_resumo.json)."""
    p = dict(getattr(op, "ecu_filha", None) or {}, pasta=op.ecu_saida)
    try:
        with open(os.path.join(op.ecu_saida, "ecu_resumo.json"), encoding="utf-8") as f:
            p["resumo"] = json.load(f)
    except (OSError, ValueError) as erro:
        p["resumo"] = None
        p["erro_resumo"] = str(erro)
    return p


def _parar_ecu(ecu_filha, op):
    """SIGTERM na ECU que este processo subiu; o resumo dela vai para o relatório."""
    try:
        rc = ecu_filha.parar()
        op.ecu_filha = {"rc": rc, "saida": ecu_filha.saida.strip().splitlines()[-1:] if ecu_filha.saida else []}
    except Exception as erro:  # noqa: BLE001
        print("ERRO ao encerrar a ECU: %s" % erro, file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
