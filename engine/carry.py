"""Board card "금리 차 · 엔/달러": US-Japan 2-year yield spread against USD/JPY.

Data (free, once a day into data/cache/carry/):
- US 2-year: FRED DGS2 (API with FRED_API_KEY, else the keyless fredgraph CSV)
- Japan 2-year: Ministry of Finance JGB yield CSVs (jgbcm_all.csv up to last month + jgbcm.csv this month,
  Shift-JIS, Japanese era dates such as R8.12.1)
- Nasdaq Composite: FRED NASDAQCOM (Nasdaq, Inc. via FRED), shown as a % line only
- USD/JPY: the MA Desk daily cache (JPY_1d), BTC: Coin Metrics price; policy spread: rates.py

build() returns the card for indicators.json and the daily series for site/data/carry.json (detail view only).
"""
import io
import os
import re

import numpy as np
import pandas as pd

from . import config as C
from .common import FetchError, http_get_json, http_get_text

DIR = os.path.join(C.CACHE_DIR, "carry")
FILES = {"us2y": "us2y.csv", "jp2y": "jp2y.csv", "nasdaq": "nasdaq.csv"}
SRC = {"us2y": "FRED DGS2", "jp2y": "일본 재무성 국채금리", "nasdaq": "Nasdaq, Inc. via FRED (NASDAQCOM)"}
ERA = {"M": 1867, "T": 1911, "S": 1925, "H": 1988, "R": 2018}


def _path(name):
    return os.path.join(DIR, name)


def _age_hours(name):
    p = _path(name + ".fetched")
    if not os.path.exists(p) or not os.path.exists(_path(name)):
        return 1e9
    with open(p, encoding="utf-8") as f:
        return (pd.Timestamp.now(tz="UTC") - pd.Timestamp(f.read().split("\n")[0].strip())).total_seconds() / 3600


def fetched_at():
    ts = []
    for n in FILES.values():
        p = _path(n + ".fetched")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                ts.append(f.read().split("\n")[0].strip())
    return max(ts, key=pd.Timestamp) if ts else None


def _save(s, key, via):
    os.makedirs(DIR, exist_ok=True)
    s.rename(key).to_frame().to_csv(_path(FILES[key]), index_label="date")
    with open(_path(FILES[key] + ".fetched"), "w", encoding="utf-8") as f:
        f.write(pd.Timestamp.now(tz="UTC").isoformat() + "\n" + via)


def load(key):
    p = _path(FILES[key])
    if not os.path.exists(p):
        return None
    return pd.read_csv(p, index_col=0, parse_dates=True)[key].dropna()


# ---------------------------------------------------------------------------- parsers

def era_date(text):
    """'R8.12.1' -> 2026-12-01, 'H31.4.30' -> 2019-04-30."""
    m = re.fullmatch(r"([MTSHR])(\d+)\.(\d+)\.(\d+)", text.strip())
    if not m:
        return None
    return pd.Timestamp(ERA[m.group(1)] + int(m.group(2)), int(m.group(3)), int(m.group(4)))


def parse_mof_csv(raw):
    """MOF JGB CSV (bytes or str) -> Series of the 2-year yield by date."""
    text = raw.decode("shift_jis", errors="replace") if isinstance(raw, bytes) else raw
    out = {}
    for line in text.splitlines():
        cells = line.split(",")
        if len(cells) < 3:
            continue
        d = era_date(cells[0])
        if d is None:
            continue
        try:
            out[d] = float(cells[2])          # columns: 基準日, 1年, 2年, ...
        except ValueError:
            continue                          # '-' = no quote
    s = pd.Series(out, dtype="float64").sort_index()
    s.index.name = "date"
    return s


def parse_fred_csv(text, sid):
    d = pd.read_csv(io.StringIO(text), na_values=["."])
    d = d.rename(columns={d.columns[0]: "date"})
    s = pd.Series(pd.to_numeric(d[sid], errors="coerce").values, index=pd.to_datetime(d["date"])).dropna()
    if s.empty:
        raise ValueError(f"FRED {sid}: no rows")
    return s


# ---------------------------------------------------------------------------- downloads

def _hide(msg, key):
    return str(msg).replace(key, "***") if key else str(msg)


