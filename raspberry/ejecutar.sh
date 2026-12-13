#!/usr/bin/env bash
# Rastreo diario de licitaciones de Navaxis en la Raspberry Pi.
# Lo lanza cron. Uso:
#   ejecutar.sh                 rastreo normal
#   ejecutar.sh --si-falta      solo si hoy no ha salido bien (repesca)
#   ejecutar.sh --si-lo-piden   solo si en GitHub se ha cambiado .github/lanzar-rastreo.txt
set -uo pipefail

REPO_DIR="$HOME/rastreador-licitaciones-navaxis"
CONF_DIR="$HOME/.config/rastreador-navaxis"
TOKEN_FILE="$CONF_DIR/token"
OK_FILE="$CONF_DIR/ultimo-ok"
LANZAR_FILE="$CONF_DIR/ultimo-lanzar"
BLOQUEO="$CONF_DIR/en-marcha"

modo="${1:-}"
hoy="$(date +%F)"

log() { echo "[$(date '+%F %T')] $*"; }

if [ ! -s "$TOKEN_FILE" ]; then
  log "Falta el permiso de GitHub en $TOKEN_FILE. Vuelve a ejecutar el instalador."
  exit 1
fi
AUTH="$(printf 'x-access-token:%s' "$(cat "$TOKEN_FILE")" | base64 -w0)"
git_auth() { git -c http.extraHeader="Authorization: Basic $AUTH" "$@"; }

cd "$REPO_DIR" || { log "No existe $REPO_DIR"; exit 1; }

if [ "$modo" = "--si-falta" ] && [ "$(cat "$OK_FILE" 2>/dev/null)" = "$hoy" ]; then
  exit 0
fi

if [ "$modo" = "--si-lo-piden" ]; then
  git_auth fetch -q origin main || exit 0
  marca="$(git rev-parse origin/main:.github/lanzar-rastreo.txt 2>/dev/null || true)"
  [ -z "$marca" ] && exit 0
  if [ ! -f "$LANZAR_FILE" ]; then echo "$marca" > "$LANZAR_FILE"; exit 0; fi
  [ "$marca" = "$(cat "$LANZAR_FILE")" ] && exit 0
  echo "$marca" > "$LANZAR_FILE"
  log "Rastreo pedido desde GitHub"
fi

# Evitar dos rastreos a la vez
exec 9>"$BLOQUEO"
if ! flock -n 9; then
  log "Ya hay un rastreo en marcha; se omite este."
  exit 0
fi

log "Inicio del rastreo"
git_auth pull -q --rebase -X theirs origin main || log "Aviso: no se pudo actualizar el repositorio"

python3 rastreador.py
codigo=$?

git add -A datos pliegos NOVEDADES.md
if ! git diff --cached --quiet; then
  git commit -q -m "Rastreo $hoy (Raspberry Pi)"
  for intento in 1 2 3; do
    git_auth pull -q --rebase -X theirs origin main && git_auth push -q origin HEAD:main && break
    log "Fallo al subir a GitHub (intento $intento); reintentando"
    sleep 30
  done
fi

if [ $codigo -eq 0 ] && ! grep -q "Fuentes con error" NOVEDADES.md; then
  echo "$hoy" > "$OK_FILE"
  log "Rastreo correcto"
else
  log "Rastreo con errores (ver NOVEDADES.md)"
fi
