"""회복 계좌: SOXL(3배)로 계속 들고 가기 vs 1배(SOXX 비슷하게)로 바꿔 들고 가기 — 과거 큰 하락장에서 나란히.

시작점: 합성 3배가 최근 2년 고점 대비 −80% 이하인 달의 첫 거래일(2000~03 · 2008~09 · 2022~23 하락장 안).
네 가지 들고 가기:
  A SOXL 그대로 · B 1배로 바꿈 · C 1배로 기다리다 SOX 추세 켜지면 SOXL(꺼지면 다시 1배) · D 반반
잰 것: 1·2·3·5년 뒤 몇 배 · '회복 목표 2.68배'(지금 $38 → $102)까지 걸린 날 · 시작 뒤 추가로 더 빠진 폭.
결과 → valhalla_portfolio_settings 'recovery_1x'."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import close, fred_rate, r4  # noqa: E402

KEY = "recovery_1x"
GOAL = 102 / 38.07          # 지금 가격에서 회복 3단계까지 배수
EPISODES = {"2000 닷컴": ("2000-03-01", "2004-12-31"), "2008 금융위기": ("2007-10-01", "2010-12-31"),
            "2022 금리 인상": ("2021-12-01", "2024-12-31")}


def paths(sox: pd.Series, rate) -> dict:
    s3 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    s1 = core.synth_leveraged(sox, 1.0, 0.0035, 0.0)
    r3, r1 = s3.pct_change().fillna(0), s1.pct_change().fillna(0)
    on = core.trend_signal(sox).reindex(r3.index).fillna(False)
    rc = pd.Series(np.where(on, r3, r1), index=r3.index)
    return {"A": s3, "B": s1, "C": (1 + rc).cumprod() * 100, "D": None, "_r3": r3, "_r1": r1}


def run_from(p: dict, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    out = {}
    for k in ["A", "B", "C"]:
        s = p[k][(p[k].index >= start)]
        out[k] = s / s.iloc[0]
    a, b = out["A"], out["B"]
    out["D"] = 0.5 * a + 0.5 * b.reindex(a.index)   # 처음에 반반 넣고 그대로
    res = {}
    for k, s in out.items():
        row = {}
        for y in (1, 2, 3, 5):
            t = start + pd.DateOffset(years=y)
            row[f"{y}년"] = float(s[s.index <= t].iloc[-1]) if s.index[-1] >= t else None
        hit = s[s >= GOAL]
        row["목표까지(일)"] = int((hit.index[0] - start).days) if len(hit) else None
        seg = s[s.index <= end]
        row["추가 하락"] = float(seg.min() - 1)
        res[k] = row
    return res


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    sox = close("^SOX", False)
    sox = sox[sox.index >= "1995-01-01"]
    p = paths(sox, rate)
    s3 = p["A"]
    dd3 = s3 / s3.rolling(504, min_periods=1).max() - 1   # 최근 2년 고점 대비 (지금 $302 → $38 같은 낙폭)
    episodes = {}
    for name, (a, b) in EPISODES.items():
        a, b = pd.Timestamp(a), pd.Timestamp(b)
        seg = dd3[(dd3.index >= a) & (dd3.index <= b)]
        firsts = seg[seg <= -0.80]
        if firsts.empty:
            continue
        months = firsts.groupby(firsts.index.to_period("M")).head(1).index
        runs = {str(d.date()): run_from(p, d, b) for d in months}
        first = str(months[0].date())

        def med(k, f):
            v = [r[k][f] for r in runs.values() if r[k][f] is not None]
            return float(np.median(v)) if v else None

        def hit_rate(k):
            v = [r[k]["목표까지(일)"] for r in runs.values()]
            return sum(x is not None and x <= 5 * 365 for x in v) / len(v)
        summary = {k: {"1년(중앙)": med(k, "1년"), "3년(중앙)": med(k, "3년"), "5년(중앙)": med(k, "5년"),
                       "5년 안 목표 도달 비율": hit_rate(k), "추가 하락(중앙)": med(k, "추가 하락"),
                       "목표까지(일·중앙)": med(k, "목표까지(일)")} for k in "ABCD"}
        episodes[name] = {"starts": len(months), "first": first, "first_run": runs[first], "summary": summary,
                          "dd_at_first": float(dd3.loc[months[0]])}
        print(name, len(months), summary)
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4({
        "ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "goal": GOAL,
        "labels": {"A": "SOXL 그대로", "B": "1배로 바꿈", "C": "1배로 기다리다 추세 켜지면 SOXL", "D": "반반"},
        "episodes": episodes})}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
