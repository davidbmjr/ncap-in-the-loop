"""Logs para o canplayer (Etapa 5): o que a bancada publicaria num CCRs SEM a ECU.

Uso:  python -m ncap.dut.log_ccrs JSON_DO_RUN -o ARQ.log [--verdade ARQ.json]
      python -m ncap.dut.log_ccrs --sintetico 80 -o ARQ.log [--perder-a 1.0] [--picos]

Formato: o do `candump -l` (`(t) vcan0 110#...`), que o `canplayer -I ARQ.log` reproduz.

Os quadros são refeitos pelo MESMO código do laço (Ponte.codificar e Radar.quadros_objetos:
quantização e saturação dos DBCs), como o replay.textos_do_painel:
  - transmissão j (enviada antes do tick j) leva o estado lido depois do tick j-1:
    0x110 com ccrs.serie.v_kmh[j-1] e contador j mod 15; a lista do radar é o item do
    radar.historico com esse j;
  - 0x121: LongAccel = diferença da velocidade da série entre dois passos (o JSON não traz a
    aceleração), LatAccel = 0;
  - ordem num passo: o radar (0x201/0x700 quando devidos, 0x60A, 0x60B) ANTES do 0x110: é a
    ordem da interface da Etapa 6 (A2), em que o 0x110 fecha o passo. A transmissão 0 não tem
    0x110 (o estado de antes do laço não está no JSON).

A "verdade" (gravada à parte, nunca lida pela ECU): por transmissão j, a distância entre os
para-choques (ccrs.serie.gap_m[j-1]), a velocidade e o TTC real = gap / v (alvo parado).

Sintético (cinemático, sem CARLA): ego a velocidade constante na direção de um alvo parado,
que só entra na lista a <= RADAR_ALCANCE_M (o objeto novo da Etapa 4, a 80 km/h). Opções:
  - perder_a: o alvo sai da lista quando a distância fica <= este valor (Etapa 4: ~1 m);
  - picos: o pico de 16,5 m/s² (Etapa 2) e a saturação da batida (Etapa 4) no 0x121;
  - sem_alvo: nenhum objeto (negativo: a ECU não pode frear).
"""
import argparse
import json
import sys

from ncap import config
from ncap import ponte as ponte_mod
from ncap import radar as radar_mod
from ncap.ponte import agenda

CANAIS = config.BARRAMENTOS["vcan"]
T_INICIO = 1700000000.0       # base arbitrária dos timestamps do log (o canplayer só usa as diferenças)
PICO_ACEL = 16.5              # Etapa 2: |LongAccel| numa troca de marcha, sem batida


class Gerador:
    """Acumula os quadros, na ordem, com o j de cada um."""

    def __init__(self, passo_s, db_veiculo=None, db_radar=None):
        self.passo = passo_s
        self.ponte = ponte_mod.Ponte(None, passo_s, db=db_veiculo)
        self.radar = radar_mod.Radar(None, passo_s, db=db_radar)
        self.quadros = []         # (t, canal, can.Message, j)
        self.listas = {}          # MeasCounter -> j
        self.j_0x110 = []         # o j de cada 0x110, em ordem

    def _por(self, j, canal, msgs):
        t = T_INICIO + j * self.passo
        for m in msgs:
            self.quadros.append((t, canal, m, j))

    def radar_no_passo(self, j, objetos, meas=None):
        """0x201/0x700 (se devidos, 1 s) e a lista de objetos (se objetos não for None)."""
        _, estado = self.radar.devidas(j)
        msgs = self.radar.quadros_estado() if estado else []
        if objetos is not None:
            if meas is not None:
                self.radar.meas = meas
            self.listas[self.radar.meas] = j
            msgs += self.radar.quadros_objetos([dict(o) for o in objetos])
            self.radar.meas = (self.radar.meas + 1) % config.RADAR_MEAS_COUNTER_MODULO
        self._por(j, CANAIS["radar"], msgs)

    def veiculo_no_passo(self, j, v_kmh, long_accel):
        for fid in (ponte_mod.ID_VELOCIDADE, ponte_mod.ID_ACEL):
            self.ponte.contadores[fid] = j % (config.CONTADOR_MAX + 1)
        msgs = self.ponte.codificar({"VehicleSpeed": v_kmh, "LongAccel": long_accel, "LatAccel": 0.0},
                                    {ponte_mod.ID_VELOCIDADE, ponte_mod.ID_ACEL})
        self.j_0x110.append(j)
        self._por(j, CANAIS["veiculo"], msgs)

    def texto(self):
        return "".join("(%.6f) %s %03X#%s\n" % (t, canal, m.arbitration_id, m.data.hex().upper())
                       for t, canal, m, _ in self.quadros)


def do_run(r, db_veiculo=None, db_radar=None):
    """(Gerador, verdade) a partir do JSON de um ncap.run --cenario ccrs com o radar ligado."""
    c = r.get("ccrs") or {}
    serie = c.get("serie") or {}
    historico = (r.get("radar") or {}).get("historico")
    if not serie.get("v_kmh") or historico is None:
        raise ValueError("o JSON precisa de ccrs.serie e radar.historico (CCRs com o radar ligado)")
    passo = r.get("passo_s") or config.PASSO_S
    g = Gerador(passo, db_veiculo, db_radar)
    listas = {h["j"]: h for h in historico}
    v, gap = serie["v_kmh"], serie["gap_m"]
    verdade = []
    for j in range(len(v) + 1):
        h = listas.get(j)
        g.radar_no_passo(j, h["objetos"] if h else None, h["meas"] if h else None)
        if j >= 1:
            a = 0.0 if j < 2 else (v[j - 1] - v[j - 2]) / 3.6 / passo
            g.veiculo_no_passo(j, v[j - 1], a)
            vm = v[j - 1] / 3.6
            verdade.append({"j": j, "gap_m": gap[j - 1], "v_kmh": v[j - 1],
                            "ttc_s": gap[j - 1] / vm if vm > 0 else None})
    info = {"origem": "run", "passo_s": passo, "velocidade_kmh": c.get("velocidade_kmh"),
            "t0_passo": (c.get("t0") or {}).get("passo"), "impacto_passo": (c.get("impacto") or {}).get("passo")}
    return g, {"info": info, "passos": verdade, "listas": g.listas, "j_0x110": g.j_0x110}


