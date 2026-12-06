"""Trend after sideways, with take-profit at the next resistance moving average (the user's setup).

Story, long side (short side is the mirror image):
  1. 4H is sideways (not confirmed), then 7·21·60 alignment gets confirmed (regime.py).
  2. Entry: at the close of the confirmation bar ("confirm"), or after a pullback to MA21 /
     the top of the sideways range followed by a candle closing back above it ("pullback").
  3. Take-profit = the nearest *meaningful* resistance among 4H MA60/120/224/365, daily and
     weekly MA60/120/224/365. Averages squeezed inside the sideways band (closer than
     `min_dist_atr` x ATR to the entry) are skipped, so the next one up counts. Averages lying
     within `cluster_pct` of each other count as one resistance (its near edge is used).
     The target follows that average bar by bar (dynamic), as the user checks it every candle.
  4. Stop below the sideways range / below MA60 / ATR multiple. One trade per confirmation.

No lookahead: a level used inside bar j is the value known at the close of bar j-1 (daily and
weekly values come from bars already closed by then). Stop first when both are hit in a bar.
"""
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


FEE = 0.0005  # per side (fee + slippage)
# averages that count as take-profit resistance / support, per timeframe
LEVEL_MAS = {"4h": (120, 224, 365), "1d": (21, 60, 120, 224, 365), "1w": (21, 60, 120, 224, 365)}
LEVEL_TEXT = "4시간봉 120·224·365선, 일봉·주봉 21·60·120·224·365선"
TF_KO = {"4h": "4시간봉", "1d": "일봉", "1w": "주봉"}
SETS = {"4h": ("4h",), "4h1d": ("4h", "1d"), "4h1d1w": ("4h", "1d", "1w"), "1d1w": ("1d", "1w")}


@dataclass(frozen=True)
class Params:
    min_sideways: int = 12        # sideways bars before the confirmation
    entry: str = "confirm"        # confirm | pullback (to MA21) | pb_range (to the range edge)
    confirm_within: int = 6       # pullback entries: bars for the confirming candle after the touch
    max_wait: int = 60            # pullback entries: touch must come within this many bars
    stop: str = "range"           # range (range edge / pullback extreme -0.25ATR) | ma60 (-0.5ATR) | atr
    stop_atr: float = 2.0
    levels: str = "4h1d1w"        # which timeframes' averages count as targets (SETS)
    min_dist_atr: float = 1.0     # averages closer than this to the entry are skipped (squeezed)
    cluster_pct: float = 1.5      # averages within this % of the nearest one form one resistance
    min_rr: float = 1.0           # skip the trade when target distance / stop distance is below this
    no_target: str = "skip"       # skip | r3 (fixed 3R when no average lies ahead)
    swings: str = "none"          # none | fallback | always: daily swing highs/lows as targets too
    dynamic: bool = True          # target follows the average every bar (False = fixed at entry)
    htf: str = "none"             # none | daily_not_opp | daily_conf
    max_hold: int = 120           # bars, then exit at close
    side: str = "both"            # both | long
    struct: str = "none"          # none | same | not_opp: 판단 근거 2 trend stretch (matrend) at entry

    def label(self):
        return (f"횡보≥{self.min_sideways} · 진입 {self.entry} · 손절 {self.stop} · 목표 {self.levels} "
                f"(≥{self.min_dist_atr}ATR, 묶음 {self.cluster_pct}%, RR≥{self.min_rr}, 없으면 {self.no_target}"
                f"{', 고정' if not self.dynamic else ''}, 일봉 고저점 {self.swings}) · 상위 {self.htf} · {self.side} · 구조 {self.struct}")


