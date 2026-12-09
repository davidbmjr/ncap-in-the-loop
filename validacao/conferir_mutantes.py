"""Confere, sem CARLA, que os mutantes dos validacao/etapa-N.sh ainda se aplicam ao código atual.

Cada ``mutante ORIGEM DESTINO "TRECHO" "TROCA"`` dos etapa-N.sh exige que o TRECHO apareça
EXATAMENTE uma vez na ORIGEM; senão a cópia do etapa-N.sh usada na regressão falha com
"mutação inválida". Este script extrai TODAS as chamadas (inclusive as feitas por funções que
repassam "$2" "$3" ao mutante, como o dbc_negativo do etapa-4.sh), avalia os argumentos com o
próprio bash (aspas, várias linhas, ${WORK}) e confere cada trecho.

Cadeias: quando a ORIGEM é um arquivo do ${WORK} (saída de um mutante anterior), o conteúdo
vem da mutação anterior, como no script real.

Nunca pula em silêncio: toda linha com a palavra "mutante" (fora a definição e os comentários)
tem que cair numa chamada analisada; a que não cair, ou que o bash não conseguir avaliar,
é listada e o script sai com 1.

Uso:  python validacao/conferir_mutantes.py [validacao/etapa-1.sh ...]   (padrão: etapa-1..7 e demos)
Saída: 0 tudo certo; 1 trecho ausente/repetido ou chamada não analisada.
"""
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = "/WORK_MUTANTES"
PADRAO = ["validacao/etapa-%d.sh" % n for n in (1, 2, 3, 4, 5, 6, 7)] + ["validacao/demos.sh"]
# funções auxiliares que um wrapper pode chamar: viram no-op
STUBS = "\n".join("%s() { :; }" % f for f in (
    "negativo_pytest", "negativo", "esperar", "pytest_com", "falha", "ok", "pulado", "so_falha"))
MUTANTE_STUB = r'''mutante() { printf 'MUTANTE\0%d\0' "$#"; for a in "$@"; do printf '%s\0' "$a"; done; }'''
DEF_MUTANTE = re.compile(r"^\s*mutante\s*\(\)\s*\{")
# "mutante" na posição de comando (no texto de uma mensagem, não conta)
CHAMADA = re.compile(r"(^\s*|[;&|]\s*|\$\(\s*|\b(then|do|else)\s+)mutante\s")
DEF_FUNCAO = re.compile(r"^\s*([A-Za-z_][A-Za-z_0-9]*)\s*\(\)\s*\{")


def sintaxe_ok(texto):
    # bytes: a mensagem de erro do bash -n pode cortar um caractere UTF-8 no meio (só o código importa)
    r = subprocess.run(["bash", "-n"], input=texto.encode("utf-8"), capture_output=True)
    return r.returncode == 0


def comando_completo(linhas, i):
    """Junta linhas a partir de i até formar um comando completo (bash -n). Devolve (texto, fim)."""
    for j in range(i, min(i + 60, len(linhas))):
        texto = "\n".join(linhas[i:j + 1])
        if texto.rstrip().endswith("\\"):
            continue
        if sintaxe_ok(texto + "\n"):
            return texto, j
    return None, i


def funcao_completa(linhas, i):
    """Definição de função começando em i, até o "}" que fecha (bash -n)."""
    return comando_completo(linhas, i)


def avaliar(texto, prefixo=""):
    """Roda o texto no bash com o mutante falso. Devolve [(argumentos)] ou levanta ValueError."""
    programa = "set -u\nWORK=%s\nPY=python\nEVID=/EVID\nREPO=%s\n%s\n%s\n%s\n%s\n" % (
        WORK, REPO, STUBS, MUTANTE_STUB, prefixo, texto)
    r = subprocess.run(["bash", "-c", programa], capture_output=True, cwd=REPO)
    if r.returncode != 0:
        raise ValueError("bash saiu com %d: %s" % (r.returncode, r.stderr.decode(errors="replace").strip()))
    partes = r.stdout.split(b"\0")
    chamadas, k = [], 0
    while k < len(partes) - 1:
        if partes[k] != b"MUTANTE":
            raise ValueError("saída inesperada do mutante falso")
        n = int(partes[k + 1])
        chamadas.append([p.decode("utf-8") for p in partes[k + 2:k + 2 + n]])
        k += 2 + n
    return chamadas


