import os

import numpy as np
import pandas as pd
import pytest

from engine import board, carry, rates

FONT = os.path.join("site", "fonts", "NanumMiRaeNaMu-subset.woff2")


def mv_frame(prices, mvrvs, start="2012-01-01"):
    idx = pd.date_range(start, periods=len(prices), freq="D", name="date")
    df = pd.DataFrame({"price": prices, "mvrv": mvrvs}, index=idx, dtype="float64")
    df["market_cap"] = df["price"] * 1e7
    df["realized_cap"] = df["market_cap"] / df["mvrv"]
    df["mvrv_z"] = (df["market_cap"] - df["realized_cap"]) / df["market_cap"].expanding(min_periods=30).std()
    return df


def test_realized_price_is_price_over_mvrv_and_floor_is_its_band():
    mv = mv_frame([100.0, 47010.356], [1.2, 0.9161951])
    r = board.realized_card(mv)
    assert r["realized"] == pytest.approx(47010.356 / 0.9161951, abs=0.01)
    assert r["floor"]["lo"] == pytest.approx(r["realized"] * 0.75, abs=0.01)
    assert r["floor"]["hi"] == pytest.approx(r["realized"] * 0.90, abs=0.01)
    assert r["floor"]["self_calc"] is True


def test_half_up_rounding():
    assert board.fx(0.825) == "0.83"
    assert board.fx(2.625) == "2.63"
    assert board.fx(0.9161) == "0.92"


def test_mvrv_run_and_merged_last_episode():
    m = [1.5] * 10 + [0.9] * 5 + [1.1] * 20 + [0.95] * 5 + [1.3] * 100 + [0.9] * 3
    c = board.mvrv_card(mv_frame([100.0] * len(m), m))
    assert c["met"] and c["run_days"] == 3
    # the two earlier dips are 20 days apart -> one episode
    assert c["last_episode"] == ["2012-01-11", "2012-02-09"]


def test_risk_index_is_mean_of_full_record_percentiles():
    rng = np.random.default_rng(1)
    p = np.exp(np.cumsum(rng.normal(0, 0.02, 1200))) * 100
    m = 1 + 0.5 * np.sin(np.arange(1200) / 50)
    mv = mv_frame(p, m, start="2012-06-01")
    rk = board.risk_series(mv)
    assert rk.index[0] >= pd.Timestamp("2013-01-01")
    assert rk["risk"].between(0, 100).all()
    last = rk.iloc[-1]
    assert last["risk"] == pytest.approx((last["z_pct"] + last["mayer_pct"]) / 2)
    # the lowest Mayer multiple in the record has the lowest Mayer percentile
    assert rk["mayer_pct"].idxmin() == rk["mayer"].idxmin()


def test_first_fed_hike_needs_a_year_without_rises():
    idx = pd.date_range("2013-01-01", "2023-12-31", freq="D")
    us = pd.Series(0.125, index=idx)
    us["2015-12-17":] = 0.375
    us["2016-12-15":] = 0.625      # second hike of the same cycle, not a first
    us["2020-03-16":] = 0.125      # cut
    us["2022-03-17":] = 0.375
    us["2022-05-05":] = 0.875
    hikes = board.first_hikes(us, 365)
    assert [f"{d:%Y-%m-%d}" for d in hikes] == ["2015-12-17", "2022-03-17"]


def test_bis_csv_parse():
    text = ("FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\n"
            "D,US,2026-12-07,3.875\nD,JP,2026-12-07,1.25\nD,KR,2026-11-02,3.0\nD,GB,2026-12-07,4.0\n")
    df = rates.parse_bis_csv(text)
    assert list(df.columns) == ["US", "JP", "KR"]
    assert df.loc["2026-12-07", "US"] == 3.875


