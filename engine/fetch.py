"""Step 1 entry point: download candles for all symbols/timeframes and cache them.

    python -m engine.fetch                         # everything, writes data/cache/
    python -m engine.fetch --symbol BTC --tf 4h --tail 5
    python -m engine.fetch --onchain

If a download fails, the last cached copy is used and marked stale. Nothing is invented.
"""
import argparse
import json
import os
import sys

import pandas as pd

from . import binance, carry, config, onchain, rates, yahoo
from .common import FetchError

META_PATH = os.path.join(config.CACHE_DIR, "meta.json")


def csv_path(sym, tf):
    return os.path.join(config.CACHE_DIR, f"{sym}_{tf}.csv")


def clean_glitches(df):
    """Yahoo sometimes returns impossible prints (KRW=X weekly close 0.11, low 3, high 21,353).
    A bar whose close is under half or over double the median of its neighbours is dropped;
    a high/low that far off is pulled back to the bar's open/close. Only used for symbols without
    an exchange feed (crypto from Binance keeps real crash wicks such as March 2020)."""
    if df is None or len(df) < 5:
        return df
    med = df["close"].rolling(9, center=True, min_periods=3).median()
    r = df["close"] / med
    df = df[(r > 0.5) & (r < 2)].copy()
    med = med.loc[df.index]
    body_hi, body_lo = df[["open", "close"]].max(axis=1), df[["open", "close"]].min(axis=1)
    df.loc[df["high"] > med * 2, "high"] = body_hi
    df.loc[df["low"] < med * 0.5, "low"] = body_lo
    df.loc[(df["open"] / med > 2) | (df["open"] / med < 0.5), "open"] = df["close"]
    return df


def load_cached(sym, tf):
    p = csv_path(sym, tf)
    if not os.path.exists(p):
        return None
    df = pd.read_csv(p, index_col="open_time", parse_dates=["open_time"])
    df.index = pd.DatetimeIndex(df.index, tz="UTC") if df.index.tz is None else df.index
    if "binance" not in config.SYMBOLS.get(sym, {}):
        df = clean_glitches(df)
    return df


