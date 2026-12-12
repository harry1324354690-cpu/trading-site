"""Central bank policy rates (US, Japan, Korea) from the BIS WS_CBPOL dataset (free, no key, daily).

US = mid-point of the Fed's target range. Downloaded at most once a day into data/cache/rates/;
if BIS fails, the cached file is used and marked stale.
"""
import io
import os

import pandas as pd

from . import config
from .common import FetchError, http_get_text

DIR = os.path.join(config.CACHE_DIR, "rates")
NAME = "policy.csv"
COUNTRIES = ["US", "JP", "KR"]
SOURCE = "BIS 정책금리 WS_CBPOL (무료, 키 없음)"


def _path(name=NAME):
    return os.path.join(DIR, name)


def age_hours():
    stamp = _path(NAME + ".fetched")
    if not os.path.exists(stamp) or not os.path.exists(_path()):
        return 1e9
    with open(stamp, encoding="utf-8") as f:
        return (pd.Timestamp.now(tz="UTC") - pd.Timestamp(f.read().strip())).total_seconds() / 3600


def fetched_at():
    stamp = _path(NAME + ".fetched")
    if not os.path.exists(stamp):
        return None
    with open(stamp, encoding="utf-8") as f:
        return f.read().strip()


def parse_bis_csv(text):
    """BIS 'dataonly' CSV -> DataFrame indexed by date, one column per country (percent)."""
    d = pd.read_csv(io.StringIO(text))
    d = d[d["REF_AREA"].isin(COUNTRIES)]
    p = d.pivot_table(index="TIME_PERIOD", columns="REF_AREA", values="OBS_VALUE", aggfunc="last")
    p.index = pd.to_datetime(p.index)
    p.index.name = "date"
    p = p.sort_index()
    if p.empty or not set(COUNTRIES) <= set(p.columns):
        raise ValueError(f"BIS: missing countries in {list(p.columns)}")
    return p[COUNTRIES]


def load():
    if not os.path.exists(_path()):
        return None
    return pd.read_csv(_path(), index_col=0, parse_dates=True)


def fetch(force=False):
    """Returns (DataFrame, stale). Respects the once-a-day limit unless force."""
    if not force and age_hours() < config.RATES_MAX_AGE_HOURS:
        return load(), False
    try:
        text = http_get_text(config.BIS_URL, {"format": "csv", "detail": "dataonly", "startPeriod": config.BIS_START})
        df = parse_bis_csv(text)
        os.makedirs(DIR, exist_ok=True)
        df.to_csv(_path())
        with open(_path(NAME + ".fetched"), "w", encoding="utf-8") as f:
            f.write(pd.Timestamp.now(tz="UTC").isoformat())
        return df, False
    except (FetchError, KeyError, ValueError) as e:
        old = load()
        if old is None:
            raise FetchError(f"BIS: {e}") from e
        return old, True
