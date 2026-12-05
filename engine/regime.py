"""Market regime per bar (RULES.md §2, §4).

Labels
  UP_CONF / DOWN_CONF  확정: alignment held >= 6 bars, |MA7-MA60| >= 0.6 ATR, MA60 sloping the
                       same way, <= 3 alignment entries in the last 30 bars. All four.
  UP_TRY / DOWN_TRY    시도: 7·21·60 aligned but not confirmed (whipsaw possible).
  SIDE                 횡보: none of the above.
"Sideways" for the setup and statistics means "not confirmed" (TRY bars included).

Release of a confirmed state is looser than entry: MA7 crosses MA60 the other way, or the
alignment is missing for 3 bars in a row.
"""
import numpy as np
import pandas as pd

from . import config as C

LABEL_KO = {
    "UP_CONF": "상승 확정",
    "DOWN_CONF": "하락 확정",
    "UP_TRY": "상승 시도",
    "DOWN_TRY": "하락 시도",
    "SIDE": "횡보",
}


def _alignment(df, mas):
    """+1 when mas strictly descending (short above long), -1 when ascending, else 0."""
    cols = [df[f"ma{n}"] for n in mas]
    up = pd.Series(True, index=df.index)
    down = pd.Series(True, index=df.index)
    for a, b in zip(cols, cols[1:]):
        up &= a > b
        down &= a < b
    return up.astype(int) - down.astype(int)  # NaN comparisons are False -> 0


def _run_length(align):
    out = np.zeros(len(align), dtype=int)
    for i, v in enumerate(align):
        if v != 0:
            out[i] = out[i - 1] + 1 if i and align[i - 1] == v else 1
    return out


def analyze(df: pd.DataFrame) -> pd.DataFrame:
    """df must already have indicator columns (see indicators.add_indicators)."""
    out = pd.DataFrame(index=df.index)
    align = _alignment(df, [7, 21, 60]).to_numpy()
    out["align"] = align
    out["long_align"] = _alignment(df, C.MAS).to_numpy()
    out["run_len"] = _run_length(align)

    atr = df["atr"]
    diff760 = df["ma7"] - df["ma60"]
    out["gap_atr"] = (diff760.abs() / atr).to_numpy()
    out["slope_atr"] = ((df["ma60"] - df["ma60"].shift(C.SLOPE_LOOKBACK)) / atr).to_numpy()
    entries = (align != 0) & (align != np.roll(align, 1))
    entries[0] = align[0] != 0
    out["flips"] = pd.Series(entries.astype(int), index=df.index).rolling(C.FLIP_WINDOW, min_periods=1).sum().astype(int)
    out["spread_pct"] = ((df["ma60"] - df["ma365"]).abs() / df["ma365"] * 100).to_numpy()

    gap_ok = out["gap_atr"] >= C.CONFIRM_MIN_GAP_ATR
    calm_ok = out["flips"] <= C.FLIP_MAX
    hold_ok = out["run_len"] >= C.CONFIRM_MIN_BARS
    out["cond_up"] = (out["align"] == 1) & hold_ok & gap_ok & (out["slope_atr"] > 0) & calm_ok
    out["cond_down"] = (out["align"] == -1) & hold_ok & gap_ok & (out["slope_atr"] < 0) & calm_ok

    _state_machine(out, df)
    _score(out, diff760)
    return out


def _state_machine(out, df):
    n = len(out)
    align = out["align"].to_numpy()
    cond_up = out["cond_up"].to_numpy()
    cond_down = out["cond_down"].to_numpy()
    ma7 = df["ma7"].to_numpy()
    ma60 = df["ma60"].to_numpy()
    spread = out["spread_pct"].to_numpy()

    state = np.zeros(n, dtype=int)
    conf_age = np.full(n, -1)          # bars since the current confirmation (0 = confirmed this bar)
    sideways_len = np.zeros(n, dtype=int)  # length of the current not-confirmed run
    setup = np.zeros(n, dtype=bool)

    s, broken, age, side, setup_ok = 0, 0, -1, 0, False
    for t in range(n):
        if s != 0:
            broken = broken + 1 if align[t] != s else 0
            crossed = (ma7[t] < ma60[t]) if s == 1 else (ma7[t] > ma60[t])
            if crossed or broken >= C.RELEASE_BROKEN_BARS:
                s, broken, age, setup_ok = 0, 0, -1, False
        if s == 0:
            if cond_up[t] or cond_down[t]:
                s = 1 if cond_up[t] else -1
                age = 0
                # ★ setup check happens once, at the moment of a bullish confirmation.
                if s == 1 and side >= C.SETUP_MIN_SIDEWAYS:
                    start = t - side
                    win = spread[max(0, start - C.SETUP_SPREAD_LOOKBACK): start + 1]
                    setup_ok = bool(np.nanmax(win) >= C.SETUP_SPREAD_PCT) if np.isfinite(win).any() else False
                side = 0
            else:
                side += 1
        else:
            age += 1
        state[t] = s
        conf_age[t] = age
        sideways_len[t] = side
        setup[t] = s == 1 and setup_ok and age <= C.SETUP_MAX_BARS_AFTER

    out["state"] = state
    out["conf_age"] = conf_age
    out["sideways_len"] = sideways_len
    out["setup"] = setup
    label = np.where(state == 1, "UP_CONF", np.where(state == -1, "DOWN_CONF",
                     np.where(align == 1, "UP_TRY", np.where(align == -1, "DOWN_TRY", "SIDE"))))
    out["label"] = label


def _score(out, diff760):
    """Direction score -100..+100 = bullish points - bearish points (RULES.md §4)."""
    W = C.SCORE_WEIGHTS
    align = out["align"]
    hold = np.minimum(out["run_len"] / C.CONFIRM_MIN_BARS, 1) * W["hold"]
    gap = np.minimum(out["gap_atr"].fillna(0) / C.CONFIRM_MIN_GAP_ATR, 1) * W["gap"]
    slope = np.minimum(out["slope_atr"].abs().fillna(0) / C.SLOPE_FULL_ATR, 1) * W["slope"]
    calm = np.maximum(0, 1 - out["flips"] / (C.FLIP_MAX + 1)) * W["calm"]

    def side(sign):
        return (
            (align == sign) * (W["align"] + hold + calm)
            + (np.sign(diff760).fillna(0) == sign) * gap
            + (np.sign(out["slope_atr"]).fillna(0) == sign) * slope
            + (out["long_align"] == sign) * W["long"]
        )

    out["score_up"] = side(1).round(1)
    out["score_down"] = side(-1).round(1)
    out["score"] = (out["score_up"] - out["score_down"]).round().astype(int)
