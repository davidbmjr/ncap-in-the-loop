"""ncap/dbc/radar.dbc (Etapa 4): o subconjunto transcrito confere com o DBC original e com o PDF.

Os três arquivos ficam FORA do git (licença em aberto): sem eles, os testes pulam com aviso.
  - comparação sinal a sinal com o DBC original da Continental: ID, nome, DLC, bits, ordem de
    bytes, signed, escala e offset IDÊNTICOS. As divergências aceitas (o PDF v1.12 prevalece)
    estão listadas aqui, uma a uma: qualquer outra reprova;
  - o 0x201 contra a Tab. 11 do PDF (ncap/dbc/radar_pdf_0x201.json; no PDF, o "Start" é o bit
    menos significativo; no DBC Motorola, é o mais significativo);
  - o radar.dbc é ignorado pelo git e não está no índice.
RADAR_DBC_PATH troca o radar.dbc (mutantes do validacao/etapa-4.sh).
"""
import json
import os
import pathlib
import subprocess
import warnings

import cantools
import pytest

from ncap import config

REPO = pathlib.Path(__file__).resolve().parents[2]
IDS = (0x201, 0x60A, 0x60B, 0x60C, 0x60D, 0x700)

# Divergências aceitas, original -> nosso (PDF v1.12). Mudam o layout:
DLC_ACEITO = {0x700: (3, 4)}                       # Tab. 24: CountryCode (bit 24) e ExtendedRange (bit 25)
SO_NO_NOSSO = {
    0x201: {"RadarState_Voltage_Error", "RadarState_Temporary_Error", "RadarState_Temperature_Error",
            "RadarState_Interference", "RadarState_Persistent_Error"},       # §7.1, Tab. 11
    0x700: {"Version_CountryCode", "Version_ExtendedRange"},                  # §7.7, Tab. 24
}
# Não mudam o layout (faixa, unidade, enum, ciclo):
FAIXA_ACEITA = {
    ("RadarState_SortIndex", "minimum"): (None, 0), ("RadarState_SortIndex", "maximum"): (None, 7),  # Tab. 11
    ("Obj_InterfaceVersion", "maximum"): (16, 15),          # Tab. 39 (4 bits)
    ("Obj_OrientationAngle", "maximum"): (229.2, 180),      # Tab. 46
    ("Version_MajorRelease", "maximum"): (256, 255),        # 8 bits (o PDF e o original dizem 256)
    ("Version_MinorRelease", "maximum"): (256, 255),
    ("Version_PatchLevel", "maximum"): (256, 255),
}
UNIDADE_ACEITA = {"RadarState_MaxDistanceCfg": (None, "m"),   # Tab. 11
                  "Obj_NofObjects": ("1", None)}              # Tab. 39: sem unidade
ENUM_ACEITO = {   # (sinal, valor): (original, nosso), comparando em minúsculas e sem espaços
    ("RadarState_NVMReadStatus", 0): ("pending", "failed"),            # Tab. 11
    ("RadarState_SortIndex", 0): (None, "nosorting"),                  # Tab. 11
    ("RadarState_SortIndex", 1): (None, "sortedbyrange"),
    ("RadarState_SortIndex", 2): (None, "sortedbyrcs"),
    ("Obj_DynProp", 4): ("crossingrigth", "crossingright"),            # Tab. 41
}
SEM_ENUM_NO_NOSSO = {"Obj_DistLong_rms", "Obj_DistLat_rms", "Obj_VrelLong_rms", "Obj_VrelLat_rms",
                     "Obj_ArelLong_rms", "Obj_ArelLat_rms", "Obj_Orientation_rms"}   # Tab. 45 é tabela, não enum
CICLO_ACEITO = {0x201: (50, 1000)}   # §7.1: "once per second"


def _arquivo(caminho, o_que):
    p = REPO / caminho
    if not p.exists():
        msg = "%s ausente (%s; fora do git, copie à mão): teste pulado" % (caminho, o_que)
        warnings.warn(msg)
        pytest.skip(msg)
    return p


@pytest.fixture(scope="module")
def nosso():
    caminho = os.environ.get("RADAR_DBC_PATH") or str(_arquivo(config.DBC_RADAR, "DBC do radar"))
    return cantools.database.load_file(caminho, strict=False)   # o estrito tem teste próprio


@pytest.fixture(scope="module")
def original():
    p = _arquivo(config.DBC_RADAR_ORIGINAL, "DBC original da Continental")
    return cantools.database.load_file(str(p), encoding="cp1252", strict=False)


def _norm(texto):
    return None if texto is None else str(texto).lower().replace(" ", "").replace("²", "2")


def _enum(sinal):
    return {int(k): _norm(v) for k, v in (sinal.choices or {}).items() if "reserved" not in _norm(v)}


def lsb(sinal):
    """Bit menos significativo de um sinal Motorola (a numeração do "Start" do PDF)."""
    bit = sinal.start
    for _ in range(sinal.length - 1):
        bit = bit - 1 if bit % 8 else bit + 15
    return bit


def test_lsb_converte_o_start_do_dbc_no_do_pdf(original):
    m = original.get_message_by_frame_id(0x201)
    assert lsb(m.get_signal_by_name("RadarState_MaxDistanceCfg")) == 22   # 15|10 -> Start 22 (Tab. 11)
    assert lsb(m.get_signal_by_name("RadarState_RadarPowerCfg")) == 39    # 25|3 -> Start 39


