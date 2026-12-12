"""Step 2 entry point: run the rule engine on cached candles and write site/data/*.json.

    python -m engine.build                    # all symbols
    python -m engine.build --symbol BTC --explain
"""
import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

from . import config as C
from . import board, direction, divergence, grade, levels, narrative, onchain, regime, sideways, stats, matrend, trend, trend_view, zones
from .fetch import load_cached, load_meta
from .indicators import add_indicators
from .regime import LABEL_KO

TF_KO = direction.TF_KO


def _f(v, nd=None):
    """JSON-safe float (NaN -> None)."""
    if v is None:
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    return round(v, nd) if nd is not None else v


def _t(ts):
    return pd.Timestamp(ts).isoformat()


def analyze_symbol(sym):
    meta = load_meta()
    frames, regimes, divs, sources = {}, {}, {}, {}
    for tf in C.TIMEFRAMES:
        raw = load_cached(sym, tf)
        m = meta.get(f"{sym}_{tf}", {})
        sources[tf] = {k: m.get(k) for k in ("source", "fetched_at", "last_close_time", "stale", "error")}
        if raw is None or len(raw) < 30:
            continue
        f = add_indicators(raw)
        frames[tf] = f
        regimes[tf] = regime.analyze(f)
        divs[tf] = divergence.find(f, tf)
    if "4h" not in frames:
        raise RuntimeError(f"{sym}: 4시간봉 데이터 없음 — 먼저 python -m engine.fetch")

    f4, r4 = frames["4h"], regimes["4h"]
    latest = frames.get("1h", f4)
    price = float(latest["close"].iloc[-1])
    price_time = latest.index[-1] + pd.Timedelta(C.TF_DELTA["1h" if "1h" in frames else "4h"])
    atr4h = float(f4["atr"].iloc[-1])

    oc = None
    if sym == "BTC":
        oc = onchain.load_cached()
    holders = {}
    if oc:
        holders = {"단기보유자 평단": oc.get("sth_realized_price", {}).get("value"),
                   "장기보유자 평단": oc.get("lth_realized_price", {}).get("value")}

    tfs = {tf: timeframe_summary(frames[tf], regimes[tf], divs[tf], tf) for tf in frames}
    # 판단 근거 2 (MA-spread trend stretches) per timeframe; daily/weekly feed the sideways signals
    sreg = {tf: matrend.reg_frame(frames[tf], regimes[tf]) for tf in frames}
    lv = trend.level_table(f4, frames.get("1d"), frames.get("1w"), sreg.get("1d"), sreg.get("1w"))
    lv["s_state"] = sreg["4h"]["state"].to_numpy()
    side_done, side_cur = sideways.runs(f4, sreg["4h"], lv)
    zs = zones.build(price, atr4h, frames, divs, holders)
    for z in zs["supports"] + zs["resistances"]:  # buy/sell zones are the same objects
        z["grade"], z["grade_reason"], z["dist_pct"] = grade.zone(z, price)
    res = {
        "symbol": sym,
        "name": C.SYMBOLS[sym]["name"],
        "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "sample": False,
        "price": price,
        "price_time": _t(price_time),
        "atr4h": atr4h,
        "sources": sources,
        "stale": any(s.get("stale") for s in sources.values()),
        "timeframes": tfs,
        "proximity": levels.proximity(price, frames.get("1d"), frames.get("1w")),
        "zones": zs,
        "direction": direction.evidence(price, regimes, frames, divs, oc),
        "stats": {
            "forward": stats.same_state_forward(r4, f4["close"]),
            "from": _t(f4.index[0]),
            "bars": len(f4),
        },
        "onchain": oc,
        "chart4h": chart_payload(f4, divs["4h"]),
        "struct4h": matrend.summary(f4, line_from=max(0, len(f4) - C.LINE_BARS)),
        "trend": None,  # filled in run(): needs every symbol's sideways history
        "_work": (f4, r4, lv, side_done, side_cur),
        "_divhist": {tf: divergence.history_stats(divs[tf], frames[tf], tf) for tf in frames},
        "div_active": [_div_json(d, tf) for tf in ("1h", "4h", "1d", "1w") if tf in divs
                       for d in divs[tf] if d["status"] == "active"],
        "line4h": [[int(t.timestamp()), float(c)] for t, c in f4["close"].iloc[-C.LINE_BARS:].items()],
        "longterm": longterm_payload() if sym == "BTC" else None,
    }
    return res


