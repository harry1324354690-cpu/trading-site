"""One-line conclusion + short supporting text per section (RULES.md §3 order).

Pure wording of numbers the engine already computed: nothing here changes a judgment.
"""
from . import config as C
from . import grade

DIR_KO = {1: "상승", -1: "하락"}


def fmt(v):
    if v is None:
        return "-"
    a = abs(v)
    return f"{v:,.0f}" if a >= 1000 else f"{v:,.2f}" if a >= 10 else f"{v:,.4g}"


def phase(t4):
    c = t4["conditions"]
    lab = t4["label"]
    long_txt = {1: " 6개 이평 모두 정배열(장기 상승장).", -1: " 6개 이평 모두 역배열(장기 하락장).", 0: ""}[t4["long_align"]]
    if lab in ("UP_CONF", "DOWN_CONF"):
        d = "상승" if lab == "UP_CONF" else "하락"
        return {
            "title": f"4시간봉 {d} 확정 — {d} 흐름이 자리 잡았습니다",
            "detail": f"7·21·60 {'정' if lab == 'UP_CONF' else '역'}배열 {c['run_len']}봉째, 7–60 간격 {c['gap_atr']} ATR, "
                      f"확정 {t4['conf_age']}봉째.{long_txt}",
        }
    if lab in ("UP_TRY", "DOWN_TRY"):
        d = "상승" if lab == "UP_TRY" else "하락"
        miss = []
        if c["run_len"] < C.CONFIRM_MIN_BARS:
            miss.append(f"유지 {c['run_len']}/{C.CONFIRM_MIN_BARS}봉")
        if (c["gap_atr"] or 0) < C.CONFIRM_MIN_GAP_ATR:
            miss.append(f"간격 {c['gap_atr']}/{C.CONFIRM_MIN_GAP_ATR} ATR")
        if c["flips"] > C.FLIP_MAX:
            miss.append(f"30봉 안 전환 {c['flips']}회")
        sgn = 1 if lab == "UP_TRY" else -1
        if (c["slope_atr"] or 0) * sgn <= 0:
            miss.append("60선 기울기 반대")
        return {
            "title": f"4시간봉 {d} 시도 — 아직 확정 전이라 휩쏘 가능",
            "detail": f"배열은 {d} 쪽이지만 확정 조건 미충족: {', '.join(miss) or '-'}.{long_txt}",
        }
    return {
        "title": "4시간봉 횡보 — 방향을 정하는 중",
        "detail": f"7·21·60 배열이 없거나 확정이 풀린 상태. 확정 아닌 구간 {t4['sideways_len']}봉째. "
                  f"횡보 중에는 정배열·역배열이 짧게 반복될 수 있습니다.{long_txt}",
    }


def structure(s4, tfs):
    """판단 근거 2: MA-spread trend stretches on 4H (+ other timeframes in one line)."""
    ko = {"1h": "1시간", "1d": "일봉", "1w": "주봉"}
    rest = " · ".join(f"{ko[tf]} {tfs[tf]['struct']['name']}" for tf in ("1h", "1d", "1w") if tfs.get(tf, {}).get("struct"))
    return {"title": f"4시간봉 {s4['text']}",
            "detail": f"지금 7–60 간격 {s4['gap_atr']:+g} ATR, 7·21·60 폭 {s4['spread_atr']:g} ATR "
                      f"(횡보 ≤{C.MAT_SQUEEZE:g} · 추세 ≥{C.MAT_GAP:g}). 다른 시간대: {rest}."}


def compare(tfs):
    d, g, reason = grade.timeframes(tfs)
    if g:
        title = f"당분간 {DIR_KO[d]} {g}"
    elif "반대로" in reason:
        title = "시간대끼리 엇갈림 — 큰 흐름과 단기 흐름이 반대"
    else:
        title = "횡보라 곧 방향이 나옴"
    return {"title": title, "grade": g, "direction": d, "detail": reason}


def direction(dr, st):
    u, dn = len(dr["up"]), len(dr["down"])
    title = (f"다음 방향은 하락 쪽 근거가 많음 ({dn} 대 {u})" if dn > u else
             f"다음 방향은 상승 쪽 근거가 많음 ({u} 대 {dn})" if u > dn else
             f"상승·하락 근거가 비슷함 ({u} 대 {dn})")
    fw = st["forward"]
    parts = []
    if fw["up_ratio"] is not None:
        parts.append(f"과거 같은 상태에서 {fw['forward_bars']}봉(4일) 뒤 오른 비율 {fw['up_ratio']}%, 중간값 {fw['median_pct']:+.2f}%"
                     + (" (표본 적음)" if fw["few"] else ""))
    return {"title": title, "detail": ". ".join(parts) + ("." if parts else "")}