def load_meta():
    if os.path.exists(META_PATH):
        with open(META_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def fetch_symbol(sym):
    """Yields (tf, df, source, errors) per timeframe; df is None when every source failed."""
    spec = config.SYMBOLS[sym]
    hourly = None
    for tf in config.TIMEFRAMES:
        errors = []
        if "binance" in spec:
            try:
                df, src = binance.fetch(spec["binance"], tf)
                yield tf, df, src, errors
                continue
            except FetchError as e:
                errors.append(f"Binance: {e}")
        try:
            if tf in ("1h", "4h") and hourly is None:
                hourly = yahoo.download_hourly(spec["yahoo"])
            df, src = yahoo.fetch(
                spec["yahoo"], tf,
                hourly=hourly if tf in ("1h", "4h") else None,
                trades_weekends="binance" in spec,  # crypto trades 24/7
            )
            yield tf, df, src, errors
        except FetchError as e:
            errors.append(f"Yahoo: {e}")
            yield tf, None, None, errors


def accumulate(old, new):
    """Keeps cached bars older than the new download, so history grows past the sources' limits
    (Yahoo gives only ~730 days of hourly bars). Overlapping bars come from the new download."""
    if old is None or old.empty:
        return new
    keep = old[old.index < new.index[0]]
    if keep.empty:
        return new
    return pd.concat([keep[new.columns.intersection(keep.columns)], new]).sort_index()


def last_close_time(df, tf, trades_weekends=True):
    # Weekend-closed markets: the weekly bar (Mon 00:00) is final at Saturday 00:00.
    delta = pd.Timedelta(days=5) if tf == "1w" and not trades_weekends else pd.Timedelta(config.TF_DELTA[tf])
    return (df.index[-1] + delta).isoformat()


def run_all(symbols=None):
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    meta = load_meta()
    now = pd.Timestamp.now(tz="UTC").isoformat()
    for sym in symbols or config.SYMBOLS:
        for tf, df, src, errors in fetch_symbol(sym):
            key = f"{sym}_{tf}"
            if df is not None and not df.empty:
                df = accumulate(load_cached(sym, tf), df)
                df.to_csv(csv_path(sym, tf))
                meta[key] = {
                    "source": src,
                    "fetched_at": now,
                    "last_close_time": last_close_time(df, tf, "binance" in config.SYMBOLS[sym]),
                    "bars": len(df),
                    "stale": False,
                    "fallback_errors": errors or None,
                }
            else:
                prev = meta.get(key, {})
                meta[key] = {**prev, "stale": True, "error": " | ".join(errors)[:500], "failed_at": now}
            print_status(key, meta[key])
    with open(META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    try:
        oc = onchain.fetch()
        g = lambda k: (oc.get(k) or {})
        print(f"onchain       {'STALE ' if oc.get('stale') else ''}MVRV Z {g('mvrv_z').get('value')} ({g('mvrv_z').get('date')}) "
              f"/ 장기보유자 평단 {g('lth_realized_price').get('value')} / 단기보유자 평단 {g('sth_realized_price').get('value')} "
              f"({g('lth_realized_price').get('date')})" + (f"  오류: {oc['errors']}" if oc.get("errors") else ""))
    except FetchError as e:
        print(f"onchain       실패: {e}")
    try:
        _, info, msgs = rates.fetch()
        last = {c: f"{i['events'][-1]['lo']:g}~{i['events'][-1]['hi']:g}%" if c == "US" else f"{i['events'][-1]['hi']:g}%"
                for c, i in info.items()}
        print("rates         " + "  ".join(f"{c} {v} ({info[c]['source']}, {info[c]['events'][-1]['decision']:%Y-%m-%d})"
                                         for c, v in last.items()))
        print("              " + "  ".join(f"{k}: {v}" for k, v in msgs.items()))
    except FetchError as e:
        print(f"rates         실패: {e}")
    print("carry         " + "  ".join(f"{k}: {v}" for k, v in carry.fetch().items()))
    return meta


def print_status(key, m):
    if m.get("stale"):
        print(f"{key:<12}  STALE  {m.get('error', '')[:120]}")
        return
    note = "  (대체 출처 사용)" if m.get("fallback_errors") else ""
    print(f"{key:<12}  {m['bars']:>6}봉  마지막 마감 {to_kst(m['last_close_time'])}  {m['source']}{note}")


def to_kst(iso):
    return pd.Timestamp(iso).tz_convert("Asia/Seoul").strftime("%Y-%m-%d %H:%M KST")


def show_tail(sym, tf, n):
    for got_tf, df, src, errors in fetch_symbol(sym):
        if got_tf != tf:
            continue
        if df is None:
            print("실패:", " | ".join(errors))
            sys.exit(1)
        print(f"{config.SYMBOLS[sym]['name']} {tf}  출처: {src}  (마감된 봉만, 시각 = 봉 시작)")
        if errors:
            print("  주 출처 실패 → 대체 출처 사용:", errors[0][:150])
        out = df.tail(n).copy()
        out.insert(0, "KST", out.index.tz_convert("Asia/Seoul").strftime("%m-%d %H:%M"))
        out.index = out.index.strftime("%Y-%m-%d %H:%M UTC")
        with pd.option_context("display.float_format", "{:,.10g}".format, "display.width", 120):
            print(out.to_string())
        print(f"총 {len(df)}봉, 첫 봉 {df.index[0]:%Y-%m-%d}")
        return


def main(argv=None):
    if not sys.stdout.isatty():  # pipes on Windows default to cp949 and garble Korean
        sys.stdout.reconfigure(encoding="utf-8")
    ap =argparse.ArgumentParser(description="MA Desk 데이터 수집")
    ap.add_argument("--symbol", choices=list(config.SYMBOLS))
    ap.add_argument("--tf", choices=config.TIMEFRAMES)
    ap.add_argument("--tail", type=int, default=5)
    ap.add_argument("--onchain", action="store_true", help="온체인 지표만 (강제 갱신)")
    a = ap.parse_args(argv)
    if a.onchain:
        print(json.dumps(onchain.fetch(force=True), ensure_ascii=False, indent=2))
    elif a.symbol and a.tf:
        show_tail(a.symbol, a.tf, a.tail)
    else:
        run_all([a.symbol] if a.symbol else None)


if __name__ == "__main__":
    main()
