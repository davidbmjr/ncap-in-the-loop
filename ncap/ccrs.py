"""Cenário CCRs (Car-to-Car Rear stationary), Etapa 3: ego contra um alvo parado na mesma faixa.

Referência: Euro NCAP TEST PROTOCOL – AEB Car-to-Car systems v4.3.1 (config.PROTOCOLO).
O ncap/run.py (o único cliente que avança a simulação) cria o ego e chama esta classe:

    cen = CenarioCCRs(world, ego, wp_ego, op)   # cria o alvo pelos waypoints da faixa
    ... a cada passo, depois do tick: cen.registrar(i, frame); if cen.terminou(colisoes): break
    resultado = cen.avaliar(colisoes)           # veredito: aprovado / reprovado / inválido

Velocidades: a mesma do 0x110 (projeção de get_velocity no eixo x do ator), em km/h.
Caminho do teste: a reta da linha de centro da faixa, a partir do waypoint do ego, na
direção dele. "s" = posição ao longo do caminho; "y" = lateral, ISO (positivo à esquerda).

Veredito (avaliar):
  inválido  T0 (TTC 4 s) não alcançado; tolerância violada na janela [T0, fim da janela);
            colisão com outro ator antes do alvo; fim pelo teto; passou pelo alvo sem contato;
  reprovado contato com o alvo (sem ECU, na Etapa 3, é o esperado);
  aprovado  o ego parou sem contato.
A janela termina no passo do impacto (exclusivo) ou no fim_janela dado (Etapa 6: o 1º
pedido de freio no 0x0A0), como no §8.4.2 ("até o AEB, o FCW ou o impacto").
"""
import math

from ncap import config
from ncap import ponte as ponte_mod

KMH_POR_M_S = 3.6


# --- geometria ----------------------------------------------------------------------------

def unitario_horizontal(v):
    n = math.hypot(v.x, v.y)
    return (v.x / n, v.y / n)


def coordenadas(p, origem, direcao):
    """(s, y) de um ponto no caminho: s ao longo da direção; y lateral ISO (+ à esquerda).
    No CARLA (mão esquerda), a direita de (fx, fy) é (-fy, fx); a esquerda, (fy, -fx)."""
    dx, dy = p.x - origem.x, p.y - origem.y
    fx, fy = direcao
    return dx * fx + dy * fy, dx * fy - dy * fx


def ponto_local(transform, x_local):
    """Ponto no eixo x do ator, a x_local metros do origem dele (só no plano)."""
    f = transform.get_forward_vector()
    fx, fy = unitario_horizontal(f)
    loc = transform.location
    return _P(loc.x + fx * x_local, loc.y + fy * x_local)


class _P:
    def __init__(self, x, y):
        self.x, self.y = x, y


def ttc_s(gap_m, v_ego_kmh, v_alvo_kmh):
    """§2.1: tempo até o contato mantidas as velocidades; inf se não está se aproximando."""
    fechamento = (v_ego_kmh - v_alvo_kmh) / KMH_POR_M_S
    return gap_m / fechamento if fechamento > 1e-9 else math.inf


def distancia_aceleracao_m(v_kmh):
    """PROPOSTA (config): v²/(2·A_ACEL) + v·T_ESTAB."""
    v = v_kmh / KMH_POR_M_S
    return v * v / (2.0 * config.CCRS_A_ACEL) + v * config.CCRS_T_ESTAB_S


def distancia_ate_t0_m(v_kmh):
    """Distância livre (para-choque a para-choque) que o alvo tem que ter na frente do ego."""
    return distancia_aceleracao_m(v_kmh) + v_kmh / KMH_POR_M_S * config.CCRS_TTC_T0_S + config.CCRS_FOLGA_M


def reta_exigida_m(v_kmh):
    """Reta à frente do spawn do ego: até o alvo (estimando as meias caixas) + a margem."""
    return distancia_ate_t0_m(v_kmh) + config.CCRS_COMPRIMENTOS_M + config.RETA_MARGEM_M


def teto_passos(v_kmh, distancia_m, passo_s):
    """Tempo previsto até o alvo (na velocidade, mais a aceleração) + CCRS_TETO_EXTRA_S."""
    v = v_kmh / KMH_POR_M_S
    t = distancia_m / v + v / config.CCRS_A_ACEL + config.CCRS_TETO_EXTRA_S
    return int(math.ceil(t / passo_s))


def frente_e_traseira(ator):
    """x local (m) do para-choque dianteiro e do traseiro, pela bounding_box."""
    bb = ator.bounding_box
    return bb.location.x + bb.extent.x, bb.location.x - bb.extent.x


