"""Decisão da ECU de AEB (Etapa 5): função pura, sem relógio, sem I/O e sem CAN.

    estado_novo, saida = decidir(estado, entrada, lim)

É chamada uma vez por 0x110 recebido. O "relógio" da ECU é o número de quadros 0x110 ×
lim.passo_s (o ciclo do 0x110 no veiculo.dbc). Nada aqui lê o relógio do sistema: a mesma
sequência de entradas dá sempre a mesma sequência de saídas (passo travado, D2).

Entrada (o que chegou desde o 0x110 anterior, inclusive ele):
  - v_kmh: VehicleSpeed do 0x110;
  - lista: a última lista COMPLETA do radar (0x60A + os NofObjects 0x60B) recebida desde o
    0x110 anterior, ou None;
  - lista_incompleta: alguma lista foi descartada por faltar 0x60B;
  - accels: as amostras de LongAccel (0x121) recebidas desde o 0x110 anterior.

Regras (limiares em ncap/config.py, todos PROPOSTA):
  1. alvo relevante: DistLong > 0, |DistLat| <= corredor, VrelLong <= -vrel_min; um Obj_ID só
     pode virar alvo depois de `confirmar` listas seguidas; entre os confirmados, o mais perto;
  2. entre as listas, d = DistLong + VrelLong * n * passo (n = quadros 0x110 desde a medida);
     TTC = d / (-VrelLong);
  3. estágios: TTC <= alerta -> 1; <= parcial -> 2; <= total -> 3. Abaixo de v_min, ou sem
     lista do radar (degradado), não inicia;
  4. a frenagem (estágio >= 2) fica travada: só sobe. Ela termina:
       - com o ego parado (0x110 <= v_parado): estágio 4 "segurando" por segurar_passos e solta;
       - com o alvo AFASTANDO-SE, medido na lista (VrelLong >= +vrel_min, 1 LSB). Com o alvo se
         aproximando, nunca: durante a frenagem o TTC = d/v cresce (v -> 0), e soltar por TTC
         soltaria o freio na reta final (ajuste 1 da aprovação). O limite de +1 LSB, e não
         VrelLong >= 0, é porque perto da parada o VrelLong quantizado vale 0;
       - com o alvo perdido LONGE depois do coast (abaixo);
  5. alvo que sai da lista (ou fica um ciclo inteiro sem medida): se a distância extrapolada
     é <= perda_perto, é colisão iminente e ele é mantido até o ego parar (o radar perde o
     objeto a ~1 m do contato, Etapa 4); se não, é mantido por coast_passos e solto;
  6. o LongAccel (0x121) NÃO entra na decisão: os picos (16,5 m/s² numa troca de marcha,
     Etapa 2) e a saturação da batida (Etapa 4) só aparecem no diagnóstico (mediana das
     amostras não saturadas e um flag). "Parado" vem do 0x110.
"""
import math
from collections import namedtuple

Objeto = namedtuple("Objeto", "id dist_long dist_lat vrel_long")
Lista = namedtuple("Lista", "meas objetos")
Entrada = namedtuple("Entrada", "v_kmh lista lista_incompleta accels")
Entrada.__new__.__defaults__ = (None, False, ())

# Estágios (AEB_Stage) e estados (AEB_State) do ncap/dbc/dut.dbc
INATIVO, ALERTA, PARCIAL, TOTAL, SEGURANDO = 0, 1, 2, 3, 4
ESPERA, ATIVO, DEGRADADO = 0, 1, 2
FREANDO = (PARCIAL, TOTAL, SEGURANDO)

Limiares = namedtuple("Limiares", (
    "passo_s ttc_alerta ttc_parcial decel_parcial ttc_total decel_total corredor vrel_min confirmar "
    "ciclo_max_passos coast_passos perda_perto ausente_passos v_min v_parado segurar_passos mediana "
    "accel_sat meas_modulo"))

# alvo seguido: a última medida, há quantos 0x110 ela foi feita, e se ele saiu da lista
Alvo = namedtuple("Alvo", "id dist vrel passos mantido perto")

Estado = namedtuple("Estado", (
    "passos passos_sem_lista ultima_meas vistos alvo estagio estagio_freio parado_passos accels"))

Saida = namedtuple("Saida", (
    "estagio freio alerta decel ttc alvo_id distancia estado alvo_mantido accel_filt "
    "accel_descartada meas_salto lista_incompleta meas_usada motivo"))


