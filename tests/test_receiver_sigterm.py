"""O receiver AVTP trata o SIGTERM e sempre fecha o ffplay.

Antes, só o SIGINT tinha handler: o SIGTERM do 2_down_environment.sh matava o
receiver sem rodar o close(), e a janela "AVTP Live Stream (FFplay)" ficava
órfã a cada subida e descida.

Roda sem rede, sem root e sem ffplay: signal.signal grava os handlers em vez de
instalá-los, o socket é falso (o recvfrom "recebe" o SIGTERM) e o ReceiverState
é falso (conta as chamadas de close()). RECEIVER_PATH aponta para outra versão
do receiver.py (usado pelo validacao/etapa-0.sh no teste negativo).
"""
import argparse
import importlib.util
import os
import pathlib
import signal

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
RECEIVER_PATH = pathlib.Path(os.environ.get("RECEIVER_PATH", REPO / "avtp_network" / "receiver.py"))


class FakeState:
    instances = []

    def __init__(self, output_dir=None):
        self.close_calls = 0
        self.start_time = 0.0
        self.bytes_received = 0
        self.packets_received = 0
        FakeState.instances.append(self)

    def handle_packet(self, raw_pkt):
        pass

    def close(self):
        self.close_calls += 1


def test_sigterm_fecha_o_receiver_uma_vez(monkeypatch):
    spec = importlib.util.spec_from_file_location("receiver_under_test", str(RECEIVER_PATH))
    receiver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(receiver)

    handlers = {}
    recebido = {}
    monkeypatch.setattr(receiver.signal, "signal", lambda sig, h: handlers.__setitem__(sig, h))

    class FakeSocket:
        def __init__(self, *args, **kwargs):
            self.recv_calls = 0

        def bind(self, addr):
            pass

        def setsockopt(self, *args):
            pass

        def settimeout(self, t):
            pass

        def close(self):
            pass

        def recvfrom(self, n):
            self.recv_calls += 1
            if self.recv_calls > 3:
                raise AssertionError("o SIGTERM não encerrou o laço de recepção")
            handler = handlers.get(signal.SIGTERM)
            assert callable(handler), "o receiver não registrou um handler de SIGTERM"
            recebido["handler"] = handler
            handler(signal.SIGTERM, None)  # o SIGTERM chega durante o recvfrom
            return b"", None

    FakeState.instances = []
    monkeypatch.setattr(receiver.socket, "socket", FakeSocket)
    monkeypatch.setattr(receiver, "ReceiverState", FakeState)

    args = argparse.Namespace(interface="veth-teste", output_dir=None, timeout=None)
    receiver.run(args)  # tem que terminar sozinho depois do SIGTERM

    assert len(FakeState.instances) == 1
    assert FakeState.instances[0].close_calls == 1, "close() (que fecha o ffplay) deveria rodar 1 vez"

    # depois do 1º sinal, os seguintes ficam ignorados pelo sistema...
    assert handlers[signal.SIGTERM] is signal.SIG_IGN
    assert handlers[signal.SIGINT] is signal.SIG_IGN
    # ...e, mesmo que o handler rode de novo, ele não levanta exceção
    recebido["handler"](signal.SIGTERM, None)
