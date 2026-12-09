"""Relatório e decisão do ncap/medir_desempenho.py, sem CARLA."""
from types import SimpleNamespace

import pytest

from carregar_ncap import carregar

medir = carregar("medir_desempenho", "MEDIR_PATH")


def resultado(cenario, modo, p99, media=1.0, passo=0.010, overruns=None):
    r = {"cenario": cenario, "modo": modo, "passo_s": passo,
         "tick": {"n": 980, "media_ms": media, "p50_ms": media, "p95_ms": p99 / 2, "p99_ms": p99, "max_ms": p99 * 2},
         "tempo_real": None, "acima_do_passo": 0}
    if overruns is not None:
        r["tempo_real"] = {"overruns": overruns, "overruns_apos_aquecimento": overruns, "atraso_max_ms": 1.0}
    return r


def medicao(p99s, passo=0.010):
    rs = [resultado(c, m, p, passo=passo) for (c, m), p in zip(
        [("parado", "livre"), ("andando", "livre"), ("parado", "tempo_real"), ("andando", "tempo_real")], p99s)]
    return {"passo_s": passo, "resultados": rs, "decisao": medir.consolidar(rs)}


def test_decisao_usa_o_pior_p99():
    d = medir.consolidar(medicao([2.0, 6.5, 3.0, 9.0])["resultados"])
    assert d["p99_pior_ms"] == 9.0
    assert d["execucao_pior"] == "andando_tempo_real_10ms"
    assert d["passo_escolhido_s"] == 0.020


def test_todos_abaixo_de_7ms_dao_10ms():
    assert medir.consolidar(medicao([2.0, 6.9, 3.0, 4.0])["resultados"])["passo_escolhido_s"] == 0.010


def test_acima_de_14ms_nao_decide():
    assert medir.consolidar(medicao([2.0, 15.0, 3.0, 4.0])["resultados"])["passo_escolhido_s"] is None


@pytest.mark.parametrize("p99s_20ms, esperado", [
    ([8.0, 9.0, 8.5, 13.0], 0.020),    # confirma 20 ms
    ([3.0, 4.0, 3.5, 5.0], 0.020),     # a 20 ms deu < 7 ms: fica 20 ms (conservador)
    ([8.0, 9.0, 8.5, 14.5], None),     # nem 20 ms cabe
])
def test_decisao_final_pela_ultima_medicao(p99s_20ms, esperado):
    medicoes = [medicao([5.0, 9.0, 6.0, 8.0]), medicao(p99s_20ms, passo=0.020)]
    assert medir.decisao_final(medicoes)["passo_escolhido_s"] == esperado


def test_decisao_final_com_uma_medicao():
    assert medir.decisao_final([medicao([2.0, 3.0, 2.5, 4.0])])["passo_escolhido_s"] == 0.010


def estado(fonte="tomada", governor="performance"):
    return {"fonte": fonte, "baterias": [{"nome": "BAT0", "status": "Not charging", "capacidade_pct": 76}],
            "governor": governor, "driver": "amd-pstate-epp", "epp": "performance",
            "platform_profile": "performance", "perfil": "performance",
            "kernel": "7.0.0", "cpu": "AMD Ryzen 7 7735HS"}


LINHA_LOW = ("65052 /proj/carla-0-9-15/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 "
             "-RenderOffScreen -quality-level=Low -nosound")


def relatorio(inicio, fim, medicoes, servidor=None):
    return {"data": "2026-12-08T02:00:00-03:00", "mapa": "Town04", "passos": 1000, "aquecimento": 20,
            "servidor": "0.9.15", "regra_passo": [[0.007, 0.010], [0.014, 0.020]],
            "servidor_processo": servidor or {"linha": LINHA_LOW, "processos": [LINHA_LOW], "avisos": []},
            "maquina": {"inicio": inicio, "fim": fim,
                        "mudancas": medir.maquina.mudancas(inicio, fim)},
            "medicoes": medicoes, "decisao": medir.decisao_final(medicoes)}


def test_resumo_tem_tabela_maquina_e_decisao():
    m = medicao([2.0, 3.0, 2.5, 4.0])
    m["resultados"][2]["tempo_real"] = {"overruns": 3, "overruns_apos_aquecimento": 2, "atraso_max_ms": 1.5}
    m["resultados"][1]["acima_do_passo"] = 7
    texto = medir.texto_resumo(relatorio(estado(), estado(), [m]))
    assert "máquina (início): tomada | bateria 76% Not charging | governor performance" in texto
    assert "AMD Ryzen 7 7735HS" in texto
    assert "parado_tempo_real_10ms" in texto and "2/980" in texto
    linha_andando = next(l for l in texto.splitlines() if l.startswith("andando_livre_10ms"))
    assert linha_andando.split()[-2:] == ["7", "-"], "coluna '> passo' do andando_livre"
    assert "DECISÃO: passo de 10 ms (pior p99 4.00 ms" in texto
    assert "AVISO" not in texto


