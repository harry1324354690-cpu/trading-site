"""Grades 유력 > 충분 > 적절, always with a short reason the user can check."""
from . import config as C

TF_KO = {"1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉"}


def _by_points(points):
    return C.GRADES[0] if points >= 2 else C.GRADES[1] if points == 1 else C.GRADES[2]


STATUS_KO = {"active": "진행 중", "done": "역할 끝(RSI 50 도달)", "expired": "기간 만료"}


def divergence(d, tf):
    """Every divergence already started in oversold/overbought (RSI 25/75). Two checks:
    clear RSI difference, daily or higher. Status says whether it still counts."""
    bull = d["type"] == "bull"
    diff = abs(d["rsi2"] - d["rsi1"])
    clear = diff >= C.GRADE_DIV_RSI_DIFF
    htf = tf in C.GRADE_DIV_HTF
    reasons = [
        f"{'과매도' if bull else '과매수'}(RSI {d['rsi1']})에서 출발",
        f"RSI 차이 {diff:.1f}p {'O' if clear else 'x'} (기준 {C.GRADE_DIV_RSI_DIFF:g}p)",
        f"{TF_KO[tf]} {'O' if htf else 'x'} (일봉 이상이면 가점)",
        _status_text(d),
    ]
    return _by_points(clear + htf), " · ".join(reasons)


def _status_text(d):
    if d["status"] == "active":
        return f"진행 중 {d['age']}/{d['max_age']}봉 (RSI {C.DIV_DONE_RSI} 닿거나 {d['max_age']}봉 지나면 끝)"
    return f"{STATUS_KO[d['status']]} — 근거에서 제외"


def zone(z, price):
    g = C.GRADES[0] if z["score"] >= C.GRADE_ZONE["유력"] else C.GRADES[1] if z["score"] >= C.GRADE_ZONE["충분"] else C.GRADES[2]
    dist = (z["mid"] - price) / price * 100
    reason = (f"근거 {len(z['items'])}개 겹침 · 점수 {z['score']:g} (유력 ≥{C.GRADE_ZONE['유력']:g}, 충분 ≥{C.GRADE_ZONE['충분']:g}) · "
              f"현재가 대비 {dist:+.1f}%")
    return g, reason, round(dist, 2)


def timeframes(tfs):
    """Agreement between 4H (main) and daily. Returns (direction, grade or None, reason)."""
    t4, t1d = tfs.get("4h"), tfs.get("1d")
    s4, a4 = t4["state"], t4["align"]
    s1, a1 = (t1d["state"], t1d["align"]) if t1d else (0, 0)
    status = " · ".join(f"{TF_KO[tf]} {tfs[tf]['label_ko']}" for tf in ("1h", "4h", "1d", "1w") if tf in tfs)
    if s4 and s4 == s1:
        return s4, C.GRADES[0], f"4시간봉과 일봉이 모두 같은 방향으로 확정 — {status}"
    if s4 and s1 == 0 and a1 == s4:
        return s4, C.GRADES[1], f"4시간봉 확정 + 일봉은 같은 방향 시도 — {status}"
    if s1 and s4 == 0 and a4 == s1:
        return s1, C.GRADES[1], f"일봉 확정 + 4시간봉은 같은 방향 시도 — {status}"
    if s4 and s1 == -s4:
        return 0, None, f"4시간봉과 일봉이 반대로 확정 — 큰 흐름 속 반등·조정일 수 있음 — {status}"
    if s4:
        return s4, C.GRADES[2], f"4시간봉만 확정, 일봉은 방향 없음 — {status}"
    return 0, None, f"4시간봉이 확정 상태가 아님(횡보) — 곧 방향이 나올 수 있음 — {status}"
