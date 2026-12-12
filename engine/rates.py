"""Central bank policy rates: US (Fed target range), Japan, Korea.

Sources, best first per country:
- US: FRED DFEDTARU / DFEDTARL (API with FRED_API_KEY, else the keyless fredgraph CSV)
- KR: Bank of Korea ECOS 722Y001 / 0101000 (needs ECOS_API_KEY)
- all: data/rates_manual.csv (date = decision day, country, rate; US as "4.00~4.25")
- all: BIS WS_CBPOL daily (no key; US is the mid-point of the range; Korea can be weeks late)

Downloads go to data/cache/rates/. combine() merges the sources by change points: an API covers
its own date span; outside it, the manual entries and then BIS add changes, and the latest change
wins. So a manual entry fixes a late BIS value now, and a later change from any source still shows.
"""
import io
import os

import pandas as pd

from . import config
from .common import FetchError, http_get_json, http_get_text

DIR = os.path.join(config.CACHE_DIR, "rates")
NAME = "policy.csv"          # BIS
FRED_NAME = "fred.csv"
ECOS_NAME = "ecos.csv"
COUNTRIES = ["US", "JP", "KR"]
COLUMNS = ["US_L", "US_U", "JP", "KR"]
SOURCE = "BIS 정책금리 WS_CBPOL (무료, 키 없음)"
SRC_KO = {"FRED": "FRED", "FRED_CSV": "FRED", "ECOS": "한국은행 ECOS", "MANUAL": "수동 입력", "BIS": "BIS"}


def _path(name=NAME):
    return os.path.join(DIR, name)


def _stamp(name):
    """(fetched_at, via) from the sidecar file, or (None, None)."""
    p = _path(name + ".fetched")
    if not os.path.exists(p) or not os.path.exists(_path(name)):
        return None, None
    with open(p, encoding="utf-8") as f:
        lines = f.read().split("\n")
    return lines[0].strip(), (lines[1].strip() if len(lines) > 1 and lines[1].strip() else None)


def _age(name):
    t, _ = _stamp(name)
    return 1e9 if t is None else (pd.Timestamp.now(tz="UTC") - pd.Timestamp(t)).total_seconds() / 3600


def age_hours():
    return _age(NAME)


def fetched_at():
    """Latest download time over all rate sources."""
    ts = [t for t in (_stamp(n)[0] for n in (NAME, FRED_NAME, ECOS_NAME)) if t]
    return max(ts, key=pd.Timestamp) if ts else None


def _save(df, name, via):
    os.makedirs(DIR, exist_ok=True)
    df.to_csv(_path(name))
    with open(_path(name + ".fetched"), "w", encoding="utf-8") as f:
        f.write(pd.Timestamp.now(tz="UTC").isoformat() + "\n" + via)


def _load(name):
    if not os.path.exists(_path(name)):
        return None
    return pd.read_csv(_path(name), index_col=0, parse_dates=True)


# ---------------------------------------------------------------------------- parsers

def parse_bis_csv(text):
    """BIS 'dataonly' CSV -> DataFrame indexed by date, one column per country (percent)."""
    d = pd.read_csv(io.StringIO(text))
    d = d[d["REF_AREA"].isin(COUNTRIES)]
    p = d.pivot_table(index="TIME_PERIOD", columns="REF_AREA", values="OBS_VALUE", aggfunc="last")
    p.index = pd.to_datetime(p.index)
    p.index.name = "date"
    p = p.sort_index()
    if p.empty or not set(COUNTRIES) <= set(p.columns):
        raise ValueError(f"BIS: missing countries in {list(p.columns)}")
    return p[COUNTRIES]


def parse_fred_csv(text):
    """fredgraph CSV (observation_date, DFEDTARU, DFEDTARL) -> DataFrame [US_L, US_U]."""
    d = pd.read_csv(io.StringIO(text), na_values=["."])
    d = d.rename(columns={d.columns[0]: "date", config.FRED_SERIES["US_U"]: "US_U", config.FRED_SERIES["US_L"]: "US_L"})
    d["date"] = pd.to_datetime(d["date"])
    d = d.set_index("date").sort_index()[["US_L", "US_U"]].astype(float).dropna()
    if d.empty:
        raise ValueError("FRED: no rows")
    return d


def parse_fred_json(obs_u, obs_l):
    def ser(obs):
        s = pd.Series({pd.Timestamp(o["date"]): o["value"] for o in obs})
        return pd.to_numeric(s, errors="coerce")
    d = pd.DataFrame({"US_L": ser(obs_l), "US_U": ser(obs_u)}).sort_index().dropna()
    d.index.name = "date"
    if d.empty:
        raise ValueError("FRED: no rows")
    return d


