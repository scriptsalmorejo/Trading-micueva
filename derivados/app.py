"""Interfaz Streamlit. Solo presentación: toda la lógica está en services/analytics/portfolio.

Ejecutar:  streamlit run app.py
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

import services
from analytics.barrier import HORIZONS, sigma_cone
from analytics.checker import check_position
from analytics.examples import factor_example, knockout_example, warrant_example
from analytics.recommender import fetch_and_recommend
from core.config import COMMISSION_EUR, INITIAL_BALANCE_EUR, FinancingConfig
from core.models import Direction
from data.provider import DataError
from portfolio.simulator import TradingError
from ui.charts import line_chart, price_chart

st.set_page_config(page_title="Simulador de derivados", page_icon="📈", layout="wide")

ERRORS = (DataError, TradingError, ValueError, KeyError)


def pct(x: float | None, d: int = 1) -> str:
    return "—" if x is None else f"{x:.{d}%}"


def eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


# --- barra lateral ----------------------------------------------------------------
with st.sidebar:
    st.header("Ajustes")
    source = st.radio("Datos", ["yfinance", "demo"], horizontal=True,
                      help="yfinance: cotizaciones diarias con retraso. demo: datos sintéticos "
                           "sin conexión (tickers DEMO y DEMO-VOL).")
    base_rate = st.number_input("Tipo base anual (%)", 0.0, 20.0, 4.0, 0.25) / 100
    issuer_spread = st.number_input("Spread del emisor (%)", 0.0, 10.0, 2.5, 0.25) / 100
    bid_ask = st.number_input("Spread bid/ask del producto (%)", 0.0, 5.0, 0.5, 0.1) / 100
    commission = st.number_input("Comisión por operación (€)", 0.0, 10.0, COMMISSION_EUR, 0.5)
    st.caption("Long: el strike sube (base + spread)/365 al día. "
               "Short: cambia (base − spread)/365.")
FIN = FinancingConfig(base_rate, issuer_spread)


@st.cache_resource
def get_ctx(src: str) -> services.AppContext:
    return services.make_context(src)


ctx = get_ctx(source)
default_ticker = "DEMO" if source == "demo" else "AAPL"

tabs = st.tabs(["Recomendador", "Simulador", "Replay", "Comprobador", "Aprende"])


# --- componentes reutilizables ---------------------------------------------------------
def product_form(key: str, on: date) -> tuple[str, object] | None:
    c1, c2, c3 = st.columns(3)
    ticker = c1.text_input("Ticker", default_ticker, key=f"{key}_t_{source}").strip().upper()
    kind = c2.selectbox("Producto", ["knockout", "factor", "warrant"], key=f"{key}_k",
                        format_func={"knockout": "Knock-out", "factor": "Factor",
                                     "warrant": "Warrant"}.get)
    try:
        S = ctx.provider.last_bar(ticker, on).close
        c3.metric("Último cierre", f"{S:,.2f}")
    except ERRORS as e:
        st.error(f"Sin datos de {ticker}: {e}")
        return None
    c1, c2, c3, c4 = st.columns(4)
    try:
        if kind == "knockout":
            d = c1.selectbox("Dirección", ["long", "short"], key=f"{key}_d")
            default_k = S * (0.85 if d == "long" else 1.15)
            strike = c2.number_input("Strike", 0.0001, value=round(default_k, 2), key=f"{key}_s")
            ratio = c3.number_input("Ratio", 0.0001, value=0.1, format="%.4f", key=f"{key}_r")
            buf = c4.number_input("Buffer barrera (%)", 0.0, 20.0, 0.0, 0.5, key=f"{key}_b") / 100
            p = services.build_product("knockout", direction=d, strike=strike, ratio=ratio,
                                       buffer_pct=buf, financing=FIN, spread_pct=bid_ask)
        elif kind == "factor":
            d = c1.selectbox("Dirección", ["long", "short"], key=f"{key}_d")
            lev = c2.selectbox("Apalancamiento", [2, 3, 4, 5, 6, 7, 8, 9, 10], 3, key=f"{key}_l")
            reset = c3.number_input("Umbral de reset (%)", 1.0, 49.0, round(50 / lev, 1),
                                    key=f"{key}_rs") / 100
            fee = c4.number_input("Comisión anual (%)", 0.0, 5.0, 1.0, key=f"{key}_f") / 100
            p = services.build_product("factor", direction=d, leverage=lev,
                                       reset_threshold=reset, fee=fee, financing=FIN,
                                       spread_pct=bid_ask)
        else:
            opt = c1.selectbox("Tipo", ["call", "put"], key=f"{key}_o")
            strike = c2.number_input("Strike", 0.0001, value=round(S, 2), key=f"{key}_s")
            exp = c3.date_input("Vencimiento", on + timedelta(days=182), key=f"{key}_e")
            iv = c4.number_input("Volatilidad implícita (%)", 1.0, 300.0, 30.0,
                                 key=f"{key}_iv") / 100
            ratio = st.number_input("Ratio", 0.0001, value=0.1, format="%.4f", key=f"{key}_r")
            p = services.build_product("warrant", option=opt, strike=strike, expiry=exp,
                                       implied_vol=iv, ratio=ratio, financing=FIN,
                                       spread_pct=bid_ask)
    except ERRORS as e:
        st.error(str(e))
        return None
    return ticker, p


def render_account(acc_id: int) -> None:
    acc = ctx.repo.get_account(acc_id)
    on = ctx.sim.account_date(acc)
    try:
        snap = ctx.sim.snapshot(acc_id, on)
    except ERRORS as e:
        st.error(f"No se pudo valorar la cuenta: {e}")
        return
    c = st.columns(5)
    c[0].metric("Efectivo", eur(snap.cash))
    c[1].metric("Valor total", eur(snap.equity), pct(snap.total_return, 2))
    c[2].metric("Posiciones (bid)", eur(snap.positions_value))
    c[3].metric("P&L realizado", eur(snap.realized_pnl))
    c[4].metric("P&L no realizado (neto)", eur(snap.unrealized_pnl))

    if snap.positions:
        st.subheader("Posiciones abiertas")
        rows = [{"id": v.position.id, "ticker": v.position.ticker,
                 "producto": v.position.description, "cantidad": v.position.quantity,
                 "subyacente": round(v.quote.underlying, 2),
                 "compra €": round(v.position.open_price_eur, 4),
                 "bid €": round(v.quote.bid_eur, 4), "valor €": round(v.value_eur, 2),
                 "P&L €": round(v.unrealized_eur, 2),
                 "apalanc.": None if v.leverage is None else round(v.leverage, 1)}
                for v in snap.positions]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        cc1, cc2 = st.columns([3, 1])
        pid = cc1.selectbox("Cerrar posición", [r["id"] for r in rows], key=f"close_{acc_id}",
                            format_func=lambda i: next(f"#{r['id']} {r['producto']}"
                                                       for r in rows if r["id"] == i))
        if cc2.button("Vender al bid", key=f"sell_{acc_id}"):
            try:
                pnl = ctx.sim.close_position(pid, on)
                st.success(f"Posición cerrada: P&L {eur(pnl)}")
                st.rerun()
            except ERRORS as e:
                st.error(str(e))

    with st.expander("Abrir posición", expanded=not snap.positions):
        res = product_form(f"new_{acc_id}", on)
        if res:
            ticker, product = res
            try:
                q = ctx.sim.quote(ticker, product, on)
                c1, c2, c3 = st.columns(3)
                c1.metric("Ask (€)", f"{q.ask_eur:.4f}")
                c2.metric("Bid (€)", f"{q.bid_eur:.4f}")
                c3.metric("Cambio", f"{q.fx:.4f} {q.currency}/EUR")
                qty = st.number_input("Cantidad", 1, 1_000_000, 10, key=f"qty_{acc_id}")
                st.caption(f"Coste: {eur(qty * q.ask_eur + acc.commission)} "
                           f"(incluye {eur(acc.commission)} de comisión)")
                if st.button("Comprar al ask", key=f"buy_{acc_id}"):
                    ctx.sim.open_position(acc_id, ticker, product, int(qty), on)
                    st.success("Posición abierta")
                    st.rerun()
            except ERRORS as e:
                st.error(str(e))

    with st.expander("Historial de operaciones y eventos"):
        trades = ctx.repo.list_trades(acc_id)
        if trades:
            st.dataframe(pd.DataFrame(trades).drop(columns=["account_id"]), hide_index=True,
                         width="stretch")
        show_fin = st.checkbox("Mostrar ajustes diarios de financiación", key=f"fin_{acc_id}")
        evs = ctx.repo.list_events(acc_id)
        if not show_fin:
            evs = [e for e in evs if e["kind"] != "financing"]
        if evs:
            st.dataframe(pd.DataFrame(evs)[["date", "position_id", "kind", "description"]],
                         hide_index=True, width="stretch")
        closed = [p for p in ctx.repo.list_positions(acc_id) if p.status != "open"]
        if closed:
            st.dataframe(pd.DataFrame([{
                "id": p.id, "ticker": p.ticker, "producto": p.description, "estado": p.status,
                "apertura": p.open_date, "cierre": p.close_date,
                "P&L €": round(p.realized_pnl_eur or 0, 2)} for p in closed]),
                hide_index=True, width="stretch")


def account_picker(mode: str, key: str) -> int | None:
    accs = ctx.repo.list_accounts(mode)
    if not accs:
        return None
    return st.selectbox("Cuenta", [a.id for a in accs], key=key,
                        format_func=lambda i: next(f"{a.name} (#{a.id})" for a in accs
                                                   if a.id == i))


# --- Recomendador ---------------------------------------------------------------------
with tabs[0]:
    st.header("Recomendador de knock-out")
    with st.form("rec_form"):
        c = st.columns(6)
        ticker = c[0].text_input("Ticker", default_ticker, key=f"rec_t_{source}").strip().upper()
        horizon = c[1].selectbox("Horizonte", list(HORIZONS), 1)
        p_target = c[2].selectbox("P(knock-out) aceptable", [0.10, 0.25, 0.45], 1,
                                  format_func=lambda x: f"{x:.0%}")
        amount = c[3].number_input("Importe (€)", 10.0, 1e6, 500.0, 50.0)
        iv = c[4].number_input("Vol. implícita (%)", 0.0, 300.0, 0.0,
                               help="0 = usar la realizada (la mayor de 30 d y 1 año)")
        dir_choice = c[5].selectbox("Dirección", ["Auto (tendencia)", "Long", "Short"])
        submitted = st.form_submit_button("Recomendar")
    if submitted:
        forced = None if dir_choice.startswith("Auto") else Direction(dir_choice.lower())
        try:
            with st.spinner("Descargando datos y calculando…"):
                st.session_state["rec_result"] = fetch_and_recommend(
                    ctx.provider, ticker, horizon, p_target, amount,
                    implied_vol=iv / 100 or None, direction=forced, financing=FIN,
                    spread=bid_ask, commission=commission)
        except ERRORS as e:
            st.session_state.pop("rec_result", None)
            st.error(f"No se pudo calcular: {e}")

    rec = st.session_state.get("rec_result")
    if rec:
        d = "Long" if rec.direction is Direction.LONG else "Short"
        st.subheader(f"{rec.ticker}: {d} · {rec.horizon} · datos al {rec.as_of}")
        c = st.columns(6)
        c[0].metric("Precio", f"{rec.S:,.2f}")
        c[1].metric("Barrera recomendada", f"{rec.barrier_today:,.2f}")
        c[2].metric("Distancia", pct(rec.distance))
        c[3].metric("Apalancamiento", f"{rec.leverage:.1f}x")
        c[4].metric("P(KO) teórica", pct(rec.p_knockout))
        c[5].metric("P(KO) histórica 5 a", pct(rec.empirical.rate) if rec.empirical else "—")
        st.success(rec.tr_text)
        if rec.direction_forced:
            st.warning("Has elegido la dirección contraria a la tendencia.")

        col1, col2 = st.columns([2, 1])
        with col1:
            hist = ctx.provider.get_history(rec.ticker, rec.as_of - timedelta(days=183),
                                            rec.as_of)
            st.plotly_chart(price_chart(
                hist, f"{rec.ticker}: 6 meses, barrera y cono ±1σ ({rec.horizon})",
                rec.barrier_today, rec.barrier_horizon, rec.days,
                sigma_cone(rec.S, rec.vol.used, rec.days)), width="stretch")
        with col2:
            st.markdown(f"**Tendencia:** {rec.trend.summary()}")
            for r in rec.trend.reasons:
                st.markdown(f"- {r}")
            v = rec.vol
            st.markdown(f"**Volatilidad:** 30 d {pct(v.vol_30d)} · 1 año {pct(v.vol_1y)}"
                        f" · implícita {pct(v.implied)} → usada **{pct(v.used)}** ({v.source})")
            st.markdown(f"**Barrera al final del horizonte:** {rec.barrier_horizon:,.2f} "
                        f"(financiación)")
            if rec.empirical:
                e = rec.empirical
                st.markdown(
                    f"**Validación histórica:** la barrera a la misma distancia se habría "
                    f"tocado en **{e.touched} de {e.windows}** ventanas de {e.window_sessions} "
                    f"sesiones ({pct(e.rate)}). Ventanas solapadas: ≈{e.effective_windows:.0f} "
                    f"independientes.")
                diff = e.rate - rec.p_knockout
                if diff > 0.05:
                    st.warning("La historia muestra más knock-outs que el modelo: "
                               "considera una barrera más lejana.")
                elif diff < -0.05:
                    st.info("La historia muestra menos knock-outs que el modelo "
                            "(puede deberse a la tendencia de estos 5 años).")

        st.markdown("**Escenarios al final del horizonte** (sin contar knock-out en el camino)")
        st.dataframe(pd.DataFrame([{
            "subyacente": f"{s.move:+.0%}", "precio": round(s.underlying, 2),
            "barrera": round(s.barrier, 2), "KO al final": "sí" if s.knocked_out else "",
            "producto": f"{s.product_return:+.1%}", "P&L €": round(s.pnl_eur, 2)}
            for s in rec.scenarios]), hide_index=True, width="stretch")

        with st.expander("Practicar esta recomendación en el simulador"):
            acc_id = account_picker("live", "rec_acc")
            if acc_id is None:
                st.info("Crea primero una cuenta en la pestaña Simulador.")
            else:
                ratio = st.number_input("Ratio del certificado", 0.0001, value=0.1,
                                        format="%.4f", key="rec_ratio")
                try:
                    ko = services.knockout_from_recommendation(rec, ratio, FIN, bid_ask)
                    qty = services.quantity_for_amount(ctx.sim, rec.ticker, ko, rec.amount_eur,
                                                       date.today())
                    st.caption(f"{qty} certificados por {eur(rec.amount_eur)}")
                    if qty and st.button("Comprar en el simulador"):
                        ctx.sim.open_position(acc_id, rec.ticker, ko, qty)
                        st.success("Posición abierta en el simulador")
                except ERRORS as e:
                    st.error(str(e))


# --- Simulador -----------------------------------------------------------------------
with tabs[1]:
    st.header("Simulador (paper trading)")
    with st.expander("Nueva cuenta"):
        c1, c2 = st.columns(2)
        name = c1.text_input("Nombre", "Mi cartera", key="live_name")
        bal = c2.number_input("Saldo inicial (€)", 10.0, 1e7, INITIAL_BALANCE_EUR, key="live_bal")
        divs = st.checkbox("Ajustar strikes por dividendos", True, key="live_div")
        if st.button("Crear cuenta"):
            ctx.sim.create_account(name, bal, commission, "live", apply_dividends=divs)
            st.rerun()
    acc_id = account_picker("live", "live_acc")
    if acc_id:
        if st.button("Proceso diario (financiación, knock-outs, vencimientos)"):
            try:
                evs = ctx.sim.run_daily(acc_id)
                imp = [e for e in evs if e.kind != "financing"]
                st.success(f"{len(evs)} eventos procesados")
                for e in imp:
                    st.warning(f"{e.date}: {e.description}")
            except ERRORS as e:
                st.error(str(e))
        render_account(acc_id)


# --- Replay ----------------------------------------------------------------------------
with tabs[2]:
    st.header("Replay histórico")
    with st.expander("Nuevo replay", expanded=not ctx.repo.list_accounts("replay")):
        c = st.columns(4)
        r_name = c[0].text_input("Nombre", "Replay", key="rp_name")
        r_start = c[1].date_input("Fecha de inicio", date.today() - timedelta(days=365),
                                  key="rp_start")
        r_cal = c[2].text_input("Ticker de referencia", default_ticker, key=f"rp_cal_{source}").upper()
        r_bal = c[3].number_input("Saldo (€)", 10.0, 1e7, INITIAL_BALANCE_EUR, key="rp_bal")
        if st.button("Empezar replay"):
            try:
                ctx.replay.start(r_name, r_start, r_cal, r_bal, commission)
                st.rerun()
            except ERRORS as e:
                st.error(str(e))
    rp_id = account_picker("replay", "rp_acc")
    if rp_id:
        acc = ctx.repo.get_account(rp_id)
        c = st.columns([2, 1, 1, 1, 1])
        c[0].markdown(f"### Fecha: {acc.current_date}")
        steps = {"+1 día": 1, "+5 días": 5, "+20 días": 20, "+60 días": 60}
        for col, (label, n) in zip(c[1:], steps.items()):
            if col.button(label, key=f"adv_{n}"):
                evs = ctx.replay.advance(rp_id, n)
                st.session_state["rp_events"] = [e for e in evs if e.kind != "financing"]
                st.rerun()
        for e in st.session_state.pop("rp_events", []):
            st.warning(f"{e.date}: {e.description}")
        if ctx.replay.next_trading_day(rp_id) is None:
            st.info("Has llegado al último día con datos.")
        acc = ctx.repo.get_account(rp_id)
        hist = ctx.provider.get_history(acc.calendar_ticker,
                                        acc.current_date - timedelta(days=183), acc.current_date)
        st.plotly_chart(price_chart(hist, f"{acc.calendar_ticker} hasta {acc.current_date}"),
                        width="stretch")
        render_account(rp_id)


# --- Comprobador ------------------------------------------------------------------------
with tabs[3]:
    st.header("Comprobador de posición real")
    with st.form("check_form"):
        c = st.columns(6)
        ck_t = c[0].text_input("Ticker", default_ticker, key=f"ck_t_{source}").strip().upper()
        ck_dir = c[1].selectbox("Tipo", ["long", "short"])
        ck_b = c[2].number_input("Barrera actual", 0.0001, value=100.0)
        ck_p = c[3].number_input("Precio de compra (€)", 0.0001, value=1.0, format="%.4f")
        ck_r = c[4].number_input("Ratio (opcional)", 0.0, value=0.0, format="%.4f",
                                 help="Con el ratio se estima el valor actual y el P&L")
        ck_iv = c[5].number_input("Vol. implícita (%)", 0.0, 300.0, 0.0)
        go_check = st.form_submit_button("Comprobar")
    if go_check:
        try:
            on = date.today()
            bars = ctx.provider.get_history(ck_t, on - timedelta(days=400), on)
            if len(bars) < 30:
                raise ValueError(f"Pocos datos de {ck_t}")
            fx = ctx.provider.get_fx_rate(ctx.provider.get_currency(ck_t), bars[-1].date)
            res = check_position(bars, ck_b, Direction(ck_dir), ck_p, ck_r or None, fx,
                                 ck_iv / 100 or None, FIN)
            c = st.columns(4)
            c[0].metric("Precio subyacente", f"{res.S:,.2f}")
            c[1].metric("Distancia a barrera", pct(res.distance))
            c[2].metric("Apalancamiento", "—" if res.leverage is None else f"{res.leverage:.1f}x")
            c[3].metric("σ usada", f"{pct(res.vol.used)} ({res.vol.source})")
            st.dataframe(pd.DataFrame([{"horizonte": h, "P(knock-out)": pct(p)}
                                       for h, p in res.p_knockout.items()]),
                         hide_index=True)
            if res.est_value_eur is not None:
                st.metric("Valor estimado del certificado", f"{res.est_value_eur:.4f} €",
                          pct(res.pnl_pct))
            for m in res.messages:
                (st.error if res.alert else st.info)(m)
            if not res.alert:
                st.success("Sin alerta: P(knock-out) a 1 mes ≤ 50 %.")
        except ERRORS as e:
            st.error(str(e))


# --- Aprende -----------------------------------------------------------------------------
with tabs[4]:
    st.header("Aprende")
    ko = knockout_example()
    st.subheader("Knock-out (turbo open-end)")
    st.markdown(f"""