# Chosen with research/trend_research.py (5,832 settings, ranked on the train period, then
# required to stay positive on the last 365 days with an equal or higher win rate). See RULES.md.
# 2026-12: entry only when the 판단 근거 2 trend stretch (MA spread, matrend) points the same way.
# 2026-12-06: 판단 근거 2 now uses Supertrend direction; with it 'not against' (not_opp) beats 'same'
# (131 trades +0.37R +48R vs 68 +0.36R +24R; research/trend_filter_research.py).
# research/ma_trend_research.py: train 60 trades 53% +0.46R / test 31 45% +0.54R, against
# 79 53% +0.37R / 56 52% +0.38R without the filter.
CHOSEN = Params(min_sideways=30, entry="confirm", stop="atr", stop_atr=2.0, levels="4h1d1w",
                min_dist_atr=1.0, cluster_pct=1.5, min_rr=0.5, no_target="r3", htf="none", struct="not_opp")


def htf_values(f4: pd.DataFrame, fh: pd.DataFrame, delta: str, cols) -> pd.DataFrame:
    """Values of `cols` from the higher timeframe bar last *closed* at each 4H close."""
    d = fh[list(cols)].copy()
    d.index = fh.index + pd.Timedelta(delta)
    d.index.name = "t"
    left = pd.DataFrame({"t": f4.index + pd.Timedelta("4h")})
    m = pd.merge_asof(left, d.reset_index().sort_values("t"), on="t", direction="backward")
    m.index = f4.index
    return m[list(cols)]


def level_table(f4, f1d=None, f1w=None, reg1d=None, reg1w=None):
    """DataFrame on the 4H index: '4h_ma120' … '1w_ma365' (LEVEL_MAS) plus 'd_state'/'d_align'/'w_state'/'w_align'."""
    out = pd.DataFrame(index=f4.index)
    for n in LEVEL_MAS["4h"]:
        out[f"4h_ma{n}"] = f4[f"ma{n}"]
    for tf, fh, delta in (("1d", f1d, "1D"), ("1w", f1w, "7D")):
        if fh is None:
            continue
        v = htf_values(f4, fh, delta, [f"ma{n}" for n in LEVEL_MAS[tf]])
        for n in LEVEL_MAS[tf]:
            out[f"{tf}_ma{n}"] = v[f"ma{n}"]
    if reg1d is not None and f1d is not None:
        r = reg1d[["state", "align"]].copy()
        r.index = f1d.index
        v = htf_values(f4, r, "1D", ["state", "align"]).fillna(0).astype(int)
        out["d_state"], out["d_align"] = v["state"], v["align"]
    if reg1w is not None and f1w is not None:
        r = reg1w[["state", "align"]].copy()
        r.index = f1w.index
        v = htf_values(f4, r, "7D", ["state", "align"]).fillna(0).astype(int)
        out["w_state"], out["w_align"] = v["state"], v["align"]
    if f1d is not None:
        out.attrs["swings"] = daily_swings(f4, f1d)
    return out


SWING_K = 5          # daily swing: highest/lowest of k days on each side
SWING_DAYS = 365     # only swings from the last year count


def daily_swings(f4, f1d, k=SWING_K):
    """Daily swing highs/lows as (4H index from which it is known, price, date), sorted by time.
    A swing is known only after k more daily bars have closed."""
    h, l = f1d["high"].to_numpy(), f1d["low"].to_numpy()
    idx4 = f4.index + pd.Timedelta("4h")  # 4H close times
    out = {"hi": [], "lo": []}
    for i in range(k, len(f1d) - k):
        known = f1d.index[i + k] + pd.Timedelta("1D")
        j = int(idx4.searchsorted(known))
        if j >= len(f4):
            continue
        if h[i] == h[i - k:i + k + 1].max():
            out["hi"].append((j, float(h[i]), f1d.index[i]))
        if l[i] == l[i - k:i + k + 1].min():
            out["lo"].append((j, float(l[i]), f1d.index[i]))
    return out


def level_name(col):
    if isinstance(col, tuple):  # ("swing", price, date)
        return f"일봉 {'이전 고점' if col[0] == 'hi' else '이전 저점'}({col[2]:%y/%m/%d})"
    tf, ma = col.split("_ma")
    return f"{TF_KO[tf]} {ma}선"


