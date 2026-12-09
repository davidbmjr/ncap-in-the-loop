"""client.apply_batch_sync dos clientes falsos (Etapa 6): o controle do ego vai em lote síncrono.

Repassa cada ApplyVehicleControl (o do stub do carla, em tests/conftest.py) ao veículo falso
com aquele id e registra em `lotes` (tick do mundo, id), no cliente e no mundo. `erro` faz o servidor falso recusar.
"""
from types import SimpleNamespace


class LoteFalso:
    erro = ""

    def apply_batch_sync(self, cmds, do_tick=False):
        assert do_tick is False, "o controle não pode avançar a simulação: só o run.py faz o tick"
        if not hasattr(self, "lotes"):
            self.lotes = []
        respostas = []
        for c in cmds:
            if getattr(c, "tipo", None) != "ApplyVehicleControl":
                respostas.append(SimpleNamespace(error="", actor_id=getattr(c, "actor_id", 0)))
                continue
            alvo = [v for v in self.veiculos() if getattr(v, "id", None) == c.actor_id and hasattr(v, "apply_control")]
            assert len(alvo) == 1, "ApplyVehicleControl para o id %s: %d veículos" % (c.actor_id, len(alvo))
            lote = (getattr(self.mundo, "ticks", getattr(self.mundo, "frame", None)), c.actor_id)
            self.lotes.append(lote)
            self.mundo.lotes = getattr(self.mundo, "lotes", []) + [lote]     # sem acesso ao cliente
            if not self.erro:
                alvo[0].apply_control(c.controle)
            respostas.append(SimpleNamespace(error=self.erro, actor_id=c.actor_id))
        return respostas
