#!/usr/bin/env bash
# Nomada — instalação (Debian/Ubuntu/Mint e Fedora)
#
# Instala tudo dentro desta pasta. Só usa sudo para os pacotes do sistema
# (e pergunta antes). Não cria serviços nem nada que arranque sozinho.
set -euo pipefail
. "$(dirname "$0")/ferramentas/comum.sh"
cd "$RAIZ" || exit 1

MAPLIBRE=5.24.1
PMTILES_JS=4.5.0
BASEMAPS=5.7.2
VENDOR="$RAIZ/painel/web/vendor"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

perguntar() { # perguntar "texto" s|n  -> 0 = sim
  local r def="$2"
  read -r -p "$1 [$( [ "$def" = s ] && echo S/n || echo s/N )] " r || true
  r="${r:-$def}"
  [[ "$r" =~ ^[sSyY] ]]
}

titulo "Nomada — instalação"
echo "Pasta: $RAIZ"
echo "Dados: $DADOS"

# ------------------------------------------------------------ 1. pacotes
titulo "1/5 Pacotes do sistema"
if command -v apt-get >/dev/null 2>&1; then
  GESTOR=apt
elif command -v dnf >/dev/null 2>&1; then
  GESTOR=dnf
else
  GESTOR=""
  aviso "Não encontrei apt nem dnf. Instala à mão: python3, curl, tar, poppler-utils."
fi

FALTAM=()
command -v python3   >/dev/null 2>&1 || FALTAM+=(python3)
command -v curl      >/dev/null 2>&1 || FALTAM+=(curl)
command -v tar       >/dev/null 2>&1 || FALTAM+=(tar)
command -v pdftotext >/dev/null 2>&1 || FALTAM+=(poppler-utils)

if [ ${#FALTAM[@]} -gt 0 ] && [ -n "$GESTOR" ]; then
  echo "Faltam: ${FALTAM[*]}"
  if perguntar "Instalar agora com sudo $GESTOR?" s; then
    if [ "$GESTOR" = apt ]; then
      sudo apt-get update && sudo apt-get install -y "${FALTAM[@]}"
    else
      sudo dnf install -y "${FALTAM[@]}"
    fi
  fi
fi
command -v python3 >/dev/null 2>&1 || { erro "É preciso o python3."; exit 1; }
command -v curl    >/dev/null 2>&1 || { erro "É preciso o curl."; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || { erro "É preciso Python 3.8 ou mais recente."; exit 1; }
ok "Python $(python3 -c 'import platform; print(platform.python_version())'), curl"
command -v pdftotext >/dev/null 2>&1 && ok "pdftotext (pesquisa dentro de PDFs)" \
  || aviso "Sem pdftotext: a pesquisa não verá o texto dos PDFs (pacote poppler-utils)."

# ------------------------------------------------------------ 2. kiwix-tools
titulo "2/5 Kiwix (leitor das enciclopédias)"
case "$(uname -m)" in
  x86_64|amd64)   KARCH=x86_64 ;;
  aarch64|arm64)  KARCH=aarch64 ;;
  armv6l|armv7l)  KARCH=armhf ;;
  i386|i686)      KARCH=i586 ;;
  *)              KARCH="" ;;
esac
mkdir -p "$RAIZ/bin"
if [ -x "$RAIZ/bin/kiwix-serve" ]; then
  ok "kiwix-serve já instalado ($("$RAIZ/bin/kiwix-serve" --version 2>/dev/null | head -1))"
else
  INSTALADO=nao
  if [ -n "$KARCH" ]; then
    URL="https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-$KARCH.tar.gz"
    echo "A descarregar $URL"
    if curl -fL --retry 3 -o "$TMP/kiwix.tar.gz" "$URL" && tar xzf "$TMP/kiwix.tar.gz" -C "$TMP"; then
      for p in kiwix-serve kiwix-manage kiwix-search; do
        f=$(find "$TMP" -type f -name "$p" | head -1)
        [ -n "$f" ] && install -m 755 "$f" "$RAIZ/bin/$p"
      done
      [ -x "$RAIZ/bin/kiwix-serve" ] && INSTALADO=sim
    fi
  fi
  if [ "$INSTALADO" = nao ]; then
    aviso "Binário oficial indisponível; a tentar o pacote kiwix-tools da distribuição."
    if [ "$GESTOR" = apt ]; then sudo apt-get install -y kiwix-tools || true
    elif [ "$GESTOR" = dnf ]; then sudo dnf install -y kiwix-tools || true; fi
  fi
  KS=$(kiwix_bin kiwix-serve)
  if [ -n "$KS" ]; then ok "kiwix-serve: $KS"; else erro "Não consegui instalar o kiwix-serve."; exit 1; fi
