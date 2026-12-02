#!/usr/bin/env bash
# Nomada — arrancar, parar e manter.
#   ./nomada.sh iniciar | parar | reiniciar | estado | indexar | locais | registar
set -uo pipefail
. "$(dirname "$0")/ferramentas/comum.sh"
cd "$RAIZ" || exit 1
mkdir -p "$EXECUCAO" "$DADOS/zim" "$DADOS/mapas" "$DADOS/biblioteca"
LIVROS_XML="$DADOS/kiwix-biblioteca.xml"

a_correr() { # nome
  local f="$EXECUCAO/$1.pid"
  [ -f "$f" ] && kill -0 "$(cat "$f")" 2>/dev/null
}

porta_ativa() {
  python3 -c "import socket,sys; s=socket.socket(); s.settimeout(.5); sys.exit(s.connect_ex(('127.0.0.1', $1)))"
}

esperar_porta() { # porta segundos
  local i
  for ((i = 0; i < $2 * 4; i++)); do porta_ativa "$1" && return 0; sleep 0.25; done
  return 1
}

lancar() { # nome comando...
  local nome="$1"; shift
  nohup "$@" >> "$EXECUCAO/$nome.log" 2>&1 &
  echo $! > "$EXECUCAO/$nome.pid"
  disown 2>/dev/null || true
}

garantir_biblioteca() {
  if [ ! -f "$LIVROS_XML" ]; then
    registar
  fi
}