def parse_ecos_json(j):
    rows = ((j or {}).get("StatisticSearch") or {}).get("row")
    if not rows:
        msg = ((j or {}).get("RESULT") or {}).get("MESSAGE", "no rows")
        raise ValueError(f"ECOS: {msg}")
    s = pd.Series({pd.Timestamp(r["TIME"]): float(r["DATA_VALUE"]) for r in rows}).sort_index()
    d = s.to_frame("KR")
    d.index.name = "date"
    return d


def load_manual(path=None):
    """data/rates_manual.csv -> list of dicts {decision, country, lo, hi}. Lines starting with # are notes."""
    path = path or config.RATES_MANUAL
    if not os.path.exists(path):
        return []
    d = pd.read_csv(path, comment="#", dtype=str, skipinitialspace=True)
    out = []
    for _, r in d.dropna(how="all").iterrows():
        c = str(r["country"]).strip().upper()
        if c not in COUNTRIES:
            raise ValueError(f"rates_manual.csv: 모르는 나라 {c}")
        txt = str(r["rate"]).strip()
        if "~" in txt:
            lo, hi = (float(x) for x in txt.split("~"))
        else:
            lo = hi = float(txt)
        out.append({"decision": pd.Timestamp(str(r["date"]).strip()), "country": c, "lo": lo, "hi": hi})
    return out


# ---------------------------------------------------------------------------- merge

def fed_decision(eff):
    """Effective day of a Fed change -> decision (announcement) day."""
    eff = pd.Timestamp(eff)
    return eff - pd.Timedelta(days=1) if eff >= pd.Timestamp(config.FED_EFFECTIVE_NEXT_DAY_FROM) else eff


def _points(df, lo_col, hi_col):
    """Rows where (lo, hi) changes, first row included -> list of (date, lo, hi)."""
    d = df[[lo_col, hi_col]].dropna()
    if d.empty:
        return []
    ch = (d.diff().abs().sum(axis=1) > 1e-9)
    ch.iloc[0] = True
    return [(t, float(r[lo_col]), float(r[hi_col])) for t, r in d[ch].iterrows()]


def combine(bis=None, fred=None, ecos=None, manual=()):
    """Merge every source -> (daily DataFrame [US_L, US_U, JP, KR], info per country).

    info[c] = {events: [{eff, decision, lo, hi, source}], last_date, source (of the current value), api}
    """
    if bis is not None:
        bis = bis.copy()
        mid = bis["US"]
        rng = (mid.index >= pd.Timestamp(config.FRED_START)).astype(float) * 0.125
        bis["US_L"], bis["US_U"] = mid - rng, mid + rng
        bis["JP_L"] = bis["JP_U"] = bis["JP"]
        bis["KR_L"] = bis["KR_U"] = bis["KR"]
    apis = {"US": ("FRED", fred, "US_L", "US_U"), "KR": ("ECOS", ecos.assign(KR_L=ecos["KR"]) if ecos is not None else None, "KR_L", "KR")}
    info, cols = {}, {}
    for c in COUNTRIES:
        ev, covered, last = [], [], []
        api = apis.get(c)
        if api and api[1] is not None and not api[1].dropna().empty:
            df = api[1]
            for t, lo, hi in _points(df, api[2], api[3]):
                ev.append((t, 3, lo, hi, api[0]))
            covered.append((df.index[0], df.index[-1]))
            last.append(df.index[-1])
        inside = lambda t: any(a <= t <= b for a, b in covered)
        for m in manual:
            if m["country"] != c:
                continue
            eff = m["decision"] + pd.Timedelta(days=1) if c == "US" and m["decision"] >= pd.Timestamp(config.FED_EFFECTIVE_NEXT_DAY_FROM) else m["decision"]
            if not inside(eff):
                ev.append((eff, 2, m["lo"], m["hi"], "MANUAL", m["decision"]))
                last.append(eff)
        if bis is not None and f"{c}_U" in bis:
            for t, lo, hi in _points(bis, f"{c}_L", f"{c}_U"):
                if not inside(t):
                    ev.append((t, 1, lo, hi, "BIS"))
            b = bis[f"{c}_U"].dropna()
            if len(b):
                last.append(b.index[-1])
        if not ev:
            continue
        ev.sort(key=lambda e: (e[0], e[1]))
        # same day: the better source wins; then drop repeats of the same value
        by_day = {}
        for e in ev:
            by_day[e[0]] = e
        steps = []
        for e in by_day.values():
            if steps and abs(steps[-1][2] - e[2]) < 1e-9 and abs(steps[-1][3] - e[3]) < 1e-9:
                continue
            steps.append(e)
        last_date = max(last)
        events = []
        for e in steps:
            dec = e[5] if len(e) > 5 else (fed_decision(e[0]) if c == "US" else e[0])
            events.append({"eff": e[0], "decision": dec, "lo": e[2], "hi": e[3], "source": e[4]})
        idx = pd.date_range(events[0]["eff"], max(last_date, events[-1]["eff"]), freq="D")
        lo = pd.Series({e["eff"]: e["lo"] for e in events}).reindex(idx).ffill()
        hi = pd.Series({e["eff"]: e["hi"] for e in events}).reindex(idx).ffill()
        if c == "US":
            cols["US_L"], cols["US_U"] = lo, hi
        else:
            cols[c] = hi
        api_ok = bool(api and api[1] is not None and not api[1].dropna().empty)
        info[c] = {"events": events, "last_date": max(last_date, events[-1]["eff"]),
                   "source": api[0] if api_ok else events[-1]["source"], "api": api_ok}
    df = pd.DataFrame(cols).reindex(columns=COLUMNS)
    df.index.name = "date"
    return df, info


