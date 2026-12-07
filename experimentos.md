# Registro de experimentos

Formato: fecha · fuente · cambio (solo in-sample) · parámetros · resultado IS · resultado OOS · decisión.

## 000 — Línea base (config.py original, sin cambios) — 2026-12-07

### Binance BTCUSDT 15m, 2024-01-01 → 2026-12-05, split 70 %
- IS (2024-01 → 2026-01-18): 140 ops, E = −0,332 R, PF 0,50, DD −39,0 %, acierto 28,6 %.
- **OOS (2026-01-19 → 2026-12-05): 51 ops, E = −0,527 R (antes de costes −0,377 R), PF 0,31,
  DD −24,5 %, acierto 17,6 %.** Largos −0,48 R (n=28), cortos −0,59 R (n=23).
  Niveles: pivot_low −0,73 R (n=22), pivot_high −0,46 R (n=23), vwap +0,16 R (n=5),
  prior_close −1,0 R (n=1). 11 de 11 meses en negativo. Mitades: −0,56 R / −0,49 R.
  Buy & hold OOS −54 %; estrategia −23,8 %.
- Decisión: **sin ventaja**. No pasa a testnet.

### Hyperliquid BTC 15m, 2026-10-16 → 2026-12-07 (5000 velas), split 70 %
- IS: 5 ops, E = +0,60 R (muestra irrelevante).
- **OOS (2026-11-21 → 2026-12-07): 7 ops, 0 aciertos, E = −0,994 R, DD −7,1 %.**
  Buy & hold OOS −19,2 %.
- Decisión: muestra demasiado pequeña; coherente con Binance.

## 001 — Filtro de régimen (solo in-sample) — 2026-12-07

Binance BTCUSDT 15m, IS = 2024-01-01 → 2026-01-18 (`--solo-in-sample`, datos cortados al 70 %;
el OOS no se calcula). Parámetros fijados antes de mirar, sin barrido:
- Tendencia: cierre de la última vela de 4 h cerrada frente a su EMA50; solo a favor.
- Volatilidad: ATR(14)/precio ≥ mediana de los últimos 30 días (2880 velas).
Criterio para mirar el OOS: IS con E > +0,1 R tras costes y ≥ 100 operaciones.

| Prueba | Flags | Ops IS | E neto | E bruto | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|---|
| 000 base | — | 140 | −0,332 R | −0,204 R | 0,50 | −39,0 % | 28,6 % | 5/24 | −0,38 / −0,29 |
| 001a | `--filtro-tendencia-4h` | 98 | −0,285 R | −0,159 R | 0,57 | −27,1 % | 29,6 % | 7/22 | −0,38 / −0,19 |
| 001b | `--filtro-volatilidad` | 100 | −0,408 R | −0,296 R | 0,41 | −34,9 % | 26,0 % | 1/22 | −0,40 / −0,42 |
| 001c | ambos | 69 | −0,368 R | −0,257 R | 0,48 | −25,8 % | 26,1 % | 3/20 | −0,44 / −0,30 |

- 001a mejora +0,05 R, dentro del ruido (error típico ≈ 0,1 R con ~100 ops). Cortos −0,33 R, largos −0,23 R.
- 001b empeora: la estrategia lo hace peor con volatilidad alta.
- OOS: **no evaluado** (ninguna variante cumple el criterio). Decisión: descartado.

## 002 — Ruptura más exigente (solo in-sample) — 2026-12-07

Mismo IS que 001 (`--solo-in-sample`). Parámetros fijados a priori: margen de cierre de ruptura
0,3·ATR (antes 0,1; el margen de retesteo y stop sigue en 0,1); volumen de la vela de ruptura
≥ 1,5 × media de su franja (20 días). Regla previa: quitar pivotes si siguen < −0,3 R en IS.

| Prueba | Flags | Ops IS | E neto | E bruto | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|---|
| 002a | `--ruptura-atr 0.3` | 76 | −0,235 R | −0,109 R | 0,60 | −20,1 % | 34,2 % | 8/23 | −0,38 / −0,09 |
| 002b | `--volumen-ruptura 1.5` | 59 | −0,382 R | −0,270 R | 0,44 | −21,8 % | 25,4 % | 4/22 | −0,37 / −0,40 |
| 002c | ambos | 42 | −0,344 R | −0,227 R | 0,45 | −15,1 % | 28,6 % | 4/19 | −0,41 / −0,28 |
| 002d | 002a + `--excluir-niveles pivot_low` | 47 | −0,087 R | +0,043 R | 0,83 | −12,1 % | 38,3 % | 7/20 | −0,30 / +0,12 |

- 002a: pivot_high −0,10 R (n=40), pivot_low −0,43 R (n=33) → se prueba 002d.
- 002b: el filtro de volumen empeora (las rupturas con mucho volumen fallan igual o más).
- 002d: sigue negativo; 37 de 47 son largos en pivot_high con BTC +121 % en el IS, y la
  exclusión de pivot_low se eligió mirando el propio IS (sesgo de selección). Una mitad
  negativa, 7/20 meses positivos, 47 ops.
- OOS: **no evaluado** (ninguna variante cumple E > +0,1 R con ≥ 100 ops). Decisión: descartado.