Un knock-out replica el movimiento del subyacente con **apalancamiento**, pagando solo la
diferencia entre el precio y el *strike*. Si el precio toca la **barrera**, el producto
muere al instante (aunque luego se recupere).

**Ejemplo Long:** acción a {ko['S']:.0f} €, strike {ko['strike']:.0f}, ratio {ko['ratio']}.
- Precio del certificado = (100 − 90) × 0,1 = **{ko['price']:.2f} €**. Apalancamiento
  = 100 × 0,1 / {ko['price']:.2f} = **{ko['leverage']:.0f}x**.
- Si la acción sube a 105 → certificado {ko['price_up']:.2f} € (**{ko['ret_up']:+.0%}**).
- Si baja a 95 → {ko['price_down']:.2f} € (**{ko['ret_down']:+.0%}**).
- Si en algún momento del día toca 90 → **knock-out**: pierdes todo.
- La financiación sube el strike cada día: tras 30 días está en {ko['strike_30d']:.2f} y,
  con la acción plana en 100, el certificado vale {ko['price_30d_flat']:.3f} €. El tiempo
  juega en contra del Long.
""")
    fe = factor_example()
    st.subheader("Certificado factor")
    st.markdown(f"""
Multiplica por {fe['leverage']} la variación **diaria** y se rebalancea cada día. No tiene
barrera fija, pero en mercados laterales sufre el **volatility decay**.

