"""Buy / sell review zones, stop and first target (RULES.md §4 매수 구간·손절·목표).

Buy side (sell side mirrors it):
  1. Collect evidence levels within 20% below the price.
       daily/weekly MA 2 · bullish divergence low 2 · 4H swing high/low 1.5 · holder cost 1.5 · 4H MA 1
  2. Group levels that sit close together (zone width <= max(0.8% of price, 0.7 x 4H ATR)).
  3. Best zone = highest score (tie: closest to price). Entry = zone middle.
  4. Stop = zone low - 1 x 4H ATR. Target = low edge of the first resistance zone above the price
     scoring >= 2. R/R = (target - entry) / (entry - stop).
"""
from . import config as C
from .divergence import pivots

P = C.ZONE_POINTS


def collect_levels(frames, divs, holders):
    """frames: {tf: indicator frame}; divs: {tf: [divergence]}; holders: {label: price}."""
    lv = []
    for tf in ("1d", "1w"):
        f = frames.get(tf)
        if f is None or not len(f):
            continue
        for n in C.MAS:
            v = f[f"ma{n}"].iloc[-1]
            if v == v:  # not NaN
                lv.append({"price": float(v), "kind": "htf_ma", "label": f"{'일봉' if tf == '1d' else '주봉'} {n}선", "points": P["htf_ma"]})
    f4 = frames["4h"]
    for n in C.MAS:
        v = f4[f"ma{n}"].iloc[-1]
        if v == v:
            lv.append({"price": float(v), "kind": "ma_4h", "label": f"4H {n}선", "points": P["ma_4h"]})
    first = len(f4) - C.ZONE_SWING_LOOKBACK
    for kind, col in (("low", "low"), ("high", "high")):
        vals = f4[col].to_numpy()
        for i in pivots(vals, C.DIV_PIVOT, kind):
            if i >= first:
                lv.append({"price": float(vals[i]), "kind": "swing",
                           "label": f"4H 최근 {'저점' if kind == 'low' else '고점'} ({f4.index[i]:%m/%d %H시})",
                           "points": P["swing"]})
    for tf in C.ZONE_DIV_TFS:
        for d in divs.get(tf, []):
            if d["status"] == "active":  # a divergence that has done its job is no longer a level
                name = "상승 다이버전스 저점" if d["type"] == "bull" else "하락 다이버전스 고점"
                lv.append({"price": d["price2"], "kind": "divergence", "div": d["type"],
                           "label": f"{tf.upper()} {name} ({d['end']:%m/%d})", "points": P["divergence"]})
    for label, v in holders.items():
        if v:
            lv.append({"price": float(v), "kind": "holder", "label": label, "points": P["holder"]})
    return lv


def cluster(levels, width, descending):
    """Greedy grouping starting from the level closest to the price."""
    zones = []
    for l in sorted(levels, key=lambda x: x["price"], reverse=descending):
        z = zones[-1] if zones else None
        if z and abs(z["anchor"] - l["price"]) <= width:
            z["items"].append(l)
        else:
            zones.append({"anchor": l["price"], "items": [l]})
    out = []
    for z in zones:
        prices = [i["price"] for i in z["items"]]
        lo, hi = min(prices), max(prices)
        out.append({
            "lo": lo, "hi": hi, "mid": (lo + hi) / 2,
            "score": round(sum(i["points"] for i in z["items"]), 1),
            "items": [{"label": i["label"], "price": i["price"], "points": i["points"]} for i in z["items"]],
        })
    return out


def rr_label(rr):
    if rr is None:
        return "계산 불가"
    return "좋음" if rr >= C.RR_GOOD else "보통" if rr >= C.RR_OK else "불리"


def build(price, atr4h, frames, divs, holders):
    levels = collect_levels(frames, divs, holders)
    rng = C.ZONE_RANGE_PCT / 100
    width = max(price * C.ZONE_WIDTH_PCT / 100, atr4h * C.ZONE_WIDTH_ATR)
    below = [l for l in levels if price * (1 - rng) <= l["price"] < price and l.get("div") != "bear"]
    above = [l for l in levels if price < l["price"] <= price * (1 + rng) and l.get("div") != "bull"]
    supports = cluster(below, width, descending=True)    # nearest first
    resists = cluster(above, width, descending=False)    # nearest first

    def best(zs):
        return max(zs, key=lambda z: (z["score"], -abs(z["mid"] - price))) if zs else None

    buy = sell = None
    b = best(supports)
    if b:
        stop = b["lo"] - C.STOP_ATR * atr4h
        tz = next((z for z in resists if z["score"] >= C.ZONE_TARGET_MIN_SCORE), None)
        target = tz["lo"] if tz else None
        rr = (target - b["mid"]) / (b["mid"] - stop) if target else None
        buy = {"zone": b, "entry": b["mid"], "stop": stop, "target": target,
               "rr": round(rr, 2) if rr is not None else None, "rr_label": rr_label(rr),
               "note": None if tz else f"위 {C.ZONE_RANGE_PCT:g}% 안에 점수 {C.ZONE_TARGET_MIN_SCORE:g} 이상 저항 없음"}
    s = best(resists)
    if s:
        stop = s["hi"] + C.STOP_ATR * atr4h
        tz = next((z for z in supports if z["score"] >= C.ZONE_TARGET_MIN_SCORE), None)
        target = tz["hi"] if tz else None
        rr = (s["mid"] - target) / (stop - s["mid"]) if target else None
        sell = {"zone": s, "entry": s["mid"], "stop": stop, "target": target,
                "rr": round(rr, 2) if rr is not None else None, "rr_label": rr_label(rr),
                "note": None if tz else f"아래 {C.ZONE_RANGE_PCT:g}% 안에 점수 {C.ZONE_TARGET_MIN_SCORE:g} 이상 지지 없음"}
    notes = {
        "buy": None if buy else f"현재가 아래 {C.ZONE_RANGE_PCT:g}% 안에 지지 근거 없음",
        "sell": None if sell else f"현재가 위 {C.ZONE_RANGE_PCT:g}% 안에 저항 근거 없음",
    }
    return {"width": width, "supports": supports, "resistances": resists, "buy": buy, "sell": sell, "notes": notes}
