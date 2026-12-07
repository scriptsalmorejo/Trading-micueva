# CLAUDE.md — breakout15m

## Quién soy y cómo trabajar conmigo
- Rubén, España. Responde siempre en español, directo y con listas cortas, sin introducciones.
- Python nivel intermedio; en trading me considero principiante. Explica lo nuevo, no lo básico.
- Si mi plan o una idea tiene fallos, dímelo claramente. Si un resultado es malo, dilo tal cual.
- Pregunta antes de asumir si falta algo importante.

## Objetivo
Bot propio para operar **perpetuos de BTC en Hyperliquid en velas de 15 minutos**, empezando
con **100 USDC**. Fases y orden obligatorio:
1. **Backtest con datos reales** (fase actual): ¿hay ventaja después de costes?
2. **Testnet de Hyperliquid** (`https://api.hyperliquid-testnet.xyz`) con la misma lógica en
   tiempo real, durante al menos 4 semanas, comparando cada operación con el backtest.
3. **Real con 100 USDC**, solo si las dos fases anteriores lo justifican.

No pasar de fase sin mi confirmación explícita.

## Estado (diciembre 2026)
- **Archivada**: ruptura-retesteo en BTC 15m. Sin ventaja en 9 variantes in-sample (detalle en
  `experimentos.md`, desde la prueba 000 hasta el ARCHIVO).
- **Archivada también en 1h** (prueba 004): ~0 R antes de costes, −0,07 R después; 0,27 ops/semana.
- **Archivado también el panel "SolPulse"** (prueba 009, `pullback.py`, `--estrategia retroceso`):
  primer retroceso a EMA9 a favor de EMA50/200 de 4 h, ADX y RSI. IS 15m −0,12 R (615 ops),
  1h −0,22 R, 15m con filtro de sesión −0,19 R; ~0 R o menos antes de costes. OOS no mirado.
  En SOL y ETH (prueba 010) pierde en 5 de 6; SOL 1h +0,15 R en IS pero ~0 R en OOS (90 ops).
- **Archivada también la ruptura de 15m a favor del Turtle diario** (prueba 012, `intradia.py`,
  `--estrategia intradia`): IS −0,03 R (1.163 ops; +0,02 R antes de costes). La ventaja diaria
  no se traslada a operaciones que cierran cada día.
- **En estudio**: tendencia Turtle System 1 diario (`trend.py`, pruebas 005-006). Positivo en IS y
  OOS en BTC y ETH, y en 7 de 8 activos nuevos (531 ops, +0,54 R, PF 1,91); la ganancia viene de
  los largos y de pocas operaciones grandes. Con 100 USDC solo BTC es operable (orden mínima).
  Validación multiactivo: `python cartera.py`. Cartera BTC+ETH en una sola cuenta (prueba 011,
  `python cartera_conjunta.py`): 18/18 parámetros vecinos positivos y E +0,47 R con costes
  estresados; ETH no mejora el riesgo ajustado (correlación 0,64); ~900-1.000 días sin máximos.
- **Fase 2 (testnet) iniciada el 2026-12-07** con confirmación de Rubén: BTC diario, Turtle S1,
  2 % de riesgo, capital virtual 100 USDC. `bot.py` (solo testnet) y `test_bot.py`.
  Señales con velas de mainnet (solo lectura); órdenes en testnet. En marcha en el VPS de Rubén
  desde el 2026-12-08 (systemd, 00:05 UTC, avisos ntfy); guía en `despliegue/VPS.md`.
  No operar a mano en esa cuenta de testnet: el bot se bloquea ante posiciones que no conoce. El deslizamiento de testnet
  no es representativo (libro muy fino).
- Opciones nuevas: `--estrategia {ruptura,tendencia,retroceso,intradia}`, `--filtro-sesion`, `--control`, `--intervalo 1d`, `--intervalo {15m,1h,4h}`, `--modo {ruptura,fallo}`, `--solo-in-sample`,
  filtros opcionales (`--filtro-tendencia-4h`, `--filtro-volatilidad`, `--ruptura-atr`,
  `--volumen-ruptura`, `--excluir-niveles`). Con `--fuente binance`, el funding que falta en
  Hyperliquid (antes de 2023) se completa con el real de Binance.

## Estructura
- `config.py`: `StrategyConfig` (estrategia) y `BacktestConfig` (capital, riesgo, costes).
- `data.py`: velas y funding de Hyperliquid (`/info`: `candleSnapshot`, `fundingHistory`),
  histórico de Binance (`data.binance.vision`, BTCUSDT perpetuo, con volumen taker buy),
  CSV propio, limpieza de datos y generador sintético para pruebas.
- `indicators.py`: EMA (inicializada con SMA), ATR de Wilder, VWAP diario 00:00 UTC,
  volumen medio de la misma franja horaria y pivotes confirmados. Todos causales.
- `strategy.py`: niveles (día anterior, pivotes de 48 h, VWAP), secuencia
  ruptura → retesteo → confirmación, plan (entrada, stop, objetivo) y sesgo de 100 puntos.
- `backtest.py`: simulación vela a vela, tamaño por riesgo, comisiones, funding, métricas,
  división in-sample/out-of-sample y CLI.
- `trend.py`: seguimiento de tendencia (Turtle System 1: Donchian 20/10, stop 2 ATR) con su
  propio motor; reutiliza costes, tamaño, funding y métricas de `backtest.py`.