def sintetico(v_kmh, d0=None, passo_s=None, perder_a=None, picos=False, sem_alvo=False, passos=None,
              db_veiculo=None, db_radar=None):
    """(Gerador, verdade) de um CCRs cinemático: ego a v constante, alvo parado a d0 m.

    passos: se dado, a velocidade fica constante e o log tem exatamente esse número de 0x110
    (para medir a latência); o alvo fica a d0 o tempo todo (vrel 0).
    """
    passo = passo_s or config.PASSO_S
    g = Gerador(passo, db_veiculo, db_radar)
    v = v_kmh / 3.6
    d0 = d0 if d0 is not None else max(config.RADAR_ALCANCE_M + 30.0, v * 8.0)
    fixo = passos is not None
    verdade = []
    j = 0
    sumiu = sem_alvo              # já saiu uma lista sem o alvo, por estar perto (ou não há alvo)?
    while True:
        d = d0 if fixo else d0 - v * j * passo        # distância depois do tick j-1 (ego já andou j passos)
        # o log segue até o contato E até uma lista sem o alvo (como no CCRs real: a lista vazia
        # do passo 1282 e o contato no 1283); depois do contato, o ego "atravessa" o alvo
        if j >= 1 and not fixo and d <= 0 and sumiu:
            break
        if fixo and j > passos:
            break
        objetos = None
        if g.radar.devidas(j)[0]:
            vivo = not sem_alvo and 0 < d <= config.RADAR_ALCANCE_M and not (perder_a is not None and d <= perder_a)
            if not vivo and d <= max(perder_a or 0.0, 0.0):
                sumiu = True
            objetos = [{"ator": 1, "tipo": "vehicle", "x": d, "y": 0.0, "vx": 0.0 if fixo else -v, "vy": 0.0,
                        "dyn": radar_mod.STATIONARY, "id": 0}] if vivo else []
        g.radar_no_passo(j, objetos)
        if j >= 1:
            a = 0.0
            if picos and j % 300 == 150:
                a = PICO_ACEL if (j // 300) % 2 == 0 else -PICO_ACEL
            if picos and not fixo and d <= v * passo:
                a = -40.0                              # a batida: satura o LongAccel (Etapa 4)
            g.veiculo_no_passo(j, v_kmh, a)
            verdade.append({"j": j, "gap_m": d, "v_kmh": v_kmh, "ttc_s": (d / v) if v > 0 and not fixo else None})
        j += 1
    info = {"origem": "sintetico", "passo_s": passo, "velocidade_kmh": v_kmh, "d0_m": d0, "perder_a_m": perder_a,
            "picos": picos, "sem_alvo": sem_alvo, "passos_fixos": passos}
    return g, {"info": info, "passos": verdade, "listas": g.listas, "j_0x110": g.j_0x110}


def gravar(g, verdade, arq_log, arq_verdade=None):
    with open(arq_log, "w", encoding="utf-8") as f:
        f.write(g.texto())
    if arq_verdade:
        v = dict(verdade)
        v["listas"] = {str(k): j for k, j in verdade["listas"].items()}
        with open(arq_verdade, "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False)


def argumentos(argv=None):
    p = argparse.ArgumentParser(prog="python -m ncap.dut.log_ccrs", description=__doc__.split("\n")[0])
    p.add_argument("json_run", nargs="?", help="JSON de um ncap.run --cenario ccrs (com o radar)")
    p.add_argument("--sintetico", type=float, metavar="KMH", help="CCRs cinemático a esta velocidade")
    p.add_argument("--d0", type=float, help="distância inicial no sintético (m)")
    p.add_argument("--perder-a", type=float, help="o alvo sai da lista a esta distância (m)")
    p.add_argument("--picos", action="store_true", help="picos e saturação no 0x121")
    p.add_argument("--sem-alvo", action="store_true", help="nenhum objeto (negativo)")
    p.add_argument("--passos", type=int, help="sintético com v constante e este número de 0x110 (latência)")
    p.add_argument("-o", "--saida", required=True, help="log no formato do candump -l")
    p.add_argument("--verdade", help="JSON com a verdade por transmissão (TTC real) e o j de cada lista")
    op = p.parse_args(argv)
    if (op.json_run is None) == (op.sintetico is None):
        p.error("dê o JSON de um run OU --sintetico KMH")
    return op


def main(argv=None):
    op = argumentos(argv)
    if not radar_mod.dbc_existe():
        print("ERRO: %s" % radar_mod.mensagem_dbc_ausente(), file=sys.stderr)
        return 10
    if op.json_run:
        with open(op.json_run, encoding="utf-8") as f:
            g, verdade = do_run(json.load(f))
    else:
        g, verdade = sintetico(op.sintetico, d0=op.d0, perder_a=op.perder_a, picos=op.picos,
                               sem_alvo=op.sem_alvo, passos=op.passos)
    gravar(g, verdade, op.saida, op.verdade)
    print("%s: %d quadros, %d quadros 0x110, %d listas do radar" % (
        op.saida, len(g.quadros), len(g.j_0x110), len(g.listas)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
