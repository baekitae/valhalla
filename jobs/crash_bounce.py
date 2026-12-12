"""SOXL '하루 −10% 이상 폭락 → 다음 날 +10% 이상 반등' 사례를 실제 데이터로 다시 세기.

사례마다(반등일 종가 기준): 다음 날 등락 · 1주·1달·3달 뒤 수익률 · 21거래일 안에 폭락일 종가 아래로 다시 내려갔는지
· 그 사이 최저 · 3달 안에 새 저점(폭락 전 20일 최저 아래)을 만들었는지.
비교 기준선: 아무 날이나 골랐을 때 21거래일 안에 '오늘 종가/1.10' 아래로 내려간 비율(같은 조건의 평소 확률).
결과 → valhalla_portfolio_settings 'crash_bounce'."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import close, r4  # noqa: E402

KEY = "crash_bounce"


def cases(px: pd.Series, down: float = -0.10, up: float = 0.10) -> list[dict]:
    r = px.pct_change()
    out = []
    for i in range(1, len(px) - 1):
        if r.iloc[i] <= down and r.iloc[i + 1] >= up:
            j = i + 1
            c_crash, c_b = float(px.iloc[i]), float(px.iloc[j])
            fwd = px.iloc[j + 1:j + 1 + 63]
            f21 = px.iloc[j + 1:j + 1 + 21]

            def ret(n):
                return float(px.iloc[j + n] / c_b - 1) if j + n < len(px) else None
            prior_low = float(px.iloc[max(0, i - 20):i].min())
            out.append({
                "crash_day": str(px.index[i].date()), "crash_ret": float(r.iloc[i]), "bounce_ret": float(r.iloc[j]),
                "crash_close": c_crash, "bounce_close": c_b,
                "next_day": ret(1), "w1": ret(5), "m1": ret(21), "m3": ret(63),
                "below_crash_21": (bool((f21 < c_crash).any()) if len(f21) == 21 else None),
                "min_21": (float(f21.min() / c_b - 1) if len(f21) else None),
                "new_low_63": (bool((fwd < min(prior_low, c_crash)).any()) if len(fwd) == 63 else None),
                "done": len(f21) == 21,
            })
    return out


def base_rate(px: pd.Series, n: int = 21, drop: float = 1.10) -> float:
    v = px.to_numpy()
    hits = tot = 0
    for i in range(len(v) - n):
        tot += 1
        hits += v[i + 1:i + 1 + n].min() < v[i] / drop
    return hits / tot


def summary(cs: list[dict]) -> dict:
    done = [c for c in cs if c["done"]]

    def frac(key):
        v = [c[key] for c in done if c[key] is not None]
        return (sum(bool(x) for x in v), len(v))

    def med(key):
        v = [c[key] for c in cs if c[key] is not None]
        return float(np.median(v)) if v else None

    def up_share(key):
        v = [c[key] for c in cs if c[key] is not None]
        return (sum(x > 0 for x in v), len(v))
    b21 = frac("below_crash_21")
    return {"n": len(cs), "n_done": len(done), "below_crash_21": b21, "new_low_63": frac("new_low_63"),
            "next_day_up": up_share("next_day"), "w1_up": up_share("w1"), "m1_up": up_share("m1"), "m3_up": up_share("m3"),
            "med_next_day": med("next_day"), "med_w1": med("w1"), "med_m1": med("m1"), "med_m3": med("m3"),
            "med_min_21": med("min_21")}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    px = close("SOXL", True)
    cs = cases(px)
    cs8 = cases(px, -0.08, 0.08)
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from": str(px.index[0].date()),
           "to": str(px.index[-1].date()), "rule": "하루 −10% 이하 → 다음 날 +10% 이상 (실제 SOXL 종가, 배당·분할 반영)",
           "summary": summary(cs), "summary_8": summary(cs8), "base_rate_21": base_rate(px), "cases": cs}
    print(r4(out["summary"]), r4(out["summary_8"]), out["base_rate_21"])
    for c in cs:
        print(c["crash_day"], round(c["crash_ret"], 3), round(c["bounce_ret"], 3), c["below_crash_21"], c["m1"], c["m3"])
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