def episodes(reg: pd.DataFrame):
    """Confirmed stretches: dicts with start, end (exclusive), direction, sideways bars before."""
    st = reg["state"].to_numpy()
    side = reg["sideways_len"].to_numpy()
    out, t, n = [], 0, len(st)
    while t < n:
        if st[t] != 0 and (t == 0 or st[t - 1] != st[t]):
            d, s, e = st[t], t, t
            while e < n and st[e] == d:
                e += 1
            out.append({"start": s, "end": e, "dir": int(d), "sideways": int(side[s - 1]) if s else 0})
            t = e
        else:
            t += 1
    return out


class _Arrays:
    def __init__(self, f, reg, lv):
        self.o, self.h, self.l, self.c = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
        self.ma21, self.ma60, self.atr = f["ma21"].to_numpy(), f["ma60"].to_numpy(), f["atr"].to_numpy()
        self.st = reg["state"].to_numpy()
        self.n = len(self.c)
        self.cols = [c for c in lv.columns if "_ma" in c]
        self.L = lv[self.cols].to_numpy(dtype=float)
        self.d_state = lv["d_state"].to_numpy() if "d_state" in lv else np.zeros(self.n, int)
        self.s_state = lv["s_state"].to_numpy() if "s_state" in lv else np.zeros(self.n, int)
        self.swings = lv.attrs.get("swings", {"hi": [], "lo": []})
        self.times = f.index


def _swing_cands(A, k, d):
    """Swings known at bar k from the last SWING_DAYS: resistances (d=1) or supports (d=-1)."""
    lim = A.times[k] - pd.Timedelta(days=SWING_DAYS)
    key = "hi" if d == 1 else "lo"
    return [(v, (key, v, t)) for j, v, t in A.swings[key] if j <= k and t >= lim]


def pick_target(A, k, d, entry, p, after=None):
    """Nearest meaningful resistance (support for shorts) at bar k beyond the entry.
    Returns (member column indexes, value) or (None, None)."""
    tfs = SETS[p.levels]
    vals = A.L[k]
    gap = p.min_dist_atr * A.atr[k]
    floor = entry + d * gap
    if after is not None:  # e.g. beyond the sideways range edge as well
        floor = max(floor, after) if d == 1 else min(floor, after)
    beyond = lambda v: (v > floor) if d == 1 else (v < floor)
    cand = [(v, j) for j, (col, v) in enumerate(zip(A.cols, vals))
            if col.split("_")[0] in tfs and np.isfinite(v) and beyond(v)]
    if p.swings == "always" or (p.swings == "fallback" and not cand):
        cand += [(v, ref) for v, ref in _swing_cands(A, k, d) if beyond(v)]
    if not cand:
        return None, None
    cand.sort(key=lambda x: x[0] * d)
    first = cand[0][0]
    members = [j for v, j in cand if abs(v - first) / first * 100 <= p.cluster_pct]
    return members, float(first)


def _edge(A, k, members, d):
    v = np.array([m[1] if isinstance(m, tuple) else A.L[k, m] for m in members], dtype=float)
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    return float(v.min() if d == 1 else v.max())


def _col(A, m):
    return m if isinstance(m, tuple) else A.cols[m]


