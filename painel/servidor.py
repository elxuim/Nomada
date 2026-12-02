#!/usr/bin/env python3
"""Nomada — painel web offline.

Servidor HTTP em Python puro (sem dependências) que:
  * mostra o painel (páginas em painel/web)
  * serve o mapa offline (ficheiros .pmtiles, com pedidos parciais/Range)
  * serve a biblioteca de PDFs/ebooks, com leitor de EPUB
  * agrega a pesquisa: enciclopédias (kiwix-serve), biblioteca e locais do mapa
"""

import html
import json
import mimetypes
import os
import posixpath
import re
import shutil
import socket
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
WEB = os.path.join(AQUI, "web")

DADOS = os.path.realpath(os.path.expanduser(
    os.environ.get("NOMADA_DADOS") or os.path.join(RAIZ, "dados")))
PORTA = int(os.environ.get("NOMADA_PORTA", "8080"))
ENDERECO = os.environ.get("NOMADA_ENDERECO", "0.0.0.0")
KIWIX_PORTA = int(os.environ.get("NOMADA_KIWIX_PORTA", "8090"))
KOLIBRI_PORTA = int(os.environ.get("NOMADA_KOLIBRI_PORTA", "8091"))
KIWIX = f"http://127.0.0.1:{KIWIX_PORTA}"

MAPAS = os.path.join(DADOS, "mapas")
BIBLIOTECA = os.path.join(DADOS, "biblioteca")
LOCAIS_TSV = os.path.join(MAPAS, "locais.tsv")
BIBLIOTECA_DB = os.path.join(DADOS, "biblioteca.db")

mimetypes.add_type("application/epub+zip", ".epub")
mimetypes.add_type("application/vnd.pmtiles", ".pmtiles")
mimetypes.add_type("application/x-protobuf", ".pbf")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/markdown", ".md")

EXT_LEGIVEIS = {".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".jpg", ".jpeg",
                ".png", ".gif", ".webp", ".svg", ".mp3", ".ogg", ".mp4", ".webm",
                ".odt", ".doc", ".docx", ".csv", ".json", ".xml", ".zip", ".cbz"}


# ---------------------------------------------------------------- utilidades

def normalizar(texto):
    """Minúsculas e sem acentos, para pesquisas tolerantes."""
    t = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def porta_aberta(porta, host="127.0.0.1"):
    try:
        with socket.create_connection((host, porta), timeout=0.5):
            return True
    except OSError:
        return False


def caminho_seguro(base, relativo):
    """Junta base + relativo sem permitir sair de base (../)."""
    relativo = urllib.parse.unquote(relativo).lstrip("/")
    destino = os.path.realpath(os.path.join(base, relativo))
    base_real = os.path.realpath(base)
    if destino != base_real and not destino.startswith(base_real + os.sep):
        return None
    return destino