def test_carrega_no_modo_estrito(nosso):
    caminho = os.environ.get("RADAR_DBC_PATH") or str(REPO / config.DBC_RADAR)
    cantools.database.load_file(caminho, strict=True)     # sinais sem sobreposição e dentro do DLC


def test_so_as_mensagens_do_subconjunto(nosso):
    assert sorted(m.frame_id for m in nosso.messages) == sorted(IDS)


def divergencias(original, nosso):
    """Lista de divergências não aceitas, uma por linha (vazia = conforme)."""
    erros = []
    for m in nosso.messages:
        mo = original.get_message_by_frame_id(m.frame_id)
        fid = "0x%03X" % m.frame_id
        if mo.name != m.name:
            erros.append("%s nome %s x %s" % (fid, mo.name, m.name))
        if mo.length != m.length and DLC_ACEITO.get(m.frame_id) != (mo.length, m.length):
            erros.append("%s DLC %d x %d" % (fid, mo.length, m.length))
        if mo.cycle_time != m.cycle_time and m.frame_id not in CICLO_ACEITO and mo.cycle_time is not None:
            erros.append("%s ciclo %s x %s" % (fid, mo.cycle_time, m.cycle_time))
        so = {s.name: s for s in mo.signals}
        sn = {s.name: s for s in m.signals}
        if set(so) - set(sn):
            erros.append("%s sinais do original faltando: %s" % (fid, sorted(set(so) - set(sn))))
        if set(sn) - set(so) != SO_NO_NOSSO.get(m.frame_id, set()):
            erros.append("%s sinais novos não aceitos: %s" % (fid, sorted(set(sn) - set(so))))
        for nome in sorted(set(so) & set(sn)):
            a, b = so[nome], sn[nome]
            for campo in ("start", "length", "byte_order", "is_signed", "scale", "offset"):
                if getattr(a, campo) != getattr(b, campo):
                    erros.append("%s %s %s: %r x %r" % (fid, nome, campo, getattr(a, campo), getattr(b, campo)))
            for campo in ("minimum", "maximum"):
                va, vb = getattr(a, campo), getattr(b, campo)
                if va != vb and FAIXA_ACEITA.get((nome, campo)) != (va, vb):
                    erros.append("%s %s %s: %r x %r" % (fid, nome, campo, va, vb))
            ua, ub = _norm(a.unit) or None, _norm(b.unit) or None
            if ua != ub and tuple(_norm(x) for x in UNIDADE_ACEITA.get(nome, (0, 0))) != (ua, ub):
                erros.append("%s %s unidade %r x %r" % (fid, nome, a.unit, b.unit))
            if nome in SEM_ENUM_NO_NOSSO and not b.choices:
                continue
            ea, eb = _enum(a), _enum(b)
            for valor in sorted(set(ea) | set(eb)):
                if ea.get(valor) != eb.get(valor) and ENUM_ACEITO.get((nome, valor)) != (ea.get(valor), eb.get(valor)):
                    erros.append("%s %s enum %d: %r x %r" % (fid, nome, valor, ea.get(valor), eb.get(valor)))
    return erros


def test_sinal_a_sinal_identico_ao_original_fora_as_divergencias_listadas(original, nosso):
    assert divergencias(original, nosso) == []


def test_novos_sinais_nao_se_sobrepoem_e_cabem_na_mensagem(nosso):
    for m in nosso.messages:
        bits = []
        for s in m.signals:
            b = s.start
            for _ in range(s.length):
                bits.append(b)
                b = b - 1 if b % 8 else b + 15
        assert len(bits) == len(set(bits)), m.name
        assert max(bits) < 8 * m.length, m.name


def test_0x201_conforme_a_tab_11_do_pdf(nosso):
    pdf = json.loads(_arquivo(config.PDF_RADAR_0X201, "Tab. 11 do PDF transcrita").read_text(encoding="utf-8"))
    m = nosso.get_message_by_frame_id(pdf["id"])
    assert m.cycle_time == pdf["ciclo_ms"] == config.RADAR_CICLO_ESTADO_MS
    assert {s.name for s in m.signals} == set(pdf["sinais"])
    for nome, esp in pdf["sinais"].items():
        s = m.get_signal_by_name(nome)
        assert (lsb(s), s.length, s.byte_order, s.is_signed) == (esp["start"], esp["len"], pdf["ordem"], False), nome
        assert (s.scale, s.offset, s.minimum, s.maximum) == (esp["res"], esp["offset"], esp["min"], esp["max"]), nome
        assert (s.unit or "") == esp["unidade"], nome


def test_ciclos_do_dbc_iguais_aos_do_config(nosso):
    for m in nosso.messages:
        esperado = config.RADAR_CICLO_ESTADO_MS if m.frame_id in (0x201, 0x700) else config.RADAR_CICLO_OBJETOS_MS
        assert m.cycle_time == esperado, m.name
    lo, hi = config.RADAR_CICLO_OBJETOS_FAIXA_MS
    assert lo <= config.RADAR_CICLO_OBJETOS_MS <= hi


def _git(*args, **kw):
    return subprocess.run(["git"] + list(args), cwd=REPO, capture_output=True, text=True, **kw)


@pytest.mark.parametrize("caminho", [config.DBC_RADAR, config.PDF_RADAR_0X201])
def test_fora_do_git(caminho):
    if _git("rev-parse", "--git-dir").returncode != 0:
        pytest.skip("fora de um repositório git")
    assert _git("check-ignore", "-q", "--no-index", caminho).returncode == 0, "%s não é ignorado" % caminho
    assert _git("ls-files", caminho).stdout.strip() == "", "%s está versionado" % caminho
