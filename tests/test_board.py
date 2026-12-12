import os

import numpy as np
import pandas as pd
import pytest

from engine import board, rates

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