def eixo_dianteiro_x(ego):
    """x local do centro do eixo dianteiro: média das 2 primeiras rodas do get_physics_control
    (posições em cm, no mundo, lidas com o ego parado)."""
    rodas = ego.get_physics_control().wheels[:2]
    px = sum(r.position.x for r in rodas) / 200.0
    py = sum(r.position.y for r in rodas) / 200.0
    t = ego.get_transform()
    fx, fy = unitario_horizontal(t.get_forward_vector())
    return (px - t.location.x) * fx + (py - t.location.y) * fy


# --- avaliação (pura) ---------------------------------------------------------------------

def _faixa(valores, minimo, maximo):
    if not valores:
        return {"min": None, "max": None, "limites": [minimo, maximo], "ok": True, "n": 0}
    return {"min": min(valores), "max": max(valores), "limites": [minimo, maximo],
            "ok": all(minimo <= v <= maximo for v in valores), "n": len(valores)}


def avaliar(amostras, eventos, alvo_id, v_teste_kmh, fim="impacto", fim_janela=None):
    """Veredito do CCRs a partir das amostras por passo e dos eventos de colisão.

    amostras: [{passo, frame, v_kmh, v_alvo_kmh, lateral_m, guinada_graus_s, gap_m, ttc_s}]
    eventos:  [(frame, id do outro ator, type_id)] na ordem de chegada
    fim: como o laço terminou ("impacto", "parou", "passou", "teto")
    fim_janela: passo em que a janela de tolerâncias termina (exclusivo); None = o impacto
                ou, sem impacto, a última amostra.
    """
    motivos = []
    por_frame = {a["frame"]: a for a in amostras}
    eventos = sorted(eventos, key=lambda e: e[0])
    do_alvo = [e for e in eventos if e[1] == alvo_id]
    impacto = None
    if do_alvo:
        frame, _, tipo = do_alvo[0]
        antes = por_frame.get(frame - 1)
        no_frame = por_frame.get(frame)
        impacto = {
            "frame": frame,
            "passo": no_frame["passo"] if no_frame else (antes["passo"] + 1 if antes else None),
            "outro": tipo,
            # V_impact (§2.1): o último estado antes do contato (frame anterior ao do evento)
            "v_impacto_kmh": antes["v_kmh"] if antes else None,
            "v_no_frame_do_evento_kmh": no_frame["v_kmh"] if no_frame else None,
        }
    outros = [e for e in eventos if e[1] != alvo_id and (impacto is None or e[0] <= impacto["frame"])]
    if outros:
        motivos.append("colisão com outro ator (%s) antes do alvo" % outros[0][2])

    t0 = next((a for a in amostras if a["ttc_s"] <= config.CCRS_TTC_T0_S), None)
    if fim_janela is None:
        fim_janela = impacto["passo"] if impacto else (amostras[-1]["passo"] + 1 if amostras else 0)
    janela = [a for a in amostras if t0 is not None and t0["passo"] <= a["passo"] < fim_janela]
    lo, hi = config.CCRS_TOL_VUT_KMH
    tol = {
        "velocidade": dict(_faixa([a["v_kmh"] for a in janela], v_teste_kmh + lo, v_teste_kmh + hi),
                           origem="§8.4.2 (VUT +1,0 km/h)"),
        "lateral": dict(_faixa([a["lateral_m"] for a in janela], -config.CCRS_TOL_LATERAL_M,
                               config.CCRS_TOL_LATERAL_M), origem="§8.4.2, §3.3.1 (CCR 0 ± 0,05 m)"),
        "guinada": dict(_faixa([a["guinada_graus_s"] for a in janela], -config.CCRS_TOL_GUINADA_GRAUS_S,
                               config.CCRS_TOL_GUINADA_GRAUS_S), origem="PROPOSTA (o 0 ± 1,0 °/s do CCFtap)"),
        "velocidade_alvo": dict(_faixa([a["v_alvo_kmh"] for a in janela], -config.CCRS_TOL_GVT_KMH,
                                       config.CCRS_TOL_GVT_KMH), origem="§8.4.2 (GVT ± 1,0 km/h)"),
    }
    if t0 is None:
        motivos.append("T0 (TTC %.1f s) não alcançado" % config.CCRS_TTC_T0_S)
    for nome, t in tol.items():
        if not t["ok"]:
            motivos.append("%s fora da tolerância entre T0 e o fim da janela (%.3f a %.3f; limites %s)"
                           % (nome, t["min"], t["max"], t["limites"]))
    if fim == "teto" and impacto is None:
        motivos.append("fim pelo teto de passos, sem contato e sem parar")
    if fim == "passou" and impacto is None:
        motivos.append("o ego passou pelo alvo sem contato")

    if motivos:
        veredito = "inválido"
    elif impacto is not None:
        veredito = "reprovado"
    else:
        veredito = "aprovado"
    v_imp = impacto["v_impacto_kmh"] if impacto else None
    return {
        "veredito": veredito,
        "motivos": motivos,
        "fim": fim,
        "t0": {"passo": t0["passo"], "v_kmh": t0["v_kmh"], "gap_m": t0["gap_m"], "ttc_s": t0["ttc_s"]} if t0 else None,
        "fim_janela_passo": fim_janela,
        "tolerancias": tol,
        "impacto": impacto,
        "reducao_kmh": (v_teste_kmh - v_imp) if v_imp is not None else None,
        # "Pronto quando" da Etapa 3: batida em velocidade cheia (sem redução): V_impact em [v, v + 1]
        "impacto_velocidade_cheia": (v_imp is not None and v_teste_kmh + lo <= v_imp <= v_teste_kmh + hi),
    }


