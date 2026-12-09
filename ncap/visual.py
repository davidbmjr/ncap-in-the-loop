"""--visual do ncap.run: câmera seguindo o ego e texto no mundo (feat/gravacao-replay).

Só para OLHAR: nada daqui muda a simulação (o teste do visual.sh compara V_impact e passo
com e sem --visual). O que aparece na tela vem do PRÓPRIO CAN, o que a ECU vai ver:
  - velocidade do ego: 0x110 (VehicleSpeed) no barramento do veículo (vcan0);
  - DistLong e VrelLong do objeto mais perto: 0x60A/0x60B no barramento do radar (vcan2);
  - TTC = DistLong / -VrelLong (só com o objeto se aproximando);
  - só com a ECU no laço (--ecu software|externa, Etapa 6): o que ela pede no 0x0A0
    (AEB_Stage, AEB_DecelRequest e AEB_BrakeRequest). Sem a ECU, o texto é o de antes.

O Painel abre sockets próprios nos dois barramentos: o SocketCAN entrega os quadros que a
ponte e o radar enviam (por outros sockets) a todos os sockets da interface. Um quadro sai
antes do tick seguinte ao da leitura (ordem do laço do run.py): o painel vê o mesmo atraso
de 1 passo que a ECU vai ver.

O texto é desenhado com world.debug.draw_string: aparece na janela do servidor (não em
câmeras/sensores). Num servidor sem janela, não há nada para ver (o run.py avisa).
"""
import math

import cantools

from ncap import config
from ncap import radar as radar_mod

ID_VELOCIDADE = 0x110
ID_PEDIDO_AEB = 0x0A0
FILTRO_VEICULO = [{"can_id": ID_VELOCIDADE, "can_mask": 0x7FF}]
FILTRO_ECU = [{"can_id": ID_PEDIDO_AEB, "can_mask": 0x7FF}]
FILTRO_RADAR = [{"can_id": radar_mod.ID_STATUS, "can_mask": 0x7FF},
                {"can_id": radar_mod.ID_GERAL, "can_mask": 0x7FF}]


def ttc_s(dist_long_m, vrel_long_m_s, vrel_min=None):
    """TTC em s, ou None se o objeto não estiver se aproximando (VrelLong >= -vrel_min)."""
    vrel_min = config.VISUAL_VREL_MIN_M_S if vrel_min is None else vrel_min
    if dist_long_m is None or vrel_long_m_s is None or vrel_long_m_s >= -vrel_min:
        return None
    return dist_long_m / -vrel_long_m_s


def _num(v, fmt):
    return "—" if v is None else (fmt % v).replace(".", ",")


class Painel:
    """O que a ECU vai ver, decodificado do CAN a cada passo."""

    def __init__(self, bus_veiculo, bus_radar, db_veiculo=None, db_radar=None, ecu=False, db_dut=None):
        self.ecu = ecu
        self.buses = []
        filtro_veiculo = FILTRO_VEICULO + FILTRO_ECU if ecu else FILTRO_VEICULO
        for bus, filtro in ((bus_veiculo, filtro_veiculo), (bus_radar, FILTRO_RADAR)):
            if bus is None:
                continue
            if hasattr(bus, "set_filters"):
                bus.set_filters(filtro)     # só o que o painel decodifica (o resto fica no kernel)
            self.buses.append(bus)
        self.db_veiculo = db_veiculo or cantools.database.load_file(config.DBC_VEICULO, strict=True)
        # sem o barramento do radar (--sem-radar), o radar.dbc nem é carregado (fica fora do git)
        self.db_radar = db_radar or (radar_mod.carregar_dbc() if bus_radar is not None else None)
        self.v_kmh = None
        self.objetos = []            # [(DistLong, DistLat, VrelLong)] da última lista completa
        self._lista, self._esperados = None, 0
        self.quadros = {ID_VELOCIDADE: 0, radar_mod.ID_STATUS: 0, radar_mod.ID_GERAL: 0}
        self.listas = 0
        self.pedido = None           # (AEB_Stage, AEB_DecelRequest, AEB_BrakeRequest) do último 0x0A0
        self.db_dut = None
        if ecu:
            self.db_dut = db_dut or cantools.database.load_file(config.DBC_DUT, strict=True)
            self.quadros[ID_PEDIDO_AEB] = 0

    def processar(self, msg):
        fid = msg.arbitration_id
        if fid == ID_VELOCIDADE:
            self.v_kmh = self.db_veiculo.decode_message(fid, bytes(msg.data))["VehicleSpeed"]
        elif fid == radar_mod.ID_STATUS:
            self._esperados = self.db_radar.decode_message(fid, bytes(msg.data))["Obj_NofObjects"]
            self._lista = []
            if self._esperados == 0:
                self._fechar()
        elif fid == radar_mod.ID_GERAL and self._lista is not None:
            d = self.db_radar.decode_message(fid, bytes(msg.data))
            self._lista.append((d["Obj_DistLong"], d["Obj_DistLat"], d["Obj_VrelLong"]))
            if len(self._lista) >= self._esperados:
                self._fechar()
        elif fid == ID_PEDIDO_AEB and self.ecu:
            d = self.db_dut.decode_message(fid, bytes(msg.data), decode_choices=False)
            self.pedido = (int(d["AEB_Stage"]), d["AEB_DecelRequest"], bool(d["AEB_BrakeRequest"]))
        else:
            return
        self.quadros[fid] += 1

    def _fechar(self):
        self.objetos, self._lista = self._lista, None
        self.listas += 1

    def drenar(self):
        """Lê tudo o que chegou, sem esperar (recv com timeout 0)."""
        for bus in self.buses:
            while True:
                msg = bus.recv(0.0)
                if msg is None:
                    break
                self.processar(msg)

    def mais_perto(self):
        """(DistLong, DistLat, VrelLong) do objeto mais perto (menor DistLong), ou None. Sem
        corte em 0: no contato, a DistLong da face mais perto fica um pouco negativa."""
        return min(self.objetos, key=lambda o: o[0]) if self.objetos else None

    def leitura(self):
        o = self.mais_perto()
        dist, vrel = (o[0], o[2]) if o else (None, None)
        l = {"v_kmh": self.v_kmh, "dist_long_m": dist, "vrel_long_m_s": vrel, "ttc_s": ttc_s(dist, vrel)}
        if self.ecu:
            l["aeb"] = None if self.pedido is None else dict(zip(("estagio", "decel_m_s2", "freio"), self.pedido))
        return l

    def texto(self):
        l = self.leitura()
        t = "ego %s km/h | DistLong %s m | TTC %s s" % (
            _num(l["v_kmh"], "%.1f"), _num(l["dist_long_m"], "%.1f"), _num(l["ttc_s"], "%.2f"))
        if self.ecu:
            t += " | " + texto_aeb(self.pedido)
        return t


