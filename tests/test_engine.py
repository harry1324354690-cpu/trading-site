"""Rule tests on hand-made series (RULES.md §4). MAs/ATR are set directly so each rule is isolated."""
import numpy as np
import pandas as pd

from engine import config as C
from engine import divergence, grade, regime, zones
from engine.indicators import rsi

UP, DOWN, NONE = "up", "down", "none"


def frame(pattern, gap=1.0, slope=1.0, atr=1.0):
    """pattern: list of 'up'/'down'/'none'/'cross_down'/'cross_up' per bar.
    up   -> ma7 > ma21 > ma60 with |ma7-ma60| = 2*gap*atr, ma60 rising by `slope` per bar
    none -> ma7 > ma60 but ma21 above ma7 (no alignment, no cross)
    cross_down -> ma7 below ma60 (not aligned)."""
    n = len(pattern)
    idx = pd.date_range("2026-01-01", periods=n, freq="4h", tz="UTC")
    ma60 = 100 + np.arange(n) * slope * 0.1
    rows = []
    for i, p in enumerate(pattern):
        b = ma60[i]
        d = gap * atr
        if p == UP:
            m7, m21 = b + 2 * d, b + d
        elif p == DOWN:
            m7, m21 = b - 2 * d, b - d
        elif p == "cross_down":
            m7, m21 = b - 0.1, b + 0.5
        elif p == "cross_up":
            m7, m21 = b + 0.1, b - 0.5
        else:  # none, still on the bullish side of ma60
            m7, m21 = b + 0.1, b + 0.5
        rows.append((m7, m21, b))
    a = np.array(rows)
    df = pd.DataFrame({"ma7": a[:, 0], "ma21": a[:, 1], "ma60": a[:, 2]}, index=idx)
    for n_ in (120, 224, 365):
        df[f"ma{n_}"] = np.nan
    df["atr"] = atr
    df["close"] = df["ma7"]
    return df


def labels(df):
    return list(regime.analyze(df)["label"])


def test_confirms_on_sixth_aligned_bar_not_fifth():
    lab = labels(frame([NONE] * 10 + [UP] * 8))
    assert lab[10:15] == ["UP_TRY"] * 5
    assert lab[15] == "UP_CONF"


def test_no_confirm_when_gap_below_06_atr():
    lab = labels(frame([NONE] * 10 + [UP] * 10, gap=0.25))  # |ma7-ma60| = 0.5 ATR
    assert "UP_CONF" not in lab


def test_no_confirm_when_ma60_slopes_the_other_way():
    lab = labels(frame([NONE] * 10 + [UP] * 10, slope=-1.0))
    assert "UP_CONF" not in lab


def test_no_confirm_with_four_entries_in_30_bars():
    whip = ([UP] * 2 + [NONE] * 2) * 3 + [UP] * 10  # 4 entries into up-alignment within 30 bars
    lab = labels(frame([NONE] * 10 + whip))
    assert "UP_CONF" not in lab


def test_release_needs_three_broken_bars_not_two():
    lab = labels(frame([NONE] * 10 + [UP] * 8 + [NONE] * 2 + [UP] * 3))
    assert lab[18:20] == ["UP_CONF", "UP_CONF"]  # 2 broken bars: still confirmed
    lab = labels(frame([NONE] * 10 + [UP] * 8 + [NONE] * 3 + [UP] * 3))
    assert lab[20] == "SIDE"  # 3rd broken bar releases


def test_release_immediately_when_ma7_crosses_ma60():
    lab = labels(frame([NONE] * 10 + [UP] * 8 + ["cross_down"]))
    assert lab[-1] == "SIDE"


def test_score_extremes_and_sign():
    r = regime.analyze(frame([NONE] * 10 + [UP] * 10))
    assert 0 < r["score"].iloc[-1] <= 100
    r = regime.analyze(frame([NONE] * 10 + [DOWN] * 10, slope=-1.0))
    assert -100 <= r["score"].iloc[-1] < 0


def test_setup_needs_spread_then_long_sideways_then_confirmation():
    pat = [NONE] * 80 + [UP] * 30
    df = frame(pat)
    df["ma365"] = df["ma60"] / 1.15  # 15% spread everywhere
    r = regime.analyze(df)
    first_conf = r.index.get_loc(r.index[r["label"] == "UP_CONF"][0])
    assert r["setup"].iloc[first_conf]
    assert r["setup"].iloc[first_conf + C.SETUP_MAX_BARS_AFTER]
    assert not r["setup"].iloc[first_conf + C.SETUP_MAX_BARS_AFTER + 1]
    df["ma365"] = df["ma60"] / 1.05  # only 5% spread -> no setup
    assert not regime.analyze(df)["setup"].any()


def test_setup_needs_60_sideways_bars():
    df = frame([NONE] * 40 + [UP] * 20)
    df["ma365"] = df["ma60"] / 1.2
    assert not regime.analyze(df)["setup"].any()


