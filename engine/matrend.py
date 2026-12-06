"""판단 근거 2: sideways / up trend / down trend.

method "st" (chosen): direction = Supertrend(st_len, st_mult); sideways when 7·21·60 are bunched
(band below `squeeze`), whatever the Supertrend says. method "ma": the older MA-only rule below.
The MA-only rule lagged: 13-15% of its trend bars were moving 2+ ATR against the label over the
last 12 bars and it missed ~30% of big moves (research/trend_filter_research.py).

  - band = how far apart 7·21·60 have been over the last `window` bars (highest of the three minus
    lowest of the three over that window)
  - gap  = MA7 - MA60
  - sideways candidate: band small; up candidate: 7 > 21 > 60 and gap large; down: mirror
  - otherwise no candidate and the current state stays
Units (`mode`):
  atr - band and gap in ATR14
  pct - band and gap in % of price
  q   - compared with this symbol/timeframe's own history: band at most its `squeeze` quantile,
        |gap| at least its `gap` quantile (expanding window, so only past bars are used)
The state switches only after a candidate held `hold` bars in a row. Closed bars only, so a stretch
drawn on the chart never changes afterwards. Strength per trend bar: stronger when the 7–60 gap is
wider than STRENGTH_BARS bars ago and MA7 moves with the trend over STRENGTH_SLOPE bars; otherwise weaker.
"""
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

KO = {0: "횡보", 1: "상승 추세", -1: "하락 추세"}
STRENGTH_BARS = 6
STRENGTH_HOLD = 2
STRENGTH_SLOPE = 3   # MA7 moving against the trend over this many bars = weaker, whatever the gap
Q_MIN_BARS = 300
UNIT = {"atr": "ATR", "pct": "%", "q": "분위"}


@dataclass(frozen=True)
class MAParams:
    mas: tuple = (7, 21, 60)
    gap: float = 1.5        # trend: MA7-MA60 at least this (ATR / % / quantile of |gap|)
    squeeze: float = 1.0    # sideways: band at most this (ATR / % / quantile of band)
    hold: int = 6           # bars a candidate must hold before the state changes
    exit: str = "hold"
    mode: str = "atr"
    window: int = 1         # bars the band is measured over
    method: str = "ma"      # ma: direction from MA order + gap | st: direction from Supertrend
    st_len: int = 10
    st_mult: float = 2.0

    def label(self):
        u = UNIT[self.mode]
        if self.method == "st":
            return (f"[st] 슈퍼트렌드({self.st_len},{self.st_mult:g}) 방향 · {self.window}봉 동안 7·21·60 폭 "
                    f"≤{self.squeeze:g}{u} → 횡보 · {self.hold}봉 유지")
        return (f"[{self.mode}] {self.window}봉 동안 7·21·60 폭 ≤{self.squeeze:g}{u} → 횡보 · "
                f"7–60 간격 ≥{self.gap:g}{u} → 추세 · {self.hold}봉 유지")


def chosen():
    from . import config as C
    return MAParams(mas=tuple(C.MAT_MAS), gap=C.MAT_GAP, squeeze=C.MAT_SQUEEZE, hold=C.MAT_HOLD,
                    mode=C.MAT_MODE, window=C.MAT_WINDOW, method=C.MAT_METHOD, st_len=C.MAT_ST_LEN,
                    st_mult=C.MAT_ST_MULT)