def finish(results):
    """Second pass: sideways analysis pooled over all symbols, trend block, headlines."""
    pooled = [r for res in results for r in res["_work"][3]]
    dpool = {tf: [r for res in results for r in res["_divhist"].get(tf, [])] for tf in C.TIMEFRAMES}
    for res in results:
        mine = res.pop("_divhist")
        res["div_record"] = {tf: {"all": divergence.record_summary(dpool[tf]),
                                  "symbol": divergence.record_summary(mine.get(tf, [])),
                                  "max_age": C.DIV_MAX_AGE[tf]} for tf in C.TIMEFRAMES}
    trades = []
    for res in results:
        f4, r4, lv, done, cur = res.pop("_work")
        sw = sideways.summarize(pooled, done, cur)
        res["trend"] = trend_view.build(f4, r4, lv, sw, struct=res["struct4h"])
        trades += res["trend"].pop("_closed")
        res["headlines"] = narrative.build(res)
    overall = trend.stats(trades)
    yearly = {}
    for t in trades:
        yearly.setdefault(f"{t['time']:%Y}", []).append(t)
    for res in results:
        res["trend"]["backtest"]["all"] = overall
        res["trend"]["backtest"]["by_year"] = {y: trend.stats(v) for y, v in sorted(yearly.items())}


def timeframe_summary(f, r, dv, tf):
    last = r.iloc[-1]
    cur = f.iloc[-1]
    hist = r.iloc[-C.HISTORY_BARS:]
    return {
        "label": last["label"],
        "label_ko": LABEL_KO[last["label"]],
        "state": int(last["state"]),
        "align": int(last["align"]),
        "long_align": int(last["long_align"]),
        "score": int(last["score"]),
        "score_up": _f(last["score_up"]),
        "score_down": _f(last["score_down"]),
        "setup": bool(last["setup"]),
        "conf_age": int(last["conf_age"]),
        "sideways_len": int(last["sideways_len"]),
        "close": _f(cur["close"]),
        "rsi": _f(cur["rsi"], 1),
        "atr": _f(cur["atr"]),
        "mas": {str(n): _f(cur[f"ma{n}"]) for n in C.MAS},
        "conditions": {
            "run_len": int(last["run_len"]),
            "gap_atr": _f(last["gap_atr"], 2),
            "slope_atr": _f(last["slope_atr"], 3),
            "flips": int(last["flips"]),
            "spread_pct": _f(last["spread_pct"], 1),
        },
        "last_bar": _t(f.index[-1]),
        "struct": {k: v for k, v in matrend.summary(f, line_from=len(f)).items()
                   if k in ("state", "name", "text", "bars", "strength", "gap_pct", "band_pct")},
        "history": [{"t": _t(t), "label": l, "score": int(s)}
                    for t, l, s in zip(hist.index, hist["label"], hist["score"])],
        "divergences": [_div_json(d, tf) for d in dv if d["confirmed_i"] >= len(f) - C.HISTORY_BARS],
    }


def _div_json(d, tf):
    out = {k: (_t(v) if k in ("start", "end", "confirmed", "end_life") else v)
           for k, v in d.items() if not k.endswith("_i")}
    out["tf"] = tf
    out["grade"], out["grade_reason"] = grade.divergence(d, tf)
    return out


