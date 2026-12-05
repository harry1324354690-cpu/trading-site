"""Search the 'trend after sideways, take profit at the next resistance average' setup.

    python -m research.trend_research
Train = before the last 365 days, test = the last 365 days. Settings are ranked on train only.
Prints per-half-year win rate for the best candidates so a declining edge is visible.
"""
import itertools
import sys
import time

import numpy as np
import pandas as pd

from engine import config as C
from engine import regime
from engine.fetch import load_cached
from engine.indicators import add_indicators
from engine.trend import Params, level_table, simulate, stats


def load_all():
    data = {}
    for sym in C.SYMBOLS:
        f = add_indicators(load_cached(sym, "4h"))
        fd = add_indicators(load_cached(sym, "1d"))
        fw = add_indicators(load_cached(sym, "1w"))
        r = regime.analyze(f)
        rd = regime.analyze(fd)
        data[sym] = (f, r, level_table(f, fd, fw, rd))
    return data


def run(data, p):
    out = []
    for sym, (f, reg, lv) in data.items():
        cut = f.index[-1] - pd.Timedelta(days=365)
        warm = f.index[min(len(f) - 1, 365)]  # 4H MA365 needs 365 bars
        for t in simulate(f, reg, lv, p):
            tm = f.index[t["entry_i"]]
            if tm < warm:
                continue
            t["sym"], t["time"], t["test"] = sym, tm, tm >= cut
            out.append(t)
    return out


def half_years(trades):
    if not trades:
        return ""
    df = pd.DataFrame({"t": [t["time"] for t in trades], "r": [t["r"] for t in trades]})
    df["h"] = df.t.dt.year.astype(str) + np.where(df.t.dt.month <= 6, "H1", "H2")
    g = df.groupby("h").r.agg(n="size", w=lambda x: (x > 0).mean() * 100, a="mean")
    return " | ".join(f"{i} {int(r.n)}회 {r.w:.0f}% {r.a:+.2f}R" for i, r in g.iterrows())


def fmt(s):
    if not s["n"]:
        return "거래 0"
    return (f"n={s['n']:>3} 승률 {s['win_rate']:>5}% 평균 {s['avg_r']:+.2f}R PF {s['pf']} "
            f"(목표 {s['win']}/손절 {s['loss']}/시간 {s['timeout']}/본전 {s['scratch']})")


GRID = dict(
    min_sideways=[0, 12, 24, 48],
    entry=["confirm", "pullback", "pb_range"],
    stop=["range", "ma60", "atr"],
    levels=["4h1d", "4h1d1w"],
    min_dist_atr=[1.0, 2.0],
    min_rr=[0.5, 1.0],
    no_target=["skip", "r3"],
    htf=["none", "daily_conf"],
)


def main():
    t0 = time.time()
    data = load_all()
    print("기간:", {s: f"{v[0].index[365]:%Y-%m}~" for s, v in data.items()})
    base = Params()
    rows = []
    keys = list(GRID)
    for vals in itertools.product(*GRID.values()):
        p = Params(**{**base.__dict__, **dict(zip(keys, vals))})
        tr = run(data, p)
        a = stats([t for t in tr if not t["test"]])
        b = stats([t for t in tr if t["test"]])
        rows.append({**p.__dict__, "trn": a["n"], "trw": a["win_rate"], "tra": a["avg_r"],
                     "ten": b["n"], "tew": b["win_rate"], "tea": b["avg_r"]})
    df = pd.DataFrame(rows)
    df.to_csv("research/trend_grid.csv", index=False)
    print(f"{len(df)} 조합, {time.time() - t0:.0f}초")
    ok = df[(df.trn >= 30) & (df.ten >= 15)]
    print("\n=== 선택지별 효과 (학습 평균R / 검증 평균R / 학습 승률 / 검증 승률 중앙값) ===")
    for k in keys:
        g = ok.groupby(k)[["tra", "tea", "trw", "tew"]].median()
        print(f" {k}: " + " | ".join(f"{i}: {r.tra:+.2f}/{r.tea:+.2f} R, {r.trw:.0f}/{r.tew:.0f}%" for i, r in g.iterrows()))
    print(f"\n학습·검증 모두 평균 +0.1R 이상: {int(((ok.tra > .1) & (ok.tea > .1)).sum())} / {len(ok)}")
    for name, col in (("학습 평균 R", "tra"), ("학습 승률(평균R>0 중)", "trw")):
        sub = ok if col == "tra" else ok[ok.tra > 0.1]
        print(f"\n=== {name} 상위 10 ===")
        for _, r in sub.sort_values(col, ascending=False).head(10).iterrows():
            p = Params(**{k: r[k] for k in Params.__dataclass_fields__})
            tr = run(data, p)
            print(f" {p.label()}\n   학습 n={r.trn} {r.trw}% {r.tra:+.2f}R | 검증 n={r.ten} {r.tew}% {r.tea:+.2f}R"
                  f"\n   반기별: {half_years(tr)}")


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