def limiares(cfg, passo_s, accel_sat, ciclo_radar_max_ms, meas_modulo):
    """Limiares a partir do ncap/config.py e dos DBCs (passo = ciclo do 0x110; accel_sat = o
    limite do LongAccel no veiculo.dbc; ciclo_radar_max_ms = o maior intervalo da lista)."""
    ciclo = int(math.ceil(ciclo_radar_max_ms / 1000.0 / passo_s - 1e-9))
    return Limiares(
        passo_s=passo_s,
        ttc_alerta=cfg.AEB_TTC_ALERTA_S, ttc_parcial=cfg.AEB_TTC_PARCIAL_S, decel_parcial=cfg.AEB_DECEL_PARCIAL,
        ttc_total=cfg.AEB_TTC_TOTAL_S, decel_total=cfg.AEB_DECEL_TOTAL,
        corredor=cfg.AEB_CORREDOR_MEIA_M, vrel_min=cfg.AEB_VREL_MIN_M_S, confirmar=cfg.AEB_CONFIRMAR_CICLOS,
        ciclo_max_passos=ciclo, coast_passos=cfg.AEB_COAST_CICLOS * ciclo,
        perda_perto=cfg.AEB_PERDA_PERTO_M, ausente_passos=cfg.AEB_RADAR_AUSENTE_CICLOS * ciclo,
        v_min=cfg.AEB_V_MIN_KMH, v_parado=cfg.AEB_V_PARADO_KMH,
        segurar_passos=int(round(cfg.AEB_SEGURAR_PARADO_S / passo_s)),
        mediana=cfg.AEB_MEDIANA_ACEL, accel_sat=accel_sat, meas_modulo=meas_modulo)


def estado_inicial():
    return Estado(passos=0, passos_sem_lista=None, ultima_meas=None, vistos=(), alvo=None,
                  estagio=INATIVO, estagio_freio=INATIVO, parado_passos=0, accels=())


def distancia(alvo, lim):
    """Distância extrapolada (>= 0) desde a última medida."""
    return max(0.0, alvo.dist + alvo.vrel * alvo.passos * lim.passo_s)


def ttc(alvo, lim):
    """TTC do alvo extrapolado, ou None se ele não se aproxima (VrelLong > -vrel_min)."""
    if alvo is None or alvo.vrel > -lim.vrel_min:
        return None
    return distancia(alvo, lim) / -alvo.vrel


def relevante(o, lim):
    return o.dist_long > 0 and abs(o.dist_lat) <= lim.corredor and o.vrel_long <= -lim.vrel_min


def estagio_por_ttc(t, lim):
    if t is None:
        return INATIVO
    if t <= lim.ttc_total:
        return TOTAL
    if t <= lim.ttc_parcial:
        return PARCIAL
    if t <= lim.ttc_alerta:
        return ALERTA
    return INATIVO


def _mediana(valores):
    v = sorted(valores)
    n = len(v)
    if n == 0:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def _acel(estado, entrada, lim):
    """Diagnóstico do LongAccel: descarta as amostras saturadas; mediana das últimas válidas."""
    buf = list(estado.accels)
    descartada = False
    for a in entrada.accels:
        if a is None or not math.isfinite(a) or abs(a) >= lim.accel_sat:
            descartada = True
            continue
        buf.append(float(a))
    buf = tuple(buf[-lim.mediana:])
    return buf, _mediana(buf), descartada


def _medir(o):
    return Alvo(id=o.id, dist=o.dist_long, vrel=o.vrel_long, passos=0, mantido=False, perto=False)


def _perder(alvo, lim):
    """O alvo ficou sem medida: decide uma vez se está perto (mantido até parar) ou longe (coast)."""
    if alvo.mantido:
        return alvo
    return alvo._replace(mantido=True, perto=distancia(alvo, lim) <= lim.perda_perto)


def _alvo_com_lista(estado, lista, vistos, lim):
    """Novo alvo depois de uma lista do radar."""
    confirmados = [o for o in lista.objetos if relevante(o, lim) and vistos.get(o.id, 0) >= lim.confirmar]
    if confirmados:
        return _medir(min(confirmados, key=lambda o: o.dist_long))
    alvo = estado.alvo
    if alvo is None:
        return None
    mesmo = [o for o in lista.objetos if o.id == alvo.id]
    if mesmo and mesmo[0].dist_long > 0 and abs(mesmo[0].dist_lat) <= lim.corredor:
        return _medir(mesmo[0])     # ainda na frente, mas sem se aproximar: medido
    return _perder(alvo, lim)


