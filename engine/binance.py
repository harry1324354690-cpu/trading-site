"""Binance spot klines (public market data, no key)."""
import pandas as pd

from . import config
from .common import COLUMNS, FetchError, closed_only, http_get_json, tail_history

INTERVAL = {"1h": "1h", "4h": "4h", "1d": "1d", "1w": "1w"}
PAGE = 1000


def parse_klines(rows):
    """Binance row: [openTime, o, h, l, c, v, closeTime, ...] -> DataFrame (UTC open_time index)."""
    df = pd.DataFrame(
        [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in rows],
        columns=["open_time"] + COLUMNS,
    )
    df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df = df.set_index("open_time").astype("float64")
    return df[~df.index.duplicated(keep="last")].sort_index()


def _fetch_from(host, pair, tf):
    want = config.HISTORY[tf]
    rows, end_time = [], None
    while True:
        params = {"symbol": pair, "interval": INTERVAL[tf], "limit": PAGE}
        if end_time is not None:
            params["endTime"] = end_time
        page = http_get_json(f"{host}/api/v3/klines", params)
        if not page:
            break
        rows = page + rows
        if len(page) < PAGE or (want is not None and len(rows) >= want + 1):
            break
        end_time = page[0][0] - 1  # continue before the oldest bar we have
    if not rows:
        raise FetchError(f"{host} returned no klines for {pair} {tf}")
    return parse_klines(rows)


def fetch(pair, tf):
    """Returns (closed-bar DataFrame, source label). Tries each Binance host in turn."""
    errors = []
    for host in config.BINANCE_HOSTS:
        try:
            df = tail_history(closed_only(_fetch_from(host, pair, tf), tf), tf)
            return df, f"Binance {pair} ({host.split('//')[1]})"
        except FetchError as e:
            errors.append(str(e))
    raise FetchError(" | ".join(errors))