- `pullback.py`: retroceso a EMA9 a favor de 4 h (reglas del panel SolPulse, prueba 009).
- `cartera_conjunta.py`: Turtle S1 con varios activos en una sola cuenta (prueba 011).
- `intradia.py`: ruptura de 15m a favor del régimen Turtle diario (prueba 012).
- `bot.py`: bot de testnet (estado, límites duros, conciliación, parada de emergencia, diario).
  `riesgo.py`: perfil de riesgo de una carpeta de resultados. `cartera.py`: validación multiactivo.
- `test_backtest.py`: tests de indicadores, ejecución, tamaño, parsers y **no look-ahead**.
- `experimentos.md`: registro de todas las pruebas (en git).
- Salidas en `resultados/`; caché de datos en `datos/` (ambas en `.gitignore`).

## Comandos
```bash
python -m unittest test_backtest -v
python backtest.py --fuente binance --desde 2024-01        # historia larga
python backtest.py --fuente hyperliquid --coin BTC         # últimas ~5000 velas
python backtest.py --fuente sintetico                       # solo para probar el código
```
Opciones: `--solo-largos`, `--solo-cortos`, `--sin-filtro-sesgo`, `--riesgo`,
`--apalancamiento`, `--capital`, `--split`, `--salida`, `--intervalo`, `--modo`,
`--solo-in-sample` (ver "Estado").

## Hechos verificados (diciembre 2026)
- Comisiones perps tier 0: taker 0,045 %, maker 0,015 %.
- Funding horario (1/8 de la tasa de 8 h); pagos = tamaño × precio oráculo × tasa.
- Orden mínima: 10 USD de nocional.
- `candleSnapshot` solo da las 5000 velas más recientes (~52 días en 15m). El script las
  acumula en `datos/` entre ejecuciones.
- Faucet de testnet: 1.000 USDC de prueba en https://app.hyperliquid-testnet.xyz/drip, solo si la
  misma dirección ha depositado en mainnet. API wallets: solo firman; para consultar hay que usar
  la dirección principal; pueden caducar o podarse; no reutilizar direcciones (docs, dic. 2026).
- SDK oficial: `hyperliquid-python-sdk` (0.24.1). Para operar, usar una **API wallet (agente)**, que
  puede abrir y cancelar órdenes pero no retirar fondos. `account_address` = dirección de
  la wallet principal.
Si algo de esto importa para un cambio, vuelve a comprobarlo en la documentación oficial.

## Reglas del proyecto
1. **Causalidad**: todo indicador o regla nueva solo puede usar velas cerradas hasta i.
   El test `test_prefix_invariance` tiene que seguir pasando. Ejecuta los tests después de
   cada cambio.
2. **Costes intocables**: no quites ni rebajes comisiones, deslizamiento o funding para
   mejorar resultados. Si cambias el modelo de ejecución, dime qué cambia y por qué.
3. **Nada de sobreoptimizar**: ajusta parámetros solo con el in-sample (`--split`, por
   defecto 70 %) y evalúa en el out-of-sample. Registra cada prueba (parámetros y resultado
   OOS) en `experimentos.md`, incluidas las que salen mal.
4. **Informes**: primero el out-of-sample; después nº de operaciones, esperanza en R tras
   costes, profit factor, drawdown, acierto, desglose por dirección y nivel, resultado por
   mes y comparación con buy & hold.
5. **Dependencias**: el backtest usa solo la biblioteca estándar. Para testnet y real se
   permite `hyperliquid-python-sdk`; cualquier otra, consúltamelo.
6. **Seguridad**:
   - Nunca envíes órdenes reales (mainnet) sin que yo lo pida explícitamente en ese momento.
   - Claves solo en `.env` (añadido a `.gitignore`); nunca en el código, logs ni commits.
   - Nunca uses la clave privada de la wallet principal; solo la de la API wallet.
   - En testnet y real: límites duros en código (pérdida diaria máxima, nº máximo de
     operaciones al día, tamaño máximo, un solo trade abierto) y parada de emergencia.

## Criterios para pasar de fase
- **Backtest → testnet**: al menos 100 operaciones fuera de muestra; esperanza positiva tras
  costes (idealmente > 0,1 R); profit factor > 1,3; resultados parecidos en ambas mitades y
  en la mayoría de meses; drawdown asumible; y que el resultado no dependa solo de los largos
  en una subida de BTC.
- **Testnet → real**: 4 semanas o más; deslizamiento y ejecuciones reales parecidos a los
  del backtest; ningún fallo de órdenes, reconexión o estado sin resolver.

## Referencia de costes
En un paseo aleatorio sin deriva, la estrategia da unos 0 R sin costes y −0,21 R con
costes. Con 100 USDC y stops de 15m, los costes se comen unos 0,15-0,25 R por operación.

## Ideas pendientes (probar solo en in-sample, de una en una)
- Toma de beneficio parcial en 1R y stop a break-even.
- Filtro horario (por ejemplo, solo sesión europea y apertura de Nueva York).
- Filtro de régimen (ATR relativo o tendencia en 4h).
- Probar ETH y SOL con la misma configuración, sin reajustarla.
- Walk-forward con varias ventanas en lugar de un solo corte 70/30.
- Turtle con entrada 40-55 / salida 10 (mejor en 011, pero elegido mirando todo el histórico):
  solo con datos nuevos o activos no usados.