def run_episode(A: _Arrays, ep: dict, p: Params) -> dict:
    o, h, l, c, atr, st, n = A.o, A.h, A.l, A.c, A.atr, A.st, A.n
    d, s, e = ep["dir"], ep["start"], ep["end"]
    side = ep["sideways"]
    rs = max(0, s - max(side, 1))
    rng_hi, rng_lo = float(h[rs:s].max()), float(l[rs:s].min())
    base = {"dir": d, "confirm_i": s, "sideways": side, "range_hi": rng_hi, "range_lo": rng_lo, "range_start_i": rs}
    if side < p.min_sideways or not np.isfinite(atr[s]):
        return {**base, "stage": "skip", "why": f"확정 전 횡보 {side}봉 (기준 {p.min_sideways}봉 이상)"}
    if p.side == "long" and d != 1:
        return {**base, "stage": "skip", "why": "매수만 보는 설정"}
    stop_at = min(e, n)
    edge = rng_hi if d == 1 else rng_lo

    if p.entry == "confirm":
        ent_i, ext = s, (l[s] if d == 1 else h[s])
    else:
        touch = None
        for t in range(s + 1, min(stop_at, s + p.max_wait)):
            lv = A.ma21[t - 1] if p.entry == "pullback" else edge
            if (l[t] <= lv) if d == 1 else (h[t] >= lv):
                touch = t
                break
        if touch is None:
            if e == n and n - 1 - s < p.max_wait:
                return {**base, "stage": "wait_touch", "why": "되돌림 대기"}
            return {**base, "stage": "no_entry", "why": "되돌림 없이 끝남"}
        base["touch_i"] = touch
        ent_i = None
        for q in range(touch, min(touch + p.confirm_within, stop_at)):
            lv = A.ma21[q] if p.entry == "pullback" else edge
            if (c[q] > o[q] and c[q] > lv) if d == 1 else (c[q] < o[q] and c[q] < lv):
                ent_i = q
                break
        if ent_i is None:
            if e == n and n - 1 < touch + p.confirm_within - 1:
                return {**base, "stage": "wait_confirm", "why": "되돌림 뒤 확인 봉 대기"}
            return {**base, "stage": "no_entry", "why": f"닿은 뒤 {p.confirm_within}봉 안에 확인 봉 없음"}
        ext = l[touch:ent_i + 1].min() if d == 1 else h[touch:ent_i + 1].max()

    entry, a = float(c[ent_i]), atr[ent_i]
    if p.htf == "daily_conf" and A.d_state[ent_i] != d:
        return {**base, "stage": "no_entry", "why": "일봉이 같은 방향으로 확정되지 않음", "entry_i": ent_i}
    if p.struct == "same" and A.s_state[ent_i] != d:
        return {**base, "stage": "no_entry", "why": "추세 구간(근거 2)이 같은 방향이 아님", "entry_i": ent_i}
    if p.struct == "not_opp" and A.s_state[ent_i] == -d:
        return {**base, "stage": "no_entry", "why": "추세 구간(근거 2)이 반대 방향", "entry_i": ent_i}
    if p.htf == "daily_not_opp" and A.d_state[ent_i] == -d:
        return {**base, "stage": "no_entry", "why": "일봉이 반대 방향으로 확정", "entry_i": ent_i}
    if p.stop == "range":
        ref = (rng_lo if d == 1 else rng_hi) if p.entry == "confirm" else ext
        stop = ref - d * 0.25 * a
    elif p.stop == "ma60":
        stop = A.ma60[ent_i] - d * 0.5 * a
    else:
        stop = entry - d * p.stop_atr * a
    risk = (entry - stop) * d
    if not np.isfinite(risk) or risk <= 0:
        return {**base, "stage": "no_entry", "why": "손절 위치가 진입가 반대편", "entry_i": ent_i}
    members, tgt = pick_target(A, ent_i, d, entry, p)
    fixed = None
    if members is None:
        if p.no_target == "skip":
            return {**base, "stage": "no_entry", "why": "진입가 너머에 목표가 될 이평선이 없음", "entry_i": ent_i}
        fixed = entry + d * 3 * risk
        tgt = fixed
    rr = (tgt - entry) * d / risk
    if rr < p.min_rr:
        return {**base, "stage": "no_entry", "why": f"목표까지 손익비 {rr:.1f} (기준 {p.min_rr} 이상)", "entry_i": ent_i,
                "entry": entry, "stop": float(stop), "target": tgt, "target_cols": [_col(A, j) for j in members or []]}
    trade = {**base, "entry_i": ent_i, "entry": entry, "stop": float(stop), "risk": float(risk),
             "target0": float(tgt), "rr0": float(rr), "target_cols": [_col(A, j) for j in members or []]}

    for j in range(ent_i + 1, min(ent_i + p.max_hold + 1, n)):
        if fixed is not None or not p.dynamic:
            t_j = tgt
        else:
            t_j = _edge(A, j - 1, members, d)
            if t_j is None:
                t_j = tgt
        if (l[j] <= stop) if d == 1 else (h[j] >= stop):
            return _close(trade, "loss", stop, j, t_j)
        if (h[j] >= t_j) if d == 1 else (l[j] <= t_j):
            px = max(t_j, o[j]) if d == 1 else min(t_j, o[j])  # gap through the target: filled at open
            return _close(trade, "win", px, j, t_j)
    if ent_i + p.max_hold < n:
        j = ent_i + p.max_hold
        return _close(trade, "timeout", c[j], j, None)
    t_now = tgt if (fixed is not None or not p.dynamic) else (_edge(A, n - 1, members, d) or tgt)
    return {**trade, "stage": "open", "target": float(t_now), "last_close": float(c[-1]),
            "r_now": float(((c[-1] - entry) * d - FEE * (entry + c[-1])) / risk)}


