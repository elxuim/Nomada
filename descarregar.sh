#!/usr/bin/env bash
# Nomada — descarregar conteúdos (precisa de internet).
#   ./descarregar.sh               menu
#   ./descarregar.sh recomendado   seleção recomendada
#   ./descarregar.sh atualizar     versões novas do que já tens
set -euo pipefail
. "$(dirname "$0")/ferramentas/comum.sh"
exec python3 "$RAIZ/ferramentas/descarregar.py" "$@"