def load():
    """Merged daily rates from the cache -> (DataFrame [US_L, US_U, JP, KR], info) or (None, {})."""
    bis, fred, ecos = _load(NAME), _load(FRED_NAME), _load(ECOS_NAME)
    try:
        manual = load_manual()
    except (ValueError, KeyError) as e:
        print(f"rates_manual.csv 읽기 실패: {e}")
        manual = []
    if bis is None and fred is None and ecos is None and not manual:
        return None, {}
    df, info = combine(bis, fred, ecos, manual)
    if fred is not None:
        info.get("US", {})["via"] = _stamp(FRED_NAME)[1]
    return df, info


# ---------------------------------------------------------------------------- downloads

def _hide(msg, key):
    return str(msg).replace(key, "***") if key else str(msg)


def fetch_fred(force=False):
    if not force and _age(FRED_NAME) < config.RATES_API_MAX_AGE_HOURS:
        return "cache"
    key = os.environ.get("FRED_API_KEY", "").strip()
    errors = []
    if key:
        try:
            obs = {}
            for col, sid in config.FRED_SERIES.items():
                j = http_get_json(config.FRED_API_URL, {"series_id": sid, "api_key": key, "file_type": "json",
                                                       "observation_start": config.FRED_START})
                obs[col] = j.get("observations") or []
            _save(parse_fred_json(obs["US_U"], obs["US_L"]), FRED_NAME, "FRED")
            return "FRED API"
        except (FetchError, ValueError, KeyError) as e:
            errors.append("API " + _hide(e, key)[:200])
    try:
        text = http_get_text(config.FRED_CSV_URL, {"id": ",".join(config.FRED_SERIES.values()), "cosd": config.FRED_START})
        _save(parse_fred_csv(text), FRED_NAME, "FRED_CSV")
        return "FRED CSV (키 없음)" + (f" / {errors[0]}" if errors else "")
    except (FetchError, ValueError, KeyError) as e:
        errors.append("CSV " + str(e)[:200])
    raise FetchError("FRED: " + " | ".join(errors))


def fetch_ecos(force=False):
    key = os.environ.get("ECOS_API_KEY", "").strip()
    if not key:
        return "키 없음"
    if not force and _age(ECOS_NAME) < config.RATES_API_MAX_AGE_HOURS:
        return "cache"
    end = pd.Timestamp.now(tz="Asia/Seoul").strftime("%Y%m%d")
    url = f"{config.ECOS_URL}/{key}/json/kr/1/100000/{config.ECOS_STAT}/D/{config.ECOS_START}/{end}/{config.ECOS_ITEM}"
    try:
        _save(parse_ecos_json(http_get_json(url)), ECOS_NAME, "ECOS")
        return "ECOS"
    except (FetchError, ValueError, KeyError) as e:
        raise FetchError("ECOS: " + _hide(e, key)[:300]) from None


def fetch_bis(force=False):
    if not force and age_hours() < config.RATES_MAX_AGE_HOURS:
        return "cache"
    try:
        text = http_get_text(config.BIS_URL, {"format": "csv", "detail": "dataonly", "startPeriod": config.BIS_START})
        _save(parse_bis_csv(text), NAME, "BIS")
        return "BIS"
    except (FetchError, KeyError, ValueError) as e:
        raise FetchError(f"BIS: {str(e)[:300]}") from None


def fetch(force=False):
    """Download what is due. Returns (merged DataFrame, info, messages). A failing source keeps its cache."""
    msgs = {}
    for name, f in (("FRED", fetch_fred), ("ECOS", fetch_ecos), ("BIS", fetch_bis)):
        try:
            msgs[name] = f(force)
        except FetchError as e:
            msgs[name] = f"실패, 이전 값 사용 ({e})"
    df, info = load()
    if df is None:
        raise FetchError("금리: 받은 데이터도 캐시도 없음 " + str(msgs))
    return df, info, msgs
