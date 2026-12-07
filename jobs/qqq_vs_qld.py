"""H안 QQQ 자리: QQQ(1배) vs QLD(나스닥100 2배) 나란히.

1) QQQ 칸만: 24개월 나눠 사고 보유 — 5년·10년 창마다 몇 배 · 최대 낙폭 · 손실 창 비율 · 위기 시작
2) 세트 전체(H안 4,000만): 같은 규칙에서 QQQ 자리만 바꿈 — 2년·5년 창 · 위기 시작
QLD는 2006년 전이 없어서 QQQ로 합성(2배 · 보수 0.95% · 차입금리). 실제 QLD가 있는 구간은 실제로도 한 번 비교.
결과 → valhalla_portfolio_settings 'qqq_vs_qld'."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import CRISES, close, fred_rate, r4  # noqa: E402

KEY = "qqq_vs_qld"


def slot_stats(px: pd.Series, years: int) -> dict:
    """QQQ 칸만: 창 시작부터 24개월 분할 매수 후 보유."""
    p = px.dropna()
    n = 252 * years
    rows = []
    for s in range(0, len(p) - n, 21):
        seg = p.iloc[s:s + n]
        eq = core._dca_equity(seg, 24, 0.0025)
        rows.append({"final": float(eq[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "low": float(eq.min())})
    df = pd.DataFrame(rows)
    return {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
            "p95": float(df["final"].quantile(0.95)), "loss_share": float((df["final"] < 1).mean()),
            "median_mdd": float(df["mdd"].median()), "worst_mdd": float(df["mdd"].min()), "worst_low": float(df["low"].min())}


def slot_crisis(px: pd.Series, start: str, years: int = 5) -> dict:
    p = px[px.index >= start].iloc[:252 * years]
    if len(p) < 60:
        return {}
    eq = core._dca_equity(p, 24, 0.0025)
    return {"final": float(eq[-1]), "low": float(eq.min()), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()),
            "years": round(len(p) / 252, 1)}


def set_stats(s1, base, on1, days: int) -> dict:
    idx = s1.dropna().index.intersection(base.dropna().index)
    rows = []
    for st0 in range(0, len(idx) - days, 21):
        seg = idx[st0:st0 + days]
        r = core.sim_plan(s1.reindex(seg), base.reindex(seg), "H", on1, deposit_at_start=True, reserve_days=20)
        if r:
            rows.append(r)
    df = pd.DataFrame(rows)
    return {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
            "p5_final": float(df["final"].quantile(0.05)), "p95_final": float(df["final"].quantile(0.95)),
            "median_mdd": float(df["mdd"].median()), "worst_mdd": float(df["mdd"].min()),
            "p5_worst_net": float(df["worst_net"].quantile(0.05)), "worst_net": float(df["worst_net"].min())}


def set_crisis(s1, base, on1, start: str, days: int = 504) -> dict:
    idx = s1.dropna().index.intersection(base.dropna().index)
    seg = idx[idx >= start][:days]
    if len(seg) < 60:
        return {}
    r = core.sim_plan(s1.reindex(seg), base.reindex(seg), "H", on1, deposit_at_start=True, reserve_days=20)
    return {"final": r.get("final"), "worst_net": r.get("worst_net"), "mdd": r.get("mdd")}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    sox = close("^SOX", False)
    qqq = close("QQQ", True)
    qld_s = core.synth_leveraged(qqq, 2.0, 0.0095, rate)
    qld_s = qld_s / qld_s.iloc[0] * qqq.iloc[0]
    try:
        qld_r = close("QLD", True)
    except Exception:
        qld_r = pd.Series(dtype=float)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    on1 = core.trend_signal(sox)
    bases = {"QQQ": qqq, "QLD": qld_s}
    slot = {k: {f"{y}년": slot_stats(v, y) for y in (5, 10)} for k, v in bases.items()}
    slot_cr = {c: {k: slot_crisis(v, d) for k, v in bases.items()} for c, d in CRISES.items()}
    whole = {k: {"2년": set_stats(s1, v, on1, 504), "5년": set_stats(s1, v, on1, 1260)} for k, v in bases.items()}
    whole_cr = {c: {k: set_crisis(s1, v, on1, d) for k, v in bases.items()} for c, d in CRISES.items()}
    real = {}
    if len(qld_r) > 500:
        ri = qqq.index.intersection(qld_r.index)
        real = {"from": str(ri[0].date()),
                "QQQ": {"buy_hold": float(qqq.reindex(ri).iloc[-1] / qqq.reindex(ri).iloc[0]),
                        "mdd": float((qqq.reindex(ri) / qqq.reindex(ri).cummax() - 1).min())},
                "QLD": {"buy_hold": float(qld_r.reindex(ri).iloc[-1] / qld_r.reindex(ri).iloc[0]),
                        "mdd": float((qld_r.reindex(ri) / qld_r.reindex(ri).cummax() - 1).min())}}
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from": str(qqq.index[0].date()),
           "slot": slot, "slot_crises": slot_cr, "set": whole, "set_crises": whole_cr, "real": real}
    print(r4(out))
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