def robustez_parada(amostras):
    """O "aprovado" resiste ao artefato do CARLA (freio de 20-26 m/s² abaixo de ~20 km/h)?

    Do 1º passo em ou abaixo de ARTEFATO_FRENAGEM_KMH (depois do último acima) até parar, o
    CARLA percorreu gap(k) - gap_final; um carro real, a DECEL_CARRO_REAL, precisaria de
    v(k)² / (2 a). A diferença é a distância extra; resiste se a parada sobrou mais que ela.
    None se o ego nunca passou do limite ou não chegou a ficar abaixo dele."""
    acima = [i for i, a in enumerate(amostras) if a["v_kmh"] > config.ARTEFATO_FRENAGEM_KMH]
    if not acima or acima[-1] + 1 >= len(amostras):
        return None
    k = acima[-1] + 1
    gap_final = amostras[-1]["gap_m"]
    v = amostras[k]["v_kmh"] / 3.6
    d_carla = amostras[k]["gap_m"] - gap_final
    d_real = v * v / (2 * config.DECEL_CARRO_REAL)
    extra = d_real - d_carla
    return {"gap_final_m": gap_final, "passo_abaixo": amostras[k]["passo"], "v_abaixo_kmh": v * 3.6,
            "distancia_carla_m": d_carla, "distancia_carro_real_m": d_real, "extra_m": extra,
            "decel_carro_real_m_s2": config.DECEL_CARRO_REAL, "limite_kmh": config.ARTEFATO_FRENAGEM_KMH,
            "resiste": gap_final > extra}


# --- cenário no mundo -----------------------------------------------------------------------

