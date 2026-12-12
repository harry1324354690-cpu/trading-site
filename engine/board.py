"""Indicator board (site/index.html): computes every card from the cached data and writes
site/data/indicators.json. Reads cache only (fetching is engine/fetch.py's job) and changes nothing
the MA Desk judgments use.

Cards
- ma       : 4H state of the six symbols, copied from the summary rows build.py already made
- mvrv     : Coin Metrics CapMVRVCur; condition = below 1
- realized : realized price = price / MVRV; past bear-market bottom multiples; estimated floor =
             realized price x 0.75 ~ 0.90 (own estimate)
- risk     : own on-chain risk index 0~100 = mean of the percentiles of MVRV Z and the Mayer multiple
             (price / 200-day mean) within the whole record since 2013; condition = below 10
- holders  : BGeometrics short/long-term holder realized price (about a week behind)
- roi      : price change since reference days (first Fed hike found from the BIS US policy rate,
             halvings, cycle highs, cycle lows), reference day = 0%; Fed hikes use the decision day
- rates    : policy rates US (FRED target range), Japan, Korea (ECOS); manual file and BIS as fallbacks;
             current rate, last change (decision day), spreads against the US upper bound

Sentences shown in the handwriting font must use only glyphs the font subset has: no · — ↑ ↓ … ×.
"""
import math
import os
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd

from . import config as C
from . import carry, onchain, rates

SRC_CM = "Coin Metrics Community"
SRC_BG = "BGeometrics 무료 API"
COIN_ORDER = ["BTC", "ETH"]
SHORT_NAME = {"GOLD": "금", "SILVER": "은", "KRW": "원/달러", "JPY": "엔/달러", "BTC": "비트코인", "ETH": "이더리움"}
COUNTRY_KO = {"US": "미국", "JP": "일본", "KR": "한국"}
LINE_COLORS = ["#8C8C8C", "#E8743B", "#2BB673"]
LAST_COLOR = "#FFFFFF"
# Glyphs the handwriting subset lacks (checked against the font in tests/test_board.py)
NO_HAND = set("·—–↑↓…×±≥≤°₩")


# ---------------------------------------------------------------------------- formatting

def fx(v, nd=2):
    """Fixed decimals rounding half up (0.825 -> '0.83', not Python's '0.82')."""
    q = Decimal(1).scaleb(-nd)
    return str(Decimal(repr(float(v))).quantize(q, rounding=ROUND_HALF_UP))


def _r(v, nd):
    if v is None:
        return None
    v = float(v)
    return round(v, nd) if math.isfinite(v) else None


def usd(v):
    return f"${v:,.0f}" if v >= 100 else f"${v:,.2f}"


def pct(r, nd=0):
    """ratio 1.25 -> '+25%'"""
    v = (r - 1) * 100
    return f"{v:+,.{nd}f}%"


def signed(v, nd=1):
    """percent -> '+0.3%' / '-12.4%' (half up)"""
    t = fx(abs(v), nd)
    return ("-" if v < 0 and float(t) != 0 else "+") + t + "%"


def where(v):
    """distance of the price from a cost basis, in words + number"""
    near = "바로 " if abs(v) < 2 else ""
    return f"{near}{'아래' if v < 0 else '위'} {signed(v)}"


def kday(d):
    d = pd.Timestamp(d)
    return f"{d.month}월 {d.day}일"


def ym(d):
    d = pd.Timestamp(d)
    return f"{d.year}.{d.month}"


def dstr(d):
    return f"{pd.Timestamp(d):%Y-%m-%d}"


# ---------------------------------------------------------------------------- helpers

def runs(mask):
    """Boolean Series -> list of (start, end) of consecutive True days."""
    out = []
    if mask.empty:
        return out
    grp = (mask != mask.shift()).cumsum()
    for _, part in mask[mask].groupby(grp[mask]):
        out.append((part.index[0], part.index[-1]))
    return out


