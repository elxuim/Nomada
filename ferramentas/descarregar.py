"""Descarrega conteúdos para o Nomada (enciclopédias, guias, mapa, cursos).

Uso:
  ./descarregar.sh                 menu interativo
  ./descarregar.sh recomendado     descarrega a seleção recomendada
  ./descarregar.sh 1 4 9           descarrega os itens indicados
  ./descarregar.sh atualizar       procura versões novas do que já tens
  ./descarregar.sh lista           mostra o catálogo e sai
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)

DADOS = os.path.realpath(os.path.expanduser(
    os.environ.get("NOMADA_DADOS") or os.path.join(RAIZ, "dados")))
ZIM = os.path.join(DADOS, "zim")
MAPAS = os.path.join(DADOS, "mapas")
BIBLIOTECA_KIWIX = os.path.join(DADOS, "kiwix-biblioteca.xml")
KIWIX_BASE = "https://download.kiwix.org/zim"
PROTOMAPS_BUILDS = "https://build-metadata.protomaps.dev/builds.json"
PROTOMAPS_BASE = "https://build.protomaps.com"
KOLIBRI_VENV = os.path.join(RAIZ, ".kolibri")
KOLIBRI_HOME = os.path.join(DADOS, "kolibri")
KHAN_PT = "c3231d844f8d5bb1b4cbc6a7ddd91eb7"  # Khan Academy (Português - Portugal)
UA = {"User-Agent": "nomada/1.0"}

# Portugal continental, Madeira, Selvagens e Açores (oeste, centro, leste)
REGIOES_PORTUGAL = [
    (-9.75, 36.85, -6.10, 42.20),
    (-17.35, 32.35, -16.20, 33.15),
    (-16.10, 29.95, -15.80, 30.20),
    (-31.35, 39.30, -30.95, 39.80),
    (-28.95, 38.30, -26.95, 39.15),
    (-25.95, 36.85, -24.95, 37.95),
]

# (grupo, título, tipo, pasta kiwix, prefixo, tamanho aprox., recomendado)
CATALOGO = [
    ("Português", "Wikipédia em português (completa, com imagens)", "zim", "wikipedia", "wikipedia_pt_all_maxi", "19 GB", True),
    ("Português", "Wikipédia em português (sem imagens — alternativa mais leve)", "zim", "wikipedia", "wikipedia_pt_all_nopic", "6,6 GB", False),
    ("Português", "Wikilivros — manuais e livros didáticos", "zim", "wikibooks", "wikibooks_pt_all_maxi", "160 MB", True),
    ("Português", "Wikcionário — dicionário", "zim", "wiktionary", "wiktionary_pt_all_nopic", "350 MB", True),
    ("Português", "Wikivoyage — guia de viagem", "zim", "wikivoyage", "wikivoyage_pt_all_maxi", "55 MB", True),
    ("Português", "Wikisource — biblioteca de textos livres", "zim", "wikisource", "wikisource_pt_all_maxi", "1,6 GB", False),
    ("Português", "Projeto Gutenberg — livros em português", "zim", "gutenberg", "gutenberg_pt_all", "500 MB", True),
    ("Português", "iFixit — guias de reparação", "zim", "ifixit", "ifixit_pt_all", "3,4 GB", True),
    ("Inglês (essencial)", "WikiMed — enciclopédia médica", "zim", "other", "mdwiki_en_all_maxi", "2,1 GB", True),
    ("Inglês (essencial)", "Medicina (seleção da Wikipedia)", "zim", "wikipedia", "wikipedia_en_medicine_maxi", "1,7 GB", False),
    ("Inglês (essencial)", "Medicina de emergência e primeiros socorros (manuais)", "zim", "other", "zimgit-medicine_en", "67 MB", True),
    ("Inglês (essencial)", "Pós-catástrofe — sobrevivência e reconstrução", "zim", "other", "zimgit-post-disaster_en", "615 MB", True),
    ("Inglês (essencial)", "Água — obter e tratar água potável", "zim", "other", "zimgit-water_en", "20 MB", True),
    ("Inglês (essencial)", "Preparação e conservação de alimentos", "zim", "other", "zimgit-food-preparation_en", "93 MB", True),
    ("Inglês (essencial)", "Nós e cordas", "zim", "other", "zimgit-knots_en", "27 MB", True),
    ("Mapa", "Mapa de Portugal (continente, Madeira e Açores, até ao nível da rua)", "mapa", "", "portugal", "700 MB", True),
    ("Cursos", "Khan Academy em português de Portugal (Kolibri)", "kolibri", "", KHAN_PT, "8,8 GB", False),
]


# ---------------------------------------------------------------- utilidades

def obter(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def livre():
    os.makedirs(DADOS, exist_ok=True)
    return shutil.disk_usage(DADOS).free


def gb(n):
    return f"{n / 1e9:.1f} GB".replace(".", ",")


def para_bytes(texto):
    m = re.match(r"([\d.,]+)\s*([KMGT])", texto.replace(",", "."))
    if not m:
        return 0
    return int(float(m.group(1)) * 1024 ** "KMGT".index(m.group(2)) * 1024)


_listagens = {}


def versao_mais_recente(pasta, prefixo):
    """(nome do ficheiro, tamanho em texto) da versão mais recente na Kiwix."""
    if pasta not in _listagens:
        _listagens[pasta] = obter(f"{KIWIX_BASE}/{pasta}/").decode("utf-8", "replace")
    padrao = re.compile(r'href="(' + re.escape(prefixo) + r'_(\d{4}-\d{2})\.zim)".*?\s([\d.]+[KMGT])\s*$',
                        re.M)
    achados = sorted(padrao.findall(_listagens[pasta]), key=lambda t: t[1])
    if not achados:
        return None, None
    nome, _, tam = achados[-1]
    return nome, tam


def instalados(prefixo):
    if not os.path.isdir(ZIM):
        return []
    pad = re.compile(re.escape(prefixo) + r"_\d{4}-\d{2}\.zim$")
    return sorted(f for f in os.listdir(ZIM) if pad.match(f))


def descarregar_ficheiro(url, destino):
    """Descarrega com retoma (curl se existir; senão urllib)."""
    parte = destino + ".parte"
    if shutil.which("curl"):
        cmd = ["curl", "-L", "--fail", "--retry", "5", "--retry-delay", "5",
               "-C", "-", "-o", parte, url]
        if subprocess.call(cmd) != 0:
            raise RuntimeError("download falhou (podes voltar a correr para retomar)")
    else:
        inicio = os.path.getsize(parte) if os.path.exists(parte) else 0
        req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={inicio}-"})
        with urllib.request.urlopen(req, timeout=60) as r, open(parte, "ab" if inicio else "wb") as f:
            if inicio and r.status != 206:
                f.truncate(0)
            total = int(r.headers.get("Content-Length") or 0) + inicio
            feito = inicio
            while True:
                bloco = r.read(1 << 20)
                if not bloco:
                    break
                f.write(bloco)
                feito += len(bloco)
                if total:
                    sys.stdout.write(f"\r  {feito / 1e6:,.0f} / {total / 1e6:,.0f} MB")
                    sys.stdout.flush()
        print()
    return parte


def verificar_sha256(caminho, url):
    try:
        esperado = obter(url + ".sha256").decode().split()[0].lower()
    except Exception:
        print("  (sem soma de verificação disponível; a continuar)")
        return True
    print("  A verificar integridade…", end="", flush=True)
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(4 << 20), b""):
            h.update(bloco)
    ok = h.hexdigest() == esperado
    print(" ok" if ok else " FALHOU")
    return ok


def kiwix_manage():
    for c in (os.path.join(RAIZ, "bin", "kiwix-manage"), shutil.which("kiwix-manage")):
        if c and os.path.exists(c):
            return c
    return None


def registar_biblioteca():
    """Reconstrói a lista de ZIMs servida pelo kiwix-serve."""
    km = kiwix_manage()
    if not km:
        print("  Aviso: kiwix-manage não encontrado; corre ./instalar.sh")
        return
    zims = sorted(os.path.join(ZIM, f) for f in os.listdir(ZIM) if f.endswith(".zim"))
    tmp = BIBLIOTECA_KIWIX + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    if zims:
        subprocess.check_call([km, tmp, "add", *zims], stdout=subprocess.DEVNULL)
    else:
        with open(tmp, "w") as f:
            f.write('<library version="20110515">\n</library>\n')
    os.replace(tmp, BIBLIOTECA_KIWIX)


# ---------------------------------------------------------------- tipos de conteúdo

def obter_zim(item, so_atualizar=False):
    _, titulo, _, pasta, prefixo, _, _ = item
    nome, tam = versao_mais_recente(pasta, prefixo)
    if not nome:
        print(f"  Não encontrei «{prefixo}» no servidor da Kiwix.")
        return False
    atuais = instalados(prefixo)
    if nome in atuais:
        print(f"  Já tens a versão mais recente ({nome}).")
        return True
    if so_atualizar and not atuais:
        return True
    necessario = para_bytes(tam) * 1.02
    if necessario > livre():
        print(f"  Sem espaço: precisa de {tam}, livres {gb(livre())}.")
        return False
    os.makedirs(ZIM, exist_ok=True)
    url = f"{KIWIX_BASE}/{pasta}/{nome}"
    print(f"  {nome} ({tam})")
    destino = os.path.join(ZIM, nome)
    parte = descarregar_ficheiro(url, destino)
    if not verificar_sha256(parte, url):
        os.remove(parte)
        print("  Ficheiro corrompido e apagado. Volta a tentar.")
        return False
    os.replace(parte, destino)
    for antigo in atuais:
        os.remove(os.path.join(ZIM, antigo))
        print(f"  Versão antiga removida: {antigo}")
    registar_biblioteca()
    return True


def obter_mapa(item, so_atualizar=False):
    import pmtiles
    import locais
    destino = os.path.join(MAPAS, "portugal.pmtiles")
    if so_atualizar and not os.path.exists(destino):
        return True
    builds = json.loads(obter(PROTOMAPS_BUILDS))
    ultimo = sorted(b["key"] for b in builds if b["key"].endswith(".pmtiles"))[-1]
    marca = os.path.join(MAPAS, "portugal.versao")
    if os.path.exists(destino) and os.path.exists(marca) and open(marca).read().strip() == ultimo:
        print(f"  Já tens a versão mais recente ({ultimo}).")
        return True
    if 1.5e9 > livre():
        print(f"  Sem espaço: precisa de ~1,5 GB, livres {gb(livre())}.")
        return False
    os.makedirs(MAPAS, exist_ok=True)
    print(f"  A recortar Portugal do mapa-mundo da Protomaps ({ultimo})…")
    pmtiles.extract(f"{PROTOMAPS_BASE}/{ultimo}", destino, REGIOES_PORTUGAL, max_zoom=15)
    with open(marca, "w") as f:
        f.write(ultimo + "\n")
    print("  A criar o índice de locais para pesquisa…")
    locais.build(destino, os.path.join(MAPAS, "locais.tsv"))
    return True


def kolibri(*args):
    exe = os.path.join(KOLIBRI_VENV, "bin", "kolibri")
    env = dict(os.environ, KOLIBRI_HOME=KOLIBRI_HOME, KOLIBRI_DISABLE_PING="1")
    return subprocess.call([exe, *args], env=env)


def obter_kolibri(item, so_atualizar=False):
    if not os.path.exists(os.path.join(KOLIBRI_VENV, "bin", "kolibri")):
        if not so_atualizar:
            print("  O Kolibri não está instalado. Corre ./instalar.sh e responde «s» aos cursos.")
        return not so_atualizar
    if so_atualizar and not os.path.isdir(os.path.join(KOLIBRI_HOME, "content", "databases")):
        return True
    canal = item[4]
    print("  A obter o índice do canal…")
    if kolibri("manage", "importchannel", "network", canal) != 0:
        return False
    if so_atualizar:
        print("  Índice atualizado. Para atualizar os vídeos/exercícios usa o Kolibri:"
              " Dispositivo → Canais.")
        return True
    print("\n  Queres descarregar já TODO o canal (~8,8 GB)?")
    print("  Em alternativa, inicia o Nomada e escolhe só os temas no Kolibri:")
    print("  Dispositivo → Canais → Khan Academy → Gerir/Importar (precisa de internet).")
    if input("  Descarregar tudo agora? [s/N] ").strip().lower() not in ("s", "sim"):
        return True
    if 9.5e9 > livre():
        print(f"  Sem espaço: precisa de ~9 GB, livres {gb(livre())}.")
        return False
    return kolibri("manage", "importcontent", "network", canal) == 0


TIPOS = {"zim": obter_zim, "mapa": obter_mapa, "kolibri": obter_kolibri}


# ---------------------------------------------------------------- menu

def tem(item):
    tipo, prefixo = item[2], item[4]
    if tipo == "zim":
        return bool(instalados(prefixo))
    if tipo == "mapa":
        return os.path.exists(os.path.join(MAPAS, "portugal.pmtiles"))
    if tipo == "kolibri":
        return os.path.exists(os.path.join(KOLIBRI_HOME, "content", "databases", prefixo + ".sqlite3"))
    return False


def mostrar_catalogo():
    grupo = None
    for i, it in enumerate(CATALOGO, 1):
        if it[0] != grupo:
            grupo = it[0]
            print(f"\n  {grupo}")
        marca = "✓" if tem(it) else ("*" if it[6] else " ")
        print(f"   {marca} {i:2}. {it[1]}  [{it[5]}]")
    print("\n  ✓ = já tens   * = recomendado")
    print(f"  Espaço livre em {DADOS}: {gb(livre())}")


def executar(indices, so_atualizar=False):
    falhas = []
    for i in indices:
        item = CATALOGO[i - 1]
        print(f"\n▶ {item[1]}")
        try:
            ok = TIPOS[item[2]](item, so_atualizar)
        except KeyboardInterrupt:
            print("\n  Interrompido. Volta a correr para retomar.")
            sys.exit(1)
        except Exception as e:
            print(f"  Erro: {e}")
            ok = False
        if not ok:
            falhas.append(item[1])
    print()
    if falhas:
        print("Alguns itens falharam:", *falhas, sep="\n  - ")
    else:
        print("Concluído.")
    print("Se o Nomada estiver a correr, os conteúdos novos aparecem sozinhos"
          " (o mapa: recarrega a página).")


def main(args):
    if args and args[0] in ("-h", "--help", "ajuda"):
        print(__doc__)
        return
    if args and args[0] == "lista":
        mostrar_catalogo()
        return
    if args and args[0] == "atualizar":
        executar(range(1, len(CATALOGO) + 1), so_atualizar=True)
        return
    if args and args[0] == "recomendado":
        executar([i for i, it in enumerate(CATALOGO, 1) if it[6]])
        return
    if args:
        indices = [int(a) for a in args if a.isdigit() and 1 <= int(a) <= len(CATALOGO)]
        executar(indices)
        return

    print("Nomada — descarregar conteúdos")
    mostrar_catalogo()
    rec = [i for i, it in enumerate(CATALOGO, 1) if it[6] and not tem(it)]
    total = sum(para_bytes(CATALOGO[i - 1][5]) for i in rec)
    print(f"\n  Escreve os números separados por espaços (ex.: 1 3 9),")
    print(f"  «r» para os recomendados que ainda não tens (~{gb(total)}), ou Enter para sair.")
    resp = input("\n> ").strip().lower()
    if not resp:
        return
    if resp == "r":
        indices = rec
    else:
        indices = [int(a) for a in resp.replace(",", " ").split()
                   if a.isdigit() and 1 <= int(a) <= len(CATALOGO)]
    if indices:
        executar(indices)


if __name__ == "__main__":
    main(sys.argv[1:])
