"""Carrega ncap/<nome>.py ou a cópia (mutante) indicada por uma variável de ambiente.

O validacao/etapa-1.sh usa as variáveis *_PATH para rodar os mesmos testes
contra cópias com mutação.
"""
import importlib
import importlib.util
import os


def carregar(nome, variavel):
    caminho = os.environ.get(variavel)
    if not caminho:
        return importlib.import_module("ncap." + nome)
    spec = importlib.util.spec_from_file_location("ncap_%s_mutante" % nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
