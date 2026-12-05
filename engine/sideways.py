"""How 4H sideways stretches ended (RULES.md 횡보 분석).

A sideways run = consecutive 4H bars whose MA-spread trend state (matrend.classify) is sideways.
It ends when an up or down trend stretch starts. For each finished run we record, at fixed checkpoints
(6/12/24/48/96 bars into the run), which way a set of simple signals pointed, using only data
known at that bar. Pooling all symbols, each signal's hit rate tells whether it said anything
about the breakout direction. For the current run we show those signals and the base rates.
"""
import numpy as np

CHECKPOINTS = (6, 12, 24, 48, 96)
MIN_ACC = 55.0   # a signal votes only when it was right at least this often
MIN_N = 30       # ... on at least this many past runs
SIGNALS = {
    "d_state": "일봉 추세 구간",
    "d_align": "일봉 7·21·60 배열",
    "w_state": "주봉 추세 구간",
    "ma224": "가격이 4시간봉 224선 위/아래",
    "slope60": "4시간봉 60선 기울기",
    "range_pos": "횡보 구간 안 위치(위쪽 1/3·아래쪽 1/3)",
    "align4": "4시간봉 7·21·60 배열(시도)",
    "rsi": "4시간봉 RSI 55 위·45 아래",
}
BUCKETS = ((6, 12), (12, 24), (24, 48), (48, 96), (96, 10**9))


class _A:
    def __init__(self, f, reg, ctx):
        self.c, self.h, self.l = f["close"].to_numpy(), f["high"].to_numpy(), f["low"].to_numpy()
        self.ma224, self.rsi = f["ma224"].to_numpy(), f["rsi"].to_numpy()
        self.st, self.al, self.slope = reg["state"].to_numpy(), reg["align"].to_numpy(), reg["slope_atr"].to_numpy()
        self.ctx = {k: ctx[k].to_numpy() if k in ctx else np.zeros(len(f), int) for k in ("d_state", "d_align", "w_state")}
        self.n = len(self.c)


def _signals(A, a, i):
    """Signals at bar i for a run that started at bar a."""
    sg = {k: int(A.ctx[k][i]) for k in ("d_state", "d_align", "w_state")}
    m = A.ma224[i]
    sg["ma224"] = 0 if not np.isfinite(m) else (1 if A.c[i] > m else -1)
    s = A.slope[i]
    sg["slope60"] = 0 if not np.isfinite(s) or abs(s) < 0.05 else (1 if s > 0 else -1)
    hi, lo = A.h[a:i + 1].max(), A.l[a:i + 1].min()
    pos = (A.c[i] - lo) / (hi - lo) if hi > lo else 0.5
    sg["range_pos"] = 1 if pos > 2 / 3 else -1 if pos < 1 / 3 else 0
    sg["align4"] = int(A.al[i])
    r = A.rsi[i]
    sg["rsi"] = 0 if not np.isfinite(r) else (1 if r > 55 else -1 if r < 45 else 0)
    return sg


def runs(f, reg, ctx):
    """(finished runs, current run or None). A run record: start, length, out (+1/-1), sig {L: {...}}."""
    A = _A(f, reg, ctx)
    done, cur, t = [], None, 0
    while t < A.n:
        if A.st[t] != 0:
            t += 1
            continue
        a = t
        while t < A.n and A.st[t] == 0:
            t += 1
        rec = {"start": a, "length": t - a,
               "sig": {L: _signals(A, a, a + L - 1) for L in CHECKPOINTS if a + L - 1 < t}}
        if a == 0:
            continue  # started before the data: its true length is unknown
        if t < A.n:
            rec["out"] = int(A.st[t])
            done.append(rec)
        else:
            rec["now"] = _signals(A, a, A.n - 1)
            rec["hi"], rec["lo"] = float(A.h[a:].max()), float(A.l[a:].min())
            cur = rec
    return done, cur


def _base(recs, n_now):
    sub = [r for r in recs if r["length"] >= n_now]
    up = sum(r["out"] == 1 for r in sub)
    left = np.array([r["length"] - n_now for r in sub]) if sub else np.array([])
    return {"n": len(sub), "up": up, "down": len(sub) - up,
            "up_pct": round(up / len(sub) * 100, 1) if sub else None,
            "left_med": int(np.median(left)) if len(left) else None,
            "left_p25": int(np.percentile(left, 25)) if len(left) else None,
            "left_p75": int(np.percentile(left, 75)) if len(left) else None}


def accuracy(recs, L):
    out = {}
    for k in SIGNALS:
        votes = [(r["sig"][L][k], r["out"]) for r in recs if L in r["sig"] and r["sig"][L][k] != 0]
        hit = sum(v == o for v, o in votes)
        out[k] = {"n": len(votes), "acc": round(hit / len(votes) * 100, 1) if votes else None}
    return out


def by_length(recs):
    rows = []
    for lo, hi in BUCKETS:
        sub = [r for r in recs if lo <= r["length"] < hi]
        up = sum(r["out"] == 1 for r in sub)
        rows.append({"range": [lo, hi if hi < 10**9 else None], "n": len(sub), "up": up, "down": len(sub) - up})
    return rows


def summarize(all_recs, sym_recs, cur, min_len=6):
    """Page block. all_recs: finished runs of every symbol; sym_recs: this symbol's; cur: current run."""
    all_recs = [r for r in all_recs if r["length"] >= min_len]
    sym_recs = [r for r in sym_recs if r["length"] >= min_len]
    out = {"checkpoints": list(CHECKPOINTS), "by_length": {"all": by_length(all_recs), "symbol": by_length(sym_recs)},
           "min_acc": MIN_ACC, "active": cur is not None}
    if cur is None:
        return out
    n_now = cur["length"]
    L = max([c for c in CHECKPOINTS if c <= n_now], default=CHECKPOINTS[0])
    acc = accuracy(all_recs, L)
    sig = []
    up = down = 0
    for k, name in SIGNALS.items():
        v, a = cur["now"][k], acc[k]
        votes = a["acc"] is not None and a["acc"] >= MIN_ACC and a["n"] >= MIN_N and v != 0
        if votes:
            up, down = up + (v == 1), down + (v == -1)
        sig.append({"key": k, "name": name, "now": v, "acc": a["acc"], "n": a["n"], "votes": bool(votes)})
    out.update({
        "bars": n_now, "checkpoint": L, "hi": cur["hi"], "lo": cur["lo"], "start_i": cur["start"],
        "base": {"all": _base(all_recs, n_now), "symbol": _base(sym_recs, n_now)},
        "signals": sig, "vote": {"up": up, "down": down},
    })
    return out