def test_resumo_avisa_quando_a_maquina_muda_no_meio():
    texto = medir.texto_resumo(relatorio(estado(), estado(fonte="bateria"), [medicao([2.0, 3.0, 2.5, 4.0])]))
    assert "AVISO: o estado da máquina mudou durante a medição: fonte tomada -> bateria" in texto


def test_resumo_mostra_o_servidor_e_os_avisos():
    m = [medicao([2.0, 3.0, 2.5, 4.0])]
    texto = medir.texto_resumo(relatorio(estado(), estado(), m))
    assert "servidor: " + LINHA_LOW in texto and "AVISO (servidor)" not in texto
    epic = {"linha": "1 CarlaUE4-Linux-Shipping CarlaUE4", "processos": [],
            "avisos": ["servidor sem -RenderOffScreen (com janela)"]}
    texto = medir.texto_resumo(relatorio(estado(), estado(), m, servidor=epic))
    assert "AVISO (servidor): servidor sem -RenderOffScreen (com janela)" in texto


def test_resumo_sem_passo_pede_decisao():
    texto = medir.texto_resumo(relatorio(estado(), estado(), [medicao([2.0, 30.0, 2.5, 4.0])]))
    assert "DECISÃO: nenhum passo cabe (pior p99 30.00 ms)" in texto


# --- Etapa 2: laço completo e critério ---------------------------------------------------------

def estat(p99, maximo=None, media=1.0):
    return {"n": 4980, "media_ms": media, "p50_ms": media, "p95_ms": p99, "p99_ms": p99,
            "max_ms": maximo if maximo is not None else p99 * 2}


def com_laco(r, p99_laco, max_laco=None, acima=0, atraso=0.0):
    r = dict(r, laco=estat(p99_laco, max_laco), laco_acima_do_passo=acima,
             laco_menos_tick=estat(0.3, 0.9, media=0.2))
    if r["tempo_real"]:
        r["tempo_real"] = dict(r["tempo_real"], atraso_max_apos_aquecimento_ms=atraso)
    r["ponte"] = {"leitura": estat(0.05), "codificacao": estat(0.1), "envio": estat(0.04),
                  "getters": {"get_light_state": estat(0.02), "get_velocity": estat(0.001)},
                  "quadros": {"0x110": 4980, "0x150": 498}, "saturacoes": {}, "erros_envio": 0}
    return r


def medicao_laco(p99s_laco, maximos=(4.0, 4.0, 4.0, 4.0), acimas=(0, 0, 0, 0), overruns=(0, 0)):
    m = medicao([1.0, 1.1, 1.2, 1.3])
    m["resultados"][2]["tempo_real"] = {"overruns": overruns[0], "overruns_apos_aquecimento": overruns[0],
                                        "atraso_max_ms": 0.5}
    m["resultados"][3]["tempo_real"] = {"overruns": overruns[1], "overruns_apos_aquecimento": overruns[1],
                                        "atraso_max_ms": 0.5}
    m["resultados"] = [com_laco(r, p, mx, a) for r, p, mx, a in zip(m["resultados"], p99s_laco, maximos, acimas)]
    return m


def relatorio_laco(m):
    rel = relatorio(estado(), estado(), [m])
    rel["criterio_laco_limites"] = dict(medir.config.CRITERIO_LACO)
    rel["criterio_laco"] = medir.criterio_laco(m["resultados"])
    return rel


def test_resumo_mostra_laco_custo_da_ponte_e_confirma_o_passo():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8])
    texto = medir.texto_resumo(relatorio_laco(m))
    linha = next(l for l in texto.splitlines() if l.startswith("andando_tempo_real_10ms") and "0.300" in l)
    assert linha.split()[1:5] == ["1.30", "1.00", "1.80", "4.00"]          # tick p99, laço méd/p99/máx
    assert "get_light_state" in texto and "leitura" in texto and "erros de envio 0" in texto
    assert "LAÇO: passo de 10 ms confirmado" in texto
    assert "SEM a ECU" in texto and "Etapa 6" in texto