## 003 — Estrategia contraria: operar la ruptura fallida (solo in-sample) — 2026-12-07

`--modo fallo`. Reglas fijadas antes de mirar: señal = `failed_breakout` de la secuencia original
(margen 0,1·ATR, todos los niveles); dirección contraria a la ruptura; entrada desde el cierre de la
vela de fallo hasta 0,25·ATR más allá; stop tras el extremo de la ruptura (vela de ruptura → fallo)
± 0,1·ATR; objetivo, filtros (stop 0,5–3 ATR, R/R ≥ 1,5), sesgo, costes y ejecución sin cambios.
Verificado: con el refactor, el modo original sigue dando 140 ops / −0,332 R en IS.

| Prueba | Ops IS | E neto | E bruto | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|
| 003 | 282 | −0,326 R | −0,188 R | 0,52 | −62,5 % | 27,0 % | 4/25 | −0,36 / −0,29 |

- Largos −0,39 R (n=156), cortos −0,25 R (n=126). pivot_high −0,43 R, pivot_low −0,25 R.
- Ruptura y fallo pierden casi lo mismo antes de costes (−0,20 R y −0,19 R): lo negativo no es la
  dirección sino lo común a ambas (stop pegado a un extremo reciente + 0,1·ATR, objetivo 2R en 8 h).
- OOS: **no evaluado**. Decisión: descartado.

## ARCHIVO — Ruptura-retesteo en BTC 15m — 2026-12-07

Archivada sin pasar a testnet. 9 variantes (000, 001a-c, 002a-d, 003), todas negativas en IS
tras costes (mejor: 002d, −0,087 R con 47 ops y sesgo de selección). Ruptura y su contraria
pierden ~−0,2 R antes de costes: el problema parece la geometría (stop pegado a un extremo de
15m, objetivo 2R en 8 h), no la dirección. El código queda con todo apagado por defecto
(`--modo ruptura`, intervalo 15m) para poder reproducir cada prueba.

## 004 — Misma familia de reglas en velas de 1h (registrada ANTES de ejecutar) — 2026-12-07

- Datos: Binance BTCUSDT perpetuo 1h, 2020-01 → 2026-12; split 70 % (`--solo-in-sample`).
- Funding: Hyperliquid donde existe; antes, funding real de Binance (8 h repartido en horas);
  tasa fija solo si faltan ambos. Comisiones, deslizamiento y ejecución sin cambios.
- Reglas: las mismas en número de velas (pivotes 192 velas = 8 días, retesteo/confirmación
  4 velas = 4 h, salida por tiempo 32 velas = 32 h, EMA200 = ~8 días). Único ajuste por
  calendario: el VWAP no se opera en su primera hora (1 vela). Sin filtros de régimen ni de ruptura.
- Dos pruebas, solo estas: 004a `--modo ruptura`, 004b `--modo fallo`.
- Criterio para mirar el OOS (una sola vez): IS con E > +0,1 R tras costes, ≥ 100 ops,
  PF > 1,2, ambas mitades positivas y no dependiente solo de largos.

### Resultados 004 (IS = 2020-01-01 → 2024-11-06, BTC buy & hold +933 %)

| Prueba | Ops IS | Ops/sem | E neto | E bruto | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|---|
| 004a ruptura 1h | 69 | 0,27 | −0,073 R | +0,003 R | 0,87 | −12,3 % | 34,8 % | 17/40 | −0,04 / −0,11 |
| 004b fallo 1h | 156 | 0,62 | −0,117 R | −0,042 R | 0,81 | −26,9 % | 31,4 % | 22/54 | −0,12 / −0,11 |

- Funding: 30 726 h de Hyperliquid y 30 025 h de Binance (2020-2023); 0 h con tasa supuesta.
- En 1h los costes bajan a ~0,08 R/op (frente a ~0,13 R en 15m) y la pérdida antes de costes
  desaparece, pero no aparece ventaja: ~0 R antes de costes, como un paseo aleatorio.
- 004a: cortos +0,12 R (n=26) y pivot_low +0,20 R (n=18): muestras mínimas; no se persiguen.
- Frecuencia: 0,27 ops/semana → 100 ops OOS exigirían ~7 años solo de OOS.
- OOS: **no evaluado** (no cumple el criterio). Decisión: descartado. La familia
  ruptura-retesteo / ruptura fallida queda sin ventaja en BTC en 15m y en 1h.

## 005 — Seguimiento de tendencia: Turtle System 1 diario (registrada ANTES de ejecutar) — 2026-12-07

Hipótesis nueva (momentum de series temporales, documentado en la literatura). Reglas estándar,
sin parámetros propios ni barrido:
- Velas diarias (UTC). Señal al cierre: cierre > máximo de los 20 días anteriores → largo;
  cierre < mínimo de los 20 días anteriores → corto. Entrada a mercado en la apertura siguiente.
- Stop inicial: entrada ∓ 2·ATR(20, Wilder) de la vela de señal; por toque (taker + desliz.;
  si abre más allá, a la apertura).
- Salida: cierre < mínimo de 10 días (largos) / > máximo de 10 días (cortos) → apertura siguiente.
- Sin objetivo, sin límite de tiempo, sin piramidar, sin filtro "saltar tras ganadora".
  Si coinciden salida y señal contraria, se gira en la misma apertura.
