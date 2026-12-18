"""H안 대기금 타이밍 다시 겨루기 (세트 전체 · 현금 구간 이자 포함).

세트 = 무한매수 1(60분할) + QQQ 1(24개월 적립) + 대기금 2(켜지면 20거래일에 나눠 SOXL, 꺼지면 전부 팔고 현금).
대기금 '켜짐'을 정하는 방법만 바꿔서 비교:
  H안(반도체 지수 50·200일선) · 빠른 추세(20·100일선) · 200일선만 · 규칙 v1 · 규칙 v2(주봉, 다음 날 적용) · 항상 켜짐(그냥 보유)
현금 구간에는 3개월 국채 금리(달러 RP 대용)를 붙임. SOXL은 합성 3배(보수 0.95% · 차입금리).
구간: A) 규칙 v1·v2 계산이 되는 2010~ 5년 창  B) 1995~ 긴 역사 5년 창(추세 방법만)  C) 최근 2년 한 번  D) 위기 시작
결과 → valhalla_portfolio_settings 'reserve_timing'."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from daily_signals import download  # noqa: E402
from stress_test import CRISES, close, fred_rate, r4  # noqa: E402

KEY = "reserve_timing"


def above_ma(c: pd.Series, n: int = 200) -> pd.Series:
    m = c.rolling(n).mean()
    return (c > m).where(m.notna()).fillna(False).astype(bool).shift(1).fillna(False).astype(bool)


def rule_on(hist: pd.DataFrame, rule: dict, daily_idx) -> pd.Series:
    w = core.rule_positions(core.action_signals(hist, rule))
    d = core.weekly_to_daily_positions(w, daily_idx)
    return (d.shift(1) >= 0.5).where(d.shift(1).notna())


def run(s1, qqq, on, seg, rate) -> dict:
    r = core.sim_plan(s1.reindex(seg), qqq.reindex(seg).ffill(), "H", on.reindex(seg).fillna(False).astype(bool),
                      deposit_at_start=True, reserve_days=20, cash_rate=rate, keep=True)
    if not r:
        return {}
    yrs = len(r["idx"]) / 252
    return {"final": r["final"], "worst_net": r["worst_net"] / r["deposited"], "mdd": r["mdd"],
            "switches_per_year": r["switches"] / max(yrs, 1e-9), "on_share": float(on.reindex(seg).fillna(False).mean())}


def windows(s1, qqq, on, idx, rate, years=5) -> dict:
    n = 252 * years
    rows = [run(s1, qqq, on, idx[s:s + n], rate) for s in range(0, len(idx) - n, 21)]
    df = pd.DataFrame([r for r in rows if r])
    if df.empty:
        return {}
    return {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
            "p95": float(df["final"].quantile(0.95)), "loss_share": float((df["final"] < 1).mean()),
            "worst_net": float(df["worst_net"].min()), "median_mdd": float(df["mdd"].median()),
            "worst_mdd": float(df["mdd"].min()), "switches_per_year": float(df["switches_per_year"].median()),
            "on_share": float(df["on_share"].mean())}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate_s = rate if len(rate) else 0.02
    rate_num = rate if len(rate) else pd.Series(0.02, index=pd.date_range("1990-01-01", periods=2, freq="D"))
    sox = close("^SOX", False)
    qqq = close("QQQ", True)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate_num)
    idx = s1.dropna().index.intersection(qqq.index)

    ons = {"H안 (50·200일선, 지금 규칙)": core.trend_signal(sox),
           "빠른 추세 (20·100일선)": core.trend_signal(sox, 20, 100),
           "200일선만": above_ma(sox, 200),
           "항상 켜짐 (그냥 보유)": pd.Series(True, index=sox.index)}

    # 규칙 v1(대표)·v2(도전): SOXL 주봉 신호 (2010~)
    soxl, soxx = download("SOXL", True), download("SOXX", True)
    macro = {t: download(t, False) for t in core.MACRO_TICKERS_SIGNAL.values()}
    hist = core.build_signal_history(soxl, soxx, macro)
    hist = hist[hist["chart_valid"] >= len(core.CHART_SIGNALS) - 1]
    version, active = core.load_active_rule(sb)
    rules = [(version, active)] + list(core.load_challengers(sb))
    for v, rule in rules:
        ons[f"규칙 v{v} (주봉)"] = rule_on(hist, rule, idx)
    rule_start = max(ons[f"규칙 v{v} (주봉)"].first_valid_index() for v, _ in rules)
    idx_a = idx[idx >= rule_start]

    res = {}
    for name, on in ons.items():
        on = on.where(on.notna(), False).astype(bool)
        is_rule = name.startswith("규칙")
        recent = idx[idx >= idx[-1] - pd.Timedelta(days=730)]
        cr = {}
        for c, d in CRISES.items():
            seg = idx[idx >= d][:504]
            if len(seg) >= 60 and (seg[0] - pd.Timestamp(d)).days <= 10 and (not is_rule or seg[0] >= rule_start):
                r = run(s1, qqq, on, seg, rate_s)
                if r:
                    cr[c] = r
        res[name] = {"A_2010": windows(s1, qqq, on, idx_a, rate_s),
                     "B_long": {} if is_rule else windows(s1, qqq, on, idx, rate_s),
                     "C_recent2y": run(s1, qqq, on, recent, rate_s),
                     "D_crises": cr,
                     "on_now": bool(on.reindex(idx).fillna(False).iloc[-1])}
        print(name, res[name]["A_2010"], res[name]["C_recent2y"])
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from_long": str(idx[0].date()),
           "from_rules": str(idx_a[0].date()), "to": str(idx[-1].date()),
           "rules": {f"v{v}": r for v, r in rules}, "active_version": int(version),
           "note": "세트 = 무한매수 1 + QQQ 1 + 대기금 2, 5년 창 21일 간격, 대기금 20일 분할, 현금에 3개월 국채 금리",
           "methods": res}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