def test_resumo_mostra_as_saturacoes_de_todas_as_execucoes():
    """Saturações por execução na tabela do laço (não só as da 1ª, como no custo da ponte)."""
    m = medicao_laco([1.5, 1.6, 1.7, 1.8])
    m["resultados"][1]["ponte"] = dict(m["resultados"][1]["ponte"], saturacoes={"LongAccel": 4, "LatAccel": 2})
    texto = medir.texto_resumo(relatorio_laco(m))
    cab = next(l for l in texto.splitlines() if "laço p99" in l)
    assert cab.split()[-1] == "saturações"
    sat = {l.split()[0]: l.split()[-1] for l in texto.splitlines() if l.split()[:1] and l.split()[0] in
           ("parado_livre_10ms", "andando_livre_10ms") and len(l.split()) == 9}
    assert sat == {"parado_livre_10ms": "0", "andando_livre_10ms": "LatAccel:2,LongAccel:4"}


def test_colisao_aparece_no_resumo_e_reprova():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8])
    for r in m["resultados"]:
        r["colisoes"] = {"n": 0, "primeira": None, "outros": []}
    rel = relatorio_laco(m)
    rel["colisoes"] = medir.colisoes(m["resultados"])
    assert "colisões: nenhuma" in medir.texto_resumo(rel)
    assert medir.codigo_saida(rel) == 0
    m["resultados"][1]["colisoes"] = {"n": 925, "primeira": {"passo": 3788, "frame": 1, "outro": "static.guardrail"},
                                      "outros": ["static.guardrail"]}
    rel["colisoes"] = medir.colisoes(m["resultados"])
    texto = medir.texto_resumo(rel)
    assert "COLISÃO: andando_livre_10ms (925 eventos, 1º no passo 3788 com static.guardrail): execução REPROVADA" in texto
    assert medir.codigo_saida(rel) == medir.run.COLISAO


def test_laco_que_nao_cabe_tem_prioridade_no_codigo_de_saida():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8], maximos=(4.0, 21.0, 4.0, 4.0))
    m["resultados"][1]["colisoes"] = {"n": 1, "primeira": {"passo": 1, "frame": 1, "outro": "x"}, "outros": ["x"]}
    rel = relatorio_laco(m)
    rel["colisoes"] = medir.colisoes(m["resultados"])
    assert medir.codigo_saida(rel) == medir.NENHUM_PASSO


def test_laco_com_pico_acima_de_2_passos_nao_cabe():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8], maximos=(4.0, 21.0, 4.0, 4.0))
    rel = relatorio_laco(m)
    assert rel["criterio_laco"]["ok"] is False
    texto = medir.texto_resumo(rel)
    assert "LAÇO NÃO CABE: andando_livre_10ms: maximo" in texto
    assert "maximo 21.00/20.00 REPROVADO" in texto


def test_laco_reprova_mesmo_com_p99_baixo_se_os_picos_passam_do_passo():
    """O critério não olha só o p99: 6 laços acima do passo em 4980 reprovam."""
    m = medicao_laco([1.5, 1.6, 1.7, 1.8], acimas=(0, 0, 6, 0))
    c = medir.criterio_laco(m["resultados"])
    assert not c["ok"]
    assert not c["execucoes"]["parado_tempo_real_10ms"]["itens"]["acima_do_passo"]["ok"]


def test_laco_overruns_no_tempo_real_reprovam():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8], overruns=(0, 9))
    c = medir.criterio_laco(m["resultados"])
    assert not c["ok"] and not c["execucoes"]["andando_tempo_real_10ms"]["itens"]["overruns"]["ok"]


def test_saida_padrao_e_a_da_etapa_2():
    assert medir.argumentos([]).saida == "validacao/evidencias/etapa-2"


def test_renderizacao_e_repassada_ao_run(monkeypatch, tmp_path):
    """Etapa 3 (item 8): medir nos dois modos; o padrão continua "desligar"."""
    assert medir.argumentos([]).renderizacao == "desligar"
    assert medir.argumentos(["--renderizacao", "manter"]).renderizacao == "manter"
    vistos = []

    class Para(Exception):
        pass

    def executar(client, op, log, bus, bus_radar=None):    # Etapa 4: o radar entrou na chamada
        vistos.append(op.renderizacao)
        raise Para

    monkeypatch.setattr(medir.run, "executar", executar)
    with pytest.raises(Para):
        medir.medir(None, 0.010, 30, str(tmp_path), print, renderizacao="manter")
    assert vistos == ["manter"]