- Costes y tamaño sin cambios: taker 0,045 % + 0,02 % desliz., funding horario real
  (Hyperliquid; Binance antes de 2023), riesgo 1 % con costes, apalancamiento ≤ 5x, mínimo 10 USD.
- Datos: Binance perpetuo 1d desde 2020-01 (SOL desde su listado); split 70 %, `--solo-in-sample`.
- Pruebas: 005a BTC (la que decide), 005b ETH y 005c SOL (robustez con la misma configuración).
- Criterio para mirar el OOS (una sola vez): BTC IS con E > +0,1 R, PF > 1,3, ambas mitades
  positivas y cortos no claramente negativos; ETH y SOL en la misma dirección.

### Resultados 005 in-sample (anotados ANTES de mirar el OOS)

| Activo | IS | Ops | E neto | PF | DD | Acierto | Largos | Cortos | Mitades | Descartes mín. 10 USD |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 2020-01 → 2024-11-05 (B&H +865 %) | 46 | +1,111 R | 2,43 | −11,6 % | 39,1 % | +2,02 R (26) | −0,07 R (20) | +2,15 / +0,08 | 6 |
| ETH | 2020-01 → 2024-11-05 (B&H +1775 %) | 32 | +0,609 R | 1,86 | −12,8 % | 34,4 % | +0,80 R (23) | +0,12 R (9) | +1,36 / −0,15 | 48 |
| SOL | 2020-09 → 2025-01-23 (B&H +7806 %) | 3 | −0,053 R | 0,83 | −4,3 % | — | — | — | — | 160 |

- Paseo aleatorio sin costes (20 semillas, 534 ops): −0,07 R → el motor no fabrica ventaja.
- Costes: comisiones mínimas (0,8 USD en BTC) pero funding alto en largos (20,3 USD en BTC).
- BTC por año: 2020 +0,28 · 2021 +5,93 · 2022 −0,05 · 2023 +0,19 · 2024 +0,07 R.
- **Concentración**: una operación de 2020-21 da +47,5 R; sin las 3 mejores, BTC = −6,9 R y ETH = −7,9 R.
- **Capital**: con 100 USDC, riesgo 1 % y stop de 2 ATR diario, la orden mínima de 10 USD descarta
  muchas entradas (SOL: 160 de ~170 → no evaluable).
- Criterio preregistrado para BTC: cumple (E, PF, mitades > 0, cortos ≈ 0); ETH misma dirección.
  → Se mira el OOS una vez, sin tocar nada.

### Resultados 005 OUT-OF-SAMPLE (2024-11-06 → 2026-12-05), mirado una vez, sin cambios

| Activo | B&H | Ops | E neto | PF | DD | Acierto | Largos | Cortos | Mitades | Meses + |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | −37,9 % | 20 | +0,453 R | 1,91 | −7,1 % | 45 % | −0,04 R (9) | +0,85 R (11) | −0,46 / +1,36 | 8/15 |
| ETH | −45,1 % | 20 | +0,297 R | 1,61 | −4,9 % | 45 % | −0,07 R (13) | +0,98 R (7) | +0,13 / +0,47 | 7/16 |

- La mayor operación de cada uno sigue **abierta** (corto desde 30-oct/9-nov-2026, cerrada a
  precio de cierre del último dato): BTC +8,05 R, ETH +4,02 R. Sin ella: BTC +0,05 R/op (19),
  ETH +0,10 R/op (19). Sin las 3 mejores: BTC −4,0 R, ETH −2,9 R.
- A favor: positivo en IS (alcista, por los largos) y en OOS (bajista, por los cortos), en BTC y ETH.
- En contra: 20 ops OOS (criterio: ≥ 100), mitades de BTC muy distintas, ~50 % de meses
  positivos, resultado dependiente de 1-3 operaciones grandes (normal en tendencia, pero frágil).
- Decisión: **no cumple los criterios de CLAUDE.md para testnet** (sobre todo nº de operaciones).
  Señal positiva y coherente con la hipótesis; pendiente de decidir cómo validarla con más muestra.

## 006 — Validación de 005 con más muestra (registrada ANTES de ejecutar) — 2026-12-07

Reglas de 005 sin ningún cambio (Turtle S1 diario: Donchian 20/10, stop 2 ATR, mismos costes).
- Activos nuevos, elegidos por liquidez antes de mirar, todos con perpetuo en Binance y en
  Hyperliquid: SOL, XRP, BNB, DOGE, ADA, LINK, AVAX, LTC. BTC y ETH ya se miraron (IS y OOS de
  005): se informan aparte y **no cuentan** para la decisión.
- Periodo: desde 2020-01 (o el primer mes con datos en Binance) hasta 2026-12-05. Todo el
  periodo es fuera de muestra para estos 8 activos (no se ha ajustado nada con ellos).
- "Walk-forward": las reglas no tienen parámetros ajustados, así que no hay nada que reajustar;
  la estabilidad se mide por ventanas anuales (año de salida de cada operación).
- Capital simulado 1.000 USDC por activo, independiente (mide la ventaja en R sin que el mínimo
  de 10 USD descarte entradas). Aparte, con 100 USDC: cuántas entradas serían operables.
