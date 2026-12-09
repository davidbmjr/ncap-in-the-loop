"""A ECU no laço do run.py (Etapa 6): espera o 0x0A0, arbitra com o piloto e aplica, antes do tick.

Ordem de cada passo i, com a ECU (passo travado, D2):
  radar.enviar -> ponte.enviar (0x110 com o contador c_i) -> malha.antes_do_tick(i, c_i)
  [espera o 0x0A0 com eco c_i; arbitra; apply_control se mudou] -> tick i -> malha.tick_feito()
O pedido que ecoa a transmissão i vale no tick i: 0 passo de atraso ("Pronto quando": no máximo 1).

O piloto (o "motorista") calcula depois de cada tick, como sem a ECU, mas quem aplica é a malha
(malha.piloto guarda a saída dele). O registro por passo (série) vai para o JSON:
  pedido (eco, freio, estágio, decel), freio da ECU no pedal, e o controle EM VIGOR em cada tick
  (anotado por tick_feito, depois do tick: o mutante que aplica depois do tick aparece como 1
  passo de atraso).
"""
from ncap import arbitragem


class Malha:
    def __init__(self, ego, espera, tabela, fabrica_controle, piloto=(0.0, 0.0), aplicado=(0.0, 0.0)):
        self.ego, self.espera, self.tabela = ego, espera, arbitragem.validar_tabela(tabela)
        self.fabrica_controle = fabrica_controle      # carla.VehicleControl (ou um falso)
        self.piloto = piloto          # (acelerador, freio) do PI, atualizado depois de cada tick
        self.aplicado = aplicado      # o último controle enviado ao ego (o padrão do CARLA: nada)
        self.serie = {k: [] for k in ("eco", "freio_pedido", "estagio", "decel", "freio_ecu",
                                      "acelerador", "freio")}
        self.primeiro_pedido = None   # passo do 1º 0x0A0 com AEB_BrakeRequest = 1
        self.freio_ecu_no_pedido = None
        self.em_vigor = []            # (acelerador, freio) em vigor em cada tick

    def antes_do_tick(self, passo, contador):
        pedido = self.espera.esperar(passo, contador)        # EcuSemResposta no timeout
        c = arbitragem.arbitrar(self.piloto, pedido, self.tabela)
        controle = (c.acelerador, c.freio)
        if controle != self.aplicado:
            self.ego.apply_control(self.fabrica_controle(throttle=c.acelerador, steer=0.0, brake=c.freio))
            self.aplicado = controle
        s = self.serie
        s["eco"].append(pedido.eco)
        s["freio_pedido"].append(int(pedido.freio))
        s["estagio"].append(pedido.estagio)
        s["decel"].append(round(pedido.decel, 3))
        s["freio_ecu"].append(round(c.freio_ecu, 4))
        if pedido.freio and self.primeiro_pedido is None:
            self.primeiro_pedido, self.freio_ecu_no_pedido = passo, c.freio_ecu
        return pedido

    def tick_feito(self):
        self.em_vigor.append(self.aplicado)
        self.serie["acelerador"].append(round(self.aplicado[0], 4))
        self.serie["freio"].append(round(self.aplicado[1], 4))

    def atraso_do_freio(self):
        """Passos entre o 1º pedido de freio e o 1º tick com o freio da ECU em vigor (None sem pedido)."""
        if self.primeiro_pedido is None:
            return None
        alvo = self.freio_ecu_no_pedido - 1e-9
        for k in range(self.primeiro_pedido, len(self.em_vigor)):
            if self.em_vigor[k][1] >= alvo and self.em_vigor[k][0] == 0.0:
                return k - self.primeiro_pedido
        return None             # o freio nunca entrou em vigor (o teste acabou antes)

    def resumo(self, aquecimento=0):
        r = self.espera.resumo(aquecimento)
        r.update({
            "tabela_freio": [list(p) for p in self.tabela],
            "freio": {"primeiro_pedido_passo": self.primeiro_pedido,
                      "freio_ecu_no_pedido": self.freio_ecu_no_pedido,
                      "atraso_passos": self.atraso_do_freio()},
            "serie": self.serie,
        })
        return r