# ---------- divergence ----------

def div_frame(lows, rsis):
    idx = pd.date_range("2026-01-01", periods=len(lows), freq="4h", tz="UTC")
    lows = np.array(lows, dtype=float)
    return pd.DataFrame({"low": lows, "high": lows + 1, "rsi": rsis}, index=idx)


def v_shape(n_bars, bottoms):
    """Price path with lows at given {index: price}; elsewhere 100."""
    p = np.full(n_bars, 100.0)
    for i, v in bottoms.items():
        p[i] = v
    return p


def test_bullish_divergence_found_and_confirmed_five_bars_later():
    lows = v_shape(40, {10: 90, 25: 85})
    r = np.full(40, 50.0)
    r[10], r[25] = 22, 30  # RSI higher low, starts oversold (<= 25)
    r[26:] = 40            # stays below 50 after confirmation
    d = divergence.find(div_frame(lows, r))
    assert len(d) == 1 and d[0]["type"] == "bull"
    assert d[0]["start_i"] == 10 and d[0]["end_i"] == 25 and d[0]["confirmed_i"] == 30
    assert d[0]["status"] == "active" and d[0]["age"] == 9


def test_divergence_done_at_rsi_50_and_expires():
    lows = v_shape(80, {10: 90, 25: 85})
    r = np.full(80, 40.0)
    r[10], r[25] = 22, 30
    r[34] = 51  # back to 50 four bars after confirmation (bar 30)
    d = divergence.find(div_frame(lows, r))[0]
    assert d["status"] == "done" and d["end_life_i"] == 34
    r[34] = 40  # never reaches 50: expires after DIV_MAX_AGE['4h'] bars
    d = divergence.find(div_frame(lows, r), "4h")[0]
    assert d["status"] == "expired" and d["end_life_i"] == 30 + C.DIV_MAX_AGE["4h"]


def test_bullish_divergence_rejected_when_not_oversold():
    lows = v_shape(40, {10: 90, 25: 85})
    r = np.full(40, 50.0)
    r[10], r[25] = 28, 36
    assert divergence.find(div_frame(lows, r)) == []


def test_divergence_gap_limits():
    lows = v_shape(40, {10: 90, 16: 85})  # 6 bars apart < 8
    r = np.full(40, 50.0)
    r[10], r[16] = 22, 30
    assert divergence.find(div_frame(lows, r)) == []


def test_bearish_divergence():
    highs = np.full(40, 100.0)
    highs[10], highs[25] = 110, 115
    r = np.full(40, 50.0)
    r[10], r[25] = 78, 70
    idx = pd.date_range("2026-01-01", periods=40, freq="4h", tz="UTC")
    df = pd.DataFrame({"low": highs - 1, "high": highs, "rsi": r}, index=idx)
    d = [x for x in divergence.find(df) if x["type"] == "bear"]
    assert len(d) == 1 and d[0]["price2"] == 115


def test_rsi_known_values():
    up = pd.Series(np.arange(1, 40, dtype=float))
    assert rsi(up).iloc[-1] == 100
    flat_alt = pd.Series([1.0, 2.0] * 30)
    assert abs(rsi(flat_alt).iloc[-1] - 50) < 5


# ---------- zones ----------

def test_cluster_groups_close_levels_and_sums_points():
    lv = [{"price": 100, "label": "a", "points": 2}, {"price": 99.5, "label": "b", "points": 1.5},
          {"price": 95, "label": "c", "points": 1}]
    z = zones.cluster(lv, width=1.0, descending=True)
    assert [(x["lo"], x["hi"], x["score"]) for x in z] == [(99.5, 100, 3.5), (95, 95, 1)]


def test_buy_and_sell_plans_through_build():
    # Price 100, 4H ATR 2 -> zone width max(0.8, 1.4) = 1.4. Flat candles: no swing pivots.
    idx = pd.date_range("2026-01-01", periods=30, freq="4h", tz="UTC")
    f4 = pd.DataFrame({"low": 99.0, "high": 101.0}, index=idx)
    for n, v in {7: 96, 21: 95.5, 60: 110, 120: 110.5, 224: np.nan, 365: np.nan}.items():
        f4[f"ma{n}"] = v
    z = zones.build(100.0, 2.0, {"4h": f4}, {}, {})
    buy, sell = z["buy"], z["sell"]
    assert (buy["zone"]["lo"], buy["zone"]["hi"], buy["zone"]["score"]) == (95.5, 96, 2.0)
    assert buy["entry"] == 95.75 and buy["stop"] == 93.5 and buy["target"] == 110
    assert buy["rr"] == round(14.25 / 2.25, 2) and buy["rr_label"] == "좋음"
    assert sell["entry"] == 110.25 and sell["stop"] == 112.5 and sell["target"] == 96
    assert sell["rr"] == round(14.25 / 2.25, 2)
    assert zones.rr_label(1.5) == "보통" and zones.rr_label(0.8) == "불리"