def _fred(sid):
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        try:
            j = http_get_json(C.FRED_API_URL, {"series_id": sid, "api_key": key, "file_type": "json",
                                               "observation_start": C.CARRY_FRED_START})
            obs = j.get("observations") or []
            s = pd.to_numeric(pd.Series({pd.Timestamp(o["date"]): o["value"] for o in obs}), errors="coerce").dropna()
            if not s.empty:
                return s.sort_index(), "FRED API"
        except (FetchError, ValueError, KeyError) as e:
            print(f"carry  FRED API {sid} 실패, CSV로: {_hide(e, key)[:150]}")
    text = http_get_text(C.FRED_CSV_URL, {"id": sid, "cosd": C.CARRY_FRED_START})
    return parse_fred_csv(text, sid), "FRED CSV"


def _mof():
    import requests
    parts = []
    for url in (C.MOF_JGB_ALL_URL, C.MOF_JGB_CUR_URL):
        r = requests.get(url, timeout=C.HTTP_TIMEOUT, headers={"User-Agent": C.USER_AGENT})
        if r.status_code != 200:
            raise FetchError(f"{url} -> HTTP {r.status_code}")
        parts.append(parse_mof_csv(r.content))
    s = pd.concat(parts)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    if s.empty:
        raise ValueError("MOF: no rows")
    return s


def fetch(force=False):
    """Download what is due (once a day each). Returns {key: message}; a failure keeps the cache."""
    msgs = {}
    jobs = {"us2y": lambda: _fred(C.CARRY_FRED["us2y"]), "nasdaq": lambda: _fred(C.CARRY_FRED["nasdaq"]),
            "jp2y": lambda: (_mof(), "MOF")}
    for key, job in jobs.items():
        if not force and _age_hours(FILES[key]) < C.CARRY_MAX_AGE_HOURS:
            msgs[key] = "cache"
            continue
        try:
            s, via = job()
            _save(s, key, via)
            msgs[key] = f"{via} {s.index[-1]:%Y-%m-%d}"
        except Exception as e:  # noqa: BLE001 - any source problem: keep the previous file
            msgs[key] = f"실패, 이전 값 사용 ({str(e)[:160]})"
    return msgs


# ---------------------------------------------------------------------------- calculations

def daily(s, start, end, fill=C.CARRY_FILL_DAYS):
    """Business-day series -> calendar days start..end, carrying a value at most `fill` days."""
    idx = pd.date_range(start, end, freq="D")
    s = s[~s.index.duplicated(keep="last")].reindex(idx)
    return s.ffill(limit=fill) if fill > 0 else s


def drop_runs(spread, drop=C.CARRY_DROP, days=C.CARRY_DROP_DAYS, gap=C.CARRY_EVENT_GAP_DAYS):
    """Episodes where the spread is at least `drop` below its high of the last `days` days.

    spread: calendar-day Series. Returns list of (start, end); runs less than `gap` days apart merge."""
    s = spread.dropna()
    if s.empty:
        return []
    high = s.rolling(f"{days}D").max()
    mask = (s - high) <= -drop + 1e-9
    out = []
    grp = (mask != mask.shift()).cumsum()
    for _, part in mask[mask].groupby(grp[mask]):
        a, b = part.index[0], part.index[-1]
        if out and (a - out[-1][1]).days <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def after_changes(jpy, starts, days=C.CARRY_AFTER_DAYS):
    """USD/JPY % change from each episode start to N days later (None if not reached yet)."""
    s = jpy.dropna()
    last = s.index[-1]
    rows = []
    for a in starts:
        base = s.loc[:a]
        if base.empty:
            continue
        b0 = float(base.iloc[-1])
        row = {"start": a}
        for n in days:
            t = a + pd.Timedelta(days=n)
            row[n] = None if t > last else round((float(s.loc[:t].iloc[-1]) / b0 - 1) * 100, 2)
        rows.append(row)
    return rows


def corr_recent(spread, jpy, days=C.CARRY_CORR_DAYS):
    """Correlation of daily changes (spread in %p, USD/JPY in %) over the last `days` calendar days,
    on days both markets quoted."""
    j = pd.concat([spread.rename("s"), jpy.rename("j")], axis=1).dropna()
    j = j.loc[j.index[-1] - pd.Timedelta(days=days):]
    d = pd.DataFrame({"s": j["s"].diff(), "j": j["j"].pct_change()}).dropna()
    if len(d) < 20 or d["s"].std() == 0 or d["j"].std() == 0:
        return None, len(d)
    return float(np.corrcoef(d["s"], d["j"])[0, 1]), len(d)


