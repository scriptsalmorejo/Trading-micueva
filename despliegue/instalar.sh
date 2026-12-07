#!/usr/bin/env bash
# Instalación en el VPS (Ubuntu/Debian con systemd), como usuario normal (no root).
# Uso, desde la carpeta del repositorio ya clonado:  bash despliegue/instalar.sh
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

python3 -c 'import sys; assert sys.version_info >= (3, 10), "Hace falta Python 3.10 o superior"'
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements-bot.txt

if [ ! -f .env ]; then
    cp .env.example .env
    echo "Creado .env: rellénalo con la clave de la API wallet de TESTNET y tu dirección principal."
fi
chmod 600 .env
chmod +x despliegue/ejecutar_diario.sh
mkdir -p estado

echo "Tests del bot y del backtest..."
.venv/bin/python -m unittest test_bot test_backtest 2>&1 | tail -n 3

# Temporizador de systemd de usuario: todos los días a las 00:05 UTC.
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/bot-testnet.service" <<UNIT
[Unit]
Description=Bot de tendencia BTC (testnet Hyperliquid) - ciclo diario
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=$DIR
ExecStart=$DIR/despliegue/ejecutar_diario.sh
UNIT
cat > "$UNIT_DIR/bot-testnet.timer" <<UNIT
[Unit]
Description=Bot de tendencia BTC (testnet) a las 00:05 UTC

[Timer]
OnCalendar=*-*-* 00:05:00 UTC
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
UNIT
# Con "sudo su - bot" no hay sesión de systemd de usuario: se usa la de linger si existe.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if systemctl --user daemon-reload 2>/dev/null; then
    echo "Unidades de systemd instaladas."
else
    echo "AVISO: no se pudo hablar con systemd de usuario. Desde un usuario con sudo ejecuta"
    echo "       'sudo loginctl enable-linger $USER', vuelve a entrar como $USER y repite este script."
fi
echo
echo "Instalado. Pasos siguientes:"
echo "  1) Rellena .env (nano .env) y prueba:  .venv/bin/python bot.py estado"
echo "  2) Actívalo:  systemctl --user enable --now bot-testnet.timer"
echo "  3) Comprueba:  systemctl --user list-timers bot-testnet.timer"
echo "  (Si systemctl --user falla: export XDG_RUNTIME_DIR=/run/user/\$(id -u) y repite.)"