def merge_runs(rs, gap_days):
    out = []
    for s, e in rs:
        if out and (s - out[-1][1]).days <= gap_days:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def full_percentile(s):
    """Percentile 0~100 of each value within the whole series (ties averaged)."""
    return s.rank(pct=True, method="average") * 100


def first_hikes(us, quiet_days):
    """Days the US policy rate rose after at least `quiet_days` without a rise (cuts or holds)."""
    us = us.dropna()
    ch = us.diff()
    ups = list(us.index[ch > 0])
    out = []
    for d in ups:
        if (d - us.index[0]).days < quiet_days:
            continue  # not enough history to know it was the first
        prev = [u for u in ups if u < d]
        if not prev or (d - prev[-1]).days >= quiet_days:
            out.append(d)
    return out


def source_info(name, source, last_date, fetched):
    return {"source": source, "last_date": dstr(last_date) if last_date is not None else None,
            "fetched_at": fetched, "max_age_days": C.BOARD_MAX_AGE_DAYS[name]}


def _fetched(path):
    p = path + ".fetched"
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return f.read().strip()
    return None


# ---------------------------------------------------------------------------- cards

def ma_card(rows):
    rows = rows or []
    by = {r["symbol"]: r for r in rows}
    out_rows = [{"symbol": r["symbol"], "name": r["name"], "label": r["label_4h"], "label_ko": r["label_ko_4h"],
                 "score": r["score_4h"], "labels": r["labels"], "price": r["price"], "verdict": r["verdict"],
                 "stale": r["stale"]} for r in rows]

    def kind(lbl):
        return "UP" if lbl.startswith("UP") else "DOWN" if lbl.startswith("DOWN") else "SIDE"

    coins = [kind(by[s]["label_4h"]) for s in COIN_ORDER if s in by]
    if coins and all(k == "DOWN" for k in coins):
        title = "코인 하락"
    elif coins and all(k == "UP" for k in coins):
        title = "코인 상승"
    elif coins and all(k == "SIDE" for k in coins):
        title = "코인 방향 대기"
    else:
        title = "코인 엇갈림"
    groups = {"SIDE": [], "UP": [], "DOWN": []}
    for s in ["GOLD", "SILVER", "KRW", "JPY"]:
        if s in by:
            groups[kind(by[s]["label_4h"])].append(SHORT_NAME[s])
    word = {"SIDE": "방향 대기 중", "UP": "상승", "DOWN": "하락"}
    parts = []
    for k in sorted(groups, key=lambda k: -len(groups[k])):
        names = groups[k]
        if names:
            parts.append(f"{', '.join(names)} {word[k]}")
    hand = ". ".join(parts) if parts else "데이터 대기 중"
    return {"title": title, "hand": hand, "rows": out_rows, "stale": any(r["stale"] for r in rows)}


