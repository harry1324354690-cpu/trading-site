"""Search the moving-average sideways/trend classifier (engine/matrend.py).

    python -m research.ma_trend_research
For every setting (6 symbols, 4H):
  - segments: length, time share, up stretches that really rose / down that fell (net, start->end)
  - forward: next 24 bars move in ATR in the state's direction (trend bars), and size of the move
    after sideways bars vs trend bars (sideways should be followed by smaller moves)
  - trading: the chosen take-profit setup (engine/trend.py CHOSEN) with this state as the filter
    (enter only when it points the same way), and as the trigger itself (N bars sideways -> trend)
Train = before the last 365 days, test = the last 365 days.
"""
import itertools
import sys
import time

import numpy as np
import pandas as pd

from engine import config as C, regime, trend
from engine.fetch import load_cached
from engine.indicators import add_indicators
from engine.matrend import MAParams, classify, segments
from research.trend_research import run

FWD = 24


def load():
    out = {}
    for s in C.SYMBOLS:
        f = add_indicators(load_cached(s, "4h"))
        fd = add_indicators(load_cached(s, "1d"))
        fw = add_indicators(load_cached(s, "1w"))
        r = regime.analyze(f)
        lv = trend.level_table(f, fd, fw, regime.analyze(fd), regime.analyze(fw))
        out[s] = (f, r, lv)
    return out


def reg_of(f, r, st):
    side, run_ = np.zeros(len(st), int), 0
    for i, x in enumerate(st):
        run_ = 0 if x else run_ + 1
        side[i] = run_
    out = pd.DataFrame({"state": st, "sideways_len": side}, index=f.index)
    for c in ("align", "slope_atr", "gap_atr"):
        out[c] = r[c].to_numpy()
    return out


def seg_quality(data, states):
    rows, fw_dir, fw_side, fw_tr = [], [], [], []
    for s, (f, r, lv) in data.items():
        st = states[s]
        c = f["close"].to_numpy()
        a_ = f["atr"].to_numpy()
        warm = 365
        for t, a, b in segments(st):
            if b <= warm:
                continue
            a = max(a, warm)
            net = c[b - 1] / c[max(a - 1, 0)] - 1
            rows.append((t, b - a, net))
        fr = np.full(len(c), np.nan)
        fr[:-FWD] = (c[FWD:] - c[:-FWD]) / a_[:-FWD]
        idx = np.arange(len(c)) >= warm
        ok = idx & np.isfinite(fr)
        fw_dir.append((fr * st)[ok & (st != 0)])
        fw_side.append(np.abs(fr[ok & (st == 0)]))
        fw_tr.append(np.abs(fr[ok & (st != 0)]))
    q = pd.DataFrame(rows, columns=["t", "n", "net"])
    up, dn, sd = q[q.t == 1], q[q.t == -1], q[q.t == 0]
    tot = q.n.sum()
    w = lambda x, cond: (x.n * cond).sum() / max(1, x.n.sum()) * 100
    d = np.concatenate(fw_dir)
    return {
        "segs": len(q), "len_med": float(q.n.median()), "len_med_trend": float(pd.concat([up, dn]).n.median() if len(up) + len(dn) else 0),
        "share_up": up.n.sum() / tot * 100, "share_dn": dn.n.sum() / tot * 100, "share_side": sd.n.sum() / tot * 100,
        "up_ok": w(up, up.net > 0), "dn_ok": w(dn, dn.net < 0),
        "fwd_hit": float((d > 0).mean() * 100), "fwd_atr": float(d.mean()),
        "side_vs_trend": float(np.median(np.concatenate(fw_side)) / max(1e-9, np.median(np.concatenate(fw_tr)))),
    }


def trade_rows(data, states):
    out = {}
    filt = trend.CHOSEN
    tr = []
    for s, (f, r, lv) in data.items():
        lv2 = lv.copy()
        lv2["s_state"] = states[s]
        tr.append((f, r, lv2))
    def go(p, use_new_trigger):
        res = []
        for (s, _), (f, r, lv2) in zip(data.items(), tr):
            reg = reg_of(f, r, states[s]) if use_new_trigger else r
            res += [dict(t, sym=s) for t in run({s: (f, reg, lv2)}, p)]
        a = trend.stats([t for t in res if not t["test"]])
        b = trend.stats([t for t in res if t["test"]])
        return a, b
    a, b = go(filt, False)
    out["filter"] = (a, b)
    for n in (12, 24, 36):
        p = trend.Params(**{**filt.__dict__, "struct": "none", "min_sideways": n})
        out[f"trig{n}"] = go(p, True)
    return out


def grid():
    out = []
    spec = {
        "atr": dict(window=[1, 6, 12], squeeze=[1.0, 1.5, 2.0, 3.0], gap=[1.0, 1.25, 1.5, 2.0]),
        "pct": dict(window=[6, 12, 24], squeeze=[1, 2, 3, 5, 8, 10, 15], gap=[1, 2, 3, 5]),
        "q": dict(window=[6, 12, 24], squeeze=[0.1, 0.2, 0.3, 0.4], gap=[0.4, 0.5, 0.6, 0.7, 0.8]),
    }
    for mode, g in spec.items():
        for w, sq, gp, h in itertools.product(g["window"], g["squeeze"], g["gap"], [3, 6]):
            out.append(MAParams(mode=mode, window=w, squeeze=sq, gap=gp, hold=h))
    return out


def main():
    t0 = time.time()
    data = load()
    rows = []
    base = {"MA regime(근거1)": {s: v[1]["state"].to_numpy() for s, v in data.items()}}
    combos = [("base", k, v) for k, v in base.items()]
    for p in grid():
        combos.append(("ma", p, {s: classify(v[0], p) for s, v in data.items()}))
    for kind, p, states in combos:
        q = seg_quality(data, states)
        tr = trade_rows(data, states)
        row = {"name": p if kind == "base" else p.label(), **({} if kind == "base" else {k: (str(v) if k == "mas" else v) for k, v in p.__dict__.items()}), **q}
        for k, (a, b) in tr.items():
            row.update({f"{k}_trn": a["n"], f"{k}_trw": a["win_rate"], f"{k}_tra": a["avg_r"],
                        f"{k}_ten": b["n"], f"{k}_tew": b["win_rate"], f"{k}_tea": b["avg_r"]})
        rows.append(row)
    df = pd.DataFrame(rows)
    df.to_csv(f"research/ma_trend_grid{sys.argv[1] if len(sys.argv) > 1 else ''}.csv", index=False)
    print(f"{len(df)} 설정, {time.time() - t0:.0f}초")


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