def supertrend(f, n=10, mult=2.0):
    """+1 / -1 per bar (0 before n bars). Bands = (high+low)/2 -/+ mult x ATR(n, Wilder-style EMA);
    the lower band only rises and the upper only falls while price stays on their side, and the
    direction flips when the close crosses the band of the bar before."""
    h, l, c = (f[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    atr = pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()
    hl2 = (h + l) / 2
    up, dn = hl2 - mult * atr, hl2 + mult * atr
    d = np.ones(len(c), dtype=int)
    fu, fd = up.copy(), dn.copy()
    for i in range(1, len(c)):
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        d[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else d[i - 1]
    d[:n] = 0
    return d


def measures(f, p: MAParams):
    """(ok, up order, down order, gap, band) in the units of p.mode, plus gap and band in %."""
    m = np.vstack([f[f"ma{n}"].to_numpy(dtype=float) for n in p.mas])
    c = f["close"].to_numpy(dtype=float)
    atr = f["atr"].to_numpy(dtype=float)
    ok = np.isfinite(m).all(axis=0) & np.isfinite(atr) & (atr > 0)
    up_ord = np.all(np.diff(m, axis=0) < 0, axis=0) & ok
    dn_ord = np.all(np.diff(m, axis=0) > 0, axis=0) & ok
    i60 = p.mas.index(60) if 60 in p.mas else len(p.mas) - 1
    hi = pd.Series(m.max(axis=0)).rolling(p.window, min_periods=p.window).max().to_numpy()
    lo = pd.Series(m.min(axis=0)).rolling(p.window, min_periods=p.window).min().to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        gap_pct = (m[0] - m[i60]) / c * 100
        band_pct = (hi - lo) / c * 100
        if p.mode == "atr":
            gap, band = (m[0] - m[i60]) / atr, (hi - lo) / atr
        else:
            gap, band = gap_pct, band_pct
    return ok, up_ord, dn_ord, gap, band, gap_pct, band_pct


def raw_candidates(f, p: MAParams):
    ok, up_ord, dn_ord, gap, band, gap_pct, band_pct = measures(f, p)
    if p.method == "st":
        with np.errstate(invalid="ignore"):
            side = ok & (band <= p.squeeze)
        st = supertrend(f, p.st_len, p.st_mult)
        cand = np.where(side, 0, np.where(st == 0, 9, st))
        return cand, up_ord, dn_ord, gap, band
    if p.mode == "q":
        thr_s = pd.Series(band).expanding(Q_MIN_BARS).quantile(p.squeeze).to_numpy()
        thr_g = pd.Series(np.abs(gap)).expanding(Q_MIN_BARS).quantile(p.gap).to_numpy()
    else:
        thr_s, thr_g = np.full(len(gap), p.squeeze), np.full(len(gap), p.gap)
    with np.errstate(invalid="ignore"):
        side = ok & (band <= thr_s)
        up = up_ord & (gap >= thr_g)
        dn = dn_ord & (-gap >= thr_g)
    cand = np.full(len(gap), 9, dtype=int)  # 9 = no candidate
    cand[side] = 0
    cand[up] = 1
    cand[dn] = -1
    return cand, up_ord, dn_ord, gap, band


def strength(f, st, p: MAParams):
    """Per bar: 0 sideways, 1 trend weakening, 2 trend strengthening.
    Strengthening = the 7–60 gap in the trend's direction at least its value STRENGTH_BARS ago and
    MA7 not moving against the trend over STRENGTH_SLOPE bars (so a sharp counter move turns it
    weaker at once). A change must hold STRENGTH_HOLD bars so the shading does not flicker."""
    _, _, _, _, _, gap_pct, _ = measures(f, p)
    a = np.where(st == 0, np.abs(gap_pct), gap_pct * st)
    prev = pd.Series(a).shift(STRENGTH_BARS).to_numpy()
    m7 = f[f"ma{p.mas[0]}"]
    slope = (m7 - m7.shift(STRENGTH_SLOPE)).to_numpy()
    with np.errstate(invalid="ignore"):
        against = np.where(st == 1, slope < 0, np.where(st == -1, slope > 0, False))
        raw = ((a >= prev) & ~against).astype(int)
    lv, cur, cand, cnt = np.zeros(len(a), dtype=int), raw[0], raw[0], 0
    for i, r in enumerate(raw):
        if r == cur:
            cnt = 0
        elif r == cand:
            cnt += 1
        else:
            cand, cnt = r, 1
        if cand != cur and cnt >= STRENGTH_HOLD:
            cur, cnt = cand, 0
        lv[i] = cur
    return np.where(st == 0, 0, lv + 1)


def classify(f, p: MAParams = None):
    """State per bar (+1 / -1 / 0), known at that bar's close."""
    p = p or chosen()
    cand, up_ord, dn_ord, _, _ = raw_candidates(f, p)
    out = np.zeros(len(cand), dtype=int)
    cur, pend, cnt = 0, None, 0
    for i, c in enumerate(cand):
        if c == 9 and p.exit == "align" and cur != 0 and not (up_ord[i] if cur == 1 else dn_ord[i]):
            c = 0
        if c == 9 or c == cur:
            pend, cnt = None, 0
        else:
            cnt = cnt + 1 if c == pend else 1
            pend = c
            if cnt >= p.hold:
                cur, pend, cnt = c, None, 0
        out[i] = cur
    return out


def segments(st):
    out, s = [], 0
    for i in range(1, len(st) + 1):
        if i == len(st) or st[i] != st[s]:
            out.append((int(st[s]), s, i))
            s = i
    return out


def describe(segs, k=2):
    """'64봉 횡보 → 23봉째 상승 추세' from the last k stretches (the last one is running)."""
    last = segs[-k:]
    parts = [f"{b - a}봉 {KO[t]}" for t, a, b in last[:-1]]
    t, a, b = last[-1]
    parts.append(f"{b - a}봉째 {KO[t]}")
    return " → ".join(parts)


def reg_frame(f, reg_ma, p: MAParams = None):
    """Regime-like frame (state, sideways_len) keeping the columns other modules read."""
    st = classify(f, p)
    side, run = np.zeros(len(st), dtype=int), 0
    for i, s in enumerate(st):
        run = 0 if s else run + 1
        side[i] = run
    out = pd.DataFrame({"state": st, "sideways_len": side}, index=f.index)
    for col in ("align", "slope_atr", "gap_atr"):
        out[col] = reg_ma[col].to_numpy()
    return out


def summary(f, p: MAParams = None, line_from=0):
    """Everything the page needs for one timeframe."""
    p = p or chosen()
    st = classify(f, p)
    segs = segments(st)
    lv = strength(f, st, p)
    _, _, _, _, _, gap_pct, band_pct = measures(f, p)
    times = f.index
    h, l = f["high"].to_numpy(), f["low"].to_numpy()
    boxes = [{"type": t, "start": times[a].isoformat(), "end": times[b - 1].isoformat(),
              "lo": float(l[a:b].min()), "hi": float(h[a:b].max()), "bars": b - a,
              "lv": "".join(map(str, lv[max(a, line_from):b]))}
             for t, a, b in segs if b > line_from]
    g, s = gap_pct[-1], band_pct[-1]
    atr_pct = float(f["atr"].iloc[-1] / f["close"].iloc[-1] * 100)
    cur = int(st[-1])
    return {
        "state": cur, "name": KO[cur],
        "text": describe(segs, 2) if len(segs) > 1 else describe(segs, 1),
        "bars": segs[-1][2] - segs[-1][1] if segs else 0,
        "strength": ("" if cur == 0 else "강해지는 중" if lv[-1] == 2 else "약해지는 중"),
        "boxes": boxes,
        "gap_pct": round(float(g), 2) if np.isfinite(g) else None,
        "band_pct": round(float(s), 2) if np.isfinite(s) else None,
        # thresholds in % of price for this symbol/timeframe right now
        "squeeze_pct": round(p.squeeze * atr_pct, 2) if p.mode == "atr" else p.squeeze,
        "gap_thr_pct": round(p.gap * atr_pct, 2) if p.mode == "atr" else p.gap,
        "method": p.method,
        "params": {**asdict(p), "mas": list(p.mas)},
    }
