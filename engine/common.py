"""Shared helpers: HTTP with retries, candle frame shape, closed-bar filter."""
import time

import pandas as pd
import requests

from . import config

COLUMNS = ["open", "high", "low", "close", "volume"]


class FetchError(Exception):
    pass


def http_get_json(url, params=None, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(
                url,
                params=params,
                timeout=config.HTTP_TIMEOUT,
                headers={"User-Agent": config.USER_AGENT},
            )
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (400, 403, 404, 451):  # won't fix itself by retrying
                break
        except (requests.RequestException, ValueError) as e:
            last = repr(e)
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"{url} -> {last}")


def http_get_text(url, params=None, retries=2):
    """Same retry rules as http_get_json, for sources that answer in CSV (BIS)."""
    last = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, timeout=config.HTTP_TIMEOUT,
                             headers={"User-Agent": config.USER_AGENT})
            if r.status_code == 200:
                return r.text
            last = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (400, 403, 404, 451):
                break
        except requests.RequestException as e:
            last = repr(e)
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"{url} -> {last}")


def empty_frame():
    df = pd.DataFrame(columns=COLUMNS, dtype="float64")
    df.index = pd.DatetimeIndex([], tz="UTC", name="open_time")
    return df


def closed_only(df, tf, now=None, trades_weekends=True):
    """Keep only bars whose period has fully ended (rules: judge on closed bars only).

    For markets shut at weekends (futures, FX) a weekly bar, which starts Monday 00:00
    exchange time, is final from Saturday 00:00 instead of waiting for next Monday.
    """
    if df.empty:
        return df
    now = now or pd.Timestamp.now(tz="UTC")
    delta = pd.Timedelta(config.TF_DELTA[tf])
    if tf == "1w" and not trades_weekends:
        delta = pd.Timedelta(days=5)
    return df[df.index + delta <= now]


def tail_history(df, tf):
    n = config.HISTORY[tf]
    return df if n is None else df.iloc[-n:]