def chart_payload(f4, dv):
    tail = f4.iloc[-C.CHART_BARS:]
    first = len(f4) - len(tail)
    bars = []
    for t, row in tail.iterrows():
        b = {"t": int(t.timestamp()), "o": row["open"], "h": row["high"], "l": row["low"], "c": row["close"],
             "rsi": _f(row["rsi"], 2)}
        for n in C.MAS:
            b[f"ma{n}"] = _f(row[f"ma{n}"])
        bars.append(b)
    return {"bars": bars,
            "divergences": [_div_json(d, "4h") for d in dv if d["end_i"] >= first]}


def longterm_payload():
    """Daily series for the long-term chart: price + MVRV Z (Coin Metrics, since 2010) and
    long/short-term holder realized price (BGeometrics, since 2022-12)."""
    mv, h = onchain.history()
    out = {"mvrv": [], "holders": []}
    if mv is not None:
        mv = mv.dropna(subset=["price"])
        out["mvrv"] = [[int(t.timestamp()), round(float(r.price), 2), _f(r.mvrv_z, 3)] for t, r in mv.iterrows()]
    if h is not None:
        out["holders"] = [[int(t.timestamp()), _f(r.lth, 2), _f(r.sth, 2)] for t, r in h.iterrows()]
    return out


def summary_row(res):
    t4 = res["timeframes"]["4h"]
    return {
        "symbol": res["symbol"], "name": res["name"], "price": res["price"],
        "price_time": res["price_time"], "label_4h": t4["label"], "label_ko_4h": t4["label_ko"],
        "score_4h": t4["score"], "setup": t4["setup"], "stale": res["stale"],
        "labels": {tf: v["label"] for tf, v in res["timeframes"].items()},
        "near": [p for p in res["proximity"] if p["near"]],
        "verdict": res["direction"]["verdict"],
        "compare": res["headlines"]["compare"]["title"],
        "trend_stage": (res.get("trend") or {}).get("stage"),
        "trend_title": (res.get("trend") or {}).get("title"),
    }


class _Enc(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return _f(o)
        if isinstance(o, (np.bool_,)):
            return bool(o)
        if isinstance(o, pd.Timestamp):
            return o.isoformat()
        return super().default(o)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, cls=_Enc, allow_nan=False, separators=(",", ":"))


def run(symbols):
    rows, results = [], []
    for sym in symbols:
        try:
            res = analyze_symbol(sym)
        except Exception as e:  # one broken symbol must not stop the others
            print(f"{sym:<7} 실패: {e}")
            continue
        results.append(res)
    finish(results)
    for res in results:
        rows.append(summary_row(res))
        sym = res["symbol"]
        t = res["timeframes"]
        print(f"{sym:<7} {res['price']:>12,.6g}  " + "  ".join(
            f"{tf}:{t[tf]['label_ko']}({t[tf]['score']:+d})" for tf in C.TIMEFRAMES if tf in t)
            + ("  ★셋업" if t["4h"]["setup"] else "") + ("  [오래된 데이터]" if res["stale"] else ""))
    for res in results:
        write_json(os.path.join(C.SITE_DATA_DIR, f"{res['symbol']}.json"), res)
    write_json(os.path.join(C.SITE_DATA_DIR, "summary.json"),
               {"generated_at": pd.Timestamp.now(tz="UTC").isoformat(), "symbols": rows,
                "rules": rules_text(), "lt_zone": [C.LT_ZONE_TOP_PCT, C.LT_ZONE_BOTTOM_PCT],
                "div": {"bull_max": C.DIV_BULL_RSI_MAX, "bear_min": C.DIV_BEAR_RSI_MIN, "done_rsi": C.DIV_DONE_RSI,
                        "max_age": C.DIV_MAX_AGE}})
    build_board(rows)
    return rows