def test_ma_card_names_dollar_pairs_not_currencies():
    rows = [{"symbol": s, "name": s, "label_4h": l, "label_ko_4h": "", "score_4h": 0, "labels": {}, "price": 1,
             "verdict": "", "stale": False}
            for s, l in [("BTC", "DOWN_TRY"), ("ETH", "DOWN_CONF"), ("GOLD", "SIDE"), ("SILVER", "SIDE"),
                         ("KRW", "SIDE"), ("JPY", "UP_CONF")]]
    c = board.ma_card(rows)
    assert c["title"] == "코인 하락"
    assert c["hand"] == "금, 은, 원/달러 방향 대기 중. 엔/달러 상승"


@pytest.mark.skipif(not os.path.exists(os.path.join("data", "cache", "onchain_hist", "mvrv.csv")), reason="no cache")
def test_handwriting_sentences_use_only_font_glyphs():
    ttlib = pytest.importorskip("fontTools.ttLib")
    try:
        cmap = set(ttlib.TTFont(FONT).getBestCmap())
    except Exception as e:  # woff2 needs brotli
        pytest.skip(f"font not readable: {e}")
    ind = board.build([])
    for t in board.hand_texts(ind):
        missing = sorted({c for c in t if c != " " and ord(c) not in cmap})
        assert not missing, (t, missing)


# ---------------------------------------------------------------------------- policy rates merge

def _bis(last="2026-11-02"):
    idx = pd.date_range("2026-01-01", last, freq="D")
    df = pd.DataFrame({"US": 3.875, "JP": 1.0, "KR": 3.0}, index=idx)
    return df


def test_manual_entry_beats_late_bis_but_not_a_later_change():
    bis = _bis()
    manual = [{"decision": pd.Timestamp("2026-11-26"), "country": "KR", "lo": 3.25, "hi": 3.25}]
    df, info = rates.combine(bis=bis, manual=manual)
    assert info["KR"]["events"][-1]["hi"] == 3.25 and info["KR"]["source"] == "MANUAL"
    assert info["KR"]["events"][-1]["decision"] == pd.Timestamp("2026-11-26")
    # BIS catches up later with a newer cut: the newer change wins over the manual line
    bis2 = _bis("2027-03-01")
    bis2.loc["2026-11-27":, "KR"] = 3.25
    bis2.loc["2027-02-20":, "KR"] = 3.0
    _, info2 = rates.combine(bis=bis2, manual=manual)
    assert info2["KR"]["events"][-1]["hi"] == 3.0
    assert [e["hi"] for e in info2["KR"]["events"]][-2:] == [3.25, 3.0]


def test_us_range_from_bis_midpoint_and_manual_range():
    bis = _bis()
    _, info = rates.combine(bis=bis)
    assert (info["US"]["events"][-1]["lo"], info["US"]["events"][-1]["hi"]) == (3.75, 4.0)
    manual = [{"decision": pd.Timestamp("2026-12-09"), "country": "US", "lo": 4.0, "hi": 4.25}]
    df, info = rates.combine(bis=bis, manual=manual)
    e = info["US"]["events"][-1]
    assert (e["lo"], e["hi"]) == (4.0, 4.25)
    assert e["eff"] == pd.Timestamp("2026-12-10") and e["decision"] == pd.Timestamp("2026-12-09")
    assert df.loc["2026-12-10", "US_U"] == 4.25 and df.loc["2026-12-09", "US_U"] == 4.0


def test_api_covers_its_span_and_decision_day():
    bis = _bis("2026-12-08")
    fidx = pd.date_range("2026-08-01", "2026-12-12", freq="D")
    fred = pd.DataFrame({"US_L": 3.5, "US_U": 3.75}, index=fidx)
    fred.loc["2026-09-17":, ["US_L", "US_U"]] = [3.75, 4.0]
    fred.loc["2026-12-10":, ["US_L", "US_U"]] = [4.0, 4.25]
    # a stale manual line inside the API span is ignored
    manual = [{"decision": pd.Timestamp("2026-10-01"), "country": "US", "lo": 9.0, "hi": 9.25}]
    df, info = rates.combine(bis=bis, fred=fred, manual=manual)
    assert info["US"]["source"] == "FRED"
    assert [f"{e['decision']:%Y-%m-%d}" for e in info["US"]["events"]][-2:] == ["2026-09-16", "2026-12-09"]
    assert df["US_U"].max() == 4.25