def analisar(script):
    """Devolve (chamadas, erros). chamada = dict(linha, origem, destino, trecho, troca)."""
    caminho = os.path.join(REPO, script)
    linhas = open(caminho, encoding="utf-8").read().split("\n")
    erros, cobertas = [], set()
    # 1. wrappers: funções (fora o próprio mutante) cujo corpo chama o mutante
    wrappers, defs = {}, []
    i = 0
    while i < len(linhas):
        m = DEF_FUNCAO.match(linhas[i])
        if m and not DEF_MUTANTE.match(linhas[i]):
            texto, fim = funcao_completa(linhas, i)
            if texto is None:
                i += 1
                continue
            if any(CHAMADA.search(l) for l in texto.split("\n")[1:]):
                wrappers[m.group(1)] = (i, fim)
                defs.append(texto)
                cobertas.update(range(i, fim + 1))
            i = fim + 1
            continue
        i += 1
    prefixo = "\n".join(defs)
    # 2. chamadas diretas e chamadas dos wrappers, na ordem do arquivo
    nomes = ["mutante"] + sorted(wrappers)
    inicio = re.compile(r"^\s*(%s)\s" % "|".join(re.escape(n) for n in nomes))
    chamadas = []
    i = 0
    while i < len(linhas):
        if i in cobertas or not inicio.match(linhas[i]) or DEF_MUTANTE.match(linhas[i]):
            i += 1
            continue
        texto, fim = comando_completo(linhas, i)
        if texto is None:
            erros.append("%s:%d: comando incompleto (não analisado): %s" % (script, i + 1, linhas[i].strip()))
            i += 1
            continue
        cobertas.update(range(i, fim + 1))
        try:
            achadas = avaliar(texto, prefixo)
        except ValueError as e:
            erros.append("%s:%d: não analisado (%s): %s" % (script, i + 1, e, linhas[i].strip()))
            i = fim + 1
            continue
        if not achadas:
            erros.append("%s:%d: nenhuma chamada ao mutante saiu da avaliação: %s" % (script, i + 1, linhas[i].strip()))
        for a in achadas:
            if len(a) != 4:
                erros.append("%s:%d: mutante com %d argumentos (esperado 4)" % (script, i + 1, len(a)))
                continue
            chamadas.append({"linha": i + 1, "origem": a[0], "destino": a[1], "trecho": a[2], "troca": a[3]})
        i = fim + 1
    # 3. nenhuma linha com "mutante" fora das analisadas
    for n, l in enumerate(linhas):
        s = l.strip()
        if s.startswith("#") or DEF_MUTANTE.match(l) or n in cobertas:
            continue
        if CHAMADA.search(l):
            erros.append("%s:%d: linha com mutante fora das chamadas analisadas: %s" % (script, n + 1, s))
    return chamadas, erros


def conferir(script, chamadas):
    """Aplica as chamadas em ordem (cadeias pelo ${WORK}). Devolve a lista de problemas."""
    virtuais, problemas = {}, []
    for c in chamadas:
        origem = c["origem"]
        if origem.startswith(WORK + "/"):
            if origem not in virtuais:
                problemas.append("%s:%d: origem %s (do WORK) não foi gerada por um mutante anterior"
                                 % (script, c["linha"], origem))
                continue
            conteudo = virtuais[origem]
        else:
            caminho = origem if os.path.isabs(origem) else os.path.join(REPO, origem)
            if not os.path.exists(caminho):
                problemas.append("%s:%d: origem %s não existe" % (script, c["linha"], origem))
                continue
            conteudo = open(caminho, encoding="utf-8").read()
        n = conteudo.count(c["trecho"])
        if n != 1:
            primeira = c["trecho"].strip().split("\n")[0][:90]
            problemas.append("%s:%d: %s: trecho aparece %d vez(es): %r" % (script, c["linha"], origem, n, primeira))
            continue
        if c["destino"].startswith(WORK + "/"):
            virtuais[c["destino"]] = conteudo.replace(c["trecho"], c["troca"])
    return problemas


def main(argv=None):
    scripts = (argv if argv is not None else sys.argv[1:]) or PADRAO
    total_problemas = 0
    for script in scripts:
        chamadas, erros = analisar(script)
        problemas = conferir(script, chamadas)
        origens = sorted({c["origem"] for c in chamadas if not c["origem"].startswith(WORK)})
        print("%s: %d chamadas ao mutante lidas (%d linhas 'mutante ' no texto), origens: %s" % (
            script, len(chamadas), sum(1 for l in open(os.path.join(REPO, script), encoding="utf-8")
                                       if re.match(r"^\s*mutante\s", l)), ", ".join(origens)))
        for e in erros + problemas:
            print("  [FALHA] %s" % e)
        if not erros and not problemas:
            print("  [OK] todos os trechos aparecem exatamente 1 vez na origem atual")
        total_problemas += len(erros) + len(problemas)
    print("RESULTADO: %s" % ("tudo certo" if total_problemas == 0 else "%d problema(s)" % total_problemas))
    return 0 if total_problemas == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
