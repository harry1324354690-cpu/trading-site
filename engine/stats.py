"""Past statistics inside the symbol's own 4H history (RULES.md §4 과거 통계)."""
import numpy as np

from . import config as C


def same_state_forward(reg, close):
    """Bars with the same label as now: share rising after 24 bars and the median change.

    Neighbouring bars overlap, so 'episodes' (separate stretches of that label) is the honest
    sample size and drives the 'few samples' flag.
    """
    h = C.STATS_FORWARD_BARS
    label = reg["label"].to_numpy()
    now = label[-1]
    c = close.to_numpy()
    idx = np.flatnonzero(label[:-h] == now) if len(label) > h else np.array([], dtype=int)
    if not len(idx):
        return {"label": now, "bars": 0, "episodes": 0, "few": True, "up_ratio": None, "median_pct": None}
    rets = (c[idx + h] / c[idx] - 1) * 100
    episodes = int(1 + np.sum(np.diff(idx) > 1))
    return {
        "label": now, "forward_bars": h, "bars": int(len(idx)), "episodes": episodes,
        "few": episodes < C.STATS_MIN_EPISODES,
        "up_ratio": round(float(np.mean(rets > 0)) * 100, 1),
        "median_pct": round(float(np.median(rets)), 2),
    }