**Ejemplo {fe['leverage']}x:** la acción alterna +{fe['move']:.0%} y −{fe['move']:.0%}
durante {fe['days']} días. Acaba en **{fe['ret_underlying']:+.2%}**; "{fe['leverage']} veces"
sería {fe['naive']:+.2%}, pero el factor acaba en **{fe['ret_factor']:+.2%}**.
""")
    st.plotly_chart(line_chart(range(fe["days"] + 1),
                               {"Subyacente (base 100)": fe["underlying"],
                                "Factor (×10)": [v * 10 for v in fe["factor"]]},
                               "Volatility decay"), width="stretch")
    we = warrant_example()
    st.subheader("Warrant (opción)")
    st.markdown(f"""
Derecho a comprar (call) o vender (put) al strike en una fecha. Se valora con
**Black-Scholes**: depende del precio, la volatilidad implícita y el tiempo.

**Ejemplo call:** acción 100, strike 100, {we['days']} días, volatilidad {we['vol']:.0%},
ratio {we['ratio']}.
- Precio: **{we['price']:.3f} €**.
- Delta {we['delta']:.3f}: si la acción sube 1 €, el warrant sube unos {we['delta']:.3f} €
  (a 105 vale {we['price_up']:.3f} €).
- Theta {we['theta']:.4f} €/día: con todo igual, en 30 días vale {we['price_30d_later']:.3f} €.
- Vega {we['vega']:.4f} € por punto de volatilidad: si la implícita baja, pierdes aunque
  la acción no se mueva.
""")
    st.info("Este simulador es para practicar: los precios reales de los emisores incluyen "
            "márgenes y ajustes que el modelo no replica exactamente.")