- Operaciones abiertas al final (`end_of_data`): se informan, pero la decisión se toma **sin**
  ellas.
- Criterio (CLAUDE.md): ≥ 100 ops en los 8 activos; E > 0 tras costes (ideal > +0,1 R);
  PF > 1,3; mayoría de activos y de años positivos; largos y cortos no claramente negativos;
  drawdown asumible. Se informa también la concentración (peso de las mejores operaciones).

### Resultados 006 (2020 → 2026-12-05, 1.000 USDC simulados por activo, solo operaciones cerradas)

| Activo | Desde | B&H | Ops | E neto | E bruto | PF | DD | Abierta al final | 100 USDC: ops / descartes |
|---|---|---|---|---|---|---|---|---|---|
| SOL | 2020-09 | +1668 % | 66 | +0,73 R | +0,92 R | 2,25 | −18,4 % | +4,2 R | 11 / 202 |
| XRP | 2020-01 | +274 % | 69 | +0,42 R | +0,54 R | 1,55 | −20,5 % | +4,0 R | 34 / 88 |
| BNB | 2020-02 | +1596 % | 67 | +0,68 R | +0,84 R | 1,93 | −17,5 % | +5,7 R | 43 / 90 |
| DOGE | 2020-07 | +1017 % | 56 | +0,77 R | +0,97 R | 2,64 | −25,8 % | +3,2 R | 17 / 101 |
| ADA | 2020-01 | +124 % | 69 | +0,83 R | +1,06 R | 2,17 | −17,1 % | +2,4 R | 23 / 147 |
| LINK | 2020-01 | +173 % | 76 | +0,08 R | +0,19 R | 1,11 | −21,8 % | +2,4 R | 15 / 179 |
| AVAX | 2020-09 | +36 % | 59 | +1,09 R | +1,29 R | 2,71 | −29,6 % | +2,9 R | 16 / 155 |
| LTC | 2020-01 | −29 % | 69 | −0,06 R | +0,09 R | 0,87 | −26,2 % | +4,3 R | 20 / 140 |
| **8 nuevos** | | | **531** | **+0,544 R** | +0,712 R | **1,91** | | | |
| BTC (ref.) | 2020-01 | +499 % | 67 | +0,87 R | +1,17 R | 2,19 | −11,6 % | +8,1 R | 66 / 6 |
| ETH (ref.) | 2020-01 | +929 % | 69 | +0,40 R | +0,64 R | 1,63 | −11,7 % | +4,0 R | 52 / 55 |

8 nuevos, detalle:
- Acierto 33,5 %. Mitades (por fecha de salida) +0,70 / +0,38 R. Activos con E > 0: 7/8.
- Por año (E): 2020 +0,41 · 2021 +2,63 · 2022 −0,15 · 2023 −0,18 · 2024 +0,85 · 2025 +0,21
  (PF 1,04) · 2026 +0,21 → 5/7 positivos. Sin 2021: +0,22 R (460 ops).
- Dirección: largos +1,14 R (274), cortos −0,09 R (257). Cortos positivos solo en 2022 (+0,17)
  y 2026 (+0,42); en 2025 −0,38 (en BTC/ETH OOS, en cambio, los cortos ganaron).
- Concentración: sin el 5 % mejor (27 ops), total −110 R. Ventaja en las colas, como es
  habitual en tendencia: frágil si faltan las grandes tendencias.
- Correlación: 181 de 531 entradas coinciden (≥ 3 activos el mismo día y dirección) → la
  muestra efectiva es bastante menor que 531.
- Costes: funding 992 USD frente a 52 USD de comisiones (sobre 8.000 USD simulados): el funding
  de los largos es el coste principal.
- 100 USDC: la orden mínima de 10 USD descarta la mayoría de entradas en altcoins (88-202 por
  activo). Con 100 USDC solo es viable BTC (66 ops, 6 descartes); ETH a medias.

Lectura frente a CLAUDE.md: cumple nº de ops (531), E > +0,1 R, PF > 1,3, mitades parecidas,
mayoría de activos y años positivos. Falla en parte "no depender solo de los largos" (cortos
−0,09 R). Drawdown por activo −17 a −30 % con 1 % de riesgo; en cartera conjunta sería mayor
por la correlación (no medido aún). Decisión de fase: pendiente de Rubén.

## 007 — Cuenta real: 100 USDC, solo BTC, Turtle S1 diario (caracterización, no validación) — 2026-12-07

`python backtest.py --fuente binance --intervalo 1d --estrategia tendencia --desde 2020-01 --capital 100 --split 0 --salida resultados/btc100`
y `python riesgo.py resultados/btc100`. BTC ya visto en 005-006: esto describe la cuenta, no valida.

- 2020-01 → 2026-12-05: 100 → 173,9 USDC (+73,9 %); BTC buy & hold +499 %. 65 ops cerradas
  (+1 corto abierto, +8,05 R). E +0,99 R (con la abierta), PF 2,41, acierto 40,9 %. Largos +1,63 R
  (35), cortos +0,26 R (31). 6 entradas descartadas por la orden mínima.
- Costes: comisiones 1,24 USD, funding 22,59 USD.
- Por año (cuenta): 2020 +25,7 % · 2021 +18,8 % · 2022 −0,6 % · 2023 +4,8 % · 2024 +2,0 %
  · 2025 −2,9 % · 2026 +12,9 %.
