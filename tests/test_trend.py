import numpy as np
import pandas as pd

from engine import matrend as MT
from engine import sideways as S
from engine.fetch import accumulate
from engine import trend as T


def frame(close, high=None, low=None, states=None, side=None, ma=None):
    n = len(close)
    idx = pd.date_range("2025-01-01", periods=n, freq="4h")
    close = np.asarray(close, float)
    f = pd.DataFrame({"open": close, "high": close + 0.5 if high is None else high,
                      "low": close - 0.5 if low is None else low, "close": close,
                      "ma21": close, "ma60": close - 3, "atr": np.full(n, 1.0)}, index=idx)
    f["open"] = f["close"].shift(1).fillna(close[0])
    st = np.asarray(states)
    k, sl = 0, []
    for s_ in st:
        k = 0 if s_ else k + 1
        sl.append(k)
    reg = pd.DataFrame({"state": st, "sideways_len": sl, "gap_atr": np.ones(n)}, index=idx)
    lv = pd.DataFrame(index=idx)
    for name, vals in (ma or {}).items():
        lv[name] = vals
    lv["d_state"] = 0
    return f, reg, lv


P = T.Params(min_sideways=10, entry="confirm", stop="atr", stop_atr=2.0, levels="4h1d1w",
             min_dist_atr=1.0, min_rr=0.5, no_target="r3")


def test_target_skips_squeezed_average_and_follows_it():
    # sideways 10 bars around 100, confirmed up at bar 10 (close 101); 4H MA60 at 101.5 is squeezed
    # (closer than 1 ATR) so the 4H MA120 at 106 -> falling to 104 becomes the target
    n = 20
    close = [100] * 10 + [101, 102, 103, 103.5, 104.6, 105, 105, 105, 105, 105]
    ma = {"4h_ma60": np.full(n, 101.5), "4h_ma120": np.r_[np.full(12, 106.0), np.full(n - 12, 104.0)]}
    f, reg, lv = frame(close, states=[0] * 10 + [1] * 10, ma=ma)
    A = T._Arrays(f, reg, lv)
    r = T.run_episode(A, T.episodes(reg)[0], P)
    assert r["target_cols"] == ["4h_ma120"]
    assert r["target0"] == 106.0
    assert r["stage"] == "closed" and r["result"] == "win"
    assert r["exit"] == 104.0  # followed the average down, hit at bar 14 (high 105.1)


def test_no_average_ahead_uses_3r_and_short_sideways_skips():
    close = [100] * 10 + [101] + [101] * 3
    f, reg, lv = frame(close, states=[0] * 10 + [1] * 4, ma={"4h_ma60": np.full(14, 90.0)})
    A = T._Arrays(f, reg, lv)
    r = T.run_episode(A, T.episodes(reg)[0], P)
    assert r["stage"] == "open" and r["target_cols"] == [] and abs(r["target"] - (101 + 3 * r["risk"])) < 1e-9
    import dataclasses
    r2 = T.run_episode(A, T.episodes(reg)[0], dataclasses.replace(P, min_sideways=20))
    assert r2["stage"] == "skip"


def test_cluster_uses_near_edge():
    close = [100] * 10 + [101] * 4
    ma = {"1d_ma120": np.full(14, 110.0), "1w_ma224": np.full(14, 109.0), "4h_ma365": np.full(14, 120.0)}
    f, reg, lv = frame(close, states=[0] * 10 + [1] * 4, ma=ma)
    A = T._Arrays(f, reg, lv)
    members, v = T.pick_target(A, 10, 1, 101.0, P)
    assert v == 109.0 and sorted(A.cols[m] for m in members) == ["1d_ma120", "1w_ma224"]


def test_htf_values_use_closed_bars_only():
    f4 = pd.DataFrame(index=pd.date_range("2025-01-06", periods=6 * 6, freq="4h"))  # 6 days: week of 01-06 still open
    fw = pd.DataFrame({"x": [1.0, 2.0]}, index=pd.to_datetime(["2024-12-30", "2025-01-06"]))
    v = T.htf_values(f4, fw, "7D", ["x"])
    assert v["x"].iloc[0] == 1.0 and v["x"].iloc[-1] == 1.0  # week of 01-06 not closed yet


def test_sideways_runs_and_summary():
    n = 60
    close = np.r_[np.full(20, 100.0), np.linspace(100, 110, 10), np.full(20, 110.0), np.linspace(110, 100, 10)]
    st = [1] * 2 + [0] * 18 + [1] * 10 + [0] * 20 + [-1] * 10
    f, reg, lv = frame(close, states=st)
    f["ma224"], f["rsi"] = 100.0, 50.0
    reg["align"], reg["slope_atr"] = 0, 0.0
    done, cur = S.runs(f, reg, lv)
    assert [(r["start"], r["length"], r["out"]) for r in done] == [(2, 18, 1), (30, 20, -1)]
    assert cur is None
    out = S.summarize(done, done, None)
    assert out["active"] is False and sum(r["n"] for r in out["by_length"]["all"]) == 2


def test_episodes():
    idx = pd.date_range("2025-01-01", periods=14, freq="4h")
    st = [0] * 5 + [1] * 4 + [0] * 3 + [-1] * 2
    side, k = [], 0
    for x in st:
        k = 0 if x else k + 1
        side.append(k)
    reg = pd.DataFrame({"state": st, "sideways_len": side}, index=idx)
    assert [(e["start"], e["end"], e["dir"], e["sideways"]) for e in T.episodes(reg)] == [(5, 9, 1, 5), (12, 14, -1, 3)]