fi

# ------------------------------------------------------------ 3. bibliotecas do mapa
titulo "3/5 Mapa (bibliotecas e tipos de letra, para funcionar offline)"
mkdir -p "$VENDOR"
npm_ficheiro() { # pacote versão ficheiro-no-pacote destino
  local nome="${1##*/}"
  if [ ! -f "$TMP/$nome-$2/package/package.json" ]; then
    mkdir -p "$TMP/$nome-$2"
    curl -fsSL --retry 3 "https://registry.npmjs.org/$1/-/$nome-$2.tgz" | tar xz -C "$TMP/$nome-$2"
  fi
  cp "$TMP/$nome-$2/package/$3" "$4"
}
if [ ! -f "$VENDOR/.versao" ] || [ "$(cat "$VENDOR/.versao")" != "$MAPLIBRE $PMTILES_JS $BASEMAPS" ]; then
  npm_ficheiro maplibre-gl "$MAPLIBRE" dist/maplibre-gl.js "$VENDOR/maplibre-gl.js"
  npm_ficheiro maplibre-gl "$MAPLIBRE" dist/maplibre-gl.css "$VENDOR/maplibre-gl.css"
  npm_ficheiro pmtiles "$PMTILES_JS" dist/pmtiles.js "$VENDOR/pmtiles.js"
  npm_ficheiro @protomaps/basemaps "$BASEMAPS" dist/basemaps.js "$VENDOR/basemaps.js"
  echo "$MAPLIBRE $PMTILES_JS $BASEMAPS" > "$VENDOR/.versao"
fi
ok "MapLibre $MAPLIBRE, PMTiles $PMTILES_JS, Protomaps basemaps $BASEMAPS"

FONTES=("Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic")
if [ ! -f "$VENDOR/fonts/Noto Sans Regular/0-255.pbf" ] || [ ! -f "$VENDOR/sprites/v4/light.json" ]; then
  echo "A descarregar tipos de letra e ícones do mapa…"
  if curl -fsSL --retry 3 -o "$TMP/assets.tar.gz" \
       "https://github.com/protomaps/basemaps-assets/archive/refs/heads/main.tar.gz" \
     && tar xzf "$TMP/assets.tar.gz" -C "$TMP"; then
    A="$TMP/basemaps-assets-main"
    mkdir -p "$VENDOR/fonts" "$VENDOR/sprites"
    for f in "${FONTES[@]}"; do rm -rf "$VENDOR/fonts/$f"; cp -r "$A/fonts/$f" "$VENDOR/fonts/"; done
    rm -rf "$VENDOR/sprites/v4"; cp -r "$A/sprites/v4" "$VENDOR/sprites/"
  else
    # alternativa: ficheiro a ficheiro
    aviso "Pacote completo indisponível; a descarregar ficheiro a ficheiro (demora um pouco)."
    RAW="https://raw.githubusercontent.com/protomaps/basemaps-assets/main"
    mkdir -p "$VENDOR/sprites/v4"
    for s in light dark; do for e in .json .png @2x.json @2x.png; do
      curl -fsSL --retry 3 -o "$VENDOR/sprites/v4/$s$e" "$RAW/sprites/v4/$s$e"
    done; done
    : > "$TMP/fontes.cfg"
    for f in "${FONTES[@]}"; do
      mkdir -p "$VENDOR/fonts/$f"
      for i in $(seq 0 255); do
        r="$((i * 256))-$((i * 256 + 255))"
        printf 'url = "%s"\noutput = "%s"\n' "$RAW/fonts/${f// /%20}/$r.pbf" "$VENDOR/fonts/$f/$r.pbf" >> "$TMP/fontes.cfg"
      done
    done
    curl -sSL --retry 3 --parallel --parallel-max 8 -K "$TMP/fontes.cfg" \
      || curl -sSL --retry 3 -K "$TMP/fontes.cfg" || true
    # remover respostas de erro (alfabetos que não existem)
    find "$VENDOR/fonts" -name '*.pbf' -size -200c -exec grep -l '404' {} + 2>/dev/null | xargs -r rm -f
  fi
fi
[ -f "$VENDOR/fonts/Noto Sans Regular/0-255.pbf" ] && ok "Tipos de letra e ícones do mapa" \
  || aviso "Faltam os tipos de letra do mapa (os nomes das ruas podem não aparecer)."