- Drawdown máximo −11,6 %. **Mayor tiempo sin nuevo máximo: 1.087 días** (2021-03 → 2024-03).
- Racha máxima de pérdidas: 5. Nocional 10-35 USD (0,1-0,2x); riesgo mediano 1,53 USD/op;
  mayor pérdida −1,74 USD, mayor ganancia +48,14 USD (una sola operación 2020-21).
- R total cerradas 57,0; sin la mejor 9,5; sin las 3 mejores −1,8.
- Monte Carlo (10.000, remuestreo de las 65 ops, riesgo 1 %; sin valoración intradía, así que
  subestima algo el DD): 1 año (~9 ops) mediana +1,6 %, prob. de perder 39 %, DD 5 % peor −6,2 %;
  3 años (~27 ops) mediana +9,6 %, prob. de perder 24 %, DD 5 % peor −11,3 %, 1 % peor −13,9 %.
  Sin las 3 mejores ops: 3 años mediana −1,3 %, prob. de perder 58 %.

## 008 — Cuenta real con 2 % de riesgo por operación (caracterización) — 2026-12-07

Igual que 007 con `--riesgo 2`. El riesgo es decisión de gestión, no un parámetro de la ventaja.
- 100 → 273,0 USDC (+173 %); 67 ops cerradas + 1 abierta (+8,05 R); E +0,98 R, PF 2,19; ningún
  descarte por orden mínima (con 1 %: 6). Comisiones 3,46 USD, funding 53,78 USD.
- Por año: 2020 +55,1 % · 2021 +32,4 % · 2022 −1,3 % · 2023 +9,3 % · 2024 +3,6 % · 2025 −5,9 %
  · 2026 +26,5 %.
- DD máximo −18,1 %; mayor tiempo sin nuevo máximo 894 días (2024-03 → 2026-08).
- Nocional 12-97 USD (mediana 51,5); riesgo mediano 4,27 USD; mayor pérdida −5,14 USD.
- Monte Carlo (2 %): 1 año mediana +4,1 %, prob. de perder 36 %, DD 5 % peor −12,5 %;
  3 años mediana +25,2 %, prob. de perder 20 %, DD 5 % peor −21,2 %, 1 % peor −26,4 %.
  Sin las 3 mejores: 3 años mediana −1,6 %, prob. de perder 55 %, DD 5 % peor −24,3 %.

## FASE 2 — Testnet iniciada (2026-12-07, confirmada por Rubén)

- Estrategia: Turtle S1 diario en BTC (005-008), 2 % de riesgo, capital virtual 100 USDC.
- `bot.py` solo testnet; señales con velas diarias de mainnet (solo lectura) y la misma función
  que el backtest (`turtle_decision`); órdenes y stops en testnet.
- Diferencias conocidas con el backtest: el backtest usó velas de Binance (el bot, de
  Hyperliquid mainnet); la ejecución es al lanzar el bot (~00:05 UTC) y no exactamente en la
  apertura; precio y libro de testnet distintos de mainnet (deslizamiento no representativo).
- El bot empieza sin posición: no hereda el corto abierto del backtest (desde 2026-10-30).
- Criterio para pasar a real (CLAUDE.md): ≥ 4 semanas, ejecuciones como el backtest, sin fallos
  de órdenes, reconexión ni estado sin resolver. Con ~10 ops/año, la testnet valida la
  mecánica, no la ventaja.
- 2026-12-07: bot instalado en el VPS de Rubén (Ubuntu 22.04, Python 3.10, systemd de usuario,
  00:05 UTC, avisos por ntfy con resumen diario). Primera ejecución bloqueada correctamente por
  un corto manual de prueba en la cuenta de testnet; cerrado con `bot.py parar` y reanudado.
  Inicio efectivo de las 4 semanas de testnet: 2026-12-08 (primera ejecución programada).

## 009 — Panel "SolPulse" v5.6.1: primer retroceso a EMA9 a favor de 4 h (registrada ANTES de ejecutar) — 2026-12-07

Origen: panel HTML de señales que Rubén usa a mano (BTC/SOL/ETH, 15m y 1h). Se traducen sus
reglas sin cambiar ningún número; solo se añade lo que el panel no define (`pullback.py`):
- Filtro 4 h: EMA50 > EMA200 (cierres de 4 h cerrados, semilla SMA) y cierre > EMA50 → solo
  largos; en espejo cortos; si no, nada ("transición").
- ADX(14) ≥ 20; RSI(14) en 38-65 (largos) / 35-62 (cortos); EMA9 frente a EMA21 a favor.
- Evento (elegido por Rubén): un cruce EMA9/EMA21 arma la dirección; el **primer retroceso**
  (primera vela posterior cuyo mínimo toca la EMA9; máximo en cortos) consume el armado. Hay
  señal si a su cierre se cumplen los filtros y el cierre sigue más allá de la EMA21.
- Stop = cierre ∓ max(1,5·ATR14, 0,3 %); objetivo 2R; sin salida por tiempo. Entrada a mercado
  en la apertura siguiente; anti-FOMO del panel: descarte si deriva > 0,35 ATR o R:R < 1,8.