def build_board(rows):
    """Indicator board (site/index.html). A failure here leaves the MA Desk files above untouched."""
    try:
        ind = board.build(rows)
        board.check_hand(ind)
        cp = ind.pop("_carry_payload", None)
        write_json(os.path.join(C.SITE_DATA_DIR, "indicators.json"), ind)
        if cp:
            write_json(os.path.join(C.SITE_DATA_DIR, "carry.json"), cp)
            c = ind["carry"]
            print(f"carry   2년물 금리 차 {c['value']} ({c['date']}) / {c['status']} / 상관 {c['check']['corr_text']}")
        print(f"board   MVRV {ind['mvrv']['value']} / 실현가 {ind['realized']['realized']:,.0f} / "
              f"리스크 {ind['risk']['value']} ({ind['asof']})")
    except Exception as e:
        print(f"board   실패: {e}")


TF_KO_SHORT = {"1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉"}


def rules_text():
    """Criteria for the grey box on the page, built from config so it never drifts."""
    G = C.GRADES
    T = trend.CHOSEN
    return [
        {"h": "판단 근거 1 · 이평 배열", "items": [
            f"확정: 7·21·60 배열 {C.CONFIRM_MIN_BARS}봉 이상 유지 + 7–60 간격 {C.CONFIRM_MIN_GAP_ATR} ATR 이상 + 60선이 같은 방향으로 기울어짐({C.SLOPE_LOOKBACK}봉 전 대비) + 최근 {C.FLIP_WINDOW}봉 안 배열 전환 {C.FLIP_MAX}회 이하. 넷 다 충족",
            f"확정 해제: 7선이 60선을 반대로 넘거나, {C.RELEASE_BROKEN_BARS}봉 연속 배열이 깨짐",
            "시도: 배열은 맞지만 확정 조건 미충족(휩쏘 가능). 횡보: 확정이 아닌 상태",
            "장기 상승·하락장: 6개 이평(7·21·60·120·224·365) 전체 정배열·역배열",
            f"★ 선호 셋업: 60–365 간격 {C.SETUP_SPREAD_PCT:g}% 이상 확산 → 횡보 {C.SETUP_MIN_SIDEWAYS}봉 이상 → 단기 정배열 확정 후 {C.SETUP_MAX_BARS_AFTER}봉 이내",
            "방향 점수(−100~+100): 배열 30 · 유지 20 · 간격 15 · 기울기 15 · 휩쏘 적음 10 · 장기 배열 10 (상승 점수 − 하락 점수)",
        ]},
        {"h": "판단 근거 2 · 추세 구간 (이평 뭉침 + 슈퍼트렌드)", "items": [
            f"횡보: 최근 {C.MAT_WINDOW}봉 동안 이평 {'·'.join(map(str, C.MAT_MAS))}이 모두 ATR14 {C.MAT_SQUEEZE:g}배 폭(종목마다 %로 환산) 안에 있음",
            f"횡보가 아니면 슈퍼트렌드({C.MAT_ST_LEN}, {C.MAT_ST_MULT:g}배) 방향: 종가가 선 위면 상승 추세, 아래면 하락 추세",
            f"위 판정이 {C.MAT_HOLD}봉 연속 이어져야 구간이 바뀜",
            "마감된 봉만 쓰므로 한 번 그려진 구간은 나중에 바뀌지 않음. 추세 구간의 색이 진하면 7–60 간격이 6봉 전보다 넓고 7선이 추세 방향(강해짐), 연하면 간격이 좁아지거나 7선이 최근 3봉 반대로 꺾임(약해짐). 2봉 이어져야 바뀜",
        ]},
        {"h": "다이버전스", "items": [
            f"좌우 {C.DIV_PIVOT}봉 기준 고·저점, {C.DIV_MIN_GAP}~{C.DIV_MAX_GAP}봉 간격. 상승: 가격 저점↓ RSI 저점↑, 첫 저점 RSI {C.DIV_BULL_RSI_MAX} 이하(과매도)만. 하락: 반대, 첫 고점 RSI {C.DIV_BEAR_RSI_MIN} 이상(과매수)만. 확정까지 {C.DIV_PIVOT}봉 지연",
            f"확정 뒤 RSI가 {C.DIV_DONE_RSI}에 닿으면 역할 끝, 못 닿고 " + " · ".join(f"{TF_KO_SHORT[k]} {v}봉" for k, v in C.DIV_MAX_AGE.items()) + " 지나면 기간 만료. 둘 다 근거(방향·매수 구간)에서 제외, 진행 중인 것만 근거",
            f"기간은 6종목 과거에서 확정부터 RSI {C.DIV_DONE_RSI}까지 걸린 봉 수의 80% 지점",
            f"등급: RSI 차이 {C.GRADE_DIV_RSI_DIFF:g}p 이상 / 일봉 이상 — 2개 {G[0]}, 1개 {G[1]}, 0개 {G[2]}",
        ]},
        {"h": "살 곳·손절", "items": [
            f"현재가 아래 {C.ZONE_RANGE_PCT:g}% 안의 근거를 묶음(폭 = 가격 {C.ZONE_WIDTH_PCT}% 또는 4H ATR {C.ZONE_WIDTH_ATR}배 중 큰 값). 점수 가장 높은 곳이 매수 검토 구간",
            "근거 점수: 일봉·주봉 이평 2 · 상승 다이버전스 저점 2 · 4H 최근 고·저점 1.5 · 보유자 평단 1.5 · 4H 이평 1",
            f"구간 등급: 점수 {C.GRADE_ZONE['유력']:g} 이상 {G[0]}, {C.GRADE_ZONE['충분']:g} 이상 {G[1]}, 그 아래 {G[2]}",
            f"진입 = 구간 가운데 · 손절 = 구간 아래 끝 − 4H ATR {C.STOP_ATR:g}개 · 1차 목표 = 위쪽 첫 저항 구간(점수 {C.ZONE_TARGET_MIN_SCORE:g} 이상) 아래 끝",
            f"손익비 = (목표 − 진입) ÷ (진입 − 손절). {C.RR_GOOD:g} 이상 좋음, {C.RR_OK:g}~{C.RR_GOOD:g} 보통, {C.RR_OK:g} 미만 불리. 매도 쪽은 위아래 대칭",
        ]},
        {"h": "총정리 · 익절 (백테스트로 고른 기준)", "items": [
            f"진입: 4시간봉 이평 배열이 {T.min_sideways}봉 이상 횡보 뒤 확정되고 추세 구간(근거 2)이 반대 방향이 아닐 때 확정 봉 종가. 손절: 진입가 ∓ 4H ATR {T.stop_atr:g}개",
            f"익절: 진입가 너머 첫 이평선({trend.LEVEL_TEXT}). ATR {T.min_dist_atr:g}개보다 가까운 이평선은 건너뜀, {T.cluster_pct:g}% 안에 겹치면 가까운 쪽 끝, 매 봉 그 이평선 값을 따라감",
            f"이평선이 없으면 3R. 익절까지 손익비 {T.min_rr:g} 미만이면 진입 안 함. {T.max_hold}봉 지나면 종가 청산. 확정 한 번에 한 번만",
            "횡보 분석: 6종목 4시간봉 과거에서 지금 길이 이상 이어진 횡보의 결과와, 과거 적중률 55% 이상·30번 이상인 신호만 셈",
        ]},
        {"h": "시간대 비교 등급", "items": [
            f"{G[0]}: 4시간봉과 일봉이 같은 방향으로 확정 · {G[1]}: 한쪽 확정 + 다른 쪽 같은 방향 시도 · {G[2]}: 4시간봉만 확정",
        ]},
        {"h": "장기 관점 (비트코인만)", "items": [
            f"MVRV Z-score: {C.MVRV_CHEAP:g} 미만 저평가 · {C.MVRV_HOT:g} 초과 과열. Coin Metrics 무료 데이터(시가총액 ÷ MVRV = 실현 시가총액)로 계산, Z = (시가총액 − 실현 시가총액) ÷ 처음부터 그날까지 시가총액의 표준편차",
            f"장기·단기보유자 평단: BGeometrics 무료(2022-12~, 약 1주 지연). 단기보유자 평단 위/아래는 방향 근거, 두 평단은 매수 구간 근거(1.5점)로 사용. 모아가기 시작선 = 장기보유자 평단 −{C.LT_ZONE_TOP_PCT:g}%, 그 아래 −{C.LT_ZONE_BOTTOM_PCT:g}%(구간 바닥)까지가 좋은 구간. MVRV Z는 참고용(방향 근거에 안 셈)",
        ]},
        {"h": "지지·저항 근접", "items": [
            f"일봉 {'·'.join(map(str, C.NEAR_DAILY_MAS))}선 ±{C.NEAR_DAILY_PCT:g}%, 주봉 120선 ±{C.NEAR_WEEKLY_PCT:g}%",
        ]},
        {"h": "데이터", "items": [
            "BTC·ETH: Binance (막히면 Yahoo). 금·은·원/달러·엔/달러: Yahoo (1시간봉 → 4시간봉 합성). 온체인: BGeometrics 무료(약 1주 지연)",
            "판정은 마감된 봉만 사용. 4시간봉 경계는 한국 시간 09·13·17·21·01·05시",
        ]},
    ]


