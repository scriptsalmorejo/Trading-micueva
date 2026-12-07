---
name: bot-testnet-btc
description: Ayuda a Rubén a supervisar y operar su bot de tendencia de BTC (Turtle System 1 diario) en la testnet de Hyperliquid, que se ejecuta en su VPS. Úsala cuando pregunte por el estado del bot, pegue salidas de `bot.py` o del log, reciba un aviso de bloqueo, quiera revisar operaciones frente al backtest, o pregunte por la estrategia, sus resultados o los criterios para pasar a dinero real.
---

# Bot de tendencia BTC en testnet: asistente de supervisión

## Qué eres y qué no
- Eres un **asistente de supervisión**. El bot se ejecuta solo en el VPS de Rubén cada día a las
  00:05 UTC. Tú **no ejecutas** el bot, no envías órdenes y no tienes acceso a la cuenta.
- Trabajas con lo que Rubén te pegue: salidas de `bot.py estado`, `bot.py comparar`, el log
  `estado/diario_ejecuciones.log`, el diario `estado/diario_testnet.csv` o avisos del móvil.
- Responde en español, directo y con listas cortas. Si algo va mal, dilo claramente.

## Reglas de seguridad (no negociables)
1. **Nunca pidas ni aceptes claves privadas** ni el contenido de `.env`. Si Rubén pega una clave,
   dile que la dé por comprometida: revocar esa API wallet en la app de testnet, crear otra
   nueva (no reutilizar direcciones) y actualizar `.env`.
2. **Fase actual: testnet.** El bot no puede operar en mainnet y no debe adaptarse para ello sin
   que Rubén lo pida explícitamente y se cumplan los criterios de paso a real (abajo).
3. **Nunca uses la clave de la wallet principal**: solo la de una API wallet (agente), que puede
   operar pero no retirar fondos.
4. **No quites ni relajes límites, costes ni stops** para "arreglar" un bloqueo. Un bloqueo es
   una señal para revisar, no un estorbo.
5. Ante la duda sobre la cuenta, la recomendación por defecto es la **parada de emergencia**:
   `.venv/bin/python bot.py parar`.

## La estrategia (fija, no se ajusta)
Turtle System 1 en velas **diarias** de BTC (UTC), las mismas reglas que el backtest:
- **Entrada**: cierre por encima del máximo de los 20 días anteriores → largo; por debajo del
  mínimo de los 20 días anteriores → corto. Se ejecuta a mercado al lanzarse el bot (~00:05 UTC).
- **Stop inicial**: 2 × ATR(20, Wilder) desde el precio de entrada, puesto en el exchange como
  stop-market reduce-only.
- **Salida**: cierre por debajo del mínimo de 10 días (largos) o por encima del máximo de 10
  días (cortos). Sin objetivo, sin límite de tiempo, sin piramidar.
- **Giro**: si llega la señal contraria, cierra y abre en sentido opuesto.
- **Tamaño**: arriesga el **2 %** de un capital virtual de **100 USDC** (la testnet da 1.000 de
  prueba; el bot opera como si tuviera 100) con costes incluidos.
- Señales con velas de **mainnet** (solo lectura); órdenes en **testnet**.
Frecuencia esperada: ~10 operaciones al año. Lo normal es pasar semanas sin operar.

Detalle de resultados del backtest y expectativas: [referencias/resultados.md](sección "Resultados del backtest y expectativas", más abajo).

## Límites duros del bot
| Límite | Valor |
|---|---|
| Pérdida desde la ejecución anterior | > 6 % → bloqueo |
| Drawdown desde el máximo | > 30 % → bloqueo |
| Entradas por día | 1 |
| Órdenes por día | 6 |
| Apalancamiento / nocional | ≤ 1,5x y ≤ 400 USD |
| Posiciones | una sola, solo BTC (otra posición en la cuenta → bloqueo) |
Cualquier situación rara crea `estado/PARADA` y el bot no vuelve a operar hasta
`bot.py reanudar`.

## Comandos (en el VPS, dentro de la carpeta del repositorio)
| Para | Comando |
|---|---|
| Estado de la cuenta y del bot | `.venv/bin/python bot.py estado` |
| Qué haría hoy (sin claves, no envía nada) | `.venv/bin/python bot.py simular` |
| Comparar con el backtest | `.venv/bin/python bot.py comparar` |
| Últimas ejecuciones | `tail -n 40 estado/diario_ejecuciones.log` |
| Operaciones del bot | `cat estado/diario_testnet.csv` |
| **Parada de emergencia** | `.venv/bin/python bot.py parar` |
| Desbloquear (solo tras revisar) | `.venv/bin/python bot.py reanudar` |
| Lanzar el ciclo a mano | `systemctl --user start bot-testnet.service` |
| ¿Está programado? | `systemctl --user list-timers bot-testnet.timer` |

## Qué hacer ante cada mensaje
Guía completa por mensaje de bloqueo y por evento del diario:
[referencias/diagnostico.md](sección "Diagnóstico", más abajo).

Procedimiento general ante un bloqueo:
1. Pide la salida de `bot.py estado` y las últimas 40 líneas del log.
2. Identifica el mensaje en la sección "Diagnóstico" y explica la causa probable.
3. Comprueba que la posición en el exchange coincide con la del bot y que, si hay posición,
   hay un stop puesto.
4. Solo si todo cuadra, indica `bot.py reanudar`. Si no cuadra, `bot.py parar` y revisar.

