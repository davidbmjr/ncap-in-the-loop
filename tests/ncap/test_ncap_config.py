"""ncap/config.py e ncap/barramento.py, sem CARLA nem vcan."""
import os
import pathlib
import re

import pytest

from carregar_ncap import carregar
from ncap import config


barramento = carregar("barramento", "BARRAMENTO_PATH")

REPO = pathlib.Path(__file__).resolve().parents[2]
# outra versão do config.py, só para a leitura do fonte (negativos do validacao/etapa-1.sh)
CONFIG_FONTE = pathlib.Path(os.environ.get("CONFIG_PATH", REPO / "ncap" / "config.py"))

# constantes que são escolha nossa: precisam da marca PROPOSTA
PROPOSTAS = ("TIMEOUT_S", "PASSO_S", "PASSOS_MEDICAO", "AQUECIMENTO_PASSOS", "REGRA_PASSO",
             "CONTADOR_MAX", "CRITERIO_LACO", "TOL_PERIODO", "TOL_VELOCIDADE_LSB", "PASSOS_VELOCIDADE",
             "VELOCIDADE_MIN_TESTE_KMH",
             "EGO_BLUEPRINT", "ACELERADOR_ANDANDO", "SPAWN_INDICE", "RETA_DISTANCIA_M", "RETA_PASSO_M",
             "VELOCIDADE_ANDANDO_KMH", "PILOTO_KP", "RETA_MARGEM_M", "RETA_DESVIO_MAX_GRAUS",
             "PILOTO_KI", "PILOTO_ACEL_MAX", "PILOTO_FREIO_MAX", "PILOTO_INTEGRAL_MAX",
             "CCRS_TOL_GUINADA_GRAUS_S", "CCRS_VELOCIDADE_PADRAO_KMH", "CCRS_SETPOINT_ACIMA_KMH",
             "CCRS_ALVO_BLUEPRINT", "CCRS_ALVO_FREIO_DE_MAO", "CCRS_A_ACEL", "CCRS_T_ESTAB_S", "CCRS_FOLGA_M",
             "CCRS_COMPRIMENTOS_M", "CCRS_TETO_EXTRA_S", "CCRS_PARADO_KMH", "REPETICOES_N",
             "REPETICAO_TOL_KMH", "REPETICAO_TOL_PASSOS",
             # Etapa 4: radar
             "RADAR_CICLO_OBJETOS_MS", "RADAR_AZIMUTE_GRAUS", "RADAR_POSICAO", "RADAR_RCS_DBM2",
             "RADAR_PARADO_M_S", "RADAR_INTERFACE_VERSION", "RADAR_SORT_INDEX", "RADAR_VERSAO_EXTENDED_RANGE",
             "RADAR_VERSAO_COUNTRY_CODE", "TOL_RADAR",
             # fix/light-state
             "PERIODO_LEITURA_LUZES_MS",
             # feat/gravacao-replay
             "VISUAL_TEXTO_PASSOS", "VISUAL_SEGURAR_S", "VISUAL_CAMERA", "VISUAL_TEXTO_ALTURA_M",
             "VISUAL_VREL_MIN_M_S", "REPLAY_ANTES_DO_T0_S", "REPLAY_MARCA_ACIMA_M", "REPLAY_MARCA_S",
             # Etapa 5: ECU de AEB
             "AEB_TTC_ALERTA_S", "AEB_TTC_PARCIAL_S", "AEB_DECEL_PARCIAL", "AEB_TTC_TOTAL_S", "AEB_DECEL_TOTAL",
             "AEB_CORREDOR_MEIA_M", "AEB_CONFIRMAR_CICLOS", "AEB_COAST_CICLOS", "AEB_PERDA_PERTO_M",
             "AEB_RADAR_AUSENTE_CICLOS", "AEB_V_MIN_KMH", "AEB_V_PARADO_KMH", "AEB_SEGURAR_PARADO_S",
             "AEB_MEDIANA_ACEL", "AEB_STATUS_A_CADA",
             # Etapa 6: malha fechada
             "ECU_TIMEOUT_S", "ECU_PRONTA_TIMEOUT_S", "ECU_SILENCIO_S", "ECU_DRENO_FINAL_S", "FREIO_DECEL_TABELA",
             "DECEL_MAX_CARLA", "DECEL_MAX_MINIMA", "FRENAGEM_SEGURAR_S", "FRENAGEM_PARADO_KMH",
             "FRENAGEM_TETO_S", "FRENAGEM_DECEL_ESTIMADA_MIN", "FRENAGEM_DECEL_ESTIMADA_POR_PEDAL",
             "FRENAGEM_MATRIZ", "FRENAGEM_TOL_REL", "FRENAGEM_FAIXA_FIM_KMH", "FRENAGEM_CONFERENCIA_KMH",
             "FRENAGEM_CONFERENCIA_TOL_REL", "ARTEFATO_FRENAGEM_KMH", "DECEL_CARRO_REAL",
             "FRENAGEM_CONFERENCIA_DECEL", "DECEL_MAX_CARLA_PIOR",
             # Etapa 7: matriz
             "MATRIZ_ECUS", "MATRIZ_TIMEOUT_CASO_S", "MATRIZ_TOLERANCIAS_DA_BANCADA")