def _close(trade, result, px, j, t_j):
    r = ((px - trade["entry"]) * trade["dir"] - FEE * (trade["entry"] + px)) / trade["risk"]
    if result == "win" and r <= 0:
        result = "scratch"  # the average came down to the entry: exited at it with ~no gain
    return {**trade, "stage": "closed", "result": result, "exit": float(px), "exit_i": j, "r": float(r),
            "target": float(t_j) if t_j is not None else None}


def simulate(f, reg, lv, p: Params):
    A = _Arrays(f, reg, lv)
    return [x for x in (run_episode(A, ep, p) for ep in episodes(reg)) if x["stage"] == "closed"]


def live(f, reg, lv, p: Params):
    A = _Arrays(f, reg, lv)
    eps = episodes(reg)
    if not eps:
        return None
    res = run_episode(A, eps[-1], p)
    res["ongoing"] = eps[-1]["end"] == A.n
    return res


def ladder(f, lv, price, p: Params, k=None):
    """Resistances above and supports below the price at bar k (default last), averages within
    cluster_pct merged into one row. For the page."""
    k = len(f) - 1 if k is None else k
    rows = []
    for col in [c for c in lv.columns if "_ma" in c and c.split("_")[0] in SETS["4h1d1w"]]:
        v = lv[col].iat[k]
        if np.isfinite(v):
            rows.append((float(v), col))
    if True:  # swings are always listed for reference, even when not used as targets
        A = _Arrays(f, pd.DataFrame({"state": np.zeros(len(f), int)}, index=f.index), lv)
        rows += [(v, ref) for v, ref in _swing_cands(A, k, 1) if v > price]
        rows += [(v, ref) for v, ref in _swing_cands(A, k, -1) if v < price]
    out = {}
    for d, key in ((1, "above"), (-1, "below")):
        side = sorted([r for r in rows if (r[0] > price) == (d == 1)], key=lambda r: r[0] * d)
        groups = []
        for v, col in side:
            if groups and abs(v - groups[-1]["value"]) / groups[-1]["value"] * 100 <= p.cluster_pct:
                groups[-1]["names"].append(level_name(col))
                groups[-1]["cols"].append(col if isinstance(col, str) else "swing")
            else:
                groups.append({"value": v, "names": [level_name(col)], "cols": [col if isinstance(col, str) else "swing"],
                               "pct": round((v - price) / price * 100, 2)})
        out[key] = groups[:6]
    return out


def stats(trades):
    if not trades:
        return {"n": 0, "win": 0, "loss": 0, "timeout": 0, "scratch": 0, "win_rate": None, "avg_r": None,
                "pf": None, "total_r": 0}
    r = np.array([t["r"] for t in trades])
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    return {
        "n": len(trades),
        "win": sum(t["result"] == "win" for t in trades),
        "loss": sum(t["result"] == "loss" for t in trades),
        "timeout": sum(t["result"] == "timeout" for t in trades),
        "scratch": sum(t["result"] == "scratch" for t in trades),
        "win_rate": round(float(np.mean(r > 0)) * 100, 1),
        "avg_r": round(float(r.mean()), 3),
        "pf": round(float(gains / losses), 2) if losses > 0 else None,
        "total_r": round(float(r.sum()), 1),
    }


def params_dict(p: Params):
    return {**asdict(p), "level_text": LEVEL_TEXT}
