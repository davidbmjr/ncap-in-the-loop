"""Emulador do radar ARS408 no barramento do radar (vcan2), Etapa 4.

Referência: "Standard Radar Interface - Technical Documentation", Continental, V1.12
(ARS408 SW 04.30.02), em docs_locais/ (fora do git). Layout no ncap/dbc/radar.dbc (fora
do git: subconjunto transcrito, só o SensorID 0). Ciclos e escolhas no ncap/config.py.

O ncap/run.py (o único que avança a simulação) chama, a cada passo, como na ponte:
  1. ``enviar()``: os quadros pendentes (o estado lido depois do tick anterior);
  2. ``world.tick()``;
  3. ``atualizar()``: SÓ nos passos em que o radar publica, lê os atores e codifica.

Agenda (a da ponte, ncap/ponte.agenda): a mensagem de ciclo C sai na transmissão j em que
floor(j·passo/C) muda. Lista de objetos a cada RADAR_CICLO_OBJETOS_MS (72 ms, PROPOSTA, dentro
dos 70-80 ms da Fig. 25): com passo de 10 ms, intervalos de 70 e 80 ms. Estado (0x201) e
versão (0x700) a cada 1000 ms (§7, Fig. 8). Ordem num passo: 0x201, 0x700, 0x60A, 0x60B...
(§10: o 0x60A primeiro, depois todos os 0x60B; o 0x60C/0x60D não são publicados, e o 0x201
diz isso: SendQualityCfg = SendExtInfoCfg = 0, o padrão da Tab. 11).

Medidas (§5, Fig. 1; posições e velocidades REAIS dos atores = ground truth):
  - origem: o centro do para-choque dianteiro do ego, no plano (PROPOSTA, config.RADAR_POSICAO);
  - eixos: x para a frente; y positivo à ESQUERDA (Fig. 1). O CARLA tem y para a direita:
    y = -(d · direita do ego);
  - ponto do objeto: o centro da face da caixa (traseira ou dianteira) mais perto do radar
    (PROPOSTA; num alvo à frente, de costas, é o centro da traseira);
  - VrelLong/VrelLat: (v_objeto - v_ego) nos eixos do ego (sem o termo da guinada: limite
    conhecido). DynProp pela velocidade do objeto sobre o solo, nos eixos do ego;
  - MotionRxState = 0x0 (input ok): o emulador usa a posição real dos atores, o que equivale a
    um radar recebendo o 0x300/0x301 corretamente (§5). A falha é da Etapa 9.
"""
import math
import os
import time

import can
import cantools

from ncap import config, estatisticas
from ncap.ponte import agenda, saturar

ID_ESTADO, ID_STATUS, ID_GERAL, ID_QUALIDADE, ID_ESTENDIDA, ID_VERSAO = (
    0x201, 0x60A, 0x60B, 0x60C, 0x60D, 0x700)
# Obj_DynProp (§10.2, Tab. 41)
MOVING, STATIONARY, ONCOMING, CROSSING_LEFT, CROSSING_RIGHT, UNKNOWN, STOPPED = range(7)
MAX_OBJ_ID = 255              # Obj_ID: 8 bits (Tab. 41)


class RadarDbcAusente(RuntimeError):
    """O ncap/dbc/radar.dbc não está na máquina (ele fica fora do git)."""


def mensagem_dbc_ausente(caminho=None):
    return ("DBC do radar não encontrado: coloque o arquivo em %s (ele fica FORA do git até decidir "
            "a licença; copie à mão de uma máquina que o tenha) ou rode com --sem-radar"
            % (caminho or config.DBC_RADAR))


def dbc_existe(caminho=None):
    return os.path.exists(caminho or config.DBC_RADAR)


def carregar_dbc(caminho=None):
    caminho = caminho or config.DBC_RADAR
    if not dbc_existe(caminho):
        raise RadarDbcAusente(mensagem_dbc_ausente(caminho))
    return cantools.database.load_file(caminho, strict=True)


# --- geometria (pura) ----------------------------------------------------------------------

def unitario_horizontal(v):
    n = math.hypot(v.x, v.y)
    return (v.x / n, v.y / n)


def no_referencial(p, origem, frente, direita):
    """(x, y) de um ponto (x, y do mundo) no referencial do radar: x para a frente; y ISO,
    positivo à ESQUERDA (§5, Fig. 1). frente e direita: unitários horizontais do ego."""
    dx, dy = p[0] - origem[0], p[1] - origem[1]
    return dx * frente[0] + dy * frente[1], -(dx * direita[0] + dy * direita[1])


