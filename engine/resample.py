"""1h -> 4h candles on UTC 00/04/08/12/16/20 boundaries (same as Binance).

Empty buckets (weekends, holidays) are skipped, not filled.
"""
import pandas as pd

from .common import empty_frame


def to_4h(hourly: pd.DataFrame) -> pd.DataFrame:
    if hourly.empty:
        return empty_frame()
    g = hourly.resample("4h", origin="epoch", label="left", closed="left")
    out = pd.DataFrame(
        {
            "open": g["open"].first(),
            "high": g["high"].max(),
            "low": g["low"].min(),
            "close": g["close"].last(),
            "volume": g["volume"].sum(),
        }
    )
    out["hours"] = g["close"].count()
    out = out[out["hours"] > 0].drop(columns="hours")
    out.index.name = "open_time"
    return out
