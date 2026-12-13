#!/usr/bin/env bash
# Instalador del rastreador de licitaciones de Navaxis en una Raspberry Pi (Raspberry Pi OS).
# Uso (en la terminal de la Raspberry):
#   curl -fsSL https://raw.githubusercontent.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis/main/raspberry/instalar.sh | bash
set -euo pipefail

REPO_URL="https://github.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis.git"
REPO_DIR="$HOME/rastreador-licitaciones-navaxis"
CONF_DIR="$HOME/.config/rastreador-navaxis"
TOKEN_FILE="$CONF_DIR/token"
LOG="$HOME/rastreador.log"

echo
echo "=== Instalación del rastreador de licitaciones de Navaxis ==="
echo

# 1. Programas necesarios
if ! command -v git >/dev/null || ! command -v python3 >/dev/null; then
  echo "Instalando git y python3 (puede pedir la contraseña de la Raspberry)..."
  sudo apt-get update -qq && sudo apt-get install -y -qq git python3
fi
python3 -c 'import sys; assert sys.version_info >= (3, 9)' || { echo "Hace falta Python 3.9 o superior."; exit 1; }

# 2. Hora de Madrid
if command -v timedatectl >/dev/null && [ "$(timedatectl show -p Timezone --value 2>/dev/null)" != "Europe/Madrid" ]; then
  echo "Poniendo la zona horaria de Madrid..."
  sudo timedatectl set-timezone Europe/Madrid || true
fi

# 3. Permiso de GitHub (se guarda solo en esta Raspberry, legible solo por este usuario)
mkdir -p "$CONF_DIR"
chmod 700 "$CONF_DIR"
if [ ! -s "$TOKEN_FILE" ]; then
  echo
  echo "Pega el permiso de GitHub (empieza por github_pat_) y pulsa Intro."
  echo "(No se verá nada mientras lo pegas; es normal.)"
  read -rs TOKEN < /dev/tty
  echo
  case "$TOKEN" in github_pat_*|ghp_*) ;; *) echo "Eso no parece un permiso de GitHub. Vuelve a ejecutar el instalador."; exit 1;; esac
  printf '%s' "$TOKEN" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi
AUTH="$(printf 'x-access-token:%s' "$(cat "$TOKEN_FILE")" | base64 -w0)"

# 4. Copia del repositorio
if [ -d "$REPO_DIR/.git" ]; then
  git -C "$REPO_DIR" -c http.extraHeader="Authorization: Basic $AUTH" pull -q --rebase origin main
else
  git -c http.extraHeader="Authorization: Basic $AUTH" clone -q "$REPO_URL" "$REPO_DIR"
fi
git -C "$REPO_DIR" config user.name "rastreador-navaxis (Raspberry Pi)"
git -C "$REPO_DIR" config user.email "julianmateoslambertos-star@users.noreply.github.com"
chmod +x "$REPO_DIR/raspberry/ejecutar.sh"

# Comprobar que el permiso deja escribir
if ! git -C "$REPO_DIR" -c http.extraHeader="Authorization: Basic $AUTH" push -q --dry-run origin HEAD:main 2>/dev/null; then
  echo "El permiso de GitHub no deja subir cambios. Revisa que tenga Contents: Read and write."
  rm -f "$TOKEN_FILE"
  exit 1
fi

# 5. Tareas programadas (cron), hora de Madrid
EJ="$REPO_DIR/raspberry/ejecutar.sh"
( crontab -l 2>/dev/null | grep -v "rastreador-licitaciones-navaxis" ;
  echo "20 6 * * 1-5 $EJ >> $LOG 2>&1   # rastreador-licitaciones-navaxis: rastreo diario"
  echo "5 7 * * 1-5 $EJ --si-falta >> $LOG 2>&1   # rastreador-licitaciones-navaxis: repesca si falló"
  echo "*/15 * * * * $EJ --si-lo-piden >> $LOG 2>&1   # rastreador-licitaciones-navaxis: lanzado desde GitHub"
) | crontab -

echo
echo "Instalado. Rastreo de lunes a viernes a las 6:20 (repesca a las 7:05 si falla)."
echo "Lanzando ahora el primer rastreo (revisa los últimos 30 días; puede tardar un rato)..."
nohup "$EJ" >> "$LOG" 2>&1 &
echo
echo "Para ver cómo va:   tail -f $LOG   (Ctrl+C para salir)"
echo "Ya puedes cerrar esta ventana; la Raspberry sigue sola."