def test_resumo_mostra_tempo_no_ar_e_cpu_do_servidor_no_inicio_e_no_fim():
    m = [medicao([2.0, 3.0, 2.5, 4.0])]
    proc = {"linha": LINHA_LOW, "processos": [LINHA_LOW], "avisos": [],
            "uso": {"pid": 65052, "no_ar_s": 32, "cpu_media_pct": 232.0, "cpu_s": 74}}
    rel = relatorio(estado(), estado(), m, servidor=proc)
    rel["servidor_uso_fim"] = {"pid": 65052, "no_ar_s": 152, "cpu_media_pct": 180.0, "cpu_s": 274}
    texto = medir.texto_resumo(rel)
    assert "servidor (início): no ar há 32 s (0,5 min), CPU média 232 % desde a subida" in texto
    assert "servidor (fim):    no ar há 152 s (2,5 min), CPU média 180 % desde a subida" in texto


def test_resumo_sem_uso_do_servidor_nao_quebra():
    texto = medir.texto_resumo(relatorio(estado(), estado(), [medicao([2.0, 3.0, 2.5, 4.0])]))
    assert "servidor (início): tempo no ar desconhecido" in texto


# --- Etapa 4: o radar no laço medido -------------------------------------------------------------

def test_radar_e_sem_radar_repassados_ao_run(monkeypatch, tmp_path):
    assert medir.argumentos([]).sem_radar is False
    vistos = []

    class Para(Exception):
        pass

    def executar(client, op, log, bus, bus_radar=None):
        vistos.append((op.sem_radar, bus_radar))
        raise Para

    monkeypatch.setattr(medir.run, "executar", executar)
    with pytest.raises(Para):
        medir.medir(None, 0.010, 30, str(tmp_path), print, bus_radar="vcan2")
    with pytest.raises(Para):
        medir.medir(None, 0.010, 30, str(tmp_path), print, bus_radar="vcan2", sem_radar=True)
    assert vistos == [(False, "vcan2"), (True, "vcan2")]


def test_resumo_mostra_o_custo_do_radar():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8])
    e = {"n": 70, "media_ms": 0.05, "p50_ms": 0.05, "p95_ms": 0.08, "p99_ms": 0.09, "max_ms": 0.2}
    for r in m["resultados"]:
        r["radar"] = {"leitura": e, "codificacao": e, "envio": e, "getters": {"get_snapshot": e},
                      "quadros": {"0x201": 1, "0x60A": 70}, "ciclos_objetos": 70, "objetos_max": 0,
                      "saturacoes": {}, "erros_envio": 0}
    texto = medir.texto_resumo(relatorio_laco(m))
    assert "custo do radar em parado_livre_10ms" in texto and "get_snapshot" in texto
    assert "ciclos 70" in texto


def test_resumo_sem_radar_diz_que_esta_desligado():
    texto = medir.texto_resumo(relatorio_laco(medicao_laco([1.5, 1.6, 1.7, 1.8])))
    assert "radar desligado (--sem-radar)" in texto


# --- feat/gravacao-replay: o medir_desempenho recusa o servidor com janela --------------------

def test_recusa_servidor_com_janela_antes_de_medir(monkeypatch, capsys):
    chamado = []
    monkeypatch.setattr(medir.barramento, "abrir", lambda bus, **k: {})
    monkeypatch.setattr(medir.radar_mod, "dbc_existe", lambda *a: True)
    monkeypatch.setattr(medir.run, "executar", lambda *a, **k: chamado.append(a))
    monkeypatch.setattr(medir.carla, "Client", lambda *a: SimpleNamespace(set_timeout=lambda t: None))
    linha = "9 /x/CarlaUE4-Linux-Shipping CarlaUE4 -quality-level=Low -nosound"
    monkeypatch.setattr(medir.servidor_local, "estado", lambda *a, **k: {
        "linha": linha, "avisos": [], "processos": [linha], "uso": None})
    assert medir.main([]) == medir.run.SERVIDOR_COM_JANELA == 11 and chamado == []
    assert "servidor com janela" in capsys.readouterr().err


def test_nao_mede_com_visual_nem_gravar(monkeypatch, tmp_path):
    monkeypatch.setattr(medir, "COMBINACOES", [("parado", False)])
    orig = medir.run.argumentos

    def com(campo, valor):
        def argumentos(argv):
            op = orig(argv)
            setattr(op, campo, valor)
            return op
        return argumentos
    for campo, valor in (("visual", True), ("gravar", "x.log")):
        monkeypatch.setattr(medir.run, "argumentos", com(campo, valor))
        with pytest.raises(ValueError, match="não aceita"):
            medir.medir(None, 0.01, 30, str(tmp_path), lambda *a: None)


