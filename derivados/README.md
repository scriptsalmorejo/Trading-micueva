# Simulador de derivados (knock-outs, factor y warrants)

App local para practicar con derivados como los de Trade Republic **sin dinero real** y
obtener recomendaciones de barrera para knock-outs.

## Instalación

Requiere Python 3.11 o superior.

```bash
cd derivados
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Tests:

```bash
python -m pytest -q
```

En la barra lateral eliges la fuente de datos: **yfinance** (real, diaria y con retraso)
o **demo** (datos sintéticos sin conexión, tickers `DEMO` y `DEMO-VOL`). Ahí también se
configuran el tipo base, el spread del emisor, el spread bid/ask y la comisión.

Tickers de yfinance: `AAPL`, `SAN.MC` (Madrid), `SAP.DE` (Xetra), `^GDAXI` (DAX),
`^GSPC` (S&P 500), `BTC-USD`…

## Pestañas

| Pestaña | Qué hace |
|---|---|
| Recomendador | Dirección por tendencia, barrera para la P(knock-out) elegida, apalancamiento, escenarios de −30 % a +30 %, gráfico con cono ±1σ, validación histórica de 5 años y texto de búsqueda para Trade Republic |
| Simulador | Cartera virtual (1.000 € y 1 € por operación por defecto). Compra al ask, venta al bid, conversión a EUR, proceso diario de financiación, knock-outs y vencimientos |
| Replay | Cuenta con fecha pasada que avanza sesión a sesión (+1, +5, +20 o +60) con datos históricos, sin ver el futuro |
| Comprobador | Para una posición real: distancia, apalancamiento, P(knock-out) a 1 semana, 1 mes, 3 y 6 meses, y alerta si a 1 mes supera el 50 % |
| Aprende | Explicación de cada producto con ejemplos numéricos |

## Estructura

```
app.py              interfaz Streamlit (solo presentación)
services.py         une proveedor, base de datos y lógica
core/               configuración, modelos de datos y matemáticas
products/           KnockOut, FactorCertificate, Warrant y serialización
data/               DataProvider, yfinance, caché SQLite y proveedor falso
portfolio/          SQLite, simulador y replay
analytics/          barrera, volatilidad, tendencia, recomendador, empírico y comprobador
ui/charts.py        gráficos Plotly
tests/              pytest (113 tests)
```

Para usar otra fuente de datos (IBKR, Alpha Vantage…), implementa `data/provider.py:DataProvider`:
`get_history`, `get_dividends` y `get_currency`.

Se crean en esta carpeta, y git las ignora, `paper.db` (carteras), `paper_demo.db` y
`cache.db` (cotizaciones).

## Modelo

- **Knock-out:**
  - Valor = max(0, (S − K) × ratio) en Long y max(0, (K − S) × ratio) en Short.
  - Barrera = K × (1 ± buffer).
  - Strike ajustado por cada día natural: en Long, K × (1 + (base + spread)/365); en Short,
    K × (1 + (base − spread)/365). Con 4 % y 2,5 % el strike Short **sube**.
  - Dividendo (opcional): el strike baja lo que el dividendo en la fecha ex.
  - El knock-out se comprueba con el mínimo (Long) o el máximo (Short) del día.
- **Factor:**
  - Rebalanceo diario con apalancamiento constante y reset intradía si el subyacente se mueve
    en contra el umbral elegido (por defecto 0,5/L).
  - Coste anual en Long: (L − 1)·(base + spread) + comisión. En Short gana
    (L + 1)·base − L·spread − comisión.
- **Warrant:** Black-Scholes europeo con la volatilidad implícita que indiques. Griegas: delta,
  gamma, theta por día, vega y rho por punto.
- **P(knock-out):** 2·N(−|ln(S/B_T)|/(σ√T)), con B_T = barrera al final del horizonte tras la
  financiación. σ = la implícita si la introduces; si no, la mayor entre la realizada a
  30 días (21 sesiones) y a 1 año.
- **Tendencia:** precio frente a SMA50, SMA50 frente a SMA200 y rentabilidad a 3 meses (+1 o −1
  cada una).

## Limitaciones (importante)

- **Datos diarios con retraso.** Las operaciones se hacen al último cierre. No hay precio
  intradía ni la ejecución real del emisor (bid/ask y horario).
- **Gaps y colas gruesas.** El modelo log-normal asume vigilancia continua y sin saltos. En
  horizontes cortos suele **infraestimar** el knock-out. Ejemplo: AAPL a 1 mes, 10 % teórico
  frente a 14,5 % histórico. Mira siempre también la cifra histórica.
- **Sin tendencia (drift).** La fórmula ignora la deriva. En activos con fuerte tendencia la
  probabilidad histórica puede salir muy distinta.
- **Validación histórica.** Las ventanas se solapan (n efectivo ≈ ventanas/horizonte) y solo
  representan esos 5 años.
- **Precio de los emisores.** Los productos reales incluyen márgenes, redondeos de strike y
  barrera, y comisiones de financiación distintas a las de este modelo.
- **Valor residual.** El residual tras un knock-out con buffer se aproxima con la barrera, o
  con la apertura si hay gap. El emisor real usa el peor precio de un periodo de liquidación.
- **Factor.** La fórmula de financiación es aproximada y cada emisor tiene la suya. Tampoco se
  modelan los resets ni la suspensión del emisor fuera de horario.
- **Warrants.** Europeos, con volatilidad constante y sin sonrisa de volatilidad. Liquidan al
  primer cierre igual o posterior al vencimiento.
- **Divisas.** El cambio EUR/USD sale del cierre diario de Yahoo (`EURUSD=X`). Los escenarios
  del recomendador no incluyen la variación del cambio.
- **Fiscalidad.** No se calcula.
- **Cierres.** No hay cierres parciales de posición.
- **yfinance** no es una API oficial: puede fallar o limitar peticiones. La caché SQLite reduce
  las llamadas, y el modo demo funciona sin conexión.

Herramienta de práctica: no es asesoramiento ni replica exactamente los precios de ningún emisor.