def decidir(estado, entrada, lim):
    """Um passo da ECU (um 0x110). Devolve (estado_novo, Saida)."""
    passos = estado.passos + 1
    accels, accel_filt, descartada = _acel(estado, entrada, lim)

    # 1. radar
    alvo = estado.alvo
    if alvo is not None:
        alvo = alvo._replace(passos=alvo.passos + 1)
    lista = entrada.lista
    meas_salto = False
    ultima_meas, vistos = estado.ultima_meas, dict(estado.vistos)
    if lista is not None:
        if ultima_meas is not None and (lista.meas - ultima_meas) % lim.meas_modulo != 1:
            meas_salto = True
        ultima_meas = lista.meas
        vistos = {o.id: vistos.get(o.id, 0) + 1 for o in lista.objetos}
        alvo = _alvo_com_lista(estado._replace(alvo=alvo), lista, vistos, lim)
        passos_sem_lista = 0
    else:
        passos_sem_lista = None if estado.passos_sem_lista is None else estado.passos_sem_lista + 1
        if alvo is not None and alvo.passos > lim.ciclo_max_passos:
            alvo = _perder(alvo, lim)       # um ciclo inteiro sem lista nenhuma
    if alvo is not None and alvo.mantido and not alvo.perto and alvo.passos > lim.coast_passos:
        alvo = None                         # perdido longe: coast acabou
    degradado = passos_sem_lista is None or passos_sem_lista > lim.ausente_passos
    t = ttc(alvo, lim)

    # 2. estágio
    estagio, estagio_freio, parado_passos = estado.estagio, estado.estagio_freio, estado.parado_passos
    motivo = ""
    if estagio in FREANDO:
        afastando = alvo is not None and alvo.passos == 0 and alvo.vrel >= lim.vrel_min
        if entrada.v_kmh <= lim.v_parado:
            parado_passos += 1
            if parado_passos > lim.segurar_passos:
                estagio, estagio_freio, parado_passos, alvo = INATIVO, INATIVO, 0, None
                motivo = "solto: ego parado por %d quadros" % lim.segurar_passos
            else:
                estagio, motivo = SEGURANDO, "segurando: ego parado"
        elif afastando:
            estagio, estagio_freio, parado_passos = INATIVO, INATIVO, 0
            motivo = "solto: alvo se afastando"
        elif alvo is None:
            estagio, estagio_freio, parado_passos = INATIVO, INATIVO, 0
            motivo = "solto: alvo perdido longe"
        else:
            parado_passos = 0
            estagio_freio = max(estagio_freio, estagio_por_ttc(t, lim), PARCIAL)
            estagio = estagio_freio
            motivo = "freando"
    if estagio not in FREANDO:
        if degradado:
            estagio, motivo = INATIVO, motivo or "degradado: sem lista do radar"
        elif entrada.v_kmh < lim.v_min:
            estagio, motivo = INATIVO, motivo or "abaixo da velocidade mínima"
        else:
            estagio = estagio_por_ttc(t, lim)
            if estagio in FREANDO:
                estagio_freio, parado_passos = estagio, 0
                motivo = "frenagem: TTC %.3f s" % t
            elif estagio == ALERTA:
                motivo = "alerta: TTC %.3f s" % t

    pedido = {PARCIAL: lim.decel_parcial, TOTAL: lim.decel_total}
    # segurando: o mesmo pedido do estágio de frenagem mais alto que foi alcançado
    decel = pedido.get(estagio_freio if estagio == SEGURANDO else estagio, 0.0)
    novo = Estado(passos=passos, passos_sem_lista=passos_sem_lista, ultima_meas=ultima_meas,
                  vistos=tuple(sorted(vistos.items())), alvo=alvo, estagio=estagio,
                  estagio_freio=estagio_freio, parado_passos=parado_passos, accels=accels)
    saida = Saida(
        estagio=estagio, freio=estagio in FREANDO, alerta=estagio != INATIVO, decel=decel, ttc=t,
        alvo_id=None if alvo is None else alvo.id,
        distancia=None if alvo is None else distancia(alvo, lim),
        estado=DEGRADADO if degradado else (ATIVO if estagio != INATIVO else ESPERA),
        alvo_mantido=bool(alvo is not None and alvo.mantido), accel_filt=accel_filt,
        accel_descartada=descartada, meas_salto=meas_salto, lista_incompleta=bool(entrada.lista_incompleta),
        meas_usada=ultima_meas, motivo=motivo)
    return novo, saida