def mvrv_card(mv):
    s = mv["mvrv"].dropna()
    last_d, v = s.index[-1], float(s.iloc[-1])
    below = v < C.BOARD_MVRV_LINE
    rs = runs(s < C.BOARD_MVRV_LINE)
    cur = rs[-1] if below and rs else None
    run_start = cur[0] if cur else None
    run_days = (last_d - run_start).days + 1 if cur else 0
    past = merge_runs([r for r in rs if r is not cur], C.BOARD_MVRV_MERGE_DAYS)
    last_ep = past[-1] if past else None
    if below:
        status = f"조건 충족 · 1 아래 {run_days}일째"
        hand = "평균 보유자가 손실 중. 역사적 바닥권"
        title = "1 아래, 평균 보유자가 손실 중"
    elif v < 3:
        status = "조건 대기 · 1 위"
        hand = "평균 보유자가 이익 중. 바닥권은 아님"
        title = "1 위, 평균 보유자가 이익 중"
    else:
        status = "과열 경계 · 3 위"
        hand = "평균 보유자가 큰 이익. 과열 경계"
        title = "3 위, 과열 경계 구간"
    return {
        "value": round(v, 3), "date": dstr(last_d), "met": below, "status": status,
        "run_start": dstr(run_start) if run_start is not None else None, "run_days": run_days,
        "last_episode": [dstr(last_ep[0]), dstr(last_ep[1])] if last_ep else None,
        "hand": hand,
        "detail": {
            "kicker": f"MVRV · {kday(last_d)}", "title": title,
            "stats": [{"k": "MVRV", "v": f"{v:.3f}"},
                      {"k": "1 아래로 내려온 날", "v": kday(run_start) if run_start is not None else "지금은 1 위"},
                      {"k": "지난 1 아래 구간", "v": f"{ym(last_ep[0])}~{ym(last_ep[1])}" if last_ep else "없음"}],
            "memo": "1 아래면 지금 가격이 모두의 평균 매입가보다 싸다는 뜻. 과거엔 여기서 바닥을 다졌음. 바로 반등한다는 뜻은 아님.",
            "note": "MVRV는 시가총액을 실현시가총액으로 나눈 값이에요. 2011, 2015, 2018, 2022년 하락장 바닥이 모두 초록 구간 안에서 나왔습니다.",
            "src": "Coin Metrics Community (무료, 하루 1번, 2010년부터 전체 기록)",
        },
    }


def realized_card(mv):
    d = mv.dropna(subset=["price", "mvrv"])
    real = d["price"] / d["mvrv"]
    last_d = d.index[-1]
    rp, m = float(real.iloc[-1]), float(d["mvrv"].iloc[-1])
    lo_k, hi_k = C.BOARD_FLOOR
    mid_k = (lo_k + hi_k) / 2
    lo, hi, mid = rp * lo_k, rp * hi_k, rp * mid_k
    bottoms = []
    for ds in C.BOARD_BOTTOM_MULTIPLE_DATES:
        t = pd.Timestamp(ds)
        if t in d.index:
            bottoms.append({"date": ds, "multiple": round(float(d.loc[t, "price"] / real.loc[t]), 2),
                            "price": _r(d.loc[t, "price"], 2)})
    if m < lo_k:
        hand = f"지금 {fx(m)}배. 바닥 구간 아래"
    elif m <= hi_k:
        hand = f"지금 {fx(m)}배. 바닥 구간 안"
    elif m < 1:
        hand = f"지금 {fx(m)}배. 바닥 구간 바로 위"
    else:
        hand = f"지금 {fx(m)}배. 바닥 구간과 거리 있음"
    mults = ", ".join(fx(b["multiple"]) for b in bottoms)
    last2 = ", ".join(fx(b["multiple"]) for b in bottoms[-2:])
    return {
        "date": dstr(last_d), "realized": round(rp, 2), "multiple": round(m, 3),
        "floor": {"lo": round(lo, 2), "mid": round(mid, 2), "hi": round(hi, 2), "k": [lo_k, mid_k, hi_k], "self_calc": True},
        "bottoms": bottoms, "hand": hand,
        "status": f"추정 저점 · 실현가의 {fx(mid_k)}배",
        "detail": {
            "kicker": "실현 가격 · 추정 저점", "title": f"추정 저점 {usd(lo)} ~ {usd(hi)}",
            "stats": [{"k": "실현 가격", "v": usd(rp)}, {"k": "현재 배수", "v": f"{fx(m)}×"},
                      {"k": "추정 저점 가운데", "v": usd(mid)}],
            "memo": f"과거 바닥 배수: {mults}. 갈수록 높아지는 중. 그래서 이번엔 {lo_k:.2f}~{hi_k:.2f}배를 저점 구간으로 잡음.",
            "note": f"추정 저점은 자체 계산이에요. 지난 두 바닥 배수({last2})가 올라가는 흐름을 이어서 실현가의 "
                    f"{lo_k:.2f}~{hi_k:.2f}배를 구간으로 잡았습니다. 표본이 {len(bottoms)}번뿐이라 참고용입니다.",
            "src": "실현 가격 = 가격 ÷ MVRV · Coin Metrics Community",
        },
    }


