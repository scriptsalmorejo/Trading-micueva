"""Proveedor basado en yfinance (Yahoo Finance, no oficial, datos con retraso)."""
from __future__ import annotations

from datetime import date, timedelta

from data.provider import DataError, DataProvider, clean_bar


class YFinanceProvider(DataProvider):
    def __init__(self):
        try:
            import yfinance as yf
        except ImportError as e:  # pragma: no cover
            raise DataError("Instala yfinance: pip install -r requirements.txt") from e
        self._yf = yf
        self._currency: dict[str, str] = {}
        self._pence: set[str] = set()

    def _frame(self, ticker: str, start: date, end: date):
        try:
            df = self._yf.Ticker(ticker).history(
                start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                interval="1d", auto_adjust=False, actions=True)
        except Exception as e:  # yfinance lanza excepciones muy variadas
            raise DataError(f"yfinance falló con {ticker}: {e}") from e
        return df

    def get_history(self, ticker, start, end):
        df = self._frame(ticker, start, end)
        if df is None or df.empty:
            return []
        self.get_currency(ticker)
        k = 0.01 if ticker in self._pence else 1.0
        out = []
        for ts, row in df.dropna(subset=["Open", "High", "Low", "Close"]).iterrows():
            d = ts.date()
            if start <= d <= end:
                out.append(clean_bar(d, row.Open * k, row.High * k, row.Low * k, row.Close * k))
        return out

    def get_dividends(self, ticker, start, end):
        df = self._frame(ticker, start, end)
        if df is None or df.empty or "Dividends" not in df:
            return {}
        k = 0.01 if ticker in self._pence else 1.0
        return {ts.date(): float(v) * k for ts, v in df["Dividends"].items()
                if v and start <= ts.date() <= end}

    def get_currency(self, ticker):
        if ticker.endswith("=X"):
            return ticker[3:6]
        if ticker not in self._currency:
            try:
                cur = self._yf.Ticker(ticker).fast_info["currency"]
            except Exception:
                cur = None
            if not cur:
                raise DataError(f"No se pudo obtener la divisa de {ticker}")
            if cur in ("GBp", "GBX"):            # bolsa de Londres cotiza en peniques
                self._pence.add(ticker)
                cur = "GBP"
            self._currency[ticker] = cur.upper()
        return self._currency[ticker]