def where(zones):
    b, s = zones["buy"], zones["sell"]
    if b:
        z = b["zone"]
        title = f"매수 검토 구간 {fmt(z['lo'])} ~ {fmt(z['hi'])} ({z['grade']})"
        detail = z["grade_reason"]
    else:
        title = "매수 검토 구간 없음"
        detail = zones["notes"]["buy"]
    if s:
        detail += f" / 매도 검토 구간 {fmt(s['zone']['lo'])} ~ {fmt(s['zone']['hi'])} ({s['zone']['grade']})"
    return {"title": title, "detail": detail}


def _plan_text(p):
    t = f"1차 목표 {fmt(p['target'])}" if p["target"] else (p["note"] or "목표 없음")
    rr = f"손익비 {p['rr']} ({p['rr_label']})" if p["rr"] is not None else "손익비 계산 불가"
    return f"진입(구간 가운데) {fmt(p['entry'])} · {t} · {rr}"


def stop(zones):
    b, s = zones["buy"], zones["sell"]
    if b:
        detail = f"매수 구간 아래 끝 − 4H ATR {C.STOP_ATR:g}개. {_plan_text(b)}."
        if s:
            detail += f" 매도 쪽: {fmt(s['stop'])} 위로 마감하면 틀린 것."
        return {"title": f"매수 기준 {fmt(b['stop'])} 아래로 마감하면 틀린 것", "detail": detail}
    if s:
        return {"title": f"매도 기준 {fmt(s['stop'])} 위로 마감하면 틀린 것",
                "detail": f"매수 구간이 없어 매도 쪽만 표시. 매도 구간 위 끝 + 4H ATR {C.STOP_ATR:g}개. {_plan_text(s)}."}
    return {"title": "손절 위치 없음", "detail": "위아래 20% 안에 근거가 없어 구간을 만들 수 없음."}


def longterm(price, oc):
    """BTC only. Long-term accumulation gauge: price vs long-term holder cost.
    Accumulation zone starts LT_ACCUM_BELOW_LTH_PCT below the LTH realized price; MVRV Z is context."""
    if not oc:
        return None
    lth = (oc.get("lth_realized_price") or {}).get("value")
    sth = (oc.get("sth_realized_price") or {}).get("value")
    z = (oc.get("mvrv_z") or {}).get("value")
    k = C.LT_ACCUM_BELOW_LTH_PCT
    parts = []
    if lth:
        line = lth * (1 - k / 100)
        d_lth = (price - lth) / lth * 100
        d_line = (price - line) / line * 100
        if price <= line:
            title = f"모아가기 구간 — 장기보유자 평단보다 {abs(d_lth):.0f}% 아래 (시작선 {fmt(line)})"
        elif price <= lth:
            title = f"모아가기 근접 — 시작선 {fmt(line)}까지 {d_line:+.1f}%"
        else:
            title = f"아직 모아가기 전 — 장기보유자 평단 {fmt(lth)} 위 ({d_lth:+.1f}%)"
        parts.append(f"장기보유자 평단 {fmt(lth)} 대비 {d_lth:+.1f}%, 모아가기 시작선(평단 −{k:g}%) {fmt(line)}")
    else:
        title = "장기보유자 평단 데이터 없음"
    if z is not None:
        zone = "저평가 영역(0 미만)" if z < C.MVRV_CHEAP else "과열 영역(3 초과)" if z > C.MVRV_HOT else "중립(0~3)"
        parts.append(f"참고: MVRV Z {z:+.2f} {zone}")
    if sth:
        parts.append(f"단기보유자 평단 {fmt(sth)}")
    dates = []
    if lth:
        dates.append(f"평단 {oc['lth_realized_price']['date']} 기준(무료 데이터 약 1주 지연)")
    if z is not None:
        dates.append(f"MVRV Z {oc['mvrv_z']['date']} 기준")
    return {"title": title, "detail": " · ".join(parts) + ". " + ", ".join(dates) + "."}


def build(res):
    tfs = res["timeframes"]
    return {
        "phase": phase(tfs["4h"]),
        "structure": structure(res["struct4h"], tfs),
        "compare": compare(tfs),
        "direction": direction(res["direction"], res["stats"]),
        "where": where(res["zones"]),
        "stop": stop(res["zones"]),
        "longterm": longterm(res["price"], res.get("onchain")) if res["symbol"] == "BTC" else None,
    }