def risk_series(mv):
    """DataFrame(mvrv_z, mayer, z_pct, mayer_pct, risk) from BOARD_RISK_START."""
    d = mv.copy()
    d["mayer"] = d["price"] / d["price"].rolling(C.BOARD_MAYER_DAYS).mean()
    d = d.loc[C.BOARD_RISK_START:, ["price", "mvrv_z", "mayer"]].dropna()
    d["z_pct"] = full_percentile(d["mvrv_z"])
    d["mayer_pct"] = full_percentile(d["mayer"])
    d["risk"] = (d["z_pct"] + d["mayer_pct"]) / 2
    return d


def risk_card(rk):
    last = rk.iloc[-1]
    v = float(last["risk"])
    vi = int(round(v))
    low = rk["risk"].iloc[-C.BOARD_RISK_LOW_DAYS:]
    met = v < C.BOARD_RISK_LINE
    if met:
        hand, title = "과열과 정반대. 공포 구간", f"{vi}, 과열의 정반대"
    elif v < 30:
        hand, title = "싼 편. 바닥권 근처", f"{vi}, 싼 편"
    elif v < 70:
        hand, title = "중간 구간. 쏠림 없음", f"{vi}, 중간 구간"
    elif v < 90:
        hand, title = "비싼 편. 들뜬 구간", f"{vi}, 비싼 편"
    else:
        hand, title = "과열 구간. 조심", f"{vi}, 과열 구간"
    return {
        "value": round(v, 2), "display": vi, "date": dstr(rk.index[-1]), "met": met,
        "status": f"조건 충족 · {C.BOARD_RISK_LINE} 아래" if met else f"조건 대기 · {C.BOARD_RISK_LINE} 위",
        "low400": round(float(low.min()), 2), "low400_date": dstr(low.idxmin()),
        "parts": {"mvrv_z": round(float(last["mvrv_z"]), 3), "mvrv_z_pct": round(float(last["z_pct"]), 1),
                  "mayer": round(float(last["mayer"]), 3), "mayer_pct": round(float(last["mayer_pct"]), 1)},
        "hand": hand,
        "detail": {
            "kicker": "온체인 리스크 지수 · 자체 계산", "title": title,
            "stats": [{"k": "지금", "v": str(vi)},
                      {"k": f"최근 {C.BOARD_RISK_LOW_DAYS}일 최저", "v": str(int(round(float(low.min()))))},
                      {"k": "조건", "v": f"{C.BOARD_RISK_LINE} 미만"}],
            "memo": "0에 가까울수록 싸고 무서운 구간, 100에 가까울수록 비싸고 들뜬 구간.",
            "note": "MVRV Z 점수와 메이어 배수(가격 ÷ 200일 평균)가 2013년 이후 전체 기록에서 몇 % 위치인지 평균 낸 값이에요. "
                    "지금은 두 지표만 쓰고, NUPL, 퓰 배수 같은 지표를 더할 수 있어요.",
            "method": [
                f"MVRV Z 점수 = (시가총액 - 실현시가총액) ÷ 시가총액의 표준편차. 지금 {last['mvrv_z']:.3f}, "
                f"2013년 이후 기록 중 하위 {last['z_pct']:.1f}%.",
                f"메이어 배수 = 가격 ÷ 200일 평균 가격. 지금 {last['mayer']:.3f}, 2013년 이후 기록 중 하위 {last['mayer_pct']:.1f}%.",
                f"리스크 지수 = 두 백분위의 평균 = ({last['z_pct']:.1f} + {last['mayer_pct']:.1f}) ÷ 2 = {v:.1f}.",
                "백분위는 2013년 1월 1일부터 오늘까지 전체 기록을 기준으로 다시 계산되므로, 새 기록이 쌓이면 과거 값도 조금씩 바뀔 수 있어요.",
            ],
            "src": "Coin Metrics Community로 직접 계산 · 지표 추가 시 BGeometrics 무료 API",
        },
    }