def test_holder_cost_and_range_limit():
    idx = pd.date_range("2026-01-01", periods=30, freq="4h", tz="UTC")
    f4 = pd.DataFrame({"low": 99.0, "high": 101.0}, index=idx)
    for n in C.MAS:
        f4[f"ma{n}"] = np.nan
    f4["ma7"] = 70.0  # more than 20% below -> ignored
    z = zones.build(100.0, 2.0, {"4h": f4}, {}, {"단기보유자 평단": 92.0})
    assert z["buy"]["zone"]["items"][0]["label"] == "단기보유자 평단"
    assert z["buy"]["zone"]["score"] == C.ZONE_POINTS["holder"]
    assert z["buy"]["target"] is None and z["buy"]["rr_label"] == "계산 불가"


# ---------- grades ----------

def _div(kind, r1, r2):
    return {"type": kind, "rsi1": r1, "rsi2": r2, "status": "active", "age": 3, "max_age": 30}


def test_divergence_grades():
    assert grade.divergence(_div("bull", 22.1, 28.6), "1d")[0] == "유력"   # clear + daily
    assert grade.divergence(_div("bull", 22.1, 28.6), "4h")[0] == "충분"   # clear only
    assert grade.divergence(_div("bull", 21.2, 22.6), "4h")[0] == "적절"   # neither
    assert grade.divergence(_div("bull", 21.2, 22.6), "1d")[0] == "충분"   # daily adds a point
    g, reason = grade.divergence(_div("bear", 78, 70), "1w")
    assert g == "유력" and "과매수" in reason and "진행 중" in reason


def test_zone_grades():
    z = {"score": 6.0, "mid": 95.0, "items": [{"label": "a"}]}
    assert grade.zone(z, 100)[0] == "유력"
    assert grade.zone({**z, "score": 3.5}, 100)[0] == "충분"
    g, reason, dist = grade.zone({**z, "score": 2.0}, 100)
    assert g == "적절" and dist == -5.0 and "-5.0%" in reason


def _tf(state, align, label="x"):
    return {"state": state, "align": align, "label_ko": label}


def test_timeframe_agreement_grades():
    assert grade.timeframes({"4h": _tf(-1, -1), "1d": _tf(-1, -1)})[1] == "유력"
    assert grade.timeframes({"4h": _tf(1, 1), "1d": _tf(0, 1)})[1] == "충분"
    assert grade.timeframes({"4h": _tf(1, 1), "1d": _tf(0, 0)})[1] == "적절"
    d, g, reason = grade.timeframes({"4h": _tf(1, 1), "1d": _tf(-1, -1)})
    assert g is None and "반대" in reason
    assert grade.timeframes({"4h": _tf(0, 0), "1d": _tf(1, 1)})[1] is None


# ---------- on-chain ----------

def test_mvrv_z_from_coinmetrics_rows():
    from engine.onchain import mvrv_from_coinmetrics
    rows = [{"time": f"2020-01-{i + 1:02d}T00:00:00Z", "PriceUSD": "100", "CapMVRVCur": "2",
             "CapMrktCurUSD": str(1000 + 10 * i)} for i in range(31)]
    df = mvrv_from_coinmetrics(rows)
    last = df.iloc[-1]
    assert last["realized_cap"] == last["market_cap"] / 2
    expected = (last["market_cap"] - last["realized_cap"]) / df["market_cap"].std()
    assert abs(last["mvrv_z"] - expected) < 1e-9
    assert np.isnan(df["mvrv_z"].iloc[0])  # needs 30 days of history first


def test_divergence_record_long_short_return_and_rsi_targets():
    import pandas as pd
    from engine import divergence as DV
    idx = pd.date_range("2025-01-01", periods=10, freq="4h")
    df = pd.DataFrame({"close": [100, 100, 102, 104, 103, 101, 100, 99, 98, 97.0],
                       "rsi": [20, 22, 40, 55, 70, 76, 60, 50, 45, 40.0]}, index=idx)
    bull = {"type": "bull", "status": "done", "confirmed_i": 1, "end_life_i": 3}
    bear = {"type": "bear", "status": "expired", "confirmed_i": 5, "end_life_i": 9}
    rows = DV.history_stats([bull, bear], df, "4h")
    assert rows[0]["opp"] is True and abs(rows[0]["ret"] - 4.0) < 1e-9        # long 100 -> 104
    assert rows[1]["opp"] is False and abs(rows[1]["ret"] - (1 - 97 / 101) * 100) < 1e-9  # short 101 -> 97
    s = DV.record_summary(rows)
    assert s["n"] == 2 and s["done_pct"] == 50.0 and s["win_pct"] == 100.0
