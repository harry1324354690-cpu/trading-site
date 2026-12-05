"""판단 근거 2: sideways / up trend / down trend from how close the short moving averages are.

Per bar (all in ATR14 units, so it works the same on every timeframe and symbol):
  - spread = (highest - lowest of MA 7·21·60[·120]) / ATR
  - up candidate:   7 > 21 > 60 (> 120) and (MA7 - MA60) / ATR >= gap
  - down candidate: mirror
  - sideways candidate: spread <= squeeze
  - otherwise no candidate (the current state stays; with exit="align" a trend whose order
    has broken becomes a sideways candidate)
The state switches only after a candidate held `hold` bars in a row. Everything uses closed bars
only, so a stretch drawn on the chart never changes afterwards (no repainting).
"""
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

KO = {0: "횡보", 1: "상승 추세", -1: "하락 추세"}


@dataclass(frozen=True)
class MAParams:
    mas: tuple = (7, 21, 60)
    gap: float = 1.5        # trend: (MA7 - MA60) / ATR at least this
    squeeze: float = 1.0    # sideways: spread of the MAs / ATR at most this
    hold: int = 6           # bars a candidate must hold before the state changes
    exit: str = "hold"      # hold: a trend stays until another candidate | align: broken order -> sideways
    order: tuple = ()       # extra averages the trend order must include (e.g. (120,)); not in the squeeze

    def label(self):
        o = f" (+{'·'.join(map(str, self.order))} 순서)" if self.order else ""
        return (f"이평 {'·'.join(map(str, self.mas))}{o} · 추세 간격 ≥{self.gap:g} ATR · 횡보 폭 ≤{self.squeeze:g} ATR · "
                f"{self.hold}봉 유지 · 해제 {self.exit}")


def chosen():
    from . import config as C
    return MAParams(mas=tuple(C.MAT_MAS), gap=C.MAT_GAP, squeeze=C.MAT_SQUEEZE, hold=C.MAT_HOLD)


def raw_candidates(f, p: MAParams):
    m = np.vstack([f[f"ma{n}"].to_numpy(dtype=float) for n in p.mas])
    atr = f["atr"].to_numpy(dtype=float)
    ok = np.isfinite(m).all(axis=0) & np.isfinite(atr) & (atr > 0)
    mo = np.vstack([m] + [f[f"ma{n}"].to_numpy(dtype=float)[None] for n in p.order]) if p.order else m
    ok &= np.isfinite(mo).all(axis=0)
    up_ord = np.all(np.diff(mo, axis=0) < 0, axis=0)
    dn_ord = np.all(np.diff(mo, axis=0) > 0, axis=0)
    i60 = p.mas.index(60) if 60 in p.mas else len(p.mas) - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = (m[0] - m[i60]) / atr
        spread = (m.max(axis=0) - m.min(axis=0)) / atr
    cand = np.full(len(atr), 9, dtype=int)  # 9 = no candidate
    cand[ok & (spread <= p.squeeze)] = 0
    cand[ok & up_ord & (gap >= p.gap)] = 1
    cand[ok & dn_ord & (gap <= -p.gap)] = -1
    return cand, up_ord & ok, dn_ord & ok, gap, spread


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
    _, _, _, gap, spread = raw_candidates(f, p)
    times = f.index
    h, l = f["high"].to_numpy(), f["low"].to_numpy()
    boxes = [{"type": t, "start": times[a].isoformat(), "end": times[b - 1].isoformat(),
              "lo": float(l[a:b].min()), "hi": float(h[a:b].max()), "bars": b - a}
             for t, a, b in segs if b > line_from]
    g, s = gap[-1], spread[-1]
    return {
        "state": int(st[-1]), "name": KO[int(st[-1])],
        "text": describe(segs, 2) if len(segs) > 1 else describe(segs, 1),
        "bars": segs[-1][2] - segs[-1][1] if segs else 0,
        "boxes": boxes, "pivots": [],
        "gap_atr": round(float(g), 2) if np.isfinite(g) else None,
        "spread_atr": round(float(s), 2) if np.isfinite(s) else None,
        "params": {**asdict(p), "mas": list(p.mas), "order": list(p.order)},
    }
