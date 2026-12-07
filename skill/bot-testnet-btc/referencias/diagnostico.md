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