# Etapa 4: constantes do radar que vêm do PDF (citam a seção ou a tabela na mesma linha)
DO_PDF_RADAR = ("RADAR_CICLO_OBJETOS_FAIXA_MS", "RADAR_CICLO_ESTADO_MS", "RADAR_MAX_OBJETOS",
                "RADAR_MEAS_COUNTER_MODULO", "RADAR_ALCANCE_M", "RADAR_VERSAO")


def test_tipos_e_faixas():
    assert isinstance(config.PORTA, int) and 0 < config.PORTA < 65536
    assert config.MAPA == "Town04"
    assert config.EGO_ROLE_NAME == "hero"
    assert 0.0 < config.ACELERADOR_ANDANDO <= 1.0
    assert config.PASSOS_MEDICAO > config.AQUECIMENTO_PASSOS >= 0
    assert config.PASSOS_MEDICAO >= 5000, "p99 de poucas amostras varia demais (Etapa 1)"


def test_passo_e_um_dos_passos_da_regra():
    limites = [lim for lim, _ in config.REGRA_PASSO]
    assert limites == sorted(limites)
    assert config.PASSO_S in [passo for _, passo in config.REGRA_PASSO]
    for limite, passo in config.REGRA_PASSO:
        assert limite < passo, "o limite do p99 tem que deixar folga dentro do passo"


def test_barramentos_tem_veiculo_e_radar():
    assert set(config.BARRAMENTOS) == {"vcan", "valuecan"}
    assert config.BARRAMENTOS["vcan"] == {"veiculo": "vcan0", "radar": "vcan2"}
    for canais in config.BARRAMENTOS.values():
        assert set(canais) == {"veiculo", "radar"}


def test_escolhas_nossas_estao_marcadas_como_proposta():
    linhas = CONFIG_FONTE.read_text(encoding="utf-8").splitlines()
    for nome in PROPOSTAS:
        idx = next(i for i, l in enumerate(linhas) if re.match(r"%s\s*=" % nome, l))
        # na própria linha, ou no bloco de comentário logo acima (sem linha no meio)
        bloco = [linhas[idx]]
        i = idx - 1
        while i >= 0 and linhas[i].lstrip().startswith("#"):
            bloco.append(linhas[i])
            i -= 1
        assert any("PROPOSTA" in l for l in bloco), "%s sem a marca PROPOSTA" % nome


class FakeBus:
    abertos = []

    def __init__(self, interface, channel, falha_no_shutdown=False):
        self.interface, self.channel = interface, channel
        self.fechado = False
        FakeBus.abertos.append(self)

    def shutdown(self):
        self.fechado = True


def test_vcan_abre_vcan0_e_vcan2():
    FakeBus.abertos = []
    b = barramento.abrir("vcan", fabrica=FakeBus)
    assert {p: (x.interface, x.channel) for p, x in b.items()} == {
        "veiculo": ("socketcan", "vcan0"), "radar": ("socketcan", "vcan2")}
    assert barramento.fechar(b) == []
    assert all(x.fechado for x in FakeBus.abertos)


def test_valuecan_ainda_nao_implementado():
    with pytest.raises(barramento.NaoImplementado, match="valuecan"):
        barramento.abrir("valuecan", fabrica=FakeBus)


def test_barramento_desconhecido():
    with pytest.raises(ValueError):
        barramento.abrir("pcan", fabrica=FakeBus)


def test_falha_ao_abrir_o_segundo_fecha_o_primeiro():
    FakeBus.abertos = []

    def fabrica(interface, channel):
        if channel == "vcan2":
            raise OSError("vcan2 não existe")
        return FakeBus(interface, channel)

    with pytest.raises(OSError):
        barramento.abrir("vcan", fabrica=fabrica)
    assert FakeBus.abertos and all(x.fechado for x in FakeBus.abertos)


def test_shutdown_que_falha_nao_impede_os_outros():
    class Ruim(FakeBus):
        def shutdown(self):
            raise OSError("já fechado")

    bons = FakeBus("socketcan", "vcan2")
    erros = barramento.fechar({"veiculo": Ruim("socketcan", "vcan0"), "radar": bons})
    assert len(erros) == 1 and bons.fechado


def test_constantes_do_radar_citam_o_pdf():
    linhas = CONFIG_FONTE.read_text(encoding="utf-8").splitlines()
    for nome in DO_PDF_RADAR:
        linha = next(l for l in linhas if re.match(r"%s\s*=" % nome, l))
        assert re.search(r"§|Tab\. \d+|Fig\. \d+", linha), "%s não cita o PDF" % nome
    lo, hi = config.RADAR_CICLO_OBJETOS_FAIXA_MS
    assert lo <= config.RADAR_CICLO_OBJETOS_MS <= hi