def holders_card(h, mv, live_price):
    h = h.dropna(how="all")
    last_d = h.index[-1]
    lth, sth = float(h["lth"].dropna().iloc[-1]), float(h["sth"].dropna().iloc[-1])
    price = float(live_price) if live_price else float(mv["price"].dropna().iloc[-1])
    below_s, below_l = price < sth, price < lth
    ds, dl = (price / sth - 1) * 100, (price / lth - 1) * 100
    hand = f"단기 평단 {where(ds)}, 장기 평단 {where(dl)}"
    if below_s and below_l:
        big, title = "둘 다 아래", "장기 보유자 평단도 깨졌다"
    elif below_s:
        big, title = "단기 아래", "단기 보유자 평단 아래"
    elif below_l:
        big, title = "장기 아래", "장기 보유자 평단 아래"
    else:
        big, title = "둘 다 위", "두 보유자 평단 모두 위"
    # When was the daily close last below the long-term holders' cost before the current run?
    j = h.join(mv[["price"]], how="inner").dropna(subset=["lth", "price"])
    note_first = ""
    if below_l and not j.empty:
        under = j["price"] < j["lth"]
        rs = runs(under)
        prev = [r for r in rs if r[1] < j.index[-1] - pd.Timedelta(days=30)]
        if prev:
            note_first = f"장기 보유자 평단 아래로 내려간 건 {prev[-1][1].year}년 {prev[-1][1].month}월 이후 처음이에요. "
    return {
        "date": dstr(last_d), "lth": round(lth, 2), "sth": round(sth, 2), "price": round(price, 2),
        "dist": {"sth": round(ds, 2), "lth": round(dl, 2)},
        "big": big, "status": f"단기 {usd(sth)} · 장기 {usd(lth)}", "hand": hand,
        "detail": {
            "kicker": f"단기·장기 보유자 평단 · {kday(last_d)}", "title": title,
            "stats": [{"k": f"단기 보유자 평단 · 현재가 {signed(ds)}", "v": usd(sth)},
                      {"k": f"장기 보유자 평단 · 현재가 {signed(dl)}", "v": usd(lth)},
                      {"k": "현재가", "v": usd(price)}],
            "memo": "단기 = 155일 안에 산 사람들 평균가. 현재가가 그 아래면 최근 산 사람이 다 손실. 올라갈 때 저항이 되기 쉬움.",
            "note": note_first + f"이 데이터는 {h.index[0].year}년 {h.index[0].month}월부터 있어요. 약 1주 늦게 나옵니다.",
            "src": "BGeometrics 무료 API · 약 1주 지연 · 무료는 최근 4년치",
        },
    }


def roi_lines(price, anchors, labeler):
    """price: daily Series; anchors: list of Timestamps -> line dicts (values = price / anchor price)."""
    out = []
    n = len(anchors)
    for i, a in enumerate(anchors):
        a = pd.Timestamp(a)
        if a not in price.index:
            continue
        seg = price.loc[a:a + pd.Timedelta(days=C.BOARD_ROI_DAYS)]
        vals = (seg / price.loc[a]).round(4).tolist()
        is_last = i == n - 1
        out.append({"t": labeler(a), "date": dstr(a), "values": vals, "days": len(vals) - 1,
                    "end": pct(vals[-1]), "c": LAST_COLOR if is_last else LINE_COLORS[i % len(LINE_COLORS)],
                    "w": 2.4 if is_last else 1.4, "current": is_last})
    return out


def fed_hike_decisions(rt, rinfo):
    """First hikes found on the US upper bound (effective days) -> FOMC decision days."""
    if rt is None or "US_U" not in rt:
        return []
    dec = {e["eff"]: e["decision"] for e in (rinfo or {}).get("US", {}).get("events", [])}
    return [dec.get(d, rates.fed_decision(d)) for d in first_hikes(rt["US_U"], C.BOARD_FED_HIKE_QUIET_DAYS)]


