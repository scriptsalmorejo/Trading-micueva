"""Parámetros de la estrategia y del backtest.

Ningún valor está calibrado: son puntos de partida razonables para 15 minutos.
Si los ajustas, hazlo solo con la parte in-sample (--split) y valida fuera de muestra.
"""

from dataclasses import dataclass, field


@dataclass
class StrategyConfig:
    interval_minutes: int = 15

    # Indicadores
    ema_fast: int = 9
    ema_slow: int = 20
    ema_trend: int = 200            # tendencia de fondo (~50 h en velas de 15m)
    atr_period: int = 14            # ATR de Wilder
    pivot_span: int = 2             # velas a cada lado para confirmar un pivote
    pivot_lookback_bars: int = 192  # pivotes de las últimas 48 h como niveles
    volume_baseline_days: int = 20  # media de volumen de la misma franja horaria
    vwap_min_bars_in_day: int = 4   # no operar el VWAP diario en su primera hora

    # Modo: "breakout" = ruptura -> retesteo -> confirmación (original);
    #       "fade" = operar en contra cuando la ruptura falla (experimento 003)
    mode: str = "breakout"

    # Secuencia ruptura -> retesteo -> confirmación
    level_buffer_atr: float = 0.10  # margen alrededor del nivel (fracción de ATR)
    breakout_buffer_atr: float | None = None  # margen exigido al cierre de ruptura (None = level_buffer_atr)
    breakout_min_rel_volume: float = 0.0      # volumen ruptura / media misma franja (0 = sin filtro)
    max_retest_bars: int = 4        # velas máximas para retestear y para confirmar
    entry_chase_atr: float = 0.25   # cuánto se permite perseguir el gatillo
    max_entry_wait_bars: int = 2    # validez de la orden límite tras confirmar

    # Filtros de riesgo del plan
    min_risk_atr: float = 0.5       # stop demasiado ajustado = ruido
    max_risk_atr: float = 3.0       # stop demasiado amplio para intradía
    min_reward_risk: float = 1.5    # R/R mínimo hasta el primer obstáculo

    # Sesgo direccional (presupuesto de 100 puntos, sin redistribuir ausencias)
    weights: dict = field(default_factory=lambda: {
        "vwap": 20,           # cierre frente al VWAP diario (00:00 UTC)
        "ema": 15,            # EMA9 frente a EMA20
        "trend": 20,          # cierre frente a EMA200
        "participation": 20,  # (cierre-apertura)/ATR x volumen relativo
        "flow": 25,           # desequilibrio comprador/vendedor (solo si hay taker buy)
    })
    min_bias_net: float = 15.0      # puntos netos mínimos a favor de la operación
    use_bias_filter: bool = True
    flow_lookback_bars: int = 3
    flow_full_scale: float = 0.10   # 10 % de desequilibrio = señal completa

    # Qué niveles usar
    use_prior_day_levels: bool = True
    use_pivots: bool = True
    use_vwap_level: bool = True
    allow_long: bool = True
    allow_short: bool = True
    exclude_setup_levels: tuple = ()    # tipos de nivel que no generan setups (siguen como objetivo)

    # Filtros de régimen (experimento 001; apagados por defecto, parámetros fijados a priori)
    use_regime_trend: bool = False      # solo a favor de la EMA del marco superior
    regime_trend_tf_minutes: int = 240  # velas de 4 h (UTC), solo las ya cerradas
    regime_trend_ema: int = 50          # EMA50 de 4 h (~8 días)
    use_regime_vol: bool = False        # solo si la volatilidad relativa supera su mediana
    regime_vol_window_bars: int = 2880  # mediana de ATR/precio de los últimos 30 días
    regime_vol_min_ratio: float = 1.0   # ATR% actual / mediana >= este valor


@dataclass
class BacktestConfig:
    initial_equity: float = 100.0       # en USDC
    risk_per_trade_pct: float = 1.0     # % del capital que pierdes si salta el stop
    max_leverage: float = 5.0           # tope de nocional / capital
    min_notional_usd: float = 10.0      # orden mínima de Hyperliquid
    taker_fee: float = 0.00045          # 0,045 % (tier 0)
    maker_fee: float = 0.00015          # 0,015 % (tier 0)
    slippage: float = 0.0002            # 0,02 % en órdenes a mercado y stops
    default_hourly_funding: float = 0.0000125  # 0,00125 %/h si falta el dato real
    maintenance_margin: float = 0.0125  # BTC a 40x máx. -> 1,25 %
    max_hold_bars: int = 32             # salida por tiempo (8 h en 15m)
