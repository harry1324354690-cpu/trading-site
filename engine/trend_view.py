"""Page block for the 'trend after sideways, take profit at the next resistance average' setup
plus the sideways analysis (RULES.md 횡보 분석 · 추세와 익절)."""
import pandas as pd

from . import config as C
from . import trend
from .narrative import fmt

DIR_KO = {1: "상승", -1: "하락"}
SIDE_KO = {1: "매수", -1: "매도"}
RES_KO = {"win": "익절", "loss": "손절", "timeout": "기간만료", "scratch": "본전"}


def _t(f, i):
    return f.index[i].isoformat() if i is not None and 0 <= i < len(f) else None


def _names(cols):
    return " · ".join(trend.level_name(c) for c in cols) if cols else "고정 3R"


def trades_json(f, trades):
    return [{"dir": t["dir"], "time": _t(f, t["entry_i"]), "exit_time": _t(f, t["exit_i"]),
             "entry": t["entry"], "stop": t["stop"], "target0": t["target0"], "exit": t["exit"],
             "target_names": _names(t["target_cols"]), "result": t["result"], "r": round(t["r"], 2)}
            for t in trades]


def _side_text(sw):
    b = sw["base"]["all"]
    bs = sw["base"]["symbol"]
    parts = []
    if b["n"]:
        parts.append(f"6종목 과거에서 {sw['bars']}봉 이상 이어진 횡보 {b['n']}번 중 상승 확정 {b['up']} · 하락 확정 {b['down']}, "
                     f"남은 기간 중간값 {b['left_med']}봉")
    if bs["n"]:
        parts.append(f"이 종목만 {bs['n']}번 중 상승 {bs['up']} · 하락 {bs['down']}")
    v = sw["vote"]
    parts.append(f"과거 적중률 {sw['min_acc']:g}% 이상인 신호: 상승 {v['up']} 대 하락 {v['down']}")
    return ". ".join(parts) + "."


def agreement(ma, ss):
    """One phrase for 판단 근거 1 (moving-average confirmation) vs 판단 근거 2 (MA-spread trend stretch)."""
    if ma and ma == ss:
        return f"근거 1·2 모두 {DIR_KO[ma]}"
    if ma and ss == -ma:
        return f"이평 배열은 {DIR_KO[ma]} 확정, 추세 구간은 {DIR_KO[ss]} — 서로 반대"
    if ma:
        return f"이평 배열은 {DIR_KO[ma]} 확정, 추세 구간은 횡보"
    if ss:
        return f"추세 구간은 {DIR_KO[ss]}, 이평 배열은 확정 전"
    return "근거 1·2 모두 횡보"


def build(f4, reg4, lv, sw, p=None, struct=None):
    """총정리 · 익절 기준. reg4 = moving-average regime (entry trigger), lv['s_state'] = 판단 근거 2 trend stretch."""
    p = p or trend.CHOSEN
    end = f4.index[-1]
    start = end - pd.Timedelta(days=365 * C.BACKTEST_YEARS)
    warm = f4.index[min(len(f4) - 1, 365)]
    trades = [t for t in trend.simulate(f4, reg4, lv, p) if f4.index[t["entry_i"]] >= max(start, warm)]
    live = trend.live(f4, reg4, lv, p)
    price = float(f4["close"].iloc[-1])
    st4 = int(reg4["state"].iloc[-1])
    ss = int(lv["s_state"].iloc[-1]) if "s_state" in lv else 0
    lad = trend.ladder(f4, lv, price, p)
    levels, stage, d = {}, "none", st4
    agree = agreement(st4, ss)
    nm = lambda g: " · ".join(x for x in g["names"] if "이전" not in x)
    ma_only = lambda gs: [g for g in gs if any(c != "swing" for c in g["cols"])]

    stg = live["stage"] if (live and st4) or (live and live["stage"] == "open") else "none"
    if live and live.get("range_hi") is not None and st4:
        levels.update(range_hi=live["range_hi"], range_lo=live["range_lo"])
    if stg == "open":
        d = live["dir"]
        stage = "open"
        levels.update(entry=live["entry"], stop=live["stop"], target=live["target"],
                      target_names=_names(live["target_cols"]))
        status = f"{SIDE_KO[d]} 진행 중, 익절 {levels['target_names']} {fmt(live['target'])} · 손절 {fmt(live['stop'])}"
        detail = (f"{f4.index[live['entry_i']]:%m/%d %H시} {fmt(live['entry'])}에 진입, 지금 {live['r_now']:+.2f}R. "
                  f"익절가는 그 이평선의 지금 값이라 봉마다 바뀝니다(진입 때 {fmt(live['target0'])}).")
    elif st4 == 0:
        stage = "wait"
        status = "진입 대기"
        detail = (f"4시간봉 이평이 {p.min_sideways}봉 이상 횡보한 뒤 확정되고, 그때 추세 구간(근거 2)도 같은 방향이면 "
                  "확정 봉 종가에 진입합니다.")
        up1, dn1 = (ma_only(lad["above"]) or [None])[0], (ma_only(lad["below"]) or [None])[0]
        if up1 or dn1:
            detail += " 지금 기준 첫 익절 후보: " + " / ".join(
                x for x in (f"상승 시 {nm(up1)} {fmt(up1['value'])}" if up1 else "",
                            f"하락 시 {nm(dn1)} {fmt(dn1['value'])}" if dn1 else "") if x) + "."
    else:
        stage = stg
        if stg == "skip":
            status = "진입 기준 밖"
            detail = (f"이평 확정 전 횡보가 {live['sideways']}봉이라 기준({p.min_sideways}봉 이상)에 못 미칩니다. "
                      "짧은 횡보 뒤 확정은 백테스트에서 성과가 낮았습니다.")
        elif stg == "no_entry":
            status = "진입 안 함"
            detail = live.get("why", "")
            if live.get("target") is not None:
                levels.update(target=live["target"], target_names=_names(live.get("target_cols")))
        elif stg == "closed":
            status = f"이번 확정의 거래는 끝남 ({RES_KO[live['result']]} {live['r']:+.2f}R)"
            detail = "확정 한 번에 한 번만 진입합니다. 다음 횡보와 확정을 기다립니다."
        else:
            status, detail = "-", live.get("why", "") if live else ""
        nxt = ma_only(lad["above" if d == 1 else "below"])
        if nxt:
            detail += (f" 참고: 지금 {'위' if d == 1 else '아래'} 첫 이평선 {'저항' if d == 1 else '지지'} "
                       f"{nm(nxt[0])} {fmt(nxt[0]['value'])}.")
    title = f"{agree} — {status}"
    return {
        "params": trend.params_dict(p), "stage": stage, "dir": d, "title": title, "detail": detail.strip(),
        "levels": levels, "ladder": lad, "sideways": sw, "agree": agree, "ma_state": st4, "struct_state": ss,
        "backtest": {"symbol": trend.stats(trades), "from": max(start, warm).isoformat(), "years": C.BACKTEST_YEARS},
        "trades": trades_json(f4, trades)[-30:],
        "_closed": [{"r": t["r"], "result": t["result"], "time": f4.index[t["entry_i"]]} for t in trades],
    }
