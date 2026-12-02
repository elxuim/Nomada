"""Indexa o texto dos documentos da biblioteca para pesquisa no painel.

Lê PDF (com o programa pdftotext, do pacote poppler-utils), EPUB, TXT, MD e HTML.
Só volta a ler ficheiros novos ou alterados.

Uso: python3 indexar.py <pasta da biblioteca> <ficheiro .db>
"""

import html
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile

MAX_TEXTO = 2_000_000  # caracteres por documento


def texto_html(dados):
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", dados)
    t = re.sub(r"<[^>]+>", " ", t)
    return html.unescape(t)


def extrair(caminho):
    ext = os.path.splitext(caminho)[1].lower()
    if ext == ".pdf":
        if not shutil.which("pdftotext"):
            return None
        r = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", caminho, "-"],
                           capture_output=True, timeout=300)
        return r.stdout.decode("utf-8", "replace")
    if ext == ".epub":
        partes = []
        with zipfile.ZipFile(caminho) as z:
            for nome in sorted(z.namelist()):
                if nome.lower().endswith((".xhtml", ".html", ".htm")):
                    partes.append(texto_html(z.read(nome).decode("utf-8", "replace")))
        return "\n".join(partes)
    if ext in (".txt", ".md", ".csv"):
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read()
    if ext in (".html", ".htm"):
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return texto_html(f.read())
    return None


def indexar(pasta, db):
    con = sqlite3.connect(db)
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS textos USING fts5("
                    "caminho UNINDEXED, titulo, texto, tokenize='unicode61 remove_diacritics 2')")
    except sqlite3.OperationalError:
        print("O SQLite deste Python não suporta FTS5; a pesquisa será só por nome de ficheiro.")
        return
    con.execute("CREATE TABLE IF NOT EXISTS ficheiros (caminho TEXT PRIMARY KEY, mtime REAL)")
    conhecidos = dict(con.execute("SELECT caminho, mtime FROM ficheiros"))
    vistos = set()
    novos = 0
    sem_pdftotext = False
    for raiz, dirs, fichs in os.walk(pasta):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for f in sorted(fichs):
            if f.startswith("."):
                continue
            p = os.path.join(raiz, f)
            rel = os.path.relpath(p, pasta).replace(os.sep, "/")
            vistos.add(rel)
            m = os.path.getmtime(p)
            if conhecidos.get(rel) == m:
                continue
            if f.lower().endswith(".pdf") and not shutil.which("pdftotext"):
                sem_pdftotext = True
            try:
                texto = extrair(p)
            except Exception as e:
                print(f"  ! {rel}: {e}")
                texto = None
            con.execute("DELETE FROM textos WHERE caminho = ?", (rel,))
            if texto:
                titulo = os.path.splitext(f)[0].replace("_", " ")
                con.execute("INSERT INTO textos VALUES (?, ?, ?)",
                            (rel, titulo, texto[:MAX_TEXTO]))
                novos += 1
                print(f"  + {rel}")
            con.execute("INSERT OR REPLACE INTO ficheiros VALUES (?, ?)", (rel, m))
            con.commit()
    for rel in set(conhecidos) - vistos:
        con.execute("DELETE FROM textos WHERE caminho = ?", (rel,))
        con.execute("DELETE FROM ficheiros WHERE caminho = ?", (rel,))
    con.commit()
    total = con.execute("SELECT count(*) FROM textos").fetchone()[0]
    con.close()
    print(f"Biblioteca indexada: {novos} novos/alterados, {total} documentos pesquisáveis.")
    if sem_pdftotext:
        print("Aviso: instala o pacote 'poppler-utils' para pesquisar dentro dos PDFs.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    os.makedirs(sys.argv[1], exist_ok=True)
    indexar(sys.argv[1], sys.argv[2])