def roi_card(mv, rt, rinfo=None):
    price = mv["price"].dropna()
    hikes = [d for d in fed_hike_decisions(rt, rinfo) if d >= price.index[0]]
    keys = {
        "fed": ("연준 첫 금리 인상", hikes, lambda a: f"{a.year} 첫 인상"),
        "halving": ("반감기", [pd.Timestamp(x) for x in C.BOARD_ROI_EVENTS["halving"]], lambda a: f"{a.year} 반감기"),
        "peak": ("사이클 고점", [pd.Timestamp(x) for x in C.BOARD_ROI_EVENTS["peak"]], lambda a: f"{a.year} 고점"),
        "bottom": ("사이클 바닥", [pd.Timestamp(x) for x in C.BOARD_ROI_EVENTS["bottom"]], lambda a: f"{a.year} 바닥"),
    }
    anchors = {}
    for k, (label, dates, lab) in keys.items():
        lines = roi_lines(price, dates, lab)
        # The oldest first-hike line (2015: +2484%) flattens the others, so it starts hidden.
        for ln in lines:
            ln["off"] = k == "fed" and len(lines) > 2 and ln is lines[0]
        anchors[k] = {"label": label, "lines": lines}
    out = {"anchors": anchors, "default": "fed", "fed_hikes": [dstr(d) for d in hikes], "days": C.BOARD_ROI_DAYS}
    fed = anchors["fed"]["lines"]
    if len(fed) >= 2:
        cur, prev = fed[-1], fed[-2]
        n = cur["days"]
        cv, pv = cur["values"][-1], prev["values"][min(n, len(prev["values"]) - 1)]
        cd, pd_ = pd.Timestamp(cur["date"]), pd.Timestamp(prev["date"])
        if cv < pv:
            hand = f"{pd_.year}년 인상 때보다 더 가파름" if cv < 1 else f"{pd_.year}년 인상 때보다 덜 오름"
            title = f"{pd_.year}년 인상 때보다 더 빠졌다" if cv < 1 else f"{pd_.year}년 인상 때보다 덜 올랐다"
        else:
            hand = f"{pd_.year}년 인상 때보다 강함"
            title = f"{pd_.year}년 인상 때보다 강하다"
        out.update({
            "value": pct(cv), "met": None, "status": f"{cd.year}년 {cd.month}월 인상 후 {n}일", "hand": hand,
            "detail": {
                "kicker": "기준점 이후 ROI", "title": title,
                "stats": [{"k": f"{cd.year} 첫 인상 결정일", "v": f"{cd.year}.{cd.month}.{cd.day}"},
                          {"k": f"그 뒤 {n}일", "v": pct(cv)},
                          {"k": f"{pd_.year}년 같은 시점", "v": pct(pv)}],
                "memo": "기준일 가격을 0%로 맞추고 겹쳐 본 것. 같은 일이 생긴 뒤 과거엔 어떻게 움직였는지 비교용.",
                "note": "연준 첫 금리 인상일은 미국 목표 범위 상단이 인하나 동결로 1년 넘게 이어지다 처음 오른 때를 자동으로 찾고, "
                        "적용일이 아닌 연준 발표(결정)일로 표시해요. 반감기, 고점, 바닥 날짜는 고정값입니다. "
                        "위 버튼으로 기준점과 겹쳐 볼 선을 바꿔 보세요.",
                "src": "가격 Coin Metrics · 금리 FRED 목표 범위 (보조 BIS)",
            },
        })
    return out