- Diferencias con el panel: tamaño por riesgo (1 %, ≤ 5x) en vez de colateral × apalancamiento;
  costes del proyecto (taker 0,045 % + 0,02 % desliz., objetivo maker 0,015 %, funding real)
  en vez de 0,12 % sin funding; velas de Binance perpetuo (el panel usa Binance spot).
- Datos: Binance BTCUSDT perpetuo; 15m desde 2022-01, 1h desde 2020-01; split 70 %,
  `--solo-in-sample`.
- Pruebas, solo estas: 009a 15m (la que decide), 009b 1h, 009c 15m `--filtro-sesion`
  (09:30-12:00 y 14:30-18:30 Madrid, laborables: el consejo horario del panel).
- Criterio para mirar el OOS (una sola vez): IS con E > +0,1 R tras costes, ≥ 100 ops,
  PF > 1,2, ambas mitades del IS positivas y no dependiente solo de los largos.

### Resultados 009 in-sample (15m: 2022-01-01 → 2025-06-14, B&H +126 %; 1h: 2020-01-01 → 2024-11-07, B&H +946 %)

| Prueba | Ops IS | Ops/sem | E neto | E bruto | Coste/op | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|---|---|
| 009a 15m | 615 | 3,41 | −0,121 R | +0,011 R | 0,13 R | 0,79 | −56,1 % | 35,9 % | 17/41 | −0,18 / −0,07 |
| 009b 1h | 232 | 0,92 | −0,217 R | −0,140 R | 0,08 R | 0,66 | −47,8 % | 29,3 % | 17/57 | −0,27 / −0,17 |
| 009c 15m + sesión | 149 | 0,83 | −0,186 R | −0,072 R | 0,11 R | 0,72 | −29,5 % | 32,2 % | 16/40 | −0,16 / −0,22 |

- 009a: largos −0,12 R (320), cortos −0,12 R (295). Por sesión de Madrid: UE −0,27 R (34),
  NY −0,17 R (111), fin de semana −0,14 R (155), resto −0,08 R (315): las "ventanas óptimas"
  del panel son las peores.
- 009b: largos −0,24 R aun con BTC ×10,5 en el periodo. Antes de costes ya pierde.
- Embudo 009a: 5.424 primeros retrocesos → 2.949 fuera por régimen 4 h, 813 por ADX,
  786 por cerrar bajo EMA21, 78 por RSI → 649 señales. Anti-FOMO casi no actúa (2 descartes).
- Lectura: antes de costes ≈ 0 R (15m) o negativo (1h), como un paseo aleatorio; los costes
  (0,08-0,13 R/op con tamaño por riesgo) lo dejan claramente negativo. Con el modelo del panel
  (0,12 % de comisiones sobre nocional con apalancamiento fijo) el coste en R sería mayor.
- OOS: **no evaluado** (ninguna prueba cumple el criterio). Decisión: **descartado**. El panel
  no tiene ventaja en BTC 15m/1h con estas reglas; no se ajustan parámetros para rescatarlo.

## 010 — Panel "SolPulse" (009) en SOL y ETH, sin reajustar (registrada ANTES de ejecutar) — 2026-12-07

- Reglas, costes, tamaño y criterio idénticos a 009; ningún parámetro cambia.
- Datos: Binance SOLUSDT y ETHUSDT perpetuo; 15m desde 2022-01, 1h desde 2020-01 (SOL desde
  su primer mes con datos); funding de Hyperliquid (`--coin SOL/ETH`) completado con Binance.
- Pruebas, solo estas: 010a/b/c SOL (15m, 1h, 15m `--filtro-sesion`); 010d/e/f ETH (igual).
- Criterio para mirar el OOS: el mismo de 009, por activo.

### Resultados 010 in-sample (anotados ANTES de mirar ningún OOS)

15m: 2022-01-01 → 2025-06-14/16 (B&H ETH −32 %, SOL −8 %). 1h: ETH 2020-01-01 → 2024-11-07
(B&H +2.086 %); SOL 2020-09-14 → 2025-01-25 (B&H +7.765 %).

| Prueba | Ops IS | E neto | E bruto | PF | DD | Acierto | Meses + | Mitades | Largos / cortos |
|---|---|---|---|---|---|---|---|---|---|
| 010a SOL 15m | 586 | −0,088 R | −0,011 R | 0,84 | −51,2 % | 34,1 % | 14/41 | −0,17 / −0,01 | −0,15 / −0,04 |
| 010b SOL 1h | 211 | **+0,154 R** | +0,196 R | 1,24 | −12,4 % | 40,8 % | 28/52 | +0,15 / +0,16 | +0,17 / +0,14 |
| 010c SOL 15m + sesión | 143 | −0,153 R | −0,081 R | 0,76 | −24,0 % | 31,5 % | 14/41 | −0,18 / −0,13 | −0,13 / −0,17 |
| 010d ETH 15m | 628 | −0,172 R | −0,058 R | 0,74 | −70,4 % | 32,6 % | 11/41 | −0,20 / −0,14 | −0,28 / −0,08 |
| 010e ETH 1h | 230 | −0,180 R | −0,117 R | 0,72 | −41,4 % | 30,0 % | 21/58 | −0,28 / −0,09 | −0,24 / −0,10 |
| 010f ETH 15m + sesión | 142 | −0,250 R | −0,146 R | 0,65 | −34,2 % | 29,6 % | 17/40 | −0,23 / −0,27 | −0,37 / −0,14 |

