"""ncap/medir_frenagem.py (Etapa 6) com um run.main falso: matriz, proposta da tabela e códigos."""
import json

import pytest

from carregar_ncap import carregar

mf = carregar("medir_frenagem", "MEDIR_FRENAGEM_PATH")


def rodar_falso(decel_por_pedal, rc_por_ponto=None, fora_da_matriz=None):
    """decel_por_pedal(b) = a faixa crível; o MFDD sai 1,2x (o artefato). fora_da_matriz(b): a
    desaceleração de um pedal que não está na matriz (a conferência da tabela)."""
    chamadas = []
    na_matriz = {b for _, b in mf.config.FRENAGEM_MATRIZ}

    def rodar(argv):
        chamadas.append(argv)
        v = float(argv[argv.index("--velocidade") + 1])
        b = float(argv[argv.index("--freio") + 1])
        rc = (rc_por_ponto or {}).get((v, b), 0)
        if rc in (3, 9):
            return rc                                   # recusou antes de rodar: sem JSON
        d = fora_da_matriz(b) if (fora_da_matriz and b not in na_matriz) else decel_por_pedal(b)
        f = {"ok": rc == 0, "motivo": None if rc == 0 else "falhou", "velocidade_kmh": v, "freio": b,
             "mfdd_m_s2": d * 1.2, "decel_faixa_m_s2": d if v * 0.8 > 25.0 else None,
             "decel_media_90_10_m_s2": d * 0.97, "decel_pico_100ms_m_s2": d * 1.02,
             "distancia_parada_m": 10.0, "tempo_parada_s": 2.0, "subida_ate_metade_s": 0.05}
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as fh:
            json.dump({"frenagem": f}, fh)
        return rc
    return rodar, chamadas


def test_matriz_completa_propoe_a_tabela_a_50_kmh(tmp_path):
    rodar, chamadas = rodar_falso(lambda b: 8.5 * b)
    rc = mf.main(["--saida", str(tmp_path)], rodar=rodar)
    # a matriz e mais 2: a conferência da tabela e o pedido parcial (informativo)
    assert rc == 0 and len(chamadas) == len(mf.config.FRENAGEM_MATRIZ) + 2
    assert all("--sem-ponte" in a and "--sem-radar" in a and "frenagem" in a for a in chamadas)
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    # da faixa crível, não do MFDD (que o falso põe 1,2x acima)
    assert r["proposta"]["tabela"] == [[0.0, 0.0], [0.05, 0.425], [0.1, 0.85], [0.15, 1.275], [0.25, 2.125],
                                       [0.5, 4.25], [0.75, 6.375], [1.0, 8.5]]
    assert r["proposta"]["decel_max_carla"] == 8.5 and r["proposta"]["valida"]
    cf = r["conferencia"]
    assert cf["pedido_m_s2"] == mf.config.FRENAGEM_CONFERENCIA_DECEL == 7.0
    assert cf["pedal"] == pytest.approx(7.0 / 8.5, abs=1e-3) and cf["ok"]
    assert chamadas[-2][chamadas[-2].index("--freio") + 1] == "%.4f" % cf["pedal"]
    pi = r["parcial_informativo"]
    assert pi["pedido_m_s2"] == mf.config.AEB_DECEL_PARCIAL
    assert pi["pedal"] == pytest.approx(4.0 / 8.5, abs=1e-3)
    assert chamadas[-1][chamadas[-1].index("--freio") + 1] == "%.4f" % pi["pedal"]
    txt = (tmp_path / "resumo.txt").read_text(encoding="utf-8")
    assert "DECEL_MAX_CARLA = 8.50" in txt and "não aplicada ao config.py" in txt
    assert "máquina (início)" in txt and "faixa crível" in txt and "artefato" in txt
    assert "conferência da tabela" in txt and "pedido parcial da ECU (informativo)" in txt


def test_conferencia_fora_da_tolerancia_pede_decisao(tmp_path):
    """O pedal da tabela para 7 m/s² dá 5 m/s² (29 % abaixo; tolerância 15 %) -> 5."""
    rodar, _ = rodar_falso(lambda b: 8.5 * b, fora_da_matriz=lambda b: 5.0)
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == mf.DECIDIR
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    assert r["conferencia"]["ok"] is False and "conferência" in r["resultado"]


def test_conferencia_dentro_da_tolerancia(tmp_path):
    rodar, _ = rodar_falso(lambda b: 8.5 * b, fora_da_matriz=lambda b: 7.8)    # +11 %
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == 0


def test_pedido_parcial_fora_do_alcance_e_so_informativo(tmp_path):
    """Como no CARLA: o pedido de 4 m/s² sai a 5,34 (+33 %, piso do acelerador zero). O
    resultado não muda (rc 0), mas o relatório mostra o otimismo."""
    rodar, _ = rodar_falso(lambda b: 8.5 * b, fora_da_matriz=lambda b: 5.34 if b < 0.6 else 7.2)
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == 0
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    assert r["conferencia"]["ok"] and r["parcial_informativo"]["ok"] is False
    assert r["parcial_informativo"]["obtida_m_s2"] == 5.34
    txt = (tmp_path / "resumo.txt").read_text(encoding="utf-8")
    assert "+33.5 %" in txt and "otimista" in txt


def test_tabela_que_satura_pede_decisao(tmp_path):
    """Pedal 0,75 e 1 com a mesma desaceleração (limite do pneu): a tabela não cresce -> 5."""
    rodar, _ = rodar_falso(lambda b: min(8.0 * b, 6.0))
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == mf.DECIDIR
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    assert r["proposta"]["valida"] is False and "PARAR E DECIDIR" in r["resultado"]


def test_desaceleracao_abaixo_do_minimo_pede_decisao(tmp_path):
    rodar, _ = rodar_falso(lambda b: 5.0 * b)
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == mf.DECIDIR
    assert "rever os TTCs" in (tmp_path / "resumo.txt").read_text(encoding="utf-8")


def test_execucao_que_falha_da_1(tmp_path):
    rodar, _ = rodar_falso(lambda b: 8.0 * b, {(80.0, 1.0): 1})
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == 1


def test_recusa_do_run_interrompe_a_matriz(tmp_path):
    rodar, chamadas = rodar_falso(lambda b: 8.0 * b, {(50.0, 0.05): 3})
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == 3
    assert len(chamadas) == 1
    assert "interrompida" in (tmp_path / "resumo.txt").read_text(encoding="utf-8")


def test_matriz_pela_linha_de_comando(tmp_path):
    rodar, chamadas = rodar_falso(lambda b: 8.0 * b)
    assert mf.main(["--saida", str(tmp_path), "--matriz", "50:0.5,50:1"], rodar=rodar) == 0
    assert len(chamadas) == 4          # os 2 pontos, a conferência e o parcial informativo
