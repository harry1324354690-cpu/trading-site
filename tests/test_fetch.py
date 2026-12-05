import pandas as pd
import pytest

from engine import binance, yahoo
from engine.common import FetchError, closed_only
from engine.resample import to_4h


def hourly(start, closes):
    idx = pd.date_range(start, periods=len(closes), freq="1h", tz="UTC", name="open_time")
    c = pd.Series(closes, index=idx, dtype="float64")
    return pd.DataFrame({"open": c - 1, "high": c + 2, "low": c - 3, "close": c, "volume": 1.0})


# ---------- 4h synthesis ----------

def test_4h_matches_its_four_hours():
    h = hourly("2026-12-01 00:00", [10, 11, 12, 13, 20, 21, 22, 23])
    out = to_4h(h)
    assert list(out.index.strftime("%H:%M")) == ["00:00", "04:00"]
    first = out.iloc[0]
    assert first["open"] == h.iloc[0]["open"]
    assert first["high"] == h.iloc[:4]["high"].max()
    assert first["low"] == h.iloc[:4]["low"].min()
    assert first["close"] == h.iloc[3]["close"]
    assert first["volume"] == 4


def test_4h_boundaries_are_utc_multiples_of_4():
    h = hourly("2026-12-01 02:00", [1, 2, 3, 4, 5])  # 02,03 | 04,05,06
    out = to_4h(h)
    assert list(out.index.hour) == [0, 4]
    assert out.iloc[0]["open"] == 0 and out.iloc[0]["close"] == 2


def test_4h_skips_weekend_gap_instead_of_filling():
    fri = hourly("2026-12-04 20:00", [1, 2, 3, 4])
    sun = hourly("2026-12-06 22:00", [5, 6])
    out = to_4h(pd.concat([fri, sun]))
    assert len(out) == 2  # no empty Saturday buckets


def test_closed_only_drops_in_progress_bar():
    h = to_4h(hourly("2026-12-01 00:00", list(range(6))))  # 00:00 bar closed, 04:00 bar open
    now = pd.Timestamp("2026-12-01 06:30", tz="UTC")
    assert list(closed_only(h, "4h", now).index.hour) == [0]


# ---------- Binance parsing ----------

def test_binance_parse_strings_to_floats():
    rows = [[1796457600000, "44838.6", "45427.81", "42021.81", "43469.83", "28315.6", 0]]
    df = binance.parse_klines(rows)
    assert df.index[0] == pd.Timestamp(1796457600000, unit="ms", tz="UTC")
    assert df.iloc[0]["close"] == 43469.83


# ---------- Yahoo parsing ----------

def yahoo_payload(ts, closes, granularity, tz="UTC"):
    return {"chart": {"error": None, "result": [{
        "meta": {"dataGranularity": granularity, "exchangeTimezoneName": tz},
        "timestamp": ts,
        "indicators": {"quote": [{"open": closes, "high": closes, "low": closes,
                                   "close": closes, "volume": [None] * len(ts)}]},
    }]}}


def test_yahoo_drops_nulls_live_row_and_float_noise():
    t0 = int(pd.Timestamp("2026-12-04 20:00", tz="UTC").timestamp())
    ts = [t0, t0 + 3600, t0 + 7198]  # last one is a live quote at 21:59:58
    df = yahoo.parse_chart(yahoo_payload(ts, [3783.300048828125, None, 3790.0], "1h"), "1h")
    assert list(df["close"]) == [3783.3]


def test_yahoo_weekly_live_row_is_deduplicated():
    ny = "America/New_York"
    mon = int(pd.Timestamp("2026-11-30 05:00", tz="UTC").timestamp())  # Monday 00:00 ET
    live = int(pd.Timestamp("2026-12-04 21:59:58", tz="UTC").timestamp())
    df = yahoo.parse_chart(yahoo_payload([mon, live], [45.68, 46.12], "1wk", ny), "1w")
    assert len(df) == 1 and df.iloc[0]["close"] == 45.68


def test_yahoo_rejects_downgraded_granularity():
    with pytest.raises(FetchError):
        yahoo.parse_chart(yahoo_payload([0], [1.0], "1mo"), "1w")


def test_weekly_bar_final_on_saturday_for_weekend_closed_markets():
    idx = pd.DatetimeIndex([pd.Timestamp("2026-11-30 05:00", tz="UTC")], name="open_time")  # Mon 00:00 ET
    w = pd.DataFrame({"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [0.0]}, index=idx)
    sat = pd.Timestamp("2026-12-05 06:00", tz="UTC")
    assert len(closed_only(w, "1w", sat, trades_weekends=False)) == 1
    assert len(closed_only(w, "1w", sat, trades_weekends=True)) == 0  # crypto week still open


def test_yahoo_repairs_high_low_but_keeps_close():
    t0 = int(pd.Timestamp("2026-11-02 00:00", tz="UTC").timestamp())
    p = yahoo_payload([t0], [0], "1d")
    p["chart"]["result"][0]["indicators"]["quote"][0].update(
        open=[1334.23], high=[1346.58], low=[1334.23], close=[1325.52])
    df = yahoo.parse_chart(p, "1d")
    r = df.iloc[0]
    assert (r["close"], r["high"], r["low"]) == (1325.52, 1346.58, 1325.52)
    assert df.attrs["repaired"] == 1


def test_clean_glitches_drops_bad_close_and_clips_wicks():
    import pandas as pd
    from engine.fetch import clean_glitches
    c = [1100, 1105, 1102, 0.11, 1108, 1110, 1107, 1112, 1109.0]
    df = pd.DataFrame({"open": c, "high": [x + 5 for x in c], "low": [x - 5 for x in c], "close": c},
                      index=pd.date_range("2017-01-01", periods=9, freq="7D"))
    df.iloc[6, df.columns.get_loc("high")] = 21353.0
    out = clean_glitches(df)
    assert len(out) == 8 and out["close"].min() > 1000
    assert out["high"].max() < 1200