def ponto_local(loc, frente, direita, x_local, y_local=0.0):
    """Ponto do mundo a (x_local, y_local) da origem do ator (y_local para a direita, CARLA)."""
    return (loc.x + frente[0] * x_local + direita[0] * y_local,
            loc.y + frente[1] * x_local + direita[1] * y_local)


def ponto_referencia(transform, caixa, radar):
    """O centro da face (traseira ou dianteira) da caixa do objeto mais perto do radar."""
    f = unitario_horizontal(transform.get_forward_vector())
    r = unitario_horizontal(transform.get_right_vector())
    faces = [ponto_local(transform.location, f, r, caixa.location.x + s * caixa.extent.x, caixa.location.y)
             for s in (-1.0, 1.0)]
    return min(faces, key=lambda p: math.hypot(p[0] - radar[0], p[1] - radar[1]))


def no_campo(x, y, alcance=None, azimute_graus=None):
    """Dentro do alcance (Tab. 11) e da abertura (PROPOSTA), e à frente do radar."""
    alcance = config.RADAR_ALCANCE_M if alcance is None else alcance
    azimute = config.RADAR_AZIMUTE_GRAUS if azimute_graus is None else azimute_graus
    return x > 0.0 and math.hypot(x, y) <= alcance and abs(math.degrees(math.atan2(y, x))) <= azimute


def dyn_prop(v_long, v_lat, ja_andou, parado=None):
    """Obj_DynProp (Tab. 41) pela velocidade do objeto sobre o solo, nos eixos do ego (m/s).

    Parado (PROPOSTA, config.RADAR_PARADO_M_S): 0x1 stationary se nunca andou; 0x6 stopped se
    já andou. Andando: 0x0 moving (no sentido do ego), 0x2 oncoming (contra), 0x3/0x4 crossing
    left/right (lateral dominante, para a esquerda / para a direita).
    """
    parado = config.RADAR_PARADO_M_S if parado is None else parado
    if math.hypot(v_long, v_lat) < parado:
        return STOPPED if ja_andou else STATIONARY
    if abs(v_long) >= abs(v_lat):
        return MOVING if v_long > 0 else ONCOMING
    return CROSSING_LEFT if v_lat > 0 else CROSSING_RIGHT


class IdsDeObjeto:
    """Obj_ID estável entre ciclos (Tab. 42): o menor ID livre para cada ator novo; um ator que
    sai da lista libera o seu ID (PROPOSTA)."""

    def __init__(self):
        self.por_ator = {}

    def atribuir(self, atores):
        atores = list(atores)
        vistos = set(atores)
        for a in [a for a in self.por_ator if a not in vistos]:
            del self.por_ator[a]
        usados = set(self.por_ator.values())
        livre = 0
        for a in atores:
            if a in self.por_ator:
                continue
            while livre in usados:
                livre += 1
            if livre > MAX_OBJ_ID:
                raise RuntimeError("mais de %d objetos com ID" % (MAX_OBJ_ID + 1))
            self.por_ator[a] = livre
            usados.add(livre)
        return {a: self.por_ator[a] for a in atores}


# --- o radar --------------------------------------------------------------------------------

