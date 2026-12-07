# Bot de testnet en un VPS

Probado con Ubuntu/Debian y systemd. Python 3.10 o superior. Unos 100 MB de disco y memoria
mínima: el bot se ejecuta un minuto al día.

## 1. Preparar el VPS (una vez)
- Usuario normal para el bot (no root): `sudo adduser bot` y entra como `bot`.
- Paquetes: `sudo apt install -y git python3 python3-venv curl`.
- Hora sincronizada (Hyperliquid rechaza firmas con hora muy desfasada):
  `timedatectl status` debe decir `System clock synchronized: yes`.
- Acceso SSH solo con clave y cortafuegos con únicamente SSH abierto (el bot no necesita
  puertos de entrada).

## 2. Traer el código
El repositorio es privado: usa una **deploy key de solo lectura** (GitHub → repositorio →
Settings → Deploy keys) en lugar de tu cuenta.
```bash
ssh-keygen -t ed25519 -f ~/.ssh/trading_deploy -N ""
cat ~/.ssh/trading_deploy.pub          # pégala como deploy key, sin permiso de escritura
GIT_SSH_COMMAND="ssh -i ~/.ssh/trading_deploy" \
  git clone -b claude/determined-bohr-oiottx git@github.com:scriptsalmorejo/Trading-micueva.git
cd Trading-micueva
git config core.sshCommand "ssh -i ~/.ssh/trading_deploy"
```

## 3. Instalar
Antes, desde un usuario con sudo (no `bot`): `sudo loginctl enable-linger bot`. Así el
temporizador funciona sin sesión abierta. Después, como `bot`:
```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)   # necesario si entraste con "sudo su - bot"
bash despliegue/instalar.sh
nano .env                 # HL_AGENT_PRIVATE_KEY (API wallet de testnet) y HL_ACCOUNT_ADDRESS
.venv/bin/python bot.py simular
.venv/bin/python bot.py estado
systemctl --user enable --now bot-testnet.timer
systemctl --user list-timers bot-testnet.timer     # próxima ejecución: 00:05 UTC
```

## 4. Avisos al móvil (opcional)
El script avisa si el bot falla o se bloquea. Con ntfy (app gratuita, sin cuenta):
1. Instala la app ntfy y suscríbete a un tema **largo y aleatorio** (quien sepa el nombre del
   tema puede leer los avisos): por ejemplo, la salida de `openssl rand -hex 16`.
2. En `.env`: `ALERTA_URL=https://ntfy.sh/<ese-tema>` y, si quieres un resumen diario que además
   confirma que el bot sigue vivo, `ALERTA_DIARIA=1`.
3. Prueba: `curl -d "prueba" https://ntfy.sh/<ese-tema>`.
Los avisos no incluyen claves ni la dirección de la cuenta.

## 5. Día a día
| Qué | Comando |
|---|---|
| Ver estado | `.venv/bin/python bot.py estado` |
| Últimas ejecuciones | `tail -n 40 estado/diario_ejecuciones.log` |
| Operaciones | `cat estado/diario_testnet.csv` |
| Comparar con el backtest | `.venv/bin/python bot.py comparar` |
| Lanzar a mano el ciclo | `systemctl --user start bot-testnet.service` |
| **Parada de emergencia** | `.venv/bin/python bot.py parar` |
| Desbloquear tras revisar | `.venv/bin/python bot.py reanudar` |
| Desactivar el temporizador | `systemctl --user disable --now bot-testnet.timer` |
| Actualizar el código | `git pull && .venv/bin/python -m unittest test_bot test_backtest` |

## Seguridad
- `.env` con permisos 600 (lo hace `instalar.sh`); nunca en git ni en avisos.
- Solo la clave de la API wallet de **testnet**. Si se filtra, revócala en la app y crea otra
  (no reutilices direcciones de API wallet).
- El bot no puede operar en mainnet: solo crea el cliente de órdenes con la URL de testnet.
