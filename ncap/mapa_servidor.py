"""Imprime o nome curto do mapa carregado no servidor do CARLA (ex.: Town04).

Usado pelo ncap/up_ncap.sh para conferir o mapa logo depois de subir o servidor
(Etapa 2, D4). Só lê: não muda configurações nem cria atores.
Código de saída: 0 ok; 2 sem resposta do servidor.
"""
import argparse
import sys


def main(argv=None):
    p = argparse.ArgumentParser(prog="ncap/mapa_servidor.py", description=__doc__.split("\n")[0])
    p.add_argument("--host", default="localhost")
    p.add_argument("--porta", type=int, default=2000)
    p.add_argument("--timeout", type=float, default=60.0)
    op = p.parse_args(argv)
    try:
        import carla
        c = carla.Client(op.host, op.porta)
        c.set_timeout(op.timeout)
        print(c.get_world().get_map().name.split("/")[-1])
    except Exception as erro:  # noqa: BLE001
        print("ERRO: não consegui ler o mapa do servidor em %s:%d (%s)" % (op.host, op.porta, erro), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