# ---------------------------------------------------------------------------
# --explain: every condition with its number, for checking by hand
# ---------------------------------------------------------------------------

def _ok(b):
    return "O" if b else "x"


def explain(sym):
    res = analyze_symbol(sym)
    finish([res])  # pooled sideways history = this symbol only here
    kst = lambda s: pd.Timestamp(s).tz_convert("Asia/Seoul").strftime("%m-%d %H:%M")
    p = res["price"]
    print(f"\n=== {res['name']} ({sym})  현재가 {p:,.8g}  ({kst(res['price_time'])} KST 마감 1H 종가)  4H ATR {res['atr4h']:,.6g}")
    print("\n[1] 국면 — 시간대별 판정과 확정 조건")
    print(f"{'':6}{'판정':<8}{'점수':>5}  {'배열':>4} {'유지':>4} {'간격ATR':>7} {'기울기':>7} {'전환30':>6}  확정조건(배열·유지·간격·기울기·휩쏘)  장기배열")
    for tf in C.TIMEFRAMES:
        t = res["timeframes"].get(tf)
        if not t:
            print(f"{tf:<6}데이터 없음")
            continue
        c = t["conditions"]
        sgn = t["align"] or t["state"]  # direction the slope must agree with
        checks = [
            t["align"] != 0,
            c["run_len"] >= C.CONFIRM_MIN_BARS,
            (c["gap_atr"] or 0) >= C.CONFIRM_MIN_GAP_ATR,
            sgn != 0 and (c["slope_atr"] or 0) * sgn > 0,
            c["flips"] <= C.FLIP_MAX,
        ]
        al = {1: "정", -1: "역", 0: "-"}[t["align"]]
        la = {1: "정배열", -1: "역배열", 0: "-"}[t["long_align"]]
        extra = f"  (확정 {t['conf_age']}봉째)" if t["state"] else f"  (미확정 {t['sideways_len']}봉째)"
        print(f"{tf:<6}{t['label_ko']:<8}{t['score']:>+5}  {al:>4} {c['run_len']:>4} {c['gap_atr'] or 0:>7.2f} "
              f"{c['slope_atr'] or 0:>+7.3f} {c['flips']:>6}  {' '.join(_ok(x) for x in checks):<34}  {la}{extra}")
    t4 = res["timeframes"]["4h"]
    print(f"      기준: 유지 ≥{C.CONFIRM_MIN_BARS}봉, 간격 ≥{C.CONFIRM_MIN_GAP_ATR} ATR, 60선 {C.SLOPE_LOOKBACK}봉 기울기 같은 방향, 30봉 안 전환 ≤{C.FLIP_MAX}회")
    print(f"      ★ 선호 셋업(4H): {'예' if t4['setup'] else '아니오'}  (현재 60–365 간격 {t4['conditions']['spread_pct']}%)")

    print("\n[2] 최근 다이버전스 (4H, 최근 120봉 안 확정)")
    for d in t4["divergences"] or []:
        print(f"      [{d['grade']}] {'상승' if d['type']=='bull' else '하락'}  {kst(d['start'])} → {kst(d['end'])}  "
              f"가격 {d['price1']:,.6g}→{d['price2']:,.6g}  RSI {d['rsi1']}→{d['rsi2']}  확정 {kst(d['confirmed'])}")
        print(f"             {d['grade_reason']}")
    if not t4["divergences"]:
        print("      없음")

    print("\n[3] 방향 근거")
    dr = res["direction"]
    print(f"      상승 {len(dr['up'])}개: " + (" / ".join(dr["up"]) or "-"))
    print(f"      하락 {len(dr['down'])}개: " + (" / ".join(dr["down"]) or "-"))
    for n in dr["na"]:
        print(f"      ({n})")
    print(f"      → {dr['verdict']}")
    st = res["stats"]
    fw = st["forward"]
    print(f"      추세 구간(4H): {res['struct4h']['text']}")
    if fw["up_ratio"] is not None:
        print(f"      지금과 같은 '{LABEL_KO[fw['label']]}' 상태에서 {fw['forward_bars']}봉 뒤: 오른 비율 {fw['up_ratio']}%, 중간값 {fw['median_pct']:+.2f}%"
              f"  (구간 {fw['episodes']}개·{fw['bars']}봉)" + ("  [표본 적음]" if fw["few"] else ""))

    print("\n[4] 지지·저항 근접")
    for r in res["proximity"]:
        if r["value"] is None:
            print(f"      {TF_KO[r['tf']]} {r['ma']}선: 데이터 부족")
        else:
            print(f"      {TF_KO[r['tf']]} {r['ma']}선 {r['value']:,.6g}  현재가 대비 {r['dist_pct']:+.2f}%  "
                  f"{'← 근접(±' + str(r['band_pct']) + '%)' if r['near'] else ''}")

    z = res["zones"]
    print(f"\n[5] 매수·매도 검토 구간 (구간 폭 {z['width']:,.6g})")
    for side, name in (("buy", "매수"), ("sell", "매도")):
        pl = z[side]
        if not pl:
            print(f"      {name}: {z['notes'][side]}")
            continue
        zz = pl["zone"]
        print(f"      {name} 구간 {zz['lo']:,.6g} ~ {zz['hi']:,.6g}  (점수 {zz['score']})  진입 {pl['entry']:,.6g}  "
              f"손절 {pl['stop']:,.6g}  1차 목표 {pl['target'] if pl['target'] is None else format(pl['target'], ',.6g')}  "
              f"손익비 {pl['rr']} ({pl['rr_label']})" + (f"  — {pl['note']}" if pl["note"] else ""))
        print("        근거: " + ", ".join(f"{i['label']} {i['price']:,.6g}(+{i['points']})" for i in zz["items"]))
    for name, key in (("지지", "supports"), ("저항", "resistances")):
        print(f"\n      {name} 구간(가까운 순)")
        for s_ in z[key][:6]:
            print(f"        [{s_['grade']}] {s_['lo']:,.6g} ~ {s_['hi']:,.6g}  {s_['grade_reason']}")
    src = res["sources"]["4h"]
    print("\n[요약] 화면 한 줄 결론")
    for k, h in res["headlines"].items():
        print(f"      {h['title']}\n         {h['detail']}")
    print(f"\n출처(4H): {src.get('source')}  {'[오래된 데이터]' if res['stale'] else ''}")


def main(argv=None):
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="MA Desk 규칙 엔진")
    ap.add_argument("--symbol", choices=list(C.SYMBOLS))
    ap.add_argument("--explain", action="store_true")
    a = ap.parse_args(argv)
    if a.explain:
        explain(a.symbol or "BTC")
    else:
        run([a.symbol] if a.symbol else list(C.SYMBOLS))


if __name__ == "__main__":
    main()