class Radar:
    def __init__(self, bus, passo_s, db=None, relogio=time.perf_counter):
        self.bus = bus
        self.passo = passo_s
        self.db = db or carregar_dbc()
        self._relogio = relogio
        self.msg = {fid: self.db.get_message_by_frame_id(fid) for fid in (ID_ESTADO, ID_VERSAO, ID_STATUS, ID_GERAL)}
        self.ciclo_objetos = config.RADAR_CICLO_OBJETOS_MS
        self.ciclo_estado = config.RADAR_CICLO_ESTADO_MS
        self.j = 0                    # índice da próxima transmissão (igual ao da ponte)
        self.meas = 0                 # Obj_MeasCounter do próximo ciclo
        self.pendentes = []
        self.enviados = {fid: 0 for fid in self.msg}
        self.saturacoes = {}
        self.erros_envio = 0
        self.ultimo_erro = None
        self.historico = []           # um item por ciclo: MeasCounter, transmissão j e a verdade
        self.ids = IdsDeObjeto()
        self.andou = set()
        self.recargas = 0
        self.objetos_max = 0
        self.tempos = {"leitura": [], "codificacao": [], "envio": []}   # leitura/codificação: (j, s)
        self.getters = {}
        self.world = self.ego = None
        self.candidatos = []

    # -- preparação (depois do 1º tick: atores no mundo) --
    def preparar(self, world, ego):
        self.world, self.ego = world, ego
        bb = ego.bounding_box
        self.radar_x = bb.location.x + bb.extent.x     # para-choque dianteiro (PROPOSTA)
        self.radar_y = bb.location.y
        self._recarregar()

    def _recarregar(self):
        """Os candidatos (vehicle.*/walker.*, menos o ego) e as caixas; RPC, só quando muda."""
        atores = self._get("get_actors", self.world.get_actors)
        self.candidatos = [(a, a.bounding_box, "walker" if a.type_id.startswith("walker.") else "vehicle")
                           for a in atores
                           if a.id != self.ego.id and a.type_id.startswith(("vehicle.", "walker."))]
        self.n_snapshot = self._n_snapshot()
        self.recargas += 1

    def _n_snapshot(self):
        return len(self._get("get_snapshot", self.world.get_snapshot))

    def _get(self, nome, f):
        t0 = self._relogio()
        v = f()
        self.getters.setdefault(nome, []).append(self._relogio() - t0)
        return v

    def devidas(self, j):
        """(lista de objetos?, estado?) na transmissão j."""
        return agenda(j, self.passo, self.ciclo_objetos), agenda(j, self.passo, self.ciclo_estado)

    # -- leitura e codificação --
    def ler_objetos(self):
        """Objetos no campo, do mais perto ao mais longe, no máximo RADAR_MAX_OBJETOS (Tab. 40)."""
        if self._n_snapshot() != self.n_snapshot:
            self._recarregar()
        te = self._get("get_transform", self.ego.get_transform)
        ve = self._get("get_velocity", self.ego.get_velocity)
        f, r = unitario_horizontal(te.get_forward_vector()), unitario_horizontal(te.get_right_vector())
        origem = ponto_local(te.location, f, r, self.radar_x, self.radar_y)
        objetos = []
        for ator, caixa, tipo in self.candidatos:
            ta = self._get("get_transform", ator.get_transform)
            va = self._get("get_velocity", ator.get_velocity)
            x, y = no_referencial(ponto_referencia(ta, caixa, origem), origem, f, r)
            if not no_campo(x, y):
                continue
            dv = (va.x - ve.x, va.y - ve.y)
            v_long, v_lat = no_referencial(dv, (0.0, 0.0), f, r)          # relativa (Tab. 42)
            a_long, a_lat = no_referencial((va.x, va.y), (0.0, 0.0), f, r)  # do objeto, sobre o solo
            if math.hypot(a_long, a_lat) >= config.RADAR_PARADO_M_S:
                self.andou.add(ator.id)
            objetos.append({"ator": ator.id, "tipo": tipo, "x": x, "y": y, "vx": v_long, "vy": v_lat,
                            "dyn": dyn_prop(a_long, a_lat, ator.id in self.andou)})
        objetos.sort(key=lambda o: math.hypot(o["x"], o["y"]))   # SortIndex 0x1 (PROPOSTA)
        objetos = objetos[:config.RADAR_MAX_OBJETOS]
        ids = self.ids.atribuir(o["ator"] for o in objetos)
        for o in objetos:
            o["id"] = ids[o["ator"]]
        return objetos

    def _quadro(self, fid, valores):
        m = self.msg[fid]
        for s in m.signals:
            v, saturou = saturar(valores[s.name], s.minimum, s.maximum)
            if saturou:
                self.saturacoes[s.name] = self.saturacoes.get(s.name, 0) + 1
            valores[s.name] = v
        return can.Message(arbitration_id=fid, data=m.encode(valores), is_extended_id=False)

    def quadros_estado(self):
        """0x201 (§7.1, Tab. 11) e 0x700 (§7.7, Tab. 24)."""
        estado = {
            "RadarState_NVMReadStatus": 1, "RadarState_NVMwriteStatus": 0,
            "RadarState_MaxDistanceCfg": config.RADAR_ALCANCE_M,
            # erros zerados: a injeção é da Etapa 9
            "RadarState_Persistent_Error": 0, "RadarState_Interference": 0,
            "RadarState_Temperature_Error": 0, "RadarState_Temporary_Error": 0, "RadarState_Voltage_Error": 0,
            "RadarState_SensorID": 0, "RadarState_SortIndex": config.RADAR_SORT_INDEX,
            "RadarState_RadarPowerCfg": 0, "RadarState_CtrlRelayCfg": 0,
            "RadarState_OutputTypeCfg": 1,          # 0x1: send objects
            "RadarState_SendQualityCfg": 0, "RadarState_SendExtInfoCfg": 0,   # 0x60C/0x60D não publicados
            "RadarState_MotionRxState": 0,          # input ok: posição real dos atores
            "RadarState_RCS_Threshold": 0,
        }
        maior, menor, patch = config.RADAR_VERSAO
        versao = {"Version_MajorRelease": maior, "Version_MinorRelease": menor, "Version_PatchLevel": patch,
                  "Version_ExtendedRange": config.RADAR_VERSAO_EXTENDED_RANGE,
                  "Version_CountryCode": config.RADAR_VERSAO_COUNTRY_CODE}
        return [self._quadro(ID_ESTADO, estado), self._quadro(ID_VERSAO, versao)]

    def quadros_objetos(self, objetos):
        """0x60A (cabeçalho) e um 0x60B por objeto, nessa ordem (§10, Fig. 25)."""
        quadros = [self._quadro(ID_STATUS, {"Obj_NofObjects": len(objetos), "Obj_MeasCounter": self.meas,
                                            "Obj_InterfaceVersion": config.RADAR_INTERFACE_VERSION})]
        for o in objetos:
            quadros.append(self._quadro(ID_GERAL, {
                "Obj_ID": o["id"], "Obj_DistLong": o["x"], "Obj_DistLat": o["y"],
                "Obj_VrelLong": o["vx"], "Obj_VrelLat": o["vy"], "Obj_DynProp": o["dyn"],
                "Obj_RCS": config.RADAR_RCS_DBM2[o["tipo"]]}))
        return quadros

    # -- o laço --
    def atualizar(self):
        """Prepara os quadros da transmissão j; só lê os atores se a lista de objetos é devida."""
        objetos_devidos, estado_devido = self.devidas(self.j)
        if not (objetos_devidos or estado_devido):
            self.pendentes = []
            return None
        t0 = self._relogio()
        objetos = self.ler_objetos() if objetos_devidos else None
        t1 = self._relogio()
        quadros = self.quadros_estado() if estado_devido else []
        if objetos is not None:
            quadros += self.quadros_objetos(objetos)
            self.historico.append({"meas": self.meas, "j": self.j, "objetos": objetos})
            self.objetos_max = max(self.objetos_max, len(objetos))
            self.meas = (self.meas + 1) % config.RADAR_MEAS_COUNTER_MODULO
        t2 = self._relogio()
        self.pendentes = quadros
        if objetos is not None:
            self.tempos["leitura"].append((self.j, t1 - t0))
        self.tempos["codificacao"].append((self.j, t2 - t1))
        return objetos

    def enviar(self):
        """Envia os pendentes, na ordem; um envio que falha é contado e não derruba o laço."""
        t0 = self._relogio()
        for msg in self.pendentes:
            try:
                self.bus.send(msg)
                self.enviados[msg.arbitration_id] += 1
            except (can.CanError, OSError) as erro:
                self.erros_envio += 1
                self.ultimo_erro = "%s: %s" % (hex(msg.arbitration_id), erro)
        enviou = bool(self.pendentes)
        self.pendentes = []
        if enviou:
            self.tempos["envio"].append((self.j, self._relogio() - t0))
        self.j += 1

    def resumo(self, aquecimento=0):
        def estat(amostras):
            v = [t for j, t in amostras if j >= aquecimento]
            return estatisticas.resumo(v) if v else None
        return {
            "dbc": config.DBC_RADAR,
            "transmissoes": self.j,
            "ciclos_objetos": len(self.historico),
            "ciclos_ms": {"objetos": self.ciclo_objetos, "estado": self.ciclo_estado},
            "quadros": {"0x%03X" % fid: n for fid, n in sorted(self.enviados.items())},
            "objetos_max": self.objetos_max,
            "saturacoes": dict(self.saturacoes),
            "erros_envio": self.erros_envio,
            "ultimo_erro": self.ultimo_erro,
            "recargas_de_atores": self.recargas,
            "posicao": config.RADAR_POSICAO,
            "radar_x_local_m": getattr(self, "radar_x", None),
            "leitura": estat(self.tempos["leitura"]),
            "codificacao": estat(self.tempos["codificacao"]),
            "envio": estat(self.tempos["envio"]),
            "getters": {n: estatisticas.resumo(ts) for n, ts in sorted(self.getters.items())},
            "historico": [{"meas": h["meas"], "j": h["j"],
                           "objetos": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in o.items()}
                                       for o in h["objetos"]]} for h in self.historico],
        }
