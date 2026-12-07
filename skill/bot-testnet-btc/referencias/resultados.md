# Resultados del backtest y expectativas

Todo con costes de Hyperliquid (taker 0,045 %, deslizamiento 0,02 %, funding horario real).
R = múltiplo del riesgo inicial de la operación.

## Cómo se llegó a esta estrategia
- La idea original (ruptura-retesteo en 15m y 1h) se **descartó**: 11 variantes sin ventaja.
- Turtle System 1 diario se probó después con reglas estándar, sin ajustar parámetros.

## Validación
- **BTC 2020-2024 (in-sample)**: 46 ops, +1,11 R/op, PF 2,43.
- **BTC nov-2024 → dic-2026 (fuera de muestra)**: 20 ops, +0,45 R/op (+0,05 R sin la operación
  aún abierta), PF 1,91, ganando con los cortos en la caída.
- **8 activos nuevos (SOL, XRP, BNB, DOGE, ADA, LINK, AVAX, LTC), 2020-2026**: 531 ops,
  +0,54 R/op, PF 1,91, 7 de 8 activos positivos, 5 de 7 años positivos.
  Largos +1,14 R, cortos −0,09 R.

## La cuenta real simulada: 100 USDC, solo BTC, 2 % de riesgo (2020-2026)
- 100 → 273 USDC (+173 %); BTC comprado y mantenido: +499 %.
- Por año: 2020 +55 % · 2021 +32 % · 2022 −1 % · 2023 +9 % · 2024 +4 % · 2025 −6 % · 2026 +27 %.
- Drawdown máximo −18 %. Hasta **894 días sin nuevo máximo**.
- Riesgo por operación ~4 USD; mayor pérdida −5,1 USD; mayor ganancia +99,5 USD.
- Racha máxima de pérdidas: 5 seguidas. Acierto ~43 %.

## Expectativas realistas (Monte Carlo, 2 % de riesgo)
| Horizonte | Resultado mediano | Prob. de perder | Drawdown (peor 5 % / 1 %) |
|---|---|---|---|
| 1 año | +4 % | 36 % | −12,5 % / −15,4 % |
| 3 años | +25 % | 20 % | −21 % / −26 % |
| 3 años sin las 3 mejores operaciones | −2 % | 55 % | −24 % |

## Puntos débiles que hay que recordar
- La ganancia depende de **pocas operaciones grandes** (grandes tendencias). Sin ellas, empata
  o pierde. Lo normal es perder 6 de cada 10 operaciones.
- Años enteros planos o negativos son normales (2022, 2023, 2025).
- Con 100 USDC el beneficio absoluto es pequeño (unos pocos USDC al año en un año mediano).
