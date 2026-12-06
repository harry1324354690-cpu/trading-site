"""Does Supertrend / Parabolic SAR fix 'falling but labelled up trend' in 판단 근거 2?

    python -m research.trend_filter_research
For each classifier (6 symbols, 4H and 1D):
  wrong  - trend bars whose last 12 bars moved more than 2 ATR against the label (what looks wrong)
  missed - bars that moved more than 4 ATR one way over the last 12 bars but are not labelled that way
  side   - share of sideways bars
  fwd    - next 24 bars move in the label's direction (ATR) on trend bars, and hit rate
  segs   - stretches per 1000 bars (flicker)
  trade  - the chosen take-profit setup with this state as the 'same direction' filter (4H, train/test)
"""
import sys

import numpy as np
import pandas as pd

from engine import config as C, matrend as M, trend
from research.ma_trend_research import load
from research.trend_research import run
from engine.fetch import load_cached
from engine.indicators import add_indicators


def supertrend(f, n=10, mult=3.0):
    h, l, c = f["high"].to_numpy(), f["low"].to_numpy(), f["close"].to_numpy()
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
    atr = pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()
    hl2 = (h + l) / 2
    up, dn = hl2 - mult * atr, hl2 + mult * atr
    d = np.ones(len(c), int)
    fu, fd = up.copy(), dn.copy()
    for i in range(1, len(c)):
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        d[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else d[i - 1]
    d[:n] = 0
    return d


def psar(f, step=0.02, mx=0.2):
    h, l = f["high"].to_numpy(), f["low"].to_numpy()
    d = np.zeros(len(h), int)
    up, sar, ep, af = True, l[0], h[0], step
    for i in range(1, len(h)):
        sar = sar + af * (ep - sar)
        if up:
            sar = min(sar, l[i - 1], l[i - 2] if i > 1 else l[i - 1])
            if l[i] < sar:
                up, sar, ep, af = False, ep, l[i], step
            elif h[i] > ep:
                ep, af = h[i], min(af + step, mx)
        else:
            sar = max(sar, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > sar:
                up, sar, ep, af = True, ep, h[i], step
            elif l[i] < ep:
                ep, af = l[i], min(af + step, mx)
        d[i] = 1 if up else -1
    return d


def squeezed(f, p):
    _, _, _, _, band, _, _ = M.measures(f, p)
    with np.errstate(invalid="ignore"):
        return band <= p.squeeze


def hold_filter(raw, hold):
    """State changes only after `raw` held `hold` bars in a row."""
    out, cur, pend, cnt = np.zeros(len(raw), int), 0, None, 0
    for i, r in enumerate(raw):
        if r == cur:
            pend, cnt = None, 0
        else:
            cnt = cnt + 1 if r == pend else 1
            pend = r
            if cnt >= hold:
                cur, pend, cnt = r, None, 0
        out[i] = cur
    return out


def classifiers(f):
    p = M.chosen()
    ma = M.classify(f, p)
    sq = squeezed(f, p)
    out = {"현재 (이평만)": ma,
           "이평 · 배열 깨지면 횡보": M.classify(f, M.MAParams(**{**p.__dict__, "exit": "align"}))}
    for n, k in ((10, 3.0), (10, 2.0), (14, 3.0), (10, 4.0)):
        st = supertrend(f, n, k)
        tag = f"ST({n},{k:g})"
        out[f"이평 + {tag} 반대면 횡보"] = np.where(ma == st, ma, 0)
        out[f"{tag} 방향, 이평 뭉치면 횡보"] = hold_filter(np.where(sq, 0, st), p.hold)
        out[f"{tag} 방향 + 이평 배열 같을 때만"] = hold_filter(
            np.where(sq, 0, np.where(M.raw_candidates(f, p)[1] & (st == 1), 1,
                                     np.where(M.raw_candidates(f, p)[2] & (st == -1), -1, 0))), p.hold)
    ps = psar(f)
    out["이평 + PSAR 반대면 횡보"] = np.where(ma == ps, ma, 0)
    out["이평 + ST(10,3)·PSAR 둘 다 같을 때"] = np.where((ma == supertrend(f)) & (ma == ps), ma, 0)
    return out


def metrics(frames, states):
    w = m = side = tot = trend_bars = segs = 0
    fwd, hit = [], []
    for s, f in frames.items():
        st = states[s]
        c, a = f["close"].to_numpy(), f["atr"].to_numpy()
        n = len(c)
        warm = np.arange(n) >= 365 if n > 800 else np.arange(n) >= 100
        r12 = np.r_[np.full(12, np.nan), c[12:] - c[:-12]] / a
        f24 = np.r_[c[24:] - c[:-24], np.full(24, np.nan)] / a
        t = warm & (st != 0) & np.isfinite(r12)
        w += (t & (st * r12 < -2)).sum()
        trend_bars += t.sum()
        big = warm & np.isfinite(r12) & (abs(r12) > 4)
        m += (big & (st != np.sign(r12))).sum()
        side += (warm & (st == 0)).sum()
        tot += big.sum()
        seg_n = warm.sum()
        segs += (np.diff(st[warm]) != 0).sum() / max(seg_n, 1) * 1000
        ok = t & np.isfinite(f24)
        fwd.append((st * f24)[ok])
    fw = np.concatenate(fwd)
    allbars = sum((np.arange(len(f)) >= (365 if len(f) > 800 else 100)).sum() for f in frames.values())
    return {"wrong%": round(w / trend_bars * 100, 1), "missed%": round(m / max(tot, 1) * 100, 1),
            "side%": round(side / allbars * 100), "fwd": round(float(fw.mean()), 2),
            "hit%": round(float((fw > 0).mean() * 100), 1), "segs/1k": round(segs / len(frames), 1)}


def trades(data, states):
    res = []
    for s, (f, r, lv) in data.items():
        lv2 = lv.copy()
        lv2["s_state"] = states[s]
        res += run({s: (f, r, lv2)}, trend.CHOSEN)
    a = trend.stats([t for t in res if not t["test"]])
    b = trend.stats([t for t in res if t["test"]])
    return f"{a['n']}회 {a['win_rate']}% {a['avg_r']:+.2f}R / {b['n']}회 {b['win_rate']}% {b['avg_r']:+.2f}R"


def main():
    data = load()
    d1 = {s: add_indicators(load_cached(s, "1d")) for s in C.SYMBOLS}
    f4 = {s: v[0] for s, v in data.items()}
    c4 = {s: classifiers(f) for s, f in f4.items()}
    c1 = {s: classifiers(f) for s, f in d1.items()}
    names = list(next(iter(c4.values())))
    for name in names:
        s4 = {s: c4[s][name] for s in f4}
        s1 = {s: c1[s][name] for s in d1}
        m4, m1 = metrics(f4, s4), metrics(d1, s1)
        print(f"\n{name}\n  4H {m4}\n  1D {m1}\n  거래(학습/검증) {trades(data, s4)}")


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