def rates_card(rt, rinfo):
    """rt: merged daily rates [US_L, US_U, JP, KR]; rinfo: rates.combine() info (events, sources)."""
    end = max(i["last_date"] for i in rinfo.values())
    start = pd.Timestamp("2010-01-01")
    countries = {}
    for c in rates.COUNTRIES:
        inf = rinfo[c]
        ev = inf["events"]
        before = [e for e in ev if e["eff"] < start]
        shown = ([{**before[-1], "eff": start}] if before else []) + [e for e in ev if e["eff"] >= start]
        steps = [[dstr(e["eff"]), e["hi"]] for e in shown] + [[dstr(end), ev[-1]["hi"]]]
        cur, prev = ev[-1], (ev[-2] if len(ev) > 1 else None)
        x = {"name": COUNTRY_KO[c], "rate": cur["hi"], "lo": cur["lo"], "hi": cur["hi"],
             "last_date": dstr(inf["last_date"]), "last_change": dstr(cur["decision"]), "last_effective": dstr(cur["eff"]),
             "prev_rate": prev["hi"] if prev else None, "source": inf["source"], "source_ko": rates.SRC_KO[inf["source"]],
             "manual": inf["source"] == "MANUAL", "steps": steps}
        if c == "US":   # shown and compared as the upper bound; the range is a side note
            x["range"] = f"{fx(cur['lo'])}~{fx(cur['hi'])}%"
        countries[c] = x
    us = countries["US"]
    jp, kr = countries["JP"]["rate"], countries["KR"]["rate"]
    sj, sk = round(us["hi"] - jp, 3), round(us["hi"] - kr, 3)

    def rate_s(c):
        return f"{fx(countries[c]['rate'])}%"

    us_range = f"실제 목표 범위 {us['range']}"

    def chg(c):
        x = countries[c]
        if x["prev_rate"] is None:
            return ""
        return "인상" if x["rate"] > x["prev_rate"] else "인하"

    def sp(v):
        return ("+" if v >= 0 else "") + fx(v) + "%p"

    hand = f"미국이 일본보다 {fx(sj)}%p, 한국보다 {fx(sk)}%p 높음" if sk >= 0 else \
        f"미국이 일본보다 {fx(sj)}%p 높고, 한국보다 {fx(-sk)}%p 낮음"
    srcs = " · ".join(f"{x['name']} {x['source_ko']}" for x in countries.values())
    return {
        "countries": countries, "spread": {"us_jp": sj, "us_kr": sk, "basis": "US_U"},
        "value": rate_s("US"), "value_sub": us_range, "status": f"일본 {rate_s('JP')} · 한국 {rate_s('KR')}", "hand": hand,
        "detail": {
            "kicker": f"기준금리 · {kday(end)}", "title": f"미국과 일본 금리 차 {fx(sj)}%p",
            "stats": [{"k": f"{countries[c]['name']} · {kday(countries[c]['last_change'])} {chg(c)}",
                       "v": rate_s(c), "country": c, **({"sub": us_range} if c == "US" else {})} for c in rates.COUNTRIES]
                     + [{"k": "미국-일본 금리 차 · 엔/달러 참고", "v": sp(sj)},
                        {"k": "미국-한국 금리 차 · 원/달러 참고", "v": sp(sk)}],
            "memo": "금리 차가 크면 달러를 들고 있는 쪽이 유리. 차이가 줄면 엔화나 원화가 강해지기 쉬움.",
            "note": "미국은 금리를 범위로 정해요. 비교하기 쉽게 위쪽 값을 씁니다. 변경일은 발표(결정)일입니다. "
                    "미국과 일본의 금리 차는 엔/달러, 미국과 한국의 금리 차는 원/달러를 볼 때 참고합니다. "
                    "API를 못 쓰면 수동 입력값(data/rates_manual.csv), 그다음 BIS 값을 씁니다.",
            "src": f"{srcs} (보조 BIS WS_CBPOL)",
        },
    }


# ---------------------------------------------------------------------------- daily series

def daily_payload(mv, rk, h):
    d = mv.dropna(subset=["price"])
    real = d["price"] / d["mvrv"]
    risk = rk["risk"].reindex(d.index)
    out = {
        "start": dstr(d.index[0]),  # continuous days from here (Coin Metrics has no gaps)
        "price": [_r(v, 2 if v >= 1 else 4) for v in d["price"]],
        "mvrv": [_r(v, 4) for v in d["mvrv"]],
        "real": [_r(v, 2 if v >= 1 else 4) for v in real],
        "risk": [_r(v, 1) for v in risk],
    }
    if h is not None:
        out["holders"] = [[dstr(t), _r(r.lth, 2), _r(r.sth, 2)] for t, r in h.iterrows()]
    return out