def _ma_frame(m7, m21, m60, atr=1.0):
    n = len(m7)
    return pd.DataFrame({"ma7": m7, "ma21": m21, "ma60": m60, "ma120": np.full(n, 50.0), "atr": np.full(n, atr),
                         "high": np.array(m7) + 1, "low": np.array(m7) - 1, "close": m7},
                        index=pd.date_range("2025-01-01", periods=n, freq="4h"))


def test_matrend_candidates_and_hold():
    p = MT.MAParams(gap=1.25, squeeze=1.0, hold=3)
    # 4 squeezed bars, 2 bars wide up (too short), 4 bars wide up, 3 bars no candidate, 3 bars wide down
    m7 = [100.0] * 4 + [102] * 2 + [102] * 4 + [100.5] * 3 + [97] * 3
    m21 = [100.2] * 4 + [101] * 2 + [101] * 4 + [101.5] * 3 + [99] * 3
    m60 = [100.4] * 4 + [100] * 2 + [100] * 4 + [100.0] * 3 + [100] * 3
    cand, *_ = MT.raw_candidates(_ma_frame(m7, m21, m60), p)
    assert list(cand[:4]) == [0] * 4 and cand[4] == 1 and list(cand[10:13]) == [9] * 3 and cand[13] == -1
    st = MT.classify(_ma_frame(m7, m21, m60), p)
    # up starts on the 3rd consecutive up bar (index 6), stays through the no-candidate bars,
    # down starts on the 3rd down bar (index 15)
    assert list(st[:6]) == [0] * 6 and st[6] == 1 and list(st[6:15]) == [1] * 9 and st[15] == -1


def test_matrend_squeeze_in_atr_units():
    p = MT.MAParams(gap=1.25, squeeze=1.0, hold=1)
    f = _ma_frame([101.5] * 3, [100.5] * 3, [100.0] * 3, atr=2.0)  # spread 1.5 = 0.75 ATR
    assert list(MT.classify(f, p)) == [0, 0, 0]


def test_matrend_band_over_window_and_strength(monkeypatch):
    monkeypatch.setattr(MT, "STRENGTH_BARS", 1)
    monkeypatch.setattr(MT, "STRENGTH_HOLD", 1)
    monkeypatch.setattr(MT, "STRENGTH_SLOPE", 1)
    p = MT.MAParams(gap=1.25, squeeze=2.0, hold=1, window=3)
    # MAs inside a 1.5-wide band for 3 bars -> sideways; then MA7 jumps: band over the window grows
    m7 = [100.0, 101.5, 100.5, 104, 105, 106]
    f = _ma_frame(m7, [100.5] * 6, [100.0] * 6)
    st = MT.classify(f, p)
    assert st[2] == 0 and list(st[3:]) == [1, 1, 1]
    lv = MT.strength(f, st, p)
    assert lv[2] == 0 and lv[5] == 2  # gap widening -> strong


def test_strength_weak_when_ma7_turns_against_downtrend(monkeypatch):
    monkeypatch.setattr(MT, "STRENGTH_BARS", 6)
    monkeypatch.setattr(MT, "STRENGTH_HOLD", 1)
    monkeypatch.setattr(MT, "STRENGTH_SLOPE", 1)
    p = MT.MAParams(gap=1.25, squeeze=0.1, hold=1)
    # downtrend widening, then MA7 bounces sharply but the gap is still wider than 6 bars ago
    m7 = [99.0, 98, 97, 96, 95, 94, 93, 92, 91, 93, 95]
    f = _ma_frame(m7, [99.5] * 11, [100.0] * 11)
    st = MT.classify(f, p)
    assert list(st[8:]) == [-1, -1, -1]
    lv = MT.strength(f, st, p)
    assert lv[8] == 2 and lv[9] == 1 and lv[10] == 1


def test_supertrend_flips_on_close_through_band():
    n = 40
    close = np.r_[np.linspace(100, 130, 20), np.linspace(128, 90, 20)]
    f = pd.DataFrame({"high": close + 1, "low": close - 1, "close": close},
                     index=pd.date_range("2025-01-01", periods=n, freq="4h"))
    d = MT.supertrend(f, n=5, mult=2.0)
    assert list(d[:5]) == [0] * 5 and d[15] == 1 and d[-1] == -1
    flip = int(np.argmax(d[20:] == -1)) + 20
    assert 20 < flip < 30  # turns down a few bars after the top, not at the end


def test_st_method_sideways_when_bunched():
    close = np.r_[np.linspace(100, 130, 20)]
    f = _ma_frame(list(close), list(close - 0.1), list(close - 0.2))  # MAs bunched within 0.2
    p = MT.MAParams(method="st", st_len=5, squeeze=1.0, hold=1)
    assert (MT.classify(f, p) == 0).all()
    f2 = _ma_frame(list(close), list(close - 3), list(close - 6))     # spread out, price rising
    assert MT.classify(f2, p)[-1] == 1


def test_matrend_text():
    assert MT.describe([(0, 0, 28), (-1, 28, 38)]) == "28봉 횡보 → 10봉째 하락 추세"
    assert MT.segments(np.array([0, 0, 1, 1, 1])) == [(0, 0, 2), (1, 2, 5)]


def test_accumulate_keeps_older_bars():
    old = pd.DataFrame({"close": [1.0, 2.0, 3.0]}, index=pd.date_range("2025-01-01", periods=3, freq="4h"))
    new = pd.DataFrame({"close": [30.0, 4.0]}, index=pd.date_range("2025-01-01 08:00", periods=2, freq="4h"))
    out = accumulate(old, new)
    assert out["close"].tolist() == [1.0, 2.0, 30.0, 4.0]