def test_fed_decision_day():
    assert rates.fed_decision("2026-09-17") == pd.Timestamp("2026-09-16")
    assert rates.fed_decision("2022-03-17") == pd.Timestamp("2022-03-16")
    assert rates.fed_decision("2015-12-16") == pd.Timestamp("2015-12-16")   # FRED dated it on the decision day


def test_manual_file_parse(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("# note\ndate,country,rate\n2026-12-09,US,4.00~4.25\n2026-11-26,kr,3.25\n", encoding="utf-8")
    m = rates.load_manual(str(p))
    assert m[0]["lo"] == 4.0 and m[0]["hi"] == 4.25 and m[1]["country"] == "KR" and m[1]["lo"] == 3.25


def test_fred_csv_parse():
    text = "observation_date,DFEDTARU,DFEDTARL\n2026-12-09,4.00,3.75\n2026-12-10,4.25,4.00\n2026-12-11,.,.\n"
    d = rates.parse_fred_csv(text)
    assert list(d.columns) == ["US_L", "US_U"] and len(d) == 2 and d.iloc[-1]["US_U"] == 4.25


def test_holder_distance_words():
    assert board.where(0.31) == "바로 위 +0.3%"
    assert board.where(-12.44) == "아래 -12.4%"
    assert board.signed(-0.04) == "+0.0%"


# ---------------------------------------------------------------------------- 금리 차 · 엔/달러

def test_mof_era_dates_and_two_year_column():
    text = ("国債金利情報,,,\n基準日,1年,2年,3年\n"
            "S49.9.24,10.327,9.362,8.83\nH31.4.26,-0.15,-0.16,-0.17\nR1.5.7,-0.15,-,-0.17\nR8.12.1,1.678,1.81,1.871\n")
    s = carry.parse_mof_csv(text.encode("shift_jis"))
    assert s.index[0] == pd.Timestamp("1974-09-24") and s.iloc[0] == 9.362
    assert s.loc["2019-04-26"] == -0.16
    assert pd.Timestamp("2019-05-07") not in s.index          # '-' = no quote
    assert s.loc["2026-12-01"] == 1.81
    assert carry.era_date("R8.12.1") == pd.Timestamp("2026-12-01")


def test_spread_drop_episodes_merge_and_after_changes():
    idx = pd.date_range("2024-01-01", "2024-12-31", freq="D")
    spread = pd.Series(4.0, index=idx)
    spread["2024-07-20":] = 3.70           # 0.30 below the 60-day high from Jul 20
    spread["2024-09-30":] = 3.70           # stays: high catches up after 60 days, run ends
    jpy = pd.Series(160.0, index=idx)
    jpy["2024-08-05":] = 145.0             # yen stronger after the drop
    runs = carry.drop_runs(spread)
    assert runs[0][0] == pd.Timestamp("2024-07-20") and len(runs) == 1
    ev = carry.after_changes(jpy, [runs[0][0]])
    assert ev[0][30] == round((145 / 160 - 1) * 100, 2) and ev[0][90] < 0


def test_carry_correlation_on_daily_changes():
    idx = pd.bdate_range("2026-08-01", "2026-12-10")
    rng = np.random.default_rng(1)
    s = pd.Series(np.cumsum(rng.normal(0, 0.03, len(idx))) + 3, index=idx)
    j = pd.Series(150 * (1 + s.diff().fillna(0) * 0.5).cumprod(), index=idx)
    rho, n = carry.corr_recent(s, j)
    assert rho > 0.95 and n >= 20


def test_carry_mood_sentences():
    assert carry.mood(-0.30, -3.2)[1] is True
    assert carry.mood(-0.30, 2.0)[1] is False
    assert carry.mood(0.02, 0.5)[1] is None
    for ds, dj in [(-0.3, -3), (0.3, 3), (-0.3, 3), (0.3, -3), (0, 0)]:
        assert not set(carry.mood(ds, dj)[0]) & board.NO_HAND