# ------------------------------------------------------------ 4. Kolibri (opcional)
titulo "4/5 Cursos — Kolibri com Khan Academy (opcional)"
# O Kolibri ainda não suporta todas as versões do Python (ex.: 3.15 no Fedora 45).
KOLIBRI_PY_MAX=14   # suporta até Python 3.14
python_para_kolibri() {
  local c
  for c in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    command -v "$c" >/dev/null 2>&1 || continue
    "$c" -c "import sys, venv, ensurepip; sys.exit(not ((3, 10) <= sys.version_info[:2] <= (3, $KOLIBRI_PY_MAX)))" \
      2>/dev/null && { command -v "$c"; return 0; }
  done
  return 1
}

if [ -x "$KOLIBRI_VENV/bin/kolibri" ] && ! "$KOLIBRI_VENV/bin/kolibri" --version >/dev/null 2>&1; then
  aviso "A instalação anterior do Kolibri não funciona (versão do Python incompatível); vai ser refeita."
  rm -rf "$KOLIBRI_VENV"
  REFAZER_KOLIBRI=sim
fi

if [ -x "$KOLIBRI_VENV/bin/kolibri" ]; then
  ok "Kolibri já instalado ($("$KOLIBRI_VENV/bin/kolibri" --version 2>&1 | grep -o "version.*"))"
elif [ "${REFAZER_KOLIBRI:-}" = sim ] || perguntar "Instalar o Kolibri (~150 MB, cursos de Matemática e Ciências)?" n; then
  PYK=$(python_para_kolibri || true)
  if [ -z "$PYK" ]; then
    echo "O Kolibri precisa de Python entre 3.10 e 3.$KOLIBRI_PY_MAX (o teu python3 é $(python3 -c 'import platform; print(platform.python_version())'))."
    if [ "$GESTOR" = dnf ]; then
      sudo dnf install -y "python3.$KOLIBRI_PY_MAX" || true
    elif [ "$GESTOR" = apt ]; then
      PV=$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
      sudo apt-get install -y "python$PV-venv" || sudo apt-get install -y python3-venv || true
    fi
    PYK=$(python_para_kolibri || true)
  fi
  if [ -z "$PYK" ]; then
    erro "Não encontrei um Python compatível com o Kolibri; os cursos ficam de fora (o resto funciona)."
  else
    echo "A usar $PYK ($("$PYK" -c 'import platform; print(platform.python_version())'))"
    "$PYK" -m venv "$KOLIBRI_VENV"
    "$KOLIBRI_VENV/bin/pip" install --upgrade --quiet pip
    # versão mínima: evita que o pip escolha uma versão antiga e incompatível
    if "$KOLIBRI_VENV/bin/pip" install --quiet "kolibri>=0.19" \
       && "$KOLIBRI_VENV/bin/kolibri" --version >/dev/null 2>&1; then
      ok "Kolibri $("$KOLIBRI_VENV/bin/kolibri" --version 2>&1 | grep -o "version.*")"
    else
      rm -rf "$KOLIBRI_VENV"
      erro "A instalação do Kolibri falhou; os cursos ficam de fora (o resto funciona)."
    fi
  fi
else
  echo "Ignorado (podes correr ./instalar.sh outra vez mais tarde)."
fi

# ------------------------------------------------------------ 5. pastas
titulo "5/5 Pastas de dados"
mkdir -p "$DADOS/zim" "$DADOS/mapas" "$DADOS/biblioteca" "$DADOS/kolibri"
ok "$DADOS"
chmod +x "$RAIZ/nomada.sh" "$RAIZ/descarregar.sh" "$RAIZ/instalar.sh"

titulo "Instalação concluída."
cat <<EOF
Próximos passos:
  1. ./descarregar.sh        escolher e descarregar conteúdos (precisa de internet)
  2. ./nomada.sh iniciar     arrancar o Nomada (funciona sem internet)
  3. Abrir http://localhost:$PORTA no navegador
EOF
if command -v firewall-cmd >/dev/null 2>&1 && [ "$REDE_LOCAL" = sim ]; then
  echo
  aviso "Fedora/firewalld: para outros aparelhos da rede acederem, abre as portas:"
  echo "    sudo firewall-cmd --permanent --add-port=$PORTA/tcp --add-port=$KIWIX_PORTA/tcp --add-port=$KOLIBRI_PORTA-$KOLIBRI_ZIP_PORTA/tcp"
  echo "    sudo firewall-cmd --reload"
fi