registar() {
  # (re)cria a lista de ZIMs a partir da pasta dados/zim
  local km; km=$(kiwix_bin kiwix-manage)
  local tmp="$LIVROS_XML.tmp"
  rm -f "$tmp"
  shopt -s nullglob
  local zims=("$DADOS"/zim/*.zim)
  shopt -u nullglob
  if [ ${#zims[@]} -gt 0 ] && [ -n "$km" ]; then
    "$km" "$tmp" add "${zims[@]}" >/dev/null
  else
    printf '<library version="20110515">\n</library>\n' > "$tmp"
  fi
  mv "$tmp" "$LIVROS_XML"
}

iniciar() {
  titulo "A iniciar o Nomada…"
  local ENDERECO="$NOMADA_ENDERECO"

  # enciclopédias
  if a_correr kiwix; then
    ok "Enciclopédias já a correr"
  else
    local ks; ks=$(kiwix_bin kiwix-serve)
    if [ -z "$ks" ]; then
      aviso "kiwix-serve não encontrado — corre ./instalar.sh"
    else
      garantir_biblioteca
      local args=(--library "$LIVROS_XML" --monitorLibrary --port "$KIWIX_PORTA")
      [ "$ENDERECO" = 127.0.0.1 ] && args+=(--address 127.0.0.1)
      lancar kiwix "$ks" "${args[@]}"
      if esperar_porta "$KIWIX_PORTA" 10; then ok "Enciclopédias (porta $KIWIX_PORTA)"
      else erro "As enciclopédias não arrancaram; vê $EXECUCAO/kiwix.log"; fi
    fi
  fi

  # cursos
  if [ -x "$KOLIBRI_VENV/bin/kolibri" ]; then
    if porta_ativa "$KOLIBRI_PORTA"; then
      ok "Cursos já a correr"
    else
      echo "  (o Kolibri demora uns segundos a arrancar…)"
      KOLIBRI_LISTEN_ADDRESS="$ENDERECO" "$KOLIBRI_VENV/bin/kolibri" start \
        --port "$KOLIBRI_PORTA" --zip-port "$KOLIBRI_ZIP_PORTA" >> "$EXECUCAO/kolibri.log" 2>&1
      if esperar_porta "$KOLIBRI_PORTA" 60; then ok "Cursos — Kolibri (porta $KOLIBRI_PORTA)"
      else erro "O Kolibri não arrancou; vê $EXECUCAO/kolibri.log"; fi
    fi
  fi

  # painel
  if a_correr painel; then
    ok "Painel já a correr"
  else
    lancar painel python3 "$RAIZ/painel/servidor.py"
    if esperar_porta "$PORTA" 10; then ok "Painel (porta $PORTA)"
    else erro "O painel não arrancou; vê $EXECUCAO/painel.log"; fi
  fi

  echo
  echo "${NEGRITO}Abre no navegador:${FIM}  http://localhost:$PORTA"
  if [ "$ENDERECO" = 0.0.0.0 ]; then
    local ip; ip=$(ip_local)
    [ -n "$ip" ] && echo "Noutros aparelhos da rede: http://$ip:$PORTA"
  fi
  echo "Para parar: ./nomada.sh parar"
}

parar_um() { # nome
  local f="$EXECUCAO/$1.pid"
  if [ -f "$f" ]; then
    local pid; pid=$(cat "$f")
    if kill "$pid" 2>/dev/null; then
      for _ in $(seq 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
      kill -9 "$pid" 2>/dev/null || true
      ok "$2 parado"
    fi
    rm -f "$f"
  fi
}

parar() {
  titulo "A parar o Nomada…"
  parar_um painel "Painel"
  parar_um kiwix "Enciclopédias"
  if [ -x "$KOLIBRI_VENV/bin/kolibri" ] && porta_ativa "$KOLIBRI_PORTA"; then
    "$KOLIBRI_VENV/bin/kolibri" stop >> "$EXECUCAO/kolibri.log" 2>&1 && ok "Cursos parados"
  fi
}

estado() {
  titulo "Estado do Nomada"
  porta_ativa "$PORTA"         && ok "Painel        http://localhost:$PORTA" || aviso "Painel parado"
  porta_ativa "$KIWIX_PORTA"   && ok "Enciclopédias http://localhost:$KIWIX_PORTA" || aviso "Enciclopédias paradas"
  if [ -x "$KOLIBRI_VENV/bin/kolibri" ]; then
    porta_ativa "$KOLIBRI_PORTA" && ok "Cursos        http://localhost:$KOLIBRI_PORTA" || aviso "Cursos parados"
  fi
  echo
  shopt -s nullglob
  local zims=("$DADOS"/zim/*.zim)
  echo "Enciclopédias/guias: ${#zims[@]}"
  [ -f "$DADOS/mapas/portugal.pmtiles" ] && echo "Mapa: sim ($(du -h "$DADOS/mapas/portugal.pmtiles" | cut -f1))" || echo "Mapa: não"
  echo "Biblioteca: $(find "$DADOS/biblioteca" -type f ! -name '.*' | wc -l) ficheiros"
  echo "Espaço usado: $(du -sh "$DADOS" 2>/dev/null | cut -f1)   livre: $(df -h "$DADOS" | awk 'NR==2{print $4}')"
}

case "${1:-ajuda}" in
  iniciar|start)     iniciar ;;
  parar|stop)        parar ;;
  reiniciar|restart) parar; iniciar ;;
  estado|status)     estado ;;
  indexar)           python3 "$RAIZ/ferramentas/indexar.py" "$DADOS/biblioteca" "$DADOS/biblioteca.db" ;;
  locais)            python3 "$RAIZ/ferramentas/locais.py" "$DADOS/mapas/portugal.pmtiles" "$DADOS/mapas/locais.tsv" ;;
  registar)          registar; ok "Lista de enciclopédias atualizada a partir de $DADOS/zim" ;;
  *)
    cat <<EOF
Nomada — uso: ./nomada.sh <comando>

  iniciar     arranca o painel, as enciclopédias e os cursos
  parar       para tudo
  reiniciar   para e volta a arrancar
  estado      mostra o que está a correr e os conteúdos instalados
  indexar     prepara a pesquisa dentro dos documentos da biblioteca
  registar    volta a ler a pasta dados/zim (se copiaste ZIMs à mão)
  locais      refaz o índice de locais do mapa
EOF
    ;;
esac