def _continuous(idx):
    return len(idx) == (idx[-1] - idx[0]).days + 1


# ---------------------------------------------------------------------------- entry

def build(summary_rows=None):
    mv, h = onchain.history()
    if mv is None:
        raise RuntimeError("Coin Metrics 캐시 없음 (python -m engine.fetch 먼저)")
    mv = mv.dropna(subset=["price", "mvrv"])
    if not _continuous(mv.index):
        mv = mv.asfreq("D").ffill()
    rt, rinfo = rates.load()
    rk = risk_series(mv)
    live = next((r["price"] for r in (summary_rows or []) if r["symbol"] == "BTC"), None)
    carry_card, carry_payload = carry_parts(rt, mv)
    out = {
        "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "asof": dstr(mv.index[-1]),
        "sources": {
            "coinmetrics": source_info("coinmetrics", SRC_CM, mv.index[-1], _fetched(os.path.join(onchain.HIST_DIR, "mvrv.csv"))),
            "holders": source_info("holders", SRC_BG, h.dropna(how="all").index[-1] if h is not None else None,
                                   _fetched(os.path.join(onchain.HIST_DIR, "holders.csv"))),
            "rates": source_info("rates", "FRED, 한국은행 ECOS, 수동 입력, BIS",
                                 max(i["last_date"] for i in rinfo.values()) if rinfo else None, rates.fetched_at()),
            "carry": source_info("carry", "FRED DGS2, 일본 재무성, Yahoo Finance, Nasdaq, Inc. via FRED",
                                 carry_card["date"] if carry_card else None, carry.fetched_at()),
        },
        "ma": ma_card(summary_rows),
        "mvrv": mvrv_card(mv),
        "realized": realized_card(mv),
        "risk": risk_card(rk),
        "holders": holders_card(h, mv, live) if h is not None else None,
        "roi": roi_card(mv, rt, rinfo),
        "rates": rates_card(rt, rinfo) if rinfo and set(rates.COUNTRIES) <= set(rinfo) else None,
        "carry": carry_card,
        "daily": daily_payload(mv, rk, h),
    }
    out["_carry_payload"] = carry_payload   # written to carry.json by build.py, not into indicators.json
    return out


def jpy_daily_close():
    """USD/JPY daily closes from the MA Desk cache (closed days only), indexed by date."""
    from .fetch import load_cached
    df = load_cached("JPY", "1d")
    if df is None or df.empty:
        return None
    s = df["close"].copy()
    s.index = s.index.tz_convert(None).normalize() if s.index.tz is not None else s.index.normalize()
    today = pd.Timestamp.now(tz="UTC").tz_convert(None).normalize()
    return s[s.index < today]


def carry_parts(rt, mv):
    try:
        return carry.build(rt, jpy_daily_close(), mv["price"].dropna())
    except Exception as e:  # noqa: BLE001 - a broken carry card must not stop the other cards
        print(f"carry   실패: {e}")
        return None, None


def hand_texts(ind):
    """Every sentence the page writes in the handwriting font (for the glyph test)."""
    out = []
    for k in ("ma", "mvrv", "realized", "risk", "holders", "roi", "rates", "carry"):
        c = ind.get(k) or {}
        if c.get("hand"):
            out.append(c["hand"])
        memo = (c.get("detail") or {}).get("memo")
        if memo:
            out.append(memo)
    return out


def check_hand(ind):
    bad = [(t, sorted(set(t) & NO_HAND)) for t in hand_texts(ind) if set(t) & NO_HAND]
    if bad:
        raise ValueError(f"손글씨 문장에 글꼴에 없는 기호: {bad}")
