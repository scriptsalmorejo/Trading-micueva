# breakout15m — backtest de ruptura-retesteo para perpetuos (BTC 15m)

Esqueleto en Python para probar, con costes reales de Hyperliquid, una estrategia de
**ruptura → retesteo → confirmación** sobre niveles, con un filtro de sesgo direccional.
La lógica de entradas está adaptada a cripto 24/7 a partir de `options-direction-score`
(MIT). El código es nuevo.

**No envía órdenes.** Sirve para decidir si la idea merece pasar a paper trading.

## Requisitos

Python 3.10 o superior. No necesita instalar nada más.

## Uso

```bash
# Historia larga (recomendado): BTCUSDT perpetuo de Binance desde 2024 + funding real de Hyperliquid
python backtest.py --fuente binance --desde 2024-01

# Últimos ~52 días de Hyperliquid (el API solo da las 5000 velas más recientes).
# Se guardan en datos/ y se acumulan cada vez que lo ejecutas.
python backtest.py --fuente hyperliquid --coin BTC

# Variantes
python backtest.py --fuente binance --desde 2024-01 --solo-largos
python backtest.py --fuente binance --desde 2024-01 --sin-filtro-sesgo
python backtest.py --fuente binance --desde 2024-01 --riesgo 0.5 --apalancamiento 3
python backtest.py --fuente csv --csv mis_velas.csv

# Comprobar que todo funciona sin internet (datos inventados: el resultado no significa nada)
python backtest.py --fuente sintetico
python -m unittest test_backtest -v
```

Resultados en `resultados/`: `operaciones.csv` (una fila por operación), `equity.csv`
y `resumen.json` (métricas, descartes y la configuración usada).

## La estrategia

**Niveles** (se recalculan vela a vela, solo con datos ya cerrados):
- Máximo, mínimo y cierre del día UTC anterior.
- Pivotes de las últimas 48 h (2 velas a cada lado).
- VWAP diario desde las 00:00 UTC.

**Secuencia** (largos; cortos en espejo):
1. Ruptura: cierre por encima del nivel + 0,1·ATR viniendo de abajo.
2. Retesteo: en menos de 4 velas el mínimo vuelve al nivel sin perderlo al cierre.
3. Confirmación: un cierre supera el máximo de la vela de retesteo.

**Plan**: entrada entre el gatillo y gatillo + 0,25·ATR; stop bajo el mínimo del retesteo;
objetivo en el primer nivel en contra o a 2R. Se descarta si el stop es menor de 0,5·ATR o
mayor de 3·ATR, si el R/R hasta el primer obstáculo es menor de 1,5, si el precio ya se
alejó o si el sesgo no acompaña.

**Sesgo** (100 puntos, sin calibrar): VWAP 20, EMA9/20 15, EMA200 20, participación de
volumen 20 y flujo comprador/vendedor 25. El flujo solo existe con datos de Binance
(volumen taker buy). Con Hyperliquid el máximo alcanzable es 75. Para operar se exigen
15 puntos netos a favor (`min_bias_net`).

Todo se ajusta en `config.py`.

## Ejecución simulada

- Nada se ejecuta en la vela de la señal. En la siguiente: si abre dentro de la zona,
  entra a mercado (taker 0,045 % + 0,02 % de deslizamiento). Si abre más lejos, deja una
  límite en el peor precio aceptable (maker 0,015 %) durante 2 velas.
- Stop por toque, a mercado. Si la vela abre más allá del stop, sale a la apertura.
- Si una vela toca stop y objetivo, cuenta el stop.
- Salida por tiempo a las 8 h.
- Funding cada hora en punto con la tasa real de Hyperliquid (si falta, 0,00125 %/h).
- Tamaño: arriesga el 1 % del capital entre entrada y stop, **costes incluidos**, con
  apalancamiento máximo 5x y orden mínima de 10 USD.

## Cómo leer el resultado

- Mira primero **OUT-OF-SAMPLE** (el 30 % final). Lo que no funcione ahí no funciona.
- Con 100 USD y 1 % de riesgo, las comisiones y el deslizamiento se comen unos
  **0,15-0,25 R por operación**. Comprobado en un paseo aleatorio: sale ~0 R sin costes
  y -0,21 R con costes. La estrategia necesita ganar más que eso solo para empatar.
- Mínimos razonables antes de pasar a paper trading: 100 operaciones o más fuera de muestra,
  esperanza claramente positiva tras costes, profit factor por encima de 1,3, drawdown
  asumible y resultados parecidos en ambas mitades y en la mayoría de meses.
- Compara con `buy_and_hold_pct`: si casi todo el beneficio viene de los largos en una
  subida, no hay ventaja, solo exposición alcista.
- Si tocas parámetros, hazlo mirando solo el in-sample y valida después en el
  out-of-sample. Si optimizas sobre todo el histórico, el backtest deja de servir.

## Limitaciones

- Binance y Hyperliquid tienen precios casi idénticos en BTC, pero no iguales. El volumen
  se usa en relativo, así que la fuente afecta menos.
- No modela profundidad del libro, latencia ni ejecución parcial. Con 100 USD en BTC no
  importa. Con más tamaño o en altcoins, sí.
- El funding se calcula con el precio de apertura de la vela, no con el oráculo.
- Las velas OHLC no dicen qué pasó primero dentro de la vela. Se resuelve siempre en contra.
- Los huecos en los datos cancelan los setups abiertos.

## Siguiente paso

Si el out-of-sample convence: ejecutar la misma lógica en tiempo real en la testnet de
Hyperliquid, comparar cada operación con lo que dice el backtest y solo después usar
dinero real.

## Fase 2: bot en testnet (tendencia BTC diario)

`bot.py` opera **solo en la testnet** de Hyperliquid la estrategia de tendencia (Turtle System 1
diario, `trend.py`) con 2 % de riesgo sobre un capital virtual de 100 USDC. Las señales salen
de las velas diarias de mainnet (solo lectura) con la misma función que el backtest.

```bash
pip install -r requirements-bot.txt
cp .env.example .env            # clave de la API wallet de testnet + dirección principal
python bot.py simular           # sin claves: qué haría hoy
python bot.py estado            # cuenta y estado del bot
python bot.py ejecutar          # una vez al día, a las 00:05 UTC (cron)
python bot.py parar             # PARADA DE EMERGENCIA: cancela, cierra y bloquea
python bot.py reanudar          # quitar el bloqueo tras revisar
python bot.py comparar          # operaciones del bot frente al backtest
python -m unittest test_bot -v
```

Límites duros (en el código, `Limits`): pérdida de más del 6 % desde la ejecución anterior,
drawdown de más del 30 %, 1 entrada y 6 órdenes al día, apalancamiento ≤ 1,5x y nocional
≤ 400 USD, un solo trade abierto (bloquea si hay posiciones en otros activos), y la clave de la
wallet principal se rechaza. Cualquier situación rara (posición desconocida, stop rechazado,
cierre parcial, error del exchange) bloquea el bot con `estado/PARADA` hasta revisarlo.
Estado, diario de operaciones y log en `estado/` (fuera de git).
