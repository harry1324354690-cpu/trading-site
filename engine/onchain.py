"""BTC long-term on-chain metrics (free sources only).

- MVRV Z-score: computed from Coin Metrics Community API (free, no key, daily since 2010-07,
  updated to yesterday). Realized cap = market cap / MVRV.
  Z = (market cap - realized cap) / std(market cap from the start up to that day)
  (the usual definition; matches BGeometrics' published value, e.g. 0.206 vs 0.2073 on 2026-11-28).
- Long-/short-term holder realized price: BGeometrics (bitcoin-data.com) free tier, daily since
  2022-12, about one week delayed, 15 requests/day -> fetched at most once per ONCHAIN_MAX_AGE_HOURS.

History is cached in data/cache/onchain_hist/. If a source fails, the cache is used and marked stale.
"""
import json
import os

import pandas as pd

from . import config
from .common import FetchError, http_get_json

HIST_DIR = os.path.join(config.CACHE_DIR, "onchain_hist")
PATH = os.path.join(config.CACHE_DIR, "onchain.json")
CM_URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
CM_MAX_AGE_HOURS = 6
HOLDERS = {"lth": ("lth-realized-price", "lthRealizedPrice"), "sth": ("sth-realized-price", "sthRealizedPrice")}

SOURCE_CM = "Coin Metrics Community (무료) — MVRV·시가총액으로 MVRV Z 계산"
SOURCE_BG = "BGeometrics bitcoin-data.com (무료, 약 1주 지연)"


def _age_hours(name):
    """Hours since `name` was last downloaded. The time is stored in a file next to it, not taken
    from the file's mtime, because a git checkout (GitHub Actions) resets mtimes."""
    stamp = os.path.join(HIST_DIR, name + ".fetched")
    if not os.path.exists(stamp) or not os.path.exists(os.path.join(HIST_DIR, name)):
        return 1e9
    with open(stamp, encoding="utf-8") as f:
        return (pd.Timestamp.now(tz="UTC") - pd.Timestamp(f.read().strip())).total_seconds() / 3600


def _save_csv(df, name):
    os.makedirs(HIST_DIR, exist_ok=True)
    df.to_csv(os.path.join(HIST_DIR, name))
    with open(os.path.join(HIST_DIR, name + ".fetched"), "w", encoding="utf-8") as f:
        f.write(pd.Timestamp.now(tz="UTC").isoformat())


def _load_csv(name):
    p = os.path.join(HIST_DIR, name)
    if not os.path.exists(p):
        return None
    return pd.read_csv(p, index_col=0, parse_dates=True)


def mvrv_from_coinmetrics(rows):
    """rows: Coin Metrics 'data' list -> DataFrame(price, mvrv, market_cap, realized_cap, mvrv_z)."""
    df = pd.DataFrame(rows)
    df.index = pd.to_datetime(df["time"]).dt.tz_localize(None).dt.normalize()
    out = pd.DataFrame({
        "price": pd.to_numeric(df["PriceUSD"]),
        "mvrv": pd.to_numeric(df["CapMVRVCur"]),
        "market_cap": pd.to_numeric(df["CapMrktCurUSD"]),
    }).dropna()
    out["realized_cap"] = out["market_cap"] / out["mvrv"]
    out["mvrv_z"] = (out["market_cap"] - out["realized_cap"]) / out["market_cap"].expanding(min_periods=30).std()
    out.index.name = "date"
    return out


def refresh_coinmetrics(force=False):
    if not force and _age_hours("mvrv.csv") < CM_MAX_AGE_HOURS:
        return _load_csv("mvrv.csv"), False
    try:
        j = http_get_json(CM_URL, {
            "assets": "btc", "metrics": "PriceUSD,CapMVRVCur,CapMrktCurUSD",
            "frequency": "1d", "page_size": 10000, "start_time": "2010-01-01",
        })
        df = mvrv_from_coinmetrics(j["data"])
        _save_csv(df, "mvrv.csv")
        return df, False
    except (FetchError, KeyError, ValueError) as e:
        old = _load_csv("mvrv.csv")
        if old is None:
            raise FetchError(f"Coin Metrics: {e}") from e
        return old, True


def refresh_holders(force=False):
    if not force and _age_hours("holders.csv") < config.ONCHAIN_MAX_AGE_HOURS:
        return _load_csv("holders.csv"), False
    try:
        cols = {}
        for key, (endpoint, field) in HOLDERS.items():
            rows = http_get_json(f"{config.BGEOMETRICS}/{endpoint}", retries=0)
            cols[key] = pd.Series({pd.Timestamp(r["d"]): float(r[field]) for r in rows if r.get(field) not in (None, "")})
        df = pd.DataFrame(cols).sort_index()
        df.index.name = "date"
        _save_csv(df, "holders.csv")
        return df, False
    except (FetchError, KeyError, TypeError, ValueError) as e:
        old = _load_csv("holders.csv")
        if old is None:
            raise FetchError(f"BGeometrics: {e}") from e
        return old, True


def fetch(force=False):
    """Refreshes both sources (respecting their limits) and writes the latest-value summary."""
    now = pd.Timestamp.now(tz="UTC").isoformat()
    out = {"fetched_at": now, "source": f"{SOURCE_CM} · {SOURCE_BG}", "stale": False, "errors": []}
    try:
        mv, stale = refresh_coinmetrics(force)
        last = mv.dropna(subset=["mvrv_z"]).iloc[-1]
        out["mvrv_z"] = {"value": round(float(last["mvrv_z"]), 3), "date": f"{mv.dropna(subset=['mvrv_z']).index[-1]:%Y-%m-%d}",
                         "source": SOURCE_CM}
        out["mvrv"] = {"value": round(float(last["mvrv"]), 3), "date": out["mvrv_z"]["date"]}
        out["stale"] |= stale
    except FetchError as e:
        out["errors"].append(str(e)[:200])
    try:
        h, stale = refresh_holders(force)
        for key in HOLDERS:
            s = h[key].dropna()
            out[f"{key}_realized_price"] = {"value": float(s.iloc[-1]), "date": f"{s.index[-1]:%Y-%m-%d}", "source": SOURCE_BG}
        out["stale"] |= stale
    except FetchError as e:
        out["errors"].append(str(e)[:200])
    if out["errors"]:
        out["stale"] = True
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def load_cached():
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    return None


def history():
    """(mvrv DataFrame or None, holders DataFrame or None) from cache, for the long-term chart."""
    return _load_csv("mvrv.csv"), _load_csv("holders.csv")
