"""Direction evidence: count bullish vs bearish signals (RULES.md §4 방향 근거)."""
from . import config as C
from .regime import LABEL_KO

TF_KO = {"1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉"}


def evidence(price, regimes, frames, divs, onchain=None):
    """Returns {"up": [...], "down": [...], "na": [...], "verdict": str}."""
    up, down, na = [], [], []

    def add(side, text):
        (up if side > 0 else down).append(text)

    for tf in ("1h", "4h", "1d", "1w"):
        r = regimes.get(tf)
        if r is None or not len(r):
            continue
        st = r["state"].iloc[-1]
        if st:
            add(st, f"{TF_KO[tf]} {LABEL_KO[r['label'].iloc[-1]]}")

    la = regimes["4h"]["long_align"].iloc[-1]
    if la:
        add(la, f"4시간봉 6개 이평 {'정배열' if la > 0 else '역배열'} (장기 {'상승' if la > 0 else '하락'})")

    for tf, n in (("1d", 365), ("1w", 120)):
        f = frames.get(tf)
        v = f[f"ma{n}"].iloc[-1] if f is not None and len(f) else float("nan")
        if v == v:
            add(1 if price >= v else -1, f"{TF_KO[tf]} {n}선 {'위' if price >= v else '아래'} ({v:,.6g})")
        else:
            na.append(f"{TF_KO[tf]} {n}선: 데이터 부족")

    # divergences count only while active: from oversold/overbought, RSI not yet back to 50, not expired
    for tf in ("1h", "4h", "1d", "1w"):
        for d in divs.get(tf, []):
            if d["status"] == "active":
                add(1 if d["type"] == "bull" else -1,
                    f"{TF_KO[tf]} {'상승' if d['type'] == 'bull' else '하락'} 다이버전스 진행 중 "
                    f"({d['end']:%m/%d}, {d['age']}/{d['max_age']}봉, RSI {C.DIV_DONE_RSI} 전)")

    rsi = frames["4h"]["rsi"].iloc[-1]
    if rsi > C.RSI_OVERBOUGHT:
        add(-1, f"4시간봉 RSI {rsi:.0f} 과매수 (70 초과)")
    elif rsi < C.RSI_OVERSOLD:
        add(1, f"4시간봉 RSI {rsi:.0f} 과매도 (30 미만)")

    if onchain:
        # MVRV Z is a long-term gauge: shown in the long-term section only, not counted here
        sth = onchain.get("sth_realized_price", {}).get("value")
        if sth:
            add(1 if price >= sth else -1, f"단기보유자 평단 {'위' if price >= sth else '아래'} ({sth:,.0f})")
    else:
        na.append("단기보유자 평단: 비트코인만 해당")

    if len(up) > len(down):
        verdict = "상승 근거 우세"
    elif len(down) > len(up):
        verdict = "하락 근거 우세"
    else:
        verdict = "근거 비슷 (방향 불명확)"
    return {"up": up, "down": down, "na": na, "verdict": verdict}