- Solo 010b cumple el criterio (E > 0,1, ≥ 100 ops, PF > 1,2, mitades +, largos y cortos +).
- Aviso antes de mirar: es 1 de 9 pruebas del panel (009 + 010); el resto pierde, incluidas
  BTC 1h y ETH 1h. Un aprobado entre 9 es compatible con el azar. Funding 1h SOL: 23.863 h de
  Binance (2020-2023). Se mira el OOS de 010b una sola vez y sin cambios.

### Resultados 010b OUT-OF-SAMPLE (SOL 1h, 2025-01-25 → 2026-12-06, B&H −75,7 %), mirado una vez

- 90 ops, **E −0,001 R** (antes de costes +0,05 R), PF 0,98, DD −13,3 %, acierto 35,6 %.
  Mitades +0,07 / −0,07 R; 11 de 23 meses positivos. Largos +0,11 R (25), cortos −0,05 R (65).
- Lectura: el +0,15 R del IS no se mantiene; el OOS da ~0 R, compatible con que el aprobado IS
  fuera azar (1 de 9). Además no llega a 100 ops OOS.
- Decisión: **descartado también en SOL y ETH**. El panel queda archivado en BTC, ETH y SOL
  (15m, 1h y 15m con sesión). Sin más variantes.

## 011 — Robustez del Turtle S1 diario: cartera conjunta BTC + ETH (registrada ANTES de ejecutar) — 2026-12-07

Caracterización, no selección: **la configuración del bot (20/10, stop 2 ATR, 2 %) no cambia
con lo que salga aquí**. Si algo sale mal, se informa y decide Rubén.
- Motor de cartera (`cartera_conjunta.py`): BTC y ETH en **una sola cuenta**, mismas reglas y
  costes que `trend.py`; cada activo puede tener su posición a la vez; tamaño por riesgo sobre
  el capital realizado de la cuenta; apalancamiento total (suma de nocionales) ≤ 5x; mínimo
  10 USD. Con un solo activo debe dar exactamente lo mismo que `trend.py` (test).
- Datos: Binance perpetuo 1d, 2020-01 → hoy; funding Hyperliquid completado con Binance.
- A) Cartera: BTC solo 2 % (lo que hace el bot) frente a BTC + ETH con 1 % y 2 % por activo;
  100 USDC y 1.000 USDC (descartes por orden mínima). DD con valoración diaria, mayor periodo
  sin máximos, resultado por año, correlación de rendimientos diarios entre las dos
  estrategias, % de días con las dos abiertas y misma dirección, riesgo simultáneo máximo.
- B) Ventanas móviles de 2 años (inicio cada trimestre): % de ventanas con ganancia y peor DD.
- C) Vecindad de parámetros (cartera BTC + ETH, 1 % y 1.000 USDC): entrada {10, 20, 40, 55} ×
  salida {5, 10, 20} (salida < entrada) × stop {2, 3} ATR. Robusto si ≥ 75 % de las
  combinaciones dan E > 0 tras costes y 20/10/2 no es un pico aislado.
- D) Costes estresados (20/10/2): comisiones ×2, deslizamiento ×5 (0,1 %), funding ×1,5 y todo
  junto. Robusto si con todo junto sigue E > 0.

### Resultados 011 (Binance 1d 2020-01-01 → 2026-12-06; E y PF solo con operaciones cerradas)

A) Cuenta única (el resultado % incluye la abierta al final):

| Cuenta | Ops | E | PF | Resultado | DD máx | Mayor periodo sin máximo | Descartes (mín. 10 USD) |
|---|---|---|---|---|---|---|---|
| 100 USDC BTC solo 2 % (bot) | 67 | +0,87 R | 1,93 | +169,5 % | −18,1 % | 893 días | 0 |
| 100 USDC BTC+ETH 1 % | 128 | +0,66 R | 1,76 | +116,2 % | −16,2 % | 996 días | 21 (ETH) |
| 100 USDC BTC+ETH 2 % | 136 | +0,63 R | 1,52 | +272,2 % | −27,6 % | 996 días | 1 |
| 1.000 USDC BTC+ETH 1 % | 136 | +0,63 R | 1,75 | +117,5 % | −16,2 % | 996 días | 0 |

- Por año (100 USDC; bot / BTC+ETH 1 % / BTC+ETH 2 %): 2020 +55/+35/+77 · 2021 +32/+36/+58 ·
  2022 −1/0/−1 · 2023 +9/+2/+2 · 2024 +4/+4/+8 · 2025 −6/−4/−9 · 2026 +25/+16/+34 %.
- Correlación diaria entre las dos estrategias 0,64 (precios 0,82). Días con las dos abiertas:
  46-50 %, casi siempre en la misma dirección (43-47 %). Riesgo abierto máx. 2,0 % (1 %) y
  4,1 % (2 %). El tope de 5x total no actúa nunca.
