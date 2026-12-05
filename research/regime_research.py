"""Compare common trend/sideways classifiers on 4H data (causal: only past bars).

    python -m research.regime_research
Quality of the segments each one draws:
  - length (the user wants longer, readable stretches)
  - up segments: price really rose start->end (share), down: fell; sideways: small net move
  - efficiency ratio |net move| / path length: trends high, sideways low
"""
import sys

import numpy as np
import pandas as pd

from engine import config as C, regime
from engine.fetch import load_cached
from engine.indicators import add_indicators, chop, dmi, supertrend


def persist(raw, k):
    """State changes only after the new raw state held k bars in a row (causal)."""
    out, cur, cand, cnt = np.zeros(len(raw), int), 0, 0, 0
    for i, r in enumerate(raw):
        if r == cur:
            cand, cnt = cur, 0
        elif r == cand:
            cnt += 1
        else:
            cand, cnt = r, 1
        if cand != cur and cnt >= k:
            cur, cnt = cand, 0
        out[i] = cur
    return out


def adx_state(f, n=14, on=25, off=20, k=3):
    pdi, mdi, adx = dmi(f, n)
    pdi, mdi, adx = pdi.to_numpy(), mdi.to_numpy(), adx.to_numpy()
    raw, cur = np.zeros(len(f), int), 0
    for i in range(len(f)):
        if not np.isfinite(adx[i]):
            continue
        d = 1 if pdi[i] > mdi[i] else -1
        if cur == 0:
            cur = d if adx[i] >= on else 0
        else:
            cur = 0 if adx[i] < off else d
        raw[i] = cur
    return persist(raw, k)


def chop_state(f, n=14, hi=61.8, lo=38.2, k=3, dir_ma=60):
    ch = chop(f, n).to_numpy()
    ma = f[f"ma{dir_ma}"].to_numpy()
    c = f["close"].to_numpy()
    raw, cur = np.zeros(len(f), int), 0
    for i in range(len(f)):
        if not np.isfinite(ch[i]) or not np.isfinite(ma[i]):
            continue
        d = 1 if c[i] > ma[i] else -1
        if cur == 0 and ch[i] < lo:
            cur = d
        elif cur != 0 and (ch[i] > hi or d != cur):
            cur = 0
        raw[i] = cur
    return persist(raw, k)


def st_adx_state(f, k=3, gate=20):
    st = supertrend(f, 10, 3).to_numpy()
    _, _, adx = dmi(f, 14)
    adx = adx.to_numpy()
    raw = np.where(np.isfinite(adx) & (adx >= gate), st, 0)
    return persist(raw, k)


def segments(st):
    out, s = [], 0
    for i in range(1, len(st) + 1):
        if i == len(st) or st[i] != st[s]:
            out.append((int(st[s]), s, i))
            s = i
    return out


def quality(f, st):
    c = f["close"].to_numpy()
    rows = []
    for t, a, b in segments(st):
        if b - a < 2:
            rows.append((t, b - a, 0.0, 0.0))
            continue
        net = c[b - 1] / c[max(a - 1, 0)] - 1
        path = np.abs(np.diff(np.log(c[max(a - 1, 0):b]))).sum()
        rows.append((t, b - a, net, abs(np.log(1 + net)) / path if path else 0))
    return pd.DataFrame(rows, columns=["t", "n", "net", "er"])


CANDS = {
    "현재: 이평 배열 확정(regime)": lambda f: regime.analyze(f)["state"].to_numpy(),
    "ADX14 25/20 + 3봉 유지": lambda f: adx_state(f, 14, 25, 20, 3),
    "ADX14 25/20 + 6봉 유지": lambda f: adx_state(f, 14, 25, 20, 6),
    "ADX14 30/20 + 6봉 유지": lambda f: adx_state(f, 14, 30, 20, 6),
    "ADX28 25/20 + 6봉 유지": lambda f: adx_state(f, 28, 25, 20, 6),
    "CHOP14 38.2/61.8 + 60선 방향 + 3봉": lambda f: chop_state(f, 14, 61.8, 38.2, 3, 60),
    "CHOP28 45/55 + 60선 방향 + 6봉": lambda f: chop_state(f, 28, 55, 45, 6, 60),
    "Supertrend(10,3) + ADX≥20 + 6봉": lambda f: st_adx_state(f, 6, 20),
    "Supertrend(10,3) + ADX≥25 + 6봉": lambda f: st_adx_state(f, 6, 25),
}


def main():
    data = {s: add_indicators(load_cached(s, "4h")) for s in C.SYMBOLS}
    for name, fn in CANDS.items():
        q = pd.concat([quality(f, fn(f)) for f in data.values()])
        q = q[q.n >= 1]
        tot = q.n.sum()
        up, dn, sd = q[q.t == 1], q[q.t == -1], q[q.t == 0]
        print(f"{name}\n  구간 {len(q)}개 · 길이 중간값 {q.n.median():.0f}봉 (평균 {q.n.mean():.0f}) · "
              f"시간 비중 상승 {up.n.sum()/tot*100:.0f}% 하락 {dn.n.sum()/tot*100:.0f}% 횡보 {sd.n.sum()/tot*100:.0f}%")
        print(f"  상승 구간 중 실제 상승 {(up.net > 0).mean()*100:.0f}% (가중 {(up.n*(up.net>0)).sum()/up.n.sum()*100:.0f}%) · "
              f"하락 구간 중 실제 하락 {(dn.net < 0).mean()*100:.0f}% (가중 {(dn.n*(dn.net<0)).sum()/dn.n.sum()*100:.0f}%)")
        print(f"  효율(ER) 중간값: 상승 {up.er.median():.2f} 하락 {dn.er.median():.2f} 횡보 {sd.er.median():.2f} · "
              f"횡보 구간 순변동 중간값 {sd.net.abs().median()*100:.1f}% · 추세 구간 순변동 중간값 {pd.concat([up,dn]).net.abs().median()*100:.1f}%")


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()