def kiwix_get(caminho, timeout=8):
    with urllib.request.urlopen(KIWIX + caminho, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- enciclopédias

_cache_livros = {"t": 0, "livros": []}
NS = {"a": "http://www.w3.org/2005/Atom"}


def livros_kiwix():
    """Lista dos ficheiros ZIM servidos pelo kiwix-serve (catálogo OPDS)."""
    if time.time() - _cache_livros["t"] < 30:
        return _cache_livros["livros"]
    livros = []
    try:
        raiz = ET.fromstring(kiwix_get("/catalog/v2/entries?count=-1"))
        for e in raiz.findall("a:entry", NS):
            def txt(tag):
                el = e.find("a:" + tag, NS)
                return (el.text or "").strip() if el is not None else ""
            url = imagem = ""
            for link in e.findall("a:link", NS):
                if link.get("type") == "text/html":
                    url = link.get("href", "")
                elif "image" in (link.get("rel") or ""):
                    imagem = link.get("href", "")
            nome_conteudo = url.rstrip("/").rsplit("/", 1)[-1]
            livros.append({
                "id": txt("id").replace("urn:uuid:", ""),
                "titulo": txt("title").lstrip("="),
                "descricao": txt("summary").lstrip("="),
                "lingua": txt("language").lstrip("="),
                "artigos": int(txt("articleCount") or 0),
                "pesquisa_texto": "_ftindex:yes" in txt("tags"),
                "url": url,
                "imagem": imagem,
                "conteudo": nome_conteudo,
            })
    except Exception:
        livros = []
    livros.sort(key=lambda l: (l["lingua"] not in ("por", "pt"), l["titulo"].lower()))
    _cache_livros.update(t=time.time(), livros=livros)
    return livros


def pesquisa_livro(livro, q, n=5):
    resultados = []
    try:
        if livro["pesquisa_texto"]:
            dados = kiwix_get("/search?" + urllib.parse.urlencode(
                {"books.id": livro["id"], "pattern": q, "format": "xml", "pageLength": n}))
            for item in ET.fromstring(dados).iter("item"):
                desc = item.findtext("description") or ""
                resultados.append({
                    "titulo": item.findtext("title") or "",
                    "url": item.findtext("link") or "",
                    "excerto": re.sub(r"<[^>]+>", "", desc)[:240],
                })
        if not resultados:
            dados = kiwix_get("/suggest?" + urllib.parse.urlencode(
                {"content": livro["conteudo"], "term": q, "count": n}))
            for s in json.loads(dados or b"[]"):
                if s.get("kind") == "pattern" or not s.get("path"):
                    continue
                base = livro["url"].rstrip("/")
                resultados.append({
                    "titulo": html.unescape(re.sub(r"<[^>]+>", "", s.get("value") or s.get("label", ""))),
                    "url": base + "/" + s["path"].lstrip("/"),
                    "excerto": "",
                })
    except Exception:
        pass
    return {"livro": livro["titulo"], "lingua": livro["lingua"], "resultados": resultados[:n]}


def pesquisa_enciclopedias(q):
    livros = livros_kiwix()
    if not livros:
        return []
    with ThreadPoolExecutor(8) as ex:
        grupos = list(ex.map(lambda l: pesquisa_livro(l, q), livros))
    return [g for g in grupos if g["resultados"]]


# ---------------------------------------------------------------- locais do mapa

class Locais:
    def __init__(self):
        self.mtime = None
        self.linhas = []
        self.lock = threading.Lock()

    def carregar(self):
        try:
            m = os.path.getmtime(LOCAIS_TSV)
        except OSError:
            self.linhas = []
            return
        if m == self.mtime:
            return
        with self.lock:
            linhas = []
            with open(LOCAIS_TSV, encoding="utf-8") as f:
                for i, linha in enumerate(f):
                    p = linha.rstrip("\n").split("\t")
                    if len(p) != 4:
                        continue
                    nome, cat, lon, lat = p
                    linhas.append((normalizar(nome), normalizar(cat), nome, cat,
                                   float(lon), float(lat), i))
            self.linhas = linhas
            self.mtime = m

    def pesquisar(self, q, lon=None, lat=None, n=30):
        self.carregar()
        termos = normalizar(q).split()
        if not termos:
            return []
        frase = " ".join(termos)
        achados = []
        for nn, cn, nome, cat, x, y, ordem in self.linhas:
            alvo = nn + " " + cn
            if not all(t in alvo for t in termos):
                continue
            if nn == frase:
                qualidade = 0
            elif nn.startswith(frase):
                qualidade = 1
            elif (" " + nn).find(" " + termos[0]) >= 0:
                qualidade = 2
            else:
                qualidade = 3
            dist = 0.0
            if lon is not None:
                dist = ((x - lon) * 0.78) ** 2 + (y - lat) ** 2
            # com posição (pesquisa no mapa): primeiro os mais próximos
            achados.append((0 if lon is not None else qualidade,
                            dist, ordem, nome, cat, x, y))
            if len(achados) > 20000:
                break
        achados.sort()
        return [{"nome": a[3], "categoria": a[4], "lon": a[5], "lat": a[6]}
                for a in achados[:n]]


LOCAIS = Locais()


# ---------------------------------------------------------------- biblioteca

def listar_biblioteca(pasta):
    base = caminho_seguro(BIBLIOTECA, pasta)
    if not base or not os.path.isdir(base):
        return None
    pastas, ficheiros = [], []
    for nome in sorted(os.listdir(base), key=str.lower):
        if nome.startswith("."):
            continue
        p = os.path.join(base, nome)
        rel = os.path.relpath(p, BIBLIOTECA).replace(os.sep, "/")
        if os.path.isdir(p):
            pastas.append({"nome": nome, "caminho": rel})
        else:
            ficheiros.append({"nome": nome, "caminho": rel,
                              "tamanho": os.path.getsize(p),
                              "tipo": os.path.splitext(nome)[1].lower().lstrip(".")})
    rel = os.path.relpath(base, os.path.realpath(BIBLIOTECA)).replace(os.sep, "/")
    return {"pasta": "" if rel == "." else rel, "pastas": pastas, "ficheiros": ficheiros}


def pesquisa_biblioteca(q, n=20):
    termos = normalizar(q).split()
    resultados = []
    vistos = set()
    # 1) conteúdo (índice criado com "./nomada.sh indexar")
    if os.path.exists(BIBLIOTECA_DB):
        try:
            con = sqlite3.connect(f"file:{BIBLIOTECA_DB}?mode=ro", uri=True)
            consulta = " ".join('"' + t.replace('"', "") + '"*' for t in termos)
            for caminho, excerto in con.execute(
                    "SELECT caminho, snippet(textos, 2, '[', ']', ' … ', 24) "
                    "FROM textos WHERE textos MATCH ? ORDER BY rank LIMIT ?",
                    (consulta, n)):
                if os.path.exists(os.path.join(BIBLIOTECA, caminho)):
                    vistos.add(caminho)
                    excerto = re.sub(r"[\x00-\x1f]+", " ", excerto).strip()
                    resultados.append({"nome": os.path.basename(caminho),
                                       "caminho": caminho, "excerto": excerto})
            con.close()
        except sqlite3.Error:
            pass
    # 2) nomes de ficheiros
    if os.path.isdir(BIBLIOTECA):
        for raiz, dirs, fichs in os.walk(BIBLIOTECA):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in fichs:
                rel = os.path.relpath(os.path.join(raiz, f), BIBLIOTECA).replace(os.sep, "/")
                if rel in vistos or f.startswith("."):
                    continue
                if all(t in normalizar(rel) for t in termos):
                    resultados.append({"nome": f, "caminho": rel, "excerto": ""})
                    if len(resultados) >= n:
                        return resultados
    return resultados


# ---------------------------------------------------------------- EPUB

def epub_info(caminho):
    """Título e lista de capítulos (ordem de leitura) de um EPUB."""
    with zipfile.ZipFile(caminho) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf_path = next(el.get("full-path") for el in container.iter()
                        if el.tag.endswith("rootfile"))
        opf = ET.fromstring(z.read(opf_path))
        base = posixpath.dirname(opf_path)
        titulo = next((el.text for el in opf.iter() if el.tag.endswith("}title") and el.text),
                      os.path.basename(caminho))
        itens = {el.get("id"): el.get("href") for el in opf.iter() if el.tag.endswith("}item")}
        capitulos = []
        for el in opf.iter():
            if el.tag.endswith("}itemref") and el.get("idref") in itens:
                href = urllib.parse.unquote(itens[el.get("idref")])
                capitulos.append(posixpath.normpath(posixpath.join(base, href)))
        nomes = []
        for i, c in enumerate(capitulos, 1):
            nome = ""
            try:
                inicio = z.read(c)[:20000].decode("utf-8", "replace")
                m = (re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", inicio, re.S | re.I)
                     or re.search(r"<title[^>]*>(.*?)</title>", inicio, re.S | re.I))
                if m:
                    nome = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(1))).strip()
            except KeyError:
                pass
            nomes.append(nome[:80] or f"Parte {i}")
    return {"titulo": titulo, "capitulos": capitulos, "nomes": nomes}


