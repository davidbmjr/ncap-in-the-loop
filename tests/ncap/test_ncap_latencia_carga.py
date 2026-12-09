"""ncap/dut/carga.py e ncap/dut/latencia_carga.py (Etapa 6), sem vcan nem CARLA."""
import io
import json
import os

import sys

import pytest

from ncap.dut import carga, latencia_carga as lc


def test_carga_python_sobe_um_processo_por_cpu_pedido_e_para_todos():
    c = carga.CargaCPU(n=2, metodo="python")
    assert "2 processos Python" in c.descricao
    with c:
        assert c.vivos() == 2
        procs = list(c.procs)
    assert all(p.poll() is not None for p in procs) and c.procs == []


def test_stress_ng_ausente_e_recusado_se_pedido(monkeypatch):
    monkeypatch.setattr(carga.shutil, "which", lambda nome: None)
    assert carga.CargaCPU(n=1).metodo == "python"
    with pytest.raises(RuntimeError, match="stress-ng"):
        carga.CargaCPU(n=1, metodo="stress-ng")


def rodar_falso(latencias):
    """Grava o relatorio.json que o reproduzir gravaria, com a latência da vez."""
    chamadas = []

    def rodar(cmd, **kw):
        chamadas.append(cmd)
        pasta = cmd[cmd.index("--saida") + 1]
        media = latencias[len(chamadas) - 1]
        with open(os.path.join(pasta, "relatorio.json"), "w", encoding="utf-8") as f:
            json.dump({"latencia_us": {"n": 5000, "media_us": media, "p50_us": media, "p99_us": 2 * media,
                                       "max_us": 5 * media},
                       "itens": dict(dict.fromkeys(lc.ESSENCIAIS, True), **{
                           "ECU usou, em cada 0x110, a última lista com j <= o do 0x110": media < 500}),
                       "lista_usada": {"exemplos": [{"n": 7}]}}, f)
        return 0 if media < 500 else 1
    return rodar, chamadas


class ProcCarla:
    """O ncap.run da carga: diz "medindo" e termina com 0."""

    def __init__(self, cmd, **kw):
        self.cmd = cmd
        self.stdout = io.StringIO("spawn automático\nmedindo 7000 passos...\n")
        self.returncode = None

    def poll(self):
        return None

    def communicate(self, timeout=None):
        self.returncode = 0
        return "fim\n", None


def test_tres_condicoes_lado_a_lado_com_a_diferenca(monkeypatch, tmp_path):
    monkeypatch.setattr(lc.processo, "esperar_linha", lambda p, prefixo, t: any(
        l.startswith(prefixo) for l in p.stdout.getvalue().splitlines()))
    monkeypatch.setattr(lc, "CargaCPU", lambda metodo: carga.CargaCPU(n=1, metodo="python"))
    rodar, chamadas = rodar_falso([300.0, 450.0, 600.0])
    rc = lc.main(["--saida", str(tmp_path), "--n", "100"], rodar=rodar, popen=ProcCarla)
    assert rc == 0 and len(chamadas) == 3
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    dif = {m["condicao"]: m["diferenca_para_ociosa_us"] for m in r["medidas"]}
    assert dif["ociosa"] == {"media_us": 0.0, "p99_us": 0.0, "max_us": 0.0}
    assert dif["cpu"]["media_us"] == 150.0 and dif["carla"]["max_us"] == 1500.0
    txt = (tmp_path / "resumo.txt").read_text(encoding="utf-8")
    assert "processos Python" in txt and "ncap.run --cenario andando --realtime" in txt
    assert "referência da Etapa 5" in txt and "não é o orçamento" in txt
    # a lista do passo seguinte (malha aberta, ECU atrasada) é aviso, não falha
    assert "aviso do reproduzir: ECU usou" in txt and "FALHOU" not in txt


def test_carla_que_nao_comeca_falha_sem_medir(monkeypatch, tmp_path):
    monkeypatch.setattr(lc.processo, "esperar_linha", lambda *a: False)
    rodar, chamadas = rodar_falso([300.0])
    assert lc.main(["--saida", str(tmp_path), "--condicoes", "carla"], rodar=rodar, popen=ProcCarla) == 1
    assert chamadas == []


def test_comando_da_carga_do_carla_cabe_na_reta():
    from ncap import config, run
    cmd = lc.comando_carla(5000, "/x")
    op = run.argumentos(cmd[cmd.index("ncap.run") + 1:])
    assert op.realtime and op.sem_ponte and op.sem_radar and op.ecu == "nenhuma"
    assert run.reta_exigida_m(op) < 440.0          # a melhor reta do Town04 tem ~447 m
    assert op.passos * config.PASSO_S >= 5000 * config.PASSO_S + 15


def test_comando_da_carga_e_sem_buffer():
    """Rodada completa de 2026-12-09: sem -u, o "medindo" do ncap.run só chegava pelo pipe no fim
    (~70 s) e a espera de 60 s desistia ("não começou a medir")."""
    cmd = lc.comando_carla(5000, "/x")
    assert cmd[:2] == [sys.executable, "-u"]


@pytest.mark.parametrize("flags,chega", [(["-u"], True), ([], False)])
def test_esperar_linha_so_ve_o_medindo_de_um_filho_sem_buffer(flags, chega):
    import subprocess
    from ncap.dut import processo
    p = subprocess.Popen([sys.executable] + flags + ["-c", "import time; print('medindo 1 passo'); time.sleep(3)"],
                         stdout=subprocess.PIPE, text=True)
    try:
        assert processo.esperar_linha(p, "medindo", 1.5) is chega
    finally:
        p.kill()          # o filho que este teste criou
        p.communicate()


def test_condicao_desconhecida_e_recusada():
    with pytest.raises(SystemExit):
        lc.argumentos(["--saida", "/x", "--condicoes", "ociosa,gpu"])


def test_pareamento_incompleto_falha(tmp_path):
    def rodar(cmd, **kw):
        pasta = cmd[cmd.index("--saida") + 1]
        with open(os.path.join(pasta, "relatorio.json"), "w", encoding="utf-8") as f:
            json.dump({"latencia_us": {"media_us": 1.0, "p50_us": 1.0, "p99_us": 1.0, "max_us": 1.0},
                       "itens": dict(dict.fromkeys(lc.ESSENCIAIS, True), **{"um 0x0A0 por 0x110": False})}, f)
        return 1
    assert lc.main(["--saida", str(tmp_path), "--condicoes", "ociosa"], rodar=rodar) == 1
    assert "FALHOU" in (tmp_path / "resumo.txt").read_text(encoding="utf-8")