# --- Etapa 6: D1 com a ECU no laço ------------------------------------------------------------

def test_ecu_software_sobe_uma_ecu_nova_por_execucao_e_repassa_o_socket(monkeypatch, tmp_path):
    eventos = []

    class Filha:
        def __init__(self, **kw):
            eventos.append(("nova", kw["log"]))

        def subir(self):
            eventos.append("subir")
            return self

        def parar(self):
            eventos.append("parar")

    def executar(client, op, log, bus, bus_radar=None, bus_ecu=None):
        eventos.append(("executar", op.ecu, bus_ecu))
        return {"cenario": op.cenario, "modo": "tempo_real" if op.realtime else "livre", "passo_s": op.passo,
                "maquina": {}}

    monkeypatch.setattr(medir.run, "executar", executar)
    monkeypatch.setattr(medir.run, "descrever", lambda r: "")
    monkeypatch.setattr(medir.estatisticas, "avaliar_laco", lambda r: {"ok": True, "itens": {}})
    monkeypatch.setattr(medir, "consolidar", lambda rs: {})
    medir.medir(None, 0.010, 30, str(tmp_path), lambda *a: None, ecu="software", bus_ecu="socket0A0",
                fabrica_ecu=Filha)
    execs = [e for e in eventos if isinstance(e, tuple) and e[0] == "executar"]
    assert execs == [("executar", "software", "socket0A0")] * 4
    assert eventos.count("subir") == eventos.count("parar") == 4
    assert len({e[1] for e in eventos if isinstance(e, tuple) and e[0] == "nova"}) == 4   # uma pasta por execução


def test_ecu_parada_mesmo_quando_a_execucao_falha(monkeypatch, tmp_path):
    eventos = []

    class Filha:
        def __init__(self, **kw):
            pass

        def subir(self):
            return self

        def parar(self):
            eventos.append("parar")

    def executar(*a, **k):
        raise RuntimeError("servidor caiu")

    monkeypatch.setattr(medir.run, "executar", executar)
    with pytest.raises(RuntimeError):
        medir.medir(None, 0.010, 30, str(tmp_path), lambda *a: None, ecu="software", bus_ecu="s", fabrica_ecu=Filha)
    assert eventos == ["parar"]


def test_resumo_mostra_as_parcelas_e_a_espera_da_ecu():
    m = medicao_laco([1.5, 1.6, 1.7, 1.8])
    e = {"n": 70, "media_ms": 0.3, "p50_ms": 0.3, "p95_ms": 0.5, "p99_ms": 0.6, "max_ms": 1.5}
    for r in m["resultados"]:
        r["parcelas"] = {"series": {n: e for n in ("tick", "radar", "ponte", "espera_ecu", "resto")},
                         "laco_acima_do_passo_por_parcela": {"tick": 2, "radar": 0, "ponte": 0, "espera_ecu": 1,
                                                             "resto": 0}}
        r["ecu"] = {"modo": "software", "respondidos": 5000, "espera": e, "ecos_duplicados": 0, "sem_resposta": None}
    texto = medir.texto_resumo(relatorio_laco(m))
    assert "laço por parcela" in texto and "tick:2 espera_ecu:1" in texto
    assert "espera pelo 0x0A0 (timeout de falha: 30 ms; não é o orçamento)" in texto
    assert "ECU software: 5000 respostas" in texto


def test_falha_da_ecu_tem_prioridade_no_codigo_de_saida():
    rel = relatorio_laco(medicao_laco([1.5, 1.6, 1.7, 1.8]))
    rel["falhas_ecu"] = {"parado_livre_10ms": {"sem_resposta": {"mensagem": "ECU sem resposta"}, "ecos_duplicados": 0}}
    assert medir.codigo_saida(rel) == 13
    rel["falhas_ecu"] = {"parado_livre_10ms": {"sem_resposta": None, "ecos_duplicados": 2}}
    assert medir.codigo_saida(rel) == 8
    assert "0x0A0 a mais" in medir.texto_resumo(rel)


def test_ecu_precisa_da_ponte_no_medir():
    assert medir.argumentos([]).ecu == "nenhuma"
    with pytest.raises(SystemExit):
        medir.argumentos(["--ecu", "software", "--sem-ponte"])
