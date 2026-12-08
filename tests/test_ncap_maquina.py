"""Estado de energia da máquina, com uma árvore sysfs falsa."""
import pytest

from carregar_ncap import carregar

maquina = carregar("maquina", "MAQUINA_PATH")


def escrever(raiz, caminho, texto):
    p = raiz / caminho
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto + "\n")


def fonte(raiz, nome, **attrs):
    for k, v in attrs.items():
        escrever(raiz, "sys/class/power_supply/%s/%s" % (nome, k), str(v))


@pytest.fixture
def notebook(tmp_path):
    fonte(tmp_path, "ADP0", type="Mains", online=1)
    fonte(tmp_path, "BAT0", type="Battery", status="Not charging", capacity=76)
    # mouse sem fio: bateria com scope=Device, descarregando
    fonte(tmp_path, "hidpp_battery_0", type="Battery", scope="Device", online=1,
          status="Discharging", capacity=34)
    cpu = "sys/devices/system/cpu/cpu0/cpufreq/"
    escrever(tmp_path, cpu + "scaling_governor", "performance")
    escrever(tmp_path, cpu + "scaling_driver", "amd-pstate-epp")
    escrever(tmp_path, cpu + "energy_performance_preference", "balance_power")
    escrever(tmp_path, "sys/firmware/acpi/platform_profile", "balanced")
    escrever(tmp_path, "proc/cpuinfo", "processor\t: 0\nmodel name\t: CPU de Teste 9000\n")
    return tmp_path


def test_na_tomada(notebook):
    e = maquina.estado(notebook, comando_perfil=None)
    assert e["fonte"] == "tomada"
    assert e["governor"] == "performance"
    assert e["driver"] == "amd-pstate-epp"
    assert e["epp"] == "balance_power"
    assert e["platform_profile"] == "balanced"
    assert e["perfil"] is None
    assert e["cpu"] == "CPU de Teste 9000"


def test_bateria_do_mouse_e_ignorada(notebook):
    e = maquina.energia(notebook, comando_perfil=None)
    assert [b["nome"] for b in e["baterias"]] == ["BAT0"]
    assert e["baterias"][0] == {"nome": "BAT0", "status": "Not charging", "capacidade_pct": 76}


def test_notebook_na_bateria_com_mouse_ligado(notebook):
    fonte(notebook, "ADP0", online=0)
    fonte(notebook, "BAT0", status="Discharging")
    e = maquina.energia(notebook, comando_perfil=None)
    assert e["fonte"] == "bateria"   # o online=1 do mouse não conta como tomada


def test_arquivos_faltando_viram_none(tmp_path):
    e = maquina.estado(tmp_path, comando_perfil=None)
    assert e["fonte"] == "desconhecida"
    assert e["baterias"] == []
    assert e["governor"] is None and e["epp"] is None and e["cpu"] is None


def test_perfil_por_comando(notebook, tmp_path):
    e = maquina.energia(notebook, comando_perfil=["echo", "power-saver"])
    assert e["perfil"] == "power-saver"
    assert maquina.energia(notebook, comando_perfil=["false"])["perfil"] is None
    assert maquina.energia(notebook, comando_perfil=["nao-existe-xyz"])["perfil"] is None


def test_mudancas_e_descricao(notebook):
    antes = maquina.estado(notebook, comando_perfil=None)
    fonte(notebook, "ADP0", online=0)
    fonte(notebook, "BAT0", capacity=75)
    depois = maquina.estado(notebook, comando_perfil=None)
    assert maquina.mudancas(antes, depois) == [("fonte", "tomada", "bateria")]
    linha = maquina.descrever(antes)
    assert linha.startswith("tomada | bateria 76% Not charging | governor performance")
    assert "epp balance_power" in linha