# ---------------------------------------------------------------- estado

def estado():
    livros = livros_kiwix()
    mapas = []
    if os.path.isdir(MAPAS):
        mapas = sorted(f for f in os.listdir(MAPAS) if f.endswith(".pmtiles"))
    n_bib = 0
    if os.path.isdir(BIBLIOTECA):
        for _, dirs, fichs in os.walk(BIBLIOTECA):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            n_bib += sum(1 for f in fichs if not f.startswith("."))
    LOCAIS.carregar()
    try:
        disco = shutil.disk_usage(DADOS)
        disco = {"livre": disco.free, "total": disco.total}
    except OSError:
        disco = None
    return {
        "kiwix": {"ativo": porta_aberta(KIWIX_PORTA), "porta": KIWIX_PORTA},
        "kolibri": {"ativo": porta_aberta(KOLIBRI_PORTA), "porta": KOLIBRI_PORTA},
        "livros": livros,
        "mapas": mapas,
        "locais": len(LOCAIS.linhas),
        "biblioteca": n_bib,
        "biblioteca_indexada": os.path.exists(BIBLIOTECA_DB),
        "disco": disco,
    }


# ---------------------------------------------------------------- HTTP

class Painel(BaseHTTPRequestHandler):
    server_version = "Nomada/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if os.environ.get("NOMADA_DEBUG"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # -- respostas
    def enviar_json(self, dados, estado_http=200):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(estado_http)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def enviar_bytes(self, corpo, tipo, cache="no-cache"):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def erro(self, codigo, msg=""):
        corpo = f"<h1>{codigo}</h1><p>{html.escape(msg)}</p>".encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def enviar_ficheiro(self, caminho, cache="no-cache", descarregar=False):
        if not caminho or not os.path.isfile(caminho):
            return self.erro(404, "Ficheiro não encontrado")
        tamanho = os.path.getsize(caminho)
        tipo = mimetypes.guess_type(caminho)[0] or "application/octet-stream"
        if tipo.startswith("text/") or tipo in ("application/json", "text/javascript"):
            tipo += "; charset=utf-8"
        inicio, fim = 0, tamanho - 1
        parcial = False
        intervalo = self.headers.get("Range")
        if intervalo:
            m = re.match(r"bytes=(\d*)-(\d*)$", intervalo.strip())
            if m:
                if m.group(1):
                    inicio = int(m.group(1))
                    if m.group(2):
                        fim = min(int(m.group(2)), tamanho - 1)
                elif m.group(2):
                    inicio = max(tamanho - int(m.group(2)), 0)
                if inicio > fim or inicio >= tamanho:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{tamanho}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                parcial = True
        comprimento = fim - inicio + 1
        self.send_response(206 if parcial else 200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(comprimento))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache)
        if parcial:
            self.send_header("Content-Range", f"bytes {inicio}-{fim}/{tamanho}")
        if descarregar:
            nome = urllib.parse.quote(os.path.basename(caminho))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{nome}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(caminho, "rb") as f:
            f.seek(inicio)
            falta = comprimento
            try:
                while falta > 0:
                    bloco = f.read(min(256 * 1024, falta))
                    if not bloco:
                        break
                    self.wfile.write(bloco)
                    falta -= len(bloco)
            except (BrokenPipeError, ConnectionResetError):
                pass

    # -- rotas
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        caminho = urllib.parse.unquote(url.path)
        q = urllib.parse.parse_qs(url.query)
        arg = lambda k, d="": q.get(k, [d])[0]  # noqa: E731

        try:
            if caminho == "/":
                return self.enviar_ficheiro(os.path.join(WEB, "index.html"))
            if caminho in ("/mapa", "/biblioteca", "/leitor", "/emergencia"):
                return self.enviar_ficheiro(os.path.join(WEB, caminho[1:] + ".html"))
            if caminho.startswith("/static/"):
                return self.enviar_ficheiro(caminho_seguro(WEB, caminho[len("/static/"):]),
                                            cache="max-age=86400")
            if caminho.startswith("/mapas/"):
                return self.enviar_ficheiro(caminho_seguro(MAPAS, caminho[len("/mapas/"):]))
            if caminho.startswith("/ficheiro/"):
                return self.enviar_ficheiro(
                    caminho_seguro(BIBLIOTECA, caminho[len("/ficheiro/"):]),
                    descarregar=arg("descarregar") == "1")
            if caminho.startswith("/epub/"):
                return self.epub(caminho[len("/epub/"):])

            if caminho == "/api/estado":
                return self.enviar_json(estado())
            if caminho == "/api/livros":
                return self.enviar_json(livros_kiwix())
            if caminho == "/api/biblioteca":
                r = listar_biblioteca(arg("pasta"))
                return self.enviar_json(r) if r else self.enviar_json({"erro": "pasta"}, 404)
            if caminho == "/api/locais":
                lon, lat = arg("lon"), arg("lat")
                return self.enviar_json(LOCAIS.pesquisar(
                    arg("q"), float(lon) if lon else None, float(lat) if lat else None,
                    n=int(arg("n", "30"))))
            if caminho == "/api/epub":
                f = caminho_seguro(BIBLIOTECA, arg("caminho"))
                if not f or not os.path.isfile(f):
                    return self.enviar_json({"erro": "não encontrado"}, 404)
                return self.enviar_json(epub_info(f))
            if caminho == "/api/pesquisa":
                termo = arg("q").strip()
                if not termo:
                    return self.enviar_json({"enciclopedia": [], "biblioteca": [], "locais": []})
                with ThreadPoolExecutor(3) as ex:
                    enc = ex.submit(pesquisa_enciclopedias, termo)
                    bib = ex.submit(pesquisa_biblioteca, termo)
                    loc = ex.submit(LOCAIS.pesquisar, termo, None, None, 8)
                    return self.enviar_json({"enciclopedia": enc.result(),
                                             "biblioteca": bib.result(),
                                             "locais": loc.result()})
            return self.erro(404, "Página não encontrada")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # nunca deixar o painel cair
            try:
                self.enviar_json({"erro": str(e)}, 500)
            except Exception:
                pass

    def epub(self, resto):
        # /epub/<caminho do livro na biblioteca>::<ficheiro dentro do epub>
        if "::" not in resto:
            return self.erro(404)
        livro, interno = resto.split("::", 1)
        f = caminho_seguro(BIBLIOTECA, livro)
        if not f or not os.path.isfile(f):
            return self.erro(404, "Livro não encontrado")
        interno = posixpath.normpath(interno.lstrip("/"))
        try:
            with zipfile.ZipFile(f) as z:
                dados = z.read(interno)
        except (KeyError, zipfile.BadZipFile):
            return self.erro(404, "Capítulo não encontrado")
        tipo = mimetypes.guess_type(interno)[0] or "application/octet-stream"
        if interno.endswith((".xhtml", ".html", ".htm")):
            tipo = "text/html; charset=utf-8"
            # estilo de leitura confortável, também em modo escuro
            estilo = (b"<style>html{font-family:Georgia,serif;line-height:1.6;max-width:42em;"
                      b"margin:auto;padding:1em}img{max-width:100%;height:auto}"
                      b"@media(prefers-color-scheme:dark){html{background:#1b1b1d;color:#ddd}"
                      b"a{color:#8ab4f8}}</style>")
            dados = re.sub(rb"(</head>)", estilo + rb"\1", dados, count=1, flags=re.I)
        self.enviar_bytes(dados, tipo, cache="max-age=3600")


def main():
    os.makedirs(MAPAS, exist_ok=True)
    os.makedirs(BIBLIOTECA, exist_ok=True)
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer((ENDERECO, PORTA), Painel)
    print(f"Nomada: painel em http://{'localhost' if ENDERECO in ('0.0.0.0', '') else ENDERECO}:{PORTA}",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