def signed(v, nd=2, unit="%p"):
    t = f"{abs(v):.{nd}f}"
    return ("-" if v < 0 and float(t) != 0 else "+") + t + unit


def mood(ds, dj):
    """60-day spread change (%p) and USD/JPY change (%) -> (hand sentence, same direction?)"""
    if abs(ds) < 0.05 and abs(dj) < 1:
        return "금리 차도 엔/달러도 거의 제자리", None
    if ds < 0 and dj < 0:
        return "금리 차 줄고 엔 강세. 같은 방향으로 움직이는 중", True
    if ds > 0 and dj > 0:
        return "금리 차 늘고 엔 약세. 같은 방향으로 움직이는 중", True
    if ds < 0:
        return "금리 차는 줄었는데 엔은 약세. 서로 엇갈림", False
    return "금리 차는 늘었는데 엔은 강세. 서로 엇갈림", False


def build(rt, jpy_close, btc_price):
    """rt: merged policy rates (rates.load); jpy_close: USD/JPY daily closes; btc_price: daily BTC.
    Returns (card dict for indicators.json, payload for carry.json) or (None, None) without data."""
    us, jp, nq = load("us2y"), load("jp2y"), load("nasdaq")
    if us is None or jp is None or jpy_close is None or jpy_close.empty:
        return None, None
    jpy_close = jpy_close.dropna()
    end = max(us.index[-1], jp.index[-1], jpy_close.index[-1])
    start = pd.Timestamp(C.CARRY_START)
    # the spread only on days where both yields exist (holidays carried at most CARRY_FILL_DAYS)
    us_d, jp_d = daily(us, start, end), daily(jp, start, end)
    spread = (us_d - jp_d)
    spread[spread.index > min(us.index[-1], jp.index[-1])] = np.nan   # no carried value after the last common day
    jpy_d = daily(jpy_close, start, end)
    policy = None
    if rt is not None and {"US_U", "JP"} <= set(rt.columns):
        policy = daily((rt["US_U"] - rt["JP"]).dropna(), start, end, fill=0)
    nq_d = daily(nq, start, end) if nq is not None else None
    btc_d = daily(btc_price, max(start, btc_price.index[0]), end) if btc_price is not None else None

    sp = spread.dropna()
    last_sp_day = sp.index[-1]
    now_sp = float(sp.iloc[-1])
    ref = last_sp_day - pd.Timedelta(days=C.CARRY_CHANGE_DAYS)
    ds = now_sp - float(sp.loc[:ref].iloc[-1])
    jj = jpy_d.dropna()
    dj = (float(jj.iloc[-1]) / float(jj.loc[:jj.index[-1] - pd.Timedelta(days=C.CARRY_CHANGE_DAYS)].iloc[-1]) - 1) * 100
    yen = f"엔 {abs(dj):.1f}% {'강세' if dj < 0 else '약세'}"
    hand, same = mood(ds, dj)

    runs = drop_runs(spread)
    ev = after_changes(jpy_d, [a for a, _ in runs])
    stats_after = {}
    for n in C.CARRY_AFTER_DAYS:
        vals = [r[n] for r in ev if r[n] is not None]
        stats_after[n] = {"n": len(vals), "yen_up": sum(1 for v in vals if v < 0),
                          "median": round(float(np.median(vals)), 2) if vals else None}
    rho, n_rho = corr_recent(us - jp.reindex(us.index), jpy_close)
    n30, n90 = stats_after[30], stats_after[90]
    if rho is None:
        rho_txt = "계산할 데이터 부족"
    else:
        strength = "강한" if abs(rho) >= 0.5 else "약한" if abs(rho) >= 0.2 else "거의 없는"
        rho_txt = f"{rho:+.2f} ({strength} {'같은' if rho > 0 else '반대'} 방향)" if abs(rho) >= 0.2 else f"{rho:+.2f} (관계 거의 없음)"

    # card: last 2 years, sampled to about 240 points per line
    c0 = end - pd.Timedelta(days=C.CARRY_CARD_DAYS)
    step = max(1, C.CARRY_CARD_DAYS // 240)
    spark_sp = spread.loc[c0:].iloc[::step]
    spark_j = jpy_d.loc[c0:].iloc[::step]
    if spread.loc[c0:].index[-1] not in spark_sp.index:
        spark_sp = pd.concat([spark_sp, spread.loc[c0:].iloc[-1:]])
        spark_j = pd.concat([spark_j, jpy_d.loc[c0:].iloc[-1:]])

    def r(v, nd):
        return None if v is None or not np.isfinite(v) else round(float(v), nd)

    last_dates = {"us2y": f"{us.index[-1]:%Y-%m-%d}", "jp2y": f"{jp.index[-1]:%Y-%m-%d}",
                  "jpy": f"{jpy_close.index[-1]:%Y-%m-%d}", "nasdaq": f"{nq.index[-1]:%Y-%m-%d}" if nq is not None else None}
    card = {
        "value": signed(now_sp), "spread": round(now_sp, 3), "date": f"{last_sp_day:%Y-%m-%d}",
        "us2y": round(float(us.iloc[-1]), 3), "jp2y": round(float(jp.iloc[-1]), 3), "jpy": round(float(jj.iloc[-1]), 3),
        "change": {"days": C.CARRY_CHANGE_DAYS, "spread": round(ds, 3), "jpy_pct": round(dj, 2), "same": same},
        "status": f"{C.CARRY_CHANGE_DAYS}일 동안 금리 차 {signed(ds)} · {yen}",
        "hand": hand,
        "spark": {"spread": [r(v, 3) for v in spark_sp], "jpy": [r(v, 3) for v in spark_j]},
        "last_dates": last_dates,
        "check": {
            "drop": C.CARRY_DROP, "window": C.CARRY_DROP_DAYS,
            "events": [{"start": f"{x['start']:%Y-%m-%d}", "d30": x[30], "d90": x[90]} for x in ev],
            "after": {str(k): v for k, v in stats_after.items()},
            "corr": r(rho, 3), "corr_n": n_rho, "corr_days": C.CARRY_CORR_DAYS, "corr_text": rho_txt,
        },
        "detail": {
            "kicker": f"금리 차 · 엔/달러 · {last_sp_day.month}월 {last_sp_day.day}일",
            "title": f"미국-일본 2년물 금리 차 {signed(now_sp)}",
            "stats": [
                {"k": "2년물 금리 차 (미국-일본)", "v": signed(now_sp), "sub": f"미국 {us.iloc[-1]:.2f}% · 일본 {jp.iloc[-1]:.3f}%"},
                {"k": "정책금리 차 (미국 상단-일본)",
                 "v": signed(float(policy.dropna().iloc[-1])) if policy is not None and policy.notna().any() else "-"},
                {"k": "엔/달러", "v": f"{jj.iloc[-1]:.2f}", "sub": f"{C.CARRY_CHANGE_DAYS}일 {'+' if dj >= 0 else ''}{dj:.1f}%"},
                {"k": f"최근 {C.CARRY_CORR_DAYS}일 상관계수", "v": f"{rho:+.2f}" if rho is not None else "-", "sub": "금리 차 변화와 엔/달러 변화"},
            ],
            "memo": (f"2년물 금리 차가 크게 줄면 30일 뒤 엔 강세가 {n30['n']}번 중 {n30['yen_up']}번. "
                     f"지금은 {hand.split('.')[0]}."),
            "note": "금리 차가 줄면 엔을 빌려 달러 자산을 사는 거래(캐리 트레이드)의 매력이 줄어 엔이 강해지기 쉽다고 봅니다. "
                    "같이 움직인다고 원인이라는 뜻은 아닙니다. 다른 이유가 같이 움직이게 했을 수도 있어요. "
                    "엔/달러가 내려가면 엔 강세입니다.",
            "src": "미국 2년물 FRED DGS2 · 일본 2년물 재무성 · 엔/달러 Yahoo Finance · 나스닥 Nasdaq, Inc. via FRED · 비트코인 Coin Metrics",
        },
    }

    def arr(s, nd):
        return None if s is None else [r(v, nd) for v in s.reindex(spread.index)]
    payload = {
        "start": f"{start:%Y-%m-%d}", "end": f"{end:%Y-%m-%d}",
        "spread2y": arr(spread, 3), "policy": arr(policy, 3), "jpy": arr(jpy_d, 3),
        "nasdaq": arr(nq_d, 2), "btc": arr(btc_d, 2),
        "bands": [[f"{a:%Y-%m-%d}", f"{b:%Y-%m-%d}"] for a, b in runs],
        "sources": {"nasdaq": "Nasdaq, Inc. via FRED", "us2y": SRC["us2y"], "jp2y": SRC["jp2y"]},
    }
    return card, payload
