"""Moving averages, RSI (Wilder) and ATR (Wilder)."""
import numpy as np
import pandas as pd

from . import config


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for n in config.MAS:
        out[f"ma{n}"] = out["close"].rolling(n, min_periods=n).mean()
    out["rsi"] = rsi(out["close"], config.RSI_LEN)
    out["atr"] = atr(out, config.ATR_LEN)
    return out


def _wilder(s: pd.Series, n: int) -> pd.Series:
    """Wilder smoothing seeded with the simple mean of the first n values."""
    vals = s.to_numpy(dtype="float64")
    out = np.full(len(vals), np.nan)
    valid = np.flatnonzero(~np.isnan(vals))
    if len(valid) < n:
        return pd.Series(out, index=s.index)
    start = valid[0]
    seed = start + n - 1
    out[seed] = vals[start:seed + 1].mean()
    for i in range(seed + 1, len(vals)):
        out[i] = (out[i - 1] * (n - 1) + vals[i]) / n
    return pd.Series(out, index=s.index)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    gain = _wilder(d.clip(lower=0), n)
    loss = _wilder((-d).clip(lower=0), n)
    rs = gain / loss
    r = 100 - 100 / (1 + rs)
    return r.where(loss != 0, 100.0).where(gain.notna())


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    tr.iloc[0] = df["high"].iloc[0] - df["low"].iloc[0]
    return _wilder(tr, n)


def dmi(df: pd.DataFrame, n: int = 14):
    """Wilder's Directional Movement: (+DI, -DI, ADX)."""
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    plus.iloc[0] = minus.iloc[0] = np.nan
    tr_s = atr(df, n) * 1.0
    pdi = 100 * _wilder(plus, n) / tr_s
    mdi = 100 * _wilder(minus, n) / tr_s
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    adx = _wilder(dx, n)
    return pdi, mdi, adx


def chop(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Choppiness Index (E. W. Dreiss): 100 = fully sideways, 0 = straight trend.
    Common reading: above 61.8 choppy, below 38.2 trending."""
    prev = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    rng = df["high"].rolling(n).max() - df["low"].rolling(n).min()
    return 100 * np.log10(tr.rolling(n).sum() / rng) / np.log10(n)


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> pd.Series:
    """Supertrend direction (+1 / -1), ATR(n) bands x mult around the bar midpoint."""
    a = atr(df, n).to_numpy()
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    mid = (h + l) / 2
    up_b, dn_b = mid - mult * a, mid + mult * a
    out = np.zeros(len(c), dtype=int)
    fu, fd, d = np.nan, np.nan, 1
    for i in range(len(c)):
        if not np.isfinite(a[i]):
            continue
        fu = up_b[i] if not np.isfinite(fu) or c[i - 1] < fu else max(up_b[i], fu)
        fd = dn_b[i] if not np.isfinite(fd) or c[i - 1] > fd else min(dn_b[i], fd)
        if d == 1 and c[i] < fu:
            d = -1
        elif d == -1 and c[i] > fd:
            d = 1
        out[i] = d
    return pd.Series(out, index=df.index)
