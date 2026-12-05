"""RSI 14 divergence (RULES.md §4).

- Pivot low/high: the bar's low (high) is the extreme of the 5 bars on each side.
- Pairs of pivots 8..80 bars apart.
- Bullish: price low lower, RSI low higher, first RSI <= 25 (oversold only).
- Bearish: price high higher, RSI high lower, first RSI >= 75 (overbought only).
- A divergence becomes known 5 bars after its second pivot (the pivot needs 5 bars on the right).
- Life after confirmation: 'active' until RSI gets back to 50 ('done': it has done its job) or
  DIV_MAX_AGE bars pass without that ('expired'). Only active divergences count as evidence.
For each second pivot only the most recent qualifying first pivot is used.
"""
import numpy as np
import pandas as pd

from . import config as C


def pivots(values: np.ndarray, k: int, kind: str) -> list[int]:
    """Indices i where values[i] is the min ('low') or max ('high') of [i-k, i+k].
    Ties: the earliest bar of a flat extreme wins (strict on the left side)."""
    idx = []
    for i in range(k, len(values) - k):
        v = values[i]
        left, right = values[i - k:i], values[i + 1:i + k + 1]
        if kind == "low" and v < left.min() and v <= right.min():
            idx.append(i)
        elif kind == "high" and v > left.max() and v >= right.max():
            idx.append(i)
    return idx


def lifecycle(d, rsi, tf):
    """Adds status (active | done | expired), end_life_i (bar it stopped counting) and age."""
    ci, n = d["confirmed_i"], len(rsi)
    sgn = 1 if d["type"] == "bull" else -1
    limit = C.DIV_MAX_AGE.get(tf, 30)
    for j in range(ci, min(n, ci + limit + 1)):
        if (rsi[j] - C.DIV_DONE_RSI) * sgn >= 0:
            d.update(status="done", end_life_i=j)
            break
    else:
        if ci + limit < n:
            d.update(status="expired", end_life_i=ci + limit)
        else:
            d.update(status="active", end_life_i=None)
    d["age"] = (d["end_life_i"] if d["end_life_i"] is not None else n - 1) - ci
    d["max_age"] = limit
    return d


def find(df: pd.DataFrame, tf: str = "4h") -> list[dict]:
    """df needs low, high, rsi. Returns divergences sorted by confirmation time, with status."""
    k = C.DIV_PIVOT
    rsi = df["rsi"].to_numpy()
    times = df.index
    out = []
    for kind, col, cmp_price, cmp_rsi, rsi_ok in (
        ("bull", "low", np.less, np.greater, lambda r: r <= C.DIV_BULL_RSI_MAX),
        ("bear", "high", np.greater, np.less, lambda r: r >= C.DIV_BEAR_RSI_MIN),
    ):
        price = df[col].to_numpy()
        piv = [i for i in pivots(price, k, "low" if kind == "bull" else "high") if np.isfinite(rsi[i])]
        for j, p2 in enumerate(piv):
            for p1 in reversed(piv[:j]):
                gap = p2 - p1
                if gap < C.DIV_MIN_GAP:
                    continue
                if gap > C.DIV_MAX_GAP:
                    break
                if cmp_price(price[p2], price[p1]) and cmp_rsi(rsi[p2], rsi[p1]) and rsi_ok(rsi[p1]):
                    out.append({
                        "type": kind,
                        "start": times[p1], "end": times[p2],
                        "confirmed": times[p2 + k],
                        "start_i": p1, "end_i": p2, "confirmed_i": p2 + k,
                        "price1": float(price[p1]), "price2": float(price[p2]),
                        "rsi1": round(float(rsi[p1]), 1), "rsi2": round(float(rsi[p2]), 1),
                    })
                    break
    for d in out:
        lifecycle(d, rsi, tf)
        d["end_life"] = times[d["end_life_i"]] if d["end_life_i"] is not None else None
    return sorted(out, key=lambda d: d["confirmed_i"])


OPP_WINDOW_X = 2  # opposite extreme (bull: RSI 75, bear: RSI 25) counted within 2x the expiry window


def history_stats(divs, df, tf="4h"):
    """Per finished divergence: did RSI reach 50 (its job), did it reach the opposite extreme,
    and the return of a trade in its direction (bull = long, bear = short) from the confirmation
    close to the close where it ended (RSI 50 reached or expired). Fees not included."""
    c = df["close"].to_numpy()
    rsi = df["rsi"].to_numpy()
    win = C.DIV_MAX_AGE.get(tf, 30) * OPP_WINDOW_X
    rows = []
    for d in divs:
        if d["status"] == "active":
            continue
        sgn = 1 if d["type"] == "bull" else -1
        ci, j = d["confirmed_i"], d["end_life_i"]
        seg = rsi[ci:ci + win + 1]
        opp = bool(np.any(seg >= C.DIV_BEAR_RSI_MIN)) if sgn == 1 else bool(np.any(seg <= C.DIV_BULL_RSI_MAX))
        rows.append({"type": d["type"], "status": d["status"], "opp": opp,
                     "ret": float((c[j] / c[ci] - 1) * 100 * sgn)})
    return rows


def record_summary(rows):
    """Table row (pooled or one symbol)."""
    if not rows:
        return {"n": 0}
    r = np.array([x["ret"] for x in rows])
    return {"n": len(rows),
            "done_pct": round(sum(x["status"] == "done" for x in rows) / len(rows) * 100, 1),
            "opp_pct": round(sum(x["opp"] for x in rows) / len(rows) * 100, 1),
            "ret_avg": round(float(r.mean()), 2),
            "win_pct": round(float((r > 0).mean() * 100), 1)}
