"""Support/resistance proximity: daily MA 21/120/224/365 within ±2%, weekly MA120 within ±3%."""
import math

from . import config as C


def proximity(price: float, daily, weekly) -> list[dict]:
    """daily/weekly: indicator frames. Returns one row per watched MA (near or not)."""
    rows = []
    for tf, frame, mas, pct in (("1d", daily, C.NEAR_DAILY_MAS, C.NEAR_DAILY_PCT),
                                ("1w", weekly, C.NEAR_WEEKLY_MAS, C.NEAR_WEEKLY_PCT)):
        for n in mas:
            v = frame[f"ma{n}"].iloc[-1] if frame is not None and len(frame) else math.nan
            if not math.isfinite(v):
                rows.append({"tf": tf, "ma": n, "value": None, "dist_pct": None, "near": False,
                             "band_pct": pct, "note": "데이터 부족"})
                continue
            dist = (price - v) / v * 100
            rows.append({"tf": tf, "ma": n, "value": float(v), "dist_pct": round(dist, 2),
                         "near": abs(dist) <= pct, "band_pct": pct,
                         "side": "above" if price >= v else "below"})
    return rows