- Rendimiento/DD: bot 9,4; BTC+ETH 1 % 7,2; BTC+ETH 2 % 9,9. Añadir ETH **no mejora** el
  riesgo ajustado: con 2 % sube rendimiento y drawdown en la misma proporción. Con 100 USDC y
  1 %, ETH pierde 21 entradas por la orden mínima.

B) Ventanas de 2 años (20, inicio trimestral): bot 90 % con ganancia (peor −4,7 %, mediana
+8,1 %); BTC+ETH 1 % 75 % (peor −5,2 %, mediana +4,6 %); BTC+ETH 2 % 75 % (peor −11,3 %,
mediana +8,3 %). Con 2 años de horizonte, 1 de cada 4-10 inicios acaba perdiendo.

C) Vecindad (18 combinaciones): **18/18 con E > 0**; 20/10/2 es la 6.ª. Patrón: salida 5 y
entrada 10 flojos (E +0,04 a +0,20); entrada 40-55 con salida 10 mejor (+0,81 a +0,98 con
stop 2). Es una meseta, no un pico. **No se cambia el bot** (sería elegir mirando todo el
histórico); queda anotado como hipótesis para una prueba futura con datos nuevos.

D) Costes: comisiones ×2 E +0,62; deslizamiento ×5 +0,61; funding ×1,5 +0,51; todo junto
+0,47 R (PF 1,55). El funding es el único coste que mueve el resultado.

Lectura: la ventaja de Turtle S1 en BTC/ETH es robusta a parámetros y costes. Ojo: 2020-2026
no es fuera de muestra para BTC/ETH (ya se usó en 005). Lo débil es la experiencia de cuenta:
900-1.000 días sin nuevos máximos y años planos o negativos (2022, 2025). Diversificar con ETH
apenas reduce riesgo (correlación alta). Decisión: el bot sigue igual (BTC solo, 2 %); añadir
ETH no compensa con 100 USDC.

## 012 — Ruptura intradía de 15m a favor de la tendencia diaria (registrada ANTES de ejecutar) — 2026-12-07

Hipótesis elegida por Rubén: aprovechar la ventaja de la tendencia diaria (005-011) con
entradas de 15m. Reglas fijadas a priori, sin barrido (`intradia.py`):
- Régimen diario: estado de una posición Turtle S1 (20/10, stop 2 ATR20) simulada con velas
  diarias UTC construidas con las de 15m (solo días completos). Se actualiza al cierre de cada
  día (si el día toca el stop, pasa a plano) y se aplica a las velas de 15m del día siguiente:
  +1 solo largos, −1 solo cortos, 0 no se opera.
- Entrada: cierre de 15m por encima del máximo de las 16 velas anteriores (4 h) en régimen
  +1 (por debajo del mínimo en −1). Máximo 1 entrada por día UTC; no en la última vela del día.
  A mercado en la apertura siguiente (taker + deslizamiento).
- Stop: entrada ∓ 0,5 × ATR20 diario del último día cerrado (stop ancho para que los costes
  pesen poco en R). Por toque (si abre más allá, a la apertura).
- Salida: stop o cierre de la última vela de 15m del día UTC (taker + deslizamiento). Sin objetivo.
- Costes y tamaño del proyecto: riesgo 1 %, ≤ 5x, mínimo 10 USD, funding horario real.
- Datos: Binance BTCUSDT perpetuo 15m, 2020-01 → hoy; split 70 %, `--solo-in-sample`.
- Pruebas: 012a con régimen (la que decide). 012b control: mismas reglas sin régimen (cualquier
  dirección, la primera ruptura del día), solo informativa: si 012a no mejora claramente a
  012b, el filtro diario no aporta.
- Criterio para mirar el OOS (una sola vez): 012a IS con E > +0,1 R tras costes, ≥ 100 ops,
  PF > 1,2, ambas mitades positivas, cortos no claramente negativos y E mayor que 012b.

### Resultados 012 in-sample (BTC 15m, 2020-01-01 → 2024-11-07, B&H +945 %)

| Prueba | Ops IS | Ops/sem | E neto | E bruto | Coste/op | PF | DD | Acierto | Meses + | Mitades |
|---|---|---|---|---|---|---|---|---|---|---|
| 012a con régimen | 1.163 | 4,6 | −0,032 R | +0,020 R | 0,05 R | 0,93 | −56,8 % | 38,9 % | 20/57 | +0,01 / −0,08 |
| 012b control | 1.751 | 6,9 | −0,051 R | −0,010 R | 0,04 R | 0,88 | −73,1 % | 39,2 % | 20/59 | −0,03 / −0,07 |

- 012a por año: 2020 +0,12 R · 2021 −0,08 · 2022 −0,07 · 2023 −0,07 · 2024 −0,08. Largos
  −0,03 R (783), cortos −0,04 R (381). Régimen: 798 días largo, 398 corto, 556 plano.
- El stop ancho cumple su objetivo (costes 0,05 R/op frente a 0,13-0,25 R antes), pero no hay
  ventaja que proteger: +0,02 R antes de costes. El filtro diario mejora al control solo en
  +0,02 R/op.
- Lectura: la ventaja del Turtle diario viene de **mantener** la posición días o semanas en las
  grandes tendencias; troceada en operaciones intradía que cierran cada noche, desaparece.
- OOS: **no evaluado**. Decisión: **descartado**.