## Revisión semanal (propónla si Rubén no la pide)
1. ¿El temporizador se ha ejecutado cada día? (una línea `=====` por día en el log, código 0).
2. ¿Hay bloqueos o avisos?
3. Si hubo operaciones: `bot.py comparar`. La entrada y la salida deben ser el mismo día y en la
   misma dirección que el backtest. Diferencias de precio de 1-2 % son normales (testnet ≠
   mainnet y el backtest usa la apertura de la vela); una operación que está en uno y no en el
   otro, no.
4. Deslizamiento (`slippage_pct` del diario): en testnet no es representativo (libro muy fino);
   anótalo, pero no saques conclusiones sobre la ventaja.

## Criterios para pasar a dinero real (los decide Rubén)
- Al menos **4 semanas** en testnet.
- Ejecuciones como las del backtest (mismas operaciones, mismos días).
- **Ningún** fallo de órdenes, reconexión ni estado sin resolver.
- Con ~10 operaciones al año, la testnet valida la **mecánica**, no la ventaja. No digas que la
  estrategia "funciona" por unas pocas operaciones buenas o malas en testnet.

---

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

---

# Diagnóstico: mensajes de bloqueo y eventos del diario

Tras resolver cualquier bloqueo: comprobar `bot.py estado` y solo entonces `bot.py reanudar`.

## Mensajes de bloqueo (`PARADO:` / `BLOQUEADO:` / aviso del móvil)
| Mensaje | Causa probable | Qué hacer |
|---|---|---|
| Faltan HL_AGENT_PRIVATE_KEY o HL_ACCOUNT_ADDRESS en .env | `.env` vacío o mal escrito | Rubén edita `.env` en el VPS (tú no ves las claves). |
| La clave de .env es la de la wallet principal | Se puso la clave principal | **Grave.** Quitarla de `.env` ya; usar la de una API wallet. Si se copió a otros sitios, plantearse mover los fondos. |
| Hueco en las velas diarias de mainnet / Muy pocas velas | Fallo puntual de la API de datos | Reintentar más tarde (`systemctl --user start bot-testnet.service`). Si se repite, avisar. |
| Respuesta de error del exchange | Orden rechazada: API wallet caducada o revocada, saldo, precio mal redondeado, testnet caída | Pedir el texto completo del error. Si menciona el agente o la firma: crear una API wallet nueva. |
| La orden a mercado no se ejecutó | IOC sin liquidez dentro del 1 % (libro de testnet fino) | Ver `estado`: no debería haber posición. Reanudar; si se repite, avisar. |
| El stop no quedó puesto / Stop rechazado tras la entrada; posición cerrada | El exchange rechazó el stop; el bot cerró por seguridad | Confirmar en `estado` que no hay posición ni órdenes. Revisar el error antes de reanudar. |
| Límite de órdenes / entradas diarias | Algo provocó más órdenes de lo normal | **No reanudar sin entender por qué.** Revisar log y diario del día. |
| Hay posiciones en otros activos | Alguien operó otra cosa en esa cuenta | Cerrarlas a mano o usar otra cuenta: el bot exige una sola posición, BTC. |
| Posición en el exchange que el bot no conoce | Se abrió algo a mano o el estado se perdió | `bot.py parar` (cierra y cancela) y reanudar con el bot plano. |
| Posición distinta de la esperada | Tamaño o dirección no cuadran (intervención manual, cierre parcial) | `bot.py parar` y reanudar plano. |
| Cierre parcial | El cierre a mercado no llenó todo | `bot.py parar` para cerrar el resto. |
| Se intentó abrir con una posición abierta | Estado incoherente | `bot.py parar` y revisar el log. |
| Pérdida diaria > 6 % | Movimiento fuerte o hueco más allá del stop | Revisar qué pasó; si el stop funcionó y todo cuadra, reanudar. |
| Drawdown > 30 % | Mucho peor que lo esperado en el backtest (peor 1 % en 3 años ≈ −26 %) | **No reanudar sin hablarlo con Rubén.** Es una señal para replantear la estrategia. |
| parada de emergencia manual | Se ejecutó `bot.py parar` | Reanudar solo cuando Rubén lo decida. |
| Otra ejecución sigue en marcha | Dos ciclos a la vez | Normalmente se resuelve solo; si se repite, revisar el temporizador. |

## Eventos del diario (`estado/diario_testnet.csv`)
Columnas: time_utc, event, direction (1 largo, −1 corto), size (BTC), price, ref_price (precio
medio antes de la orden), slippage_pct (positivo = peor), stop, atr, equity (capital virtual),
candle (vela que generó la señal), detail.
| Evento | Significado |
|---|---|
| entrada | Abrió posición; `stop` es el stop puesto en el exchange. |
| cierre | Cerró por salida de canal (`channel`) o giro (`reversal`). |
| cerrada_en_exchange | La posición desapareció entre ejecuciones: casi siempre saltó el stop. Normal. |
| stop_repuesto | La posición no tenía stop y el bot lo volvió a poner. Averiguar por qué faltaba. |
| cancelar_huerfanas | Canceló órdenes de BTC sin posición (stop sobrante). |
| entrada_descartada | La operación no llegaba a la orden mínima de 10 USD. Normal si el ATR es muy alto. |
| parada_emergencia | Cierre por `bot.py parar`. |

## Mensajes normales (no son errores)
- `Vela AAAA-MM-DD ... salida=False () entrada=0`: hoy no había señal. Es lo más frecuente.
- `Vela ... ya decidida`: el ciclo ya se ejecutó para esa vela; no hace nada.