def texto_aeb(pedido):
    """O 0x0A0 no painel: "AEB —" antes do 1º; "AEB estágio 3, 4,0 m/s2, FREIO" com o pedido."""
    if pedido is None:
        return "AEB —"
    estagio, decel, freio = pedido
    return "AEB estágio %d, %s m/s2%s" % (estagio, _num(decel, "%.1f"), ", FREIO" if freio else "")


def camera_atras(x, y, z, yaw_graus, atras=None, acima=None, pitch=None):
    """(x, y, z, pitch, yaw) da câmera atrás do ego, no rumo dele (eixos do CARLA)."""
    a, h, p = config.VISUAL_CAMERA
    atras = a if atras is None else atras
    acima = h if acima is None else acima
    pitch = p if pitch is None else pitch
    r = math.radians(yaw_graus)
    return (x - atras * math.cos(r), y - atras * math.sin(r), z + acima, pitch, yaw_graus)


class Visual:
    """Câmera e texto a cada passo; o veredito no fim. Fora do tempo medido do laço."""

    def __init__(self, world, ego, painel, carla_mod, log=print, texto_passos=None):
        self.world, self.ego, self.painel, self.carla, self.log = world, ego, painel, carla_mod, log
        self.espectador = world.get_spectator()
        self.texto_passos = texto_passos or config.VISUAL_TEXTO_PASSOS
        self.passo_s = world.get_settings().fixed_delta_seconds or config.PASSO_S
        self.desenhos = 0

    def seguir(self):
        t = self.ego.get_transform()
        x, y, z, pitch, yaw = camera_atras(t.location.x, t.location.y, t.location.z, t.rotation.yaw)
        c = self.carla
        self.espectador.set_transform(c.Transform(c.Location(x=x, y=y, z=z), c.Rotation(pitch=pitch, yaw=yaw)))

    def _escrever(self, texto, vida_s, cor=(255, 255, 0)):
        loc = self.ego.get_transform().location
        c = self.carla
        self.world.debug.draw_string(c.Location(x=loc.x, y=loc.y, z=loc.z + config.VISUAL_TEXTO_ALTURA_M),
                                     texto, draw_shadow=True, color=c.Color(*cor), life_time=vida_s)
        self.desenhos += 1

    def passo(self, i):
        self.painel.drenar()
        self.seguir()
        if i % self.texto_passos == 0:
            self._escrever(self.painel.texto(), 1.5 * self.texto_passos * self.passo_s)

    def fim(self, veredito, segurar_s=None):
        """Desenha o veredito e dá ticks extras (o relatório já está calculado)."""
        segurar_s = config.VISUAL_SEGURAR_S if segurar_s is None else segurar_s
        n = int(round(segurar_s / self.passo_s))
        cor = (0, 255, 0) if veredito.startswith("aprovado") else (255, 64, 64)
        self._escrever("%s | %s" % (veredito.upper(), self.painel.texto()), segurar_s + 1.0, cor)
        for _ in range(n):
            self.world.tick()
            self.seguir()
        return n


def resumo(visual):
    if visual is None:
        return None
    p = visual.painel
    return {"quadros_lidos": {hex(k): v for k, v in p.quadros.items()}, "listas_radar": p.listas,
            "desenhos": visual.desenhos, "ultima_leitura": p.leitura()}