class CenarioCCRs:
    """Cria o alvo na mesma faixa, a uma distância medida pelos waypoints, e registra o teste."""

    def __init__(self, world, ego, wp_ego, op, log=print, z_spawn=None):
        self.world, self.ego, self.op = world, ego, op
        self.v_teste = op.velocidade
        self.origem = wp_ego.transform.location
        self.direcao = unitario_horizontal(wp_ego.transform.get_forward_vector())
        frente_ego, _ = frente_e_traseira(ego)
        bp = world.get_blueprint_library().find(config.CCRS_ALVO_BLUEPRINT)
        bp.set_attribute("role_name", "alvo")
        # meia caixa do alvo: a mesma blueprint do ego, ou a do próprio alvo depois de criado
        _, traseira_alvo = frente_e_traseira(ego) if config.CCRS_ALVO_BLUEPRINT == op.blueprint else (0.0, -2.5)
        self.distancia_livre_m = distancia_ate_t0_m(self.v_teste)
        self.distancia_centros_m = self.distancia_livre_m + frente_ego - traseira_alvo
        wp_alvo = wp_ego.next(self.distancia_centros_m)[0]     # pelos waypoints da faixa
        t = wp_alvo.transform
        loc = t.location
        # mesma altura do spawn do ego acima da via (z_spawn: o ponto de spawn; antes do 1º
        # tick, o ego.get_transform() do CARLA ainda devolve a origem); --alvo-lateral só
        # nos testes negativos
        if z_spawn is None:
            z_spawn = ego.get_transform().location.z
        dz = z_spawn - self.origem.z
        fx, fy = unitario_horizontal(t.get_forward_vector())
        lat = op.alvo_lateral          # ISO: + à esquerda = -direita
        destino = _carla_transform(loc.x + fy * lat, loc.y - fx * lat, loc.z + dz, t.rotation)
        self.alvo = world.try_spawn_actor(bp, destino)
        if self.alvo is None:
            raise RuntimeError("não foi possível criar o alvo a %.1f m do ego (ocupado?)" % self.distancia_centros_m)
        self.alvo_pedido = {"x": destino.location.x, "y": destino.location.y, "z": destino.location.z}
        self.amostras = []
        self.fim = None
        self.eixo_x = None
        self.teto = teto_passos(self.v_teste, self.distancia_centros_m, op.passo)
        log("CCRs: %.0f km/h, alvo %s a %.1f m (centros, pelos waypoints; %.1f m livres), "
            "teto %d passos" % (self.v_teste, config.CCRS_ALVO_BLUEPRINT, self.distancia_centros_m,
                                self.distancia_livre_m, self.teto))

    def preparar(self):
        """Depois do 1º tick (atores no mundo): freio de mão no alvo e o eixo dianteiro do ego."""
        if config.CCRS_ALVO_FREIO_DE_MAO:
            self.alvo.apply_control(_carla_controle_freio_de_mao())
        self.eixo_x = eixo_dianteiro_x(self.ego)
        self.frente_ego, _ = frente_e_traseira(self.ego)
        _, self.traseira_alvo = frente_e_traseira(self.alvo)

    def registrar(self, passo, frame):
        te, ta = self.ego.get_transform(), self.alvo.get_transform()
        v = ponte_mod.velocidade_longitudinal_kmh(self.ego.get_velocity(), te.get_forward_vector())
        v_alvo = ponte_mod.velocidade_longitudinal_kmh(self.alvo.get_velocity(), ta.get_forward_vector())
        s_frente, _ = coordenadas(ponto_local(te, self.frente_ego), self.origem, self.direcao)
        s_tras, y_tras = coordenadas(ponto_local(ta, self.traseira_alvo), self.origem, self.direcao)
        _, y_eixo = coordenadas(ponto_local(te, self.eixo_x), self.origem, self.direcao)
        gap = s_tras - s_frente
        a = {"passo": passo, "frame": frame, "v_kmh": v, "v_alvo_kmh": v_alvo,
             "lateral_m": y_eixo - y_tras,
             "guinada_graus_s": ponte_mod.guinada_iso_graus_s(self.ego.get_angular_velocity()),
             "gap_m": gap, "ttc_s": ttc_s(gap, v, v_alvo)}
        self.amostras.append(a)
        return a

    def terminou(self, eventos):
        """§8.4.3: contato; V = 0 (depois de andar); ou o ego passou do alvo; ou o teto."""
        a = self.amostras[-1]
        if any(e[1] == self.alvo.id for e in eventos):
            self.fim = "impacto"
        elif a["passo"] > 10 and a["v_kmh"] < config.CCRS_PARADO_KMH and self._andou():
            self.fim = "parou"
        elif a["gap_m"] < -2.0 * (self.frente_ego - self.traseira_alvo) - 1.0:   # passou inteiro
            self.fim = "passou"
        elif a["passo"] + 1 >= self.teto:
            self.fim = "teto"
        return self.fim is not None

    def _andou(self):
        return any(x["v_kmh"] > 1.0 for x in self.amostras)

    def avaliar(self, eventos, fim_janela=None):
        r = avaliar(self.amostras, eventos, self.alvo.id, self.v_teste, self.fim or "teto", fim_janela)
        r.update({
            "protocolo": dict(config.PROTOCOLO),
            "velocidade_kmh": self.v_teste,
            "velocidade_fonte": "0x110: projeção de get_velocity() no eixo x do ego (km/h)",
            "sobreposicao_pct": 100,
            "setpoint_kmh": self.v_teste + config.CCRS_SETPOINT_ACIMA_KMH,
            "alvo": {"blueprint": config.CCRS_ALVO_BLUEPRINT, "id": self.alvo.id,
                     "distancia_centros_m": self.distancia_centros_m, "distancia_livre_m": self.distancia_livre_m,
                     "lateral_pedido_m": self.op.alvo_lateral, "posicao": self.alvo_pedido,
                     "fisica": True, "freio_de_mao": config.CCRS_ALVO_FREIO_DE_MAO,
                     "posicionamento": "waypoints da faixa (wp_ego.next)"},
            "reta_exigida_m": reta_exigida_m(self.v_teste),
            "teto_passos": self.teto,
            # o "aprovado" contra o artefato do freio abaixo de 20 km/h (só quando parou sem contato)
            "parada": robustez_parada(self.amostras) if r["fim"] == "parou" and r["impacto"] is None else None,
            "serie": {k: [round(a[k], 4) if isinstance(a[k], float) and math.isfinite(a[k]) else a[k]
                          for a in self.amostras]
                      for k in ("passo", "v_kmh", "lateral_m", "guinada_graus_s", "gap_m", "v_alvo_kmh")},
        })
        return r


def _carla_transform(x, y, z, rotacao):
    import carla
    return carla.Transform(carla.Location(x=x, y=y, z=z), rotacao)


def _carla_controle_freio_de_mao():
    import carla
    return carla.VehicleControl(throttle=0.0, brake=1.0, hand_brake=True)
