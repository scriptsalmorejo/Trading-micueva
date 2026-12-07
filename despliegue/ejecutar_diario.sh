#!/usr/bin/env bash
# Ciclo diario del bot de testnet. Lo lanza el temporizador de systemd (o cron) a las 00:05 UTC.
# - Evita dos ejecuciones a la vez (flock).
# - Guarda la salida en estado/diario_ejecuciones.log.
# - Avisa si el bot falla o está bloqueado (y, si se pide, con un resumen diario).
# Aviso opcional en .env:
#   ALERTA_URL=https://ntfy.sh/<tema-largo-y-aleatorio>   (o cualquier URL que acepte un POST de texto)
#   ALERTA_DIARIA=1                                       (también un resumen cada día)
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"
mkdir -p estado
LOG="estado/diario_ejecuciones.log"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

leer_env() {  # lee una variable de .env sin ejecutar el fichero
    [ -f .env ] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- | tr -d '"'"'"
}
ALERTA_URL="$(leer_env ALERTA_URL || true)"
ALERTA_DIARIA="$(leer_env ALERTA_DIARIA || true)"

avisar() {
    echo "$(date -u +%FT%TZ) AVISO: $1" >> "$LOG"
    if [ -n "${ALERTA_URL:-}" ]; then
        curl -s -m 20 -H "Title: bot testnet BTC" --data-binary "$1" "$ALERTA_URL" > /dev/null \
            || echo "$(date -u +%FT%TZ) no se pudo enviar el aviso" >> "$LOG"
    fi
}

exec 9> estado/.bloqueo_ejecucion
if ! flock -n 9; then
    avisar "Otra ejecución sigue en marcha; esta se salta."
    exit 1
fi

{
    echo "===== $(date -u +%FT%TZ)"
    SALIDA="$("$PY" bot.py ejecutar 2>&1)"
    CODIGO=$?
    echo "$SALIDA"
    echo "código de salida: $CODIGO"
} >> "$LOG" 2>&1

ULTIMO="$(awk '/^===== /{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$LOG" | tail -n 15)"

if [ -f estado/PARADA ]; then
    avisar "BOT BLOQUEADO: $(cat estado/PARADA). Revisa con 'python bot.py estado' y, si todo está bien, 'python bot.py reanudar'."
elif ! echo "$ULTIMO" | grep -q "código de salida: 0"; then
    avisar "El bot terminó con error. Últimas líneas: $(echo "$ULTIMO" | tail -n 6)"
elif [ "${ALERTA_DIARIA:-0}" = "1" ]; then
    avisar "OK: $(echo "$ULTIMO" | grep -vE '^=====|código de salida' | grep -v '^$' | tail -n 3)"
fi
