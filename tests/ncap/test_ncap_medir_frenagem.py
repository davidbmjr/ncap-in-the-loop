"""ncap/medir_frenagem.py (Etapa 6) com um run.main falso: matriz, proposta da tabela e códigos."""
import json

from carregar_ncap import carregar

mf = carregar("medir_frenagem", "MEDIR_FRENAGEM_PATH")


def rodar_falso(decel_por_pedal, rc_por_ponto=None):
    chamadas = []

    def rodar(argv):
        chamadas.append(argv)
        v = float(argv[argv.index("--velocidade") + 1])
        b = float(argv[argv.index("--freio") + 1])
        rc = (rc_por_ponto or {}).get((v, b), 0)
        if rc in (3, 9):
            return rc                                   # recusou antes de rodar: sem JSON
        d = decel_por_pedal(b)
        f = {"ok": rc == 0, "motivo": None if rc == 0 else "falhou", "velocidade_kmh": v, "freio": b,
             "mfdd_m_s2": d, "decel_media_90_10_m_s2": d * 0.97, "decel_pico_100ms_m_s2": d * 1.02,
             "distancia_parada_m": 10.0, "tempo_parada_s": 2.0, "subida_ate_metade_s": 0.05}
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as fh:
            json.dump({"frenagem": f}, fh)
        return rc
    return rodar, chamadas


def test_matriz_completa_propoe_a_tabela_a_50_kmh(tmp_path):
    rodar, chamadas = rodar_falso(lambda b: 8.5 * b)
    rc = mf.main(["--saida", str(tmp_path)], rodar=rodar)
    assert rc == 0 and len(chamadas) == len(mf.config.FRENAGEM_MATRIZ)
    assert all("--sem-ponte" in a and "--sem-radar" in a and "frenagem" in a for a in chamadas)
    r = json.loads((tmp_path / "resumo.json").read_text(encoding="utf-8"))
    assert r["proposta"]["tabela"] == [[0.0, 0.0], [0.25, 2.125], [0.5, 4.25], [0.75, 6.375], [1.0, 8.5]]
    assert r["proposta"]["decel_max_carla"] == 8.5 and r["proposta"]["valida"]
    txt = (tmp_path / "resumo.txt").read_text(encoding="utf-8")
    assert "DECEL_MAX_CARLA = 8.50" in txt and "não aplicada ao config.py" in txt
    assert "máquina (início)" in txt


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
    rodar, chamadas = rodar_falso(lambda b: 8.0 * b, {(50.0, 0.25): 3})
    assert mf.main(["--saida", str(tmp_path)], rodar=rodar) == 3
    assert len(chamadas) == 1
    assert "interrompida" in (tmp_path / "resumo.txt").read_text(encoding="utf-8")


def test_matriz_pela_linha_de_comando(tmp_path):
    rodar, chamadas = rodar_falso(lambda b: 8.0 * b)
    assert mf.main(["--saida", str(tmp_path), "--matriz", "50:0.5,50:1"], rodar=rodar) == 0
    assert len(chamadas) == 2
