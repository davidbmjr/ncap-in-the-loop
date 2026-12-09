"""Argumentos do servidor do CARLA (pgrep -af CarlaUE4), sem CARLA."""
from carregar_ncap import carregar

servidor = carregar("servidor", "SERVIDOR_PATH")

SH = "65041 /bin/sh ./carla-0-9-15/CarlaUE4.sh -RenderOffScreen -quality-level=Low -nosound"
BIN = ("65052 /home/u/ncap/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 "
       "-RenderOffScreen -quality-level=Low -nosound")


def test_par_real_sh_e_binario_nao_gera_aviso():
    assert servidor.avisos([SH, BIN]) == []


def test_up_ncap_com_porta_explicita():
    linha = BIN + " -carla-rpc-port=2000"
    assert servidor.avisos([SH, linha], porta=2000) == []
    assert servidor.avisos([SH, linha], porta=2002) == ["servidor na porta 2000, cliente na 2002"]


def test_com_janela():
    linha = BIN.replace("-RenderOffScreen ", "")
    assert servidor.avisos([linha]) == ["servidor sem -RenderOffScreen (com janela)"]


def test_qualidade_epic_ou_padrao():
    assert servidor.avisos([BIN.replace("Low", "Epic")]) == ["servidor com -quality-level=Epic (esperado Low)"]
    sem = BIN.replace(" -quality-level=Low", "")
    assert servidor.avisos([sem]) == ["servidor com -quality-level=padrão (Epic) (esperado Low)"]


def test_dois_servidores_contam_so_os_binarios():
    outro_sh = SH.replace("65041", "70001")
    outro_bin = BIN.replace("65052", "70002") + " -carla-rpc-port=3000"
    av = servidor.avisos([SH, BIN, outro_sh, outro_bin])
    assert av == ["2 servidores do CARLA rodando nesta máquina"]


def test_outros_processos_com_o_nome_na_linha_nao_contam():
    shell = "105796 /bin/bash -c pgrep -af CarlaUE4; grep CarlaUE4-Linux-Shipping log"
    editor = "2222 vim carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping"
    assert servidor.avisos([SH, BIN, shell, editor]) == []
    assert servidor.processos(["printf", "%s\\n", SH, BIN, shell, editor]) == [SH, BIN]


def test_nenhum_servidor():
    assert servidor.avisos([]) and "não encontrado" in servidor.avisos([])[0]
    assert "não encontrado" in servidor.avisos([SH])[0]   # só o .sh: o binário morreu


def test_processos_pelo_comando():
    assert servidor.processos(["printf", "%s\\n", SH, BIN]) == [SH, BIN]
    assert servidor.processos(["false"]) == []
    assert servidor.processos(["comando-que-nao-existe-xyz"]) == []


def test_estado():
    e = servidor.estado("localhost", 2000, comando=["printf", "%s\\n", SH, BIN],
                        comando_ps=["printf", "  3420   236    8070\\n"])
    assert e == {"processos": [SH, BIN], "linha": BIN, "avisos": [],
                 "uso": {"pid": 65052, "no_ar_s": 3420, "cpu_media_pct": 236.0, "cpu_s": 8070}}
    remoto = servidor.estado("10.0.0.5", 2000)
    assert remoto["linha"] is None and "remoto" in remoto["avisos"][0]


def test_uso_tempo_no_ar_e_cpu_do_binario():
    """Etapa 3: o desempenho cai com o tempo de uso do servidor (57 min e o etapa-2.sh
    inteiro: p99 do laço de 1,9 para ~8 ms). O relatório registra o tempo no ar e a CPU."""
    u = servidor.uso(65052, comando=["printf", "     32   232     74\\n"])
    assert u == {"pid": 65052, "no_ar_s": 32, "cpu_media_pct": 232.0, "cpu_s": 74}
    assert servidor.uso(65052, comando=["false"]) is None
    assert servidor.uso(None) is None
    assert servidor.descrever_uso(u) == "no ar há 32 s (0,5 min), CPU média 232 % desde a subida"
    assert servidor.descrever_uso({"pid": 1, "no_ar_s": 3420, "cpu_media_pct": 236.0, "cpu_s": 1}) \
        == "no ar há 3420 s (57,0 min), CPU média 236 % desde a subida"
    assert servidor.descrever_uso(None) == "tempo no ar desconhecido"


def test_estado_chama_o_ps_com_o_pid_do_binario():
    vistos = []

    def ps(pid):
        vistos.append(pid)
        return ["printf", "1 2 3\\n"]

    servidor.estado("localhost", 2000, comando=["printf", "%s\\n", SH, BIN], comando_ps=ps)
    assert vistos == [65052]


# --- feat/gravacao-replay: servidor com janela (UP_NCAP_JANELA=1) ---------------------------

def test_com_janela_esperada_nao_avisa_mas_o_resto_continua():
    # (a qualidade continua conferida com a janela esperada; o mutante de qualidade do
    # etapa-1.sh espera falhar SÓ no test_qualidade_epic_ou_padrao, então aqui só a porta)
    linha = BIN.replace("-RenderOffScreen ", "")
    assert servidor.avisos([linha], janela_esperada=True) == []
    assert servidor.avisos([linha + " -carla-rpc-port=2000"], porta=2002, janela_esperada=True) == [
        "servidor na porta 2000, cliente na 2002"]


def test_com_janela_pela_linha_do_binario():
    assert servidor.com_janela({"linha": BIN}) is False
    assert servidor.com_janela({"linha": BIN.replace("-RenderOffScreen ", "")}) is True
    assert servidor.com_janela({"linha": None}) is None and servidor.com_janela(None) is None
    # o texto no caminho do executável não conta, só os argumentos
    assert servidor.com_janela({"linha": "1 /x/-RenderOffScreen/CarlaUE4-Linux-Shipping CarlaUE4"}) is True
