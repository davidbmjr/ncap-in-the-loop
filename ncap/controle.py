"""Controle do ego aplicado em lote síncrono (Etapa 6, achado da rodada completa de 2026-12-09).

O ego.apply_control() do CARLA é um RPC assíncrono. Com a ECU no laço, a malha o enviava
microssegundos antes do world.tick(), e às vezes o servidor processava o tick antes: o
controle entrava um tick depois. No experimento, 7 séries distintas em 10 CCRs iguais; o gap
final variou de 9,196 a 9,386 m.
Com client.apply_batch_sync([ApplyVehicleControl], False), o servidor confirma o controle antes
de o run.py mandar o tick. Resultado: 10 de 10 idênticas, com e sem a ECU. Sem a ECU, a série é
a mesma de antes, bit a bit (50,4897519399514 km/h no passo 1283).
Custo: ~0,2 ms por mudança de controle (uma ida e volta ao servidor).

ControleSincrono é um proxy do ego: apply_control vai pelo lote, e o resto (get_velocity,
get_transform, id...) vai ao ego. Uma resposta com erro, ou sem resposta, levanta FalhaControle
(código 16 no run.py): um teste com o controle perdido não vale.
"""
import carla


class FalhaControle(RuntimeError):
    pass


class ControleSincrono:
    def __init__(self, client, ego):
        self._client, self._ego = client, ego
        self.aplicados = 0

    def __getattr__(self, nome):
        return getattr(self._ego, nome)

    def apply_control(self, controle):
        respostas = self._client.apply_batch_sync([carla.command.ApplyVehicleControl(self._ego.id, controle)], False)
        self.aplicados += 1
        erros = [r.error for r in respostas or [] if r.error]
        if len(respostas or []) != 1 or erros:
            raise FalhaControle("o servidor não aplicou o controle do ego (id %s) pelo apply_batch_sync: %s" % (
                self._ego.id, "; ".join(erros) if erros else "%d respostas" % len(respostas or [])))

    def resumo(self):
        return {"modo": "client.apply_batch_sync (síncrono, antes do tick)", "aplicados": self.aplicados}
