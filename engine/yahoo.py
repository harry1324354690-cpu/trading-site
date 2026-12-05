"""Yahoo Finance chart API (no key).

Pitfalls handled here:
- range=max silently downgrades to monthly bars, so explicit period1/period2 are used.
- Some rows have null prices (holidays, illiquid hours) and are dropped.
- The last row can be a live quote (e.g. 21:59:58) duplicating the current period; dropped.
"""
import time

import pandas as pd

from . import config
from .common import COLUMNS, FetchError, closed_only, http_get_json, tail_history
from .resample import to_4h

INTERVAL = {"1h": "1h", "1d": "1d", "1w": "1wk"}


def parse_chart(payload, tf):
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise FetchError(f"Yahoo error: {chart['error']}")
    res = (chart.get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise FetchError("Yahoo returned no rows")
    granularity = res["meta"].get("dataGranularity")
    if granularity != INTERVAL[tf]:
        raise FetchError(f"Yahoo gave {granularity} bars, expected {INTERVAL[tf]}")

    q = res["indicators"]["quote"][0]
    df = pd.DataFrame(
        {c: q.get(c) for c in COLUMNS},
        index=pd.to_datetime(res["timestamp"], unit="s", utc=True),
    ).astype("float64")
    df["volume"] = df["volume"].fillna(0.0)
    df = df.dropna(subset=["open", "high", "low", "close"])
    # Yahoo prices carry float32 noise (3783.300048828125 -> 3783.3): keep 7 significant digits.
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].map(lambda v: float(f"{v:.7g}"))
    # Yahoo FX/futures daily bars sometimes have high < close or low > open. Repair so that
    # low <= open,close <= high (closes are untouched) and keep the count for the record.
    hi = df[["open", "high", "close"]].max(axis=1)
    lo = df[["open", "low", "close"]].min(axis=1)
    repaired = int(((hi != df["high"]) | (lo != df["low"])).sum())
    df["high"], df["low"] = hi, lo

    tz = res["meta"].get("exchangeTimezoneName") or "UTC"
    if tf == "1h":
        # A live-quote row is not on the hour.
        df = df[(df.index.minute == 0) & (df.index.second == 0)]
    else:
        # Label each row by its period start (exchange-local midnight / Monday), in UTC.
        local = df.index.tz_convert(tz)
        start = local.normalize()
        if tf == "1w":
            start = start - pd.to_timedelta(local.weekday, unit="D")
        df.index = start.tz_convert("UTC")
    df.index.name = "open_time"
    # The first row of a period is the real bar; a later duplicate is the live quote.
    df = df[~df.index.duplicated(keep="first")].sort_index()
    df.attrs["repaired"] = repaired
    return df


def _download(ticker, tf):
    now = int(time.time())
    p1 = now - config.YAHOO_1H_DAYS * 86400 if tf == "1h" else 0
    params = {"interval": INTERVAL[tf], "period1": p1, "period2": now, "includePrePost": "false"}
    errors = []
    for host in config.YAHOO_HOSTS:
        try:
            return parse_chart(http_get_json(f"{host}/v8/finance/chart/{ticker}", params), tf)
        except FetchError as e:
            errors.append(str(e))
    raise FetchError(" | ".join(errors))


def download_hourly(ticker):
    """Raw 1h frame (may include the in-progress hour); shared by the 1h and 4h fetches."""
    return _download(ticker, "1h")


def fetch(ticker, tf, hourly=None, trades_weekends=False):
    """Returns (closed-bar DataFrame, source label). 4h is built from 1h (rules §5).

    `hourly` lets the caller pass an already-downloaded raw 1h frame to avoid a second request.
    `trades_weekends` is True for crypto fallbacks (BTC-USD), False for futures/FX.
    """
    if tf in ("1h", "4h"):
        raw = hourly if hourly is not None else download_hourly(ticker)
        if tf == "4h":
            df = to_4h(closed_only(raw, "1h"))
            return tail_history(closed_only(df, "4h"), "4h"), f"Yahoo {ticker} (1시간봉→4시간봉 합성)"
        return tail_history(closed_only(raw, "1h"), "1h"), f"Yahoo {ticker}"
    df = _download(ticker, tf)
    out = tail_history(closed_only(df, tf, trades_weekends=trades_weekends), tf)
    label = f"Yahoo {ticker}"
    if df.attrs.get("repaired"):
        label += f" (고가·저가 보정 {df.attrs['repaired']}봉)"
    return out, label
