# shellcheck shell=bash disable=SC2034
# Definições partilhadas pelos scripts do Nomada (não executar diretamente).

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# valores por omissão (podem ser alterados em nomada.conf)
DADOS="$RAIZ/dados"
PORTA=8080
KIWIX_PORTA=8090
KOLIBRI_PORTA=8091
KOLIBRI_ZIP_PORTA=8092
REDE_LOCAL=sim

if [ -f "$RAIZ/nomada.conf" ]; then
  # shellcheck disable=SC1091
  . "$RAIZ/nomada.conf"
fi
DADOS="${DADOS/#\~/$HOME}"

export NOMADA_DADOS="$DADOS"
export NOMADA_PORTA="$PORTA"
export NOMADA_KIWIX_PORTA="$KIWIX_PORTA"
export NOMADA_KOLIBRI_PORTA="$KOLIBRI_PORTA"
if [ "$REDE_LOCAL" = "sim" ]; then
  export NOMADA_ENDERECO="0.0.0.0"
else
  export NOMADA_ENDERECO="127.0.0.1"
fi

KOLIBRI_VENV="$RAIZ/.kolibri"
export KOLIBRI_HOME="$DADOS/kolibri"
export KOLIBRI_DISABLE_PING=1
EXECUCAO="$DADOS/.execucao"   # ficheiros .pid e registos

if [ -t 1 ]; then
  VERDE=$'\e[32m'; AMARELO=$'\e[33m'; VERMELHO=$'\e[31m'; NEGRITO=$'\e[1m'; FIM=$'\e[0m'
else
  VERDE=""; AMARELO=""; VERMELHO=""; NEGRITO=""; FIM=""
fi
ok()    { echo "${VERDE}✓${FIM} $*"; }
aviso() { echo "${AMARELO}!${FIM} $*"; }
erro()  { echo "${VERMELHO}✗${FIM} $*" >&2; }
titulo(){ echo; echo "${NEGRITO}$*${FIM}"; }

kiwix_bin() {
  # kiwix-serve / kiwix-manage: primeiro o da pasta bin/, depois o do sistema
  if [ -x "$RAIZ/bin/$1" ]; then echo "$RAIZ/bin/$1"; else command -v "$1" || true; fi
}

ip_local() {
  local ip=""
  if command -v hostname >/dev/null 2>&1; then
    ip=$(hostname -I 2>/dev/null | awk '{print $1}')
  fi
  if [ -z "$ip" ] && command -v ip >/dev/null 2>&1; then
    ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')
  fi
  echo "$ip"
}
