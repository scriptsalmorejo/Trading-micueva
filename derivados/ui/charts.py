"""Gráficos Plotly (solo presentación)."""
from __future__ import annotations

from datetime import timedelta
from typing import Sequence

import plotly.graph_objects as go

from analytics.barrier import ConePoint
from core.models import DailyBar


def price_chart(bars: Sequence[DailyBar], title: str = "",
                barrier_today: float | None = None, barrier_horizon: float | None = None,
                horizon_days: int | None = None,
                cone: Sequence[ConePoint] | None = None) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=[b.date for b in bars], open=[b.open for b in bars], high=[b.high for b in bars],
        low=[b.low for b in bars], close=[b.close for b in bars], name="Precio"))
    if not bars:
        return fig
    last = bars[-1].date
    end = last + timedelta(days=horizon_days or 0)
    if cone:
        xs = [last + timedelta(days=p.day) for p in cone]
        fig.add_trace(go.Scatter(x=xs, y=[p.high for p in cone], mode="lines",
                                 line=dict(width=1, color="rgba(90,120,200,0.6)"),
                                 name="+1σ"))
        fig.add_trace(go.Scatter(x=xs, y=[p.low for p in cone], mode="lines",
                                 line=dict(width=1, color="rgba(90,120,200,0.6)"),
                                 fill="tonexty", fillcolor="rgba(90,120,200,0.12)",
                                 name="−1σ"))
    if barrier_today is not None:
        fig.add_trace(go.Scatter(x=[bars[0].date, last], y=[barrier_today] * 2, mode="lines",
                                 line=dict(color="#d62728", width=2), name="Barrera actual"))
    if barrier_today is not None and barrier_horizon is not None and horizon_days:
        fig.add_trace(go.Scatter(x=[last, end], y=[barrier_today, barrier_horizon],
                                 mode="lines", line=dict(color="#d62728", width=2, dash="dash"),
                                 name="Barrera proyectada"))
    fig.update_layout(title=title, height=460, xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=40, b=10),
                      legend=dict(orientation="h", y=-0.12))
    return fig


def line_chart(xs, series: dict[str, Sequence[float]], title: str = "") -> go.Figure:
    fig = go.Figure()
    for name, ys in series.items():
        fig.add_trace(go.Scatter(x=list(xs), y=list(ys), mode="lines+markers", name=name))
    fig.update_layout(title=title, height=320, margin=dict(l=10, r=10, t=40, b=10))
    return fig
