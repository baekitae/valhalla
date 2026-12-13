"""H안 QQQ 칸 조합 비교: QQQ · QLD(나스닥 2배) · UGL(금 2배)을 여러 비율로.

규칙: 칸 1,000만을 24개월 나눠 사는데 매달 조합 비율대로 나눠 사고, 다시 맞추지 않고(팔지 않고) 보유.
UGL(금2배)은 PTP라 끝에 팔 때 그 몫의 10%를 뺌(원천징수). 금1배(GLD, PTP 아님)도 비교.
금은 GLD(2004-11~) 앞을 금 선물(GC=F, 2000-08~)로 이어 붙여 닷컴 하락 일부도 들어가게 함. 2배는 합성(보수 0.95% · 차입금리).
1) 칸만: 5·10년 창 · 위기 시작  2) 세트 전체(H안, 대기금 20분할): 5년 창 · 위기 시작
결과 → valhalla_portfolio_settings 'qqq_mix'."""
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

KEY = "qqq_mix"
MIXES = {
    "QQQ 100": {"QQQ": 1.0},
    "QLD 100": {"QLD": 1.0},
    "QQQ 50 · QLD 50": {"QQQ": 0.5, "QLD": 0.5},
    "QQQ 70 · 금2배 30": {"QQQ": 0.7, "UGL": 0.3},
    "QQQ 50 · 금2배 50": {"QQQ": 0.5, "UGL": 0.5},
    "QLD 70 · 금2배 30": {"QLD": 0.7, "UGL": 0.3},
    "QLD 50 · 금2배 50": {"QLD": 0.5, "UGL": 0.5},
    "QQQ·QLD·금2배 1/3씩": {"QQQ": 1 / 3, "QLD": 1 / 3, "UGL": 1 / 3},
    "QQQ 50 · QLD 25 · 금2배 25": {"QQQ": 0.5, "QLD": 0.25, "UGL": 0.25},
    "QQQ 50 · QLD 25 · 금1배 25": {"QQQ": 0.5, "QLD": 0.25, "GLD": 0.25},
    "QLD 50 · 금1배 50": {"QLD": 0.5, "GLD": 0.5},
    "QLD 70 · 금1배 30": {"QLD": 0.7, "GLD": 0.3},
    "QQQ 70 · 금1배 30": {"QQQ": 0.7, "GLD": 0.3},
    "금2배 100 (참고)": {"UGL": 1.0},
}


def gold_spliced() -> pd.Series:
    gld = close("GLD", True)
    try:
        gc = close("GC=F", False)
    except Exception:
        gc = pd.Series(dtype=float)
    if gc.empty:
        return gld
    first = gld.index[0]
    head = gc[gc.index < first]
    if head.empty:
        return gld
    scale = gld.iloc[0] / gc[gc.index <= first].iloc[-1]
    return pd.concat([head * scale, gld]).sort_index()


def mix_dca(px: dict, w: dict, idx) -> np.ndarray:
    return sum(wt * core._dca_equity(px[k].reindex(idx).ffill(), 24, 0.0025) for k, wt in w.items())


def ptp_cut(px, w, seg) -> float:
    """끝에 팔 때 PTP(금2배 UGL) 몫의 10% 원천징수."""
    return 0.10 * w.get("UGL", 0.0) * float(core._dca_equity(px["UGL"].reindex(seg).ffill(), 24, 0.0025)[-1]) if w.get("UGL") else 0.0


def slot_stats(px, w, idx, years) -> dict:
    n = 252 * years
    rows = []
    for s in range(0, len(idx) - n, 21):
        seg = idx[s:s + n]
        eq = mix_dca(px, w, seg)
        rows.append({"final": float(eq[-1] - ptp_cut(px, w, seg)), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "low": float(eq.min())})
    df = pd.DataFrame(rows)
    return {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
            "loss_share": float((df["final"] < 1).mean()), "median_mdd": float(df["mdd"].median()),
            "worst_mdd": float(df["mdd"].min()), "worst_low": float(df["low"].min())}


def set_run(s1, on1, px, w, seg) -> dict:
    r = core.sim_plan(s1.reindex(seg), px["QQQ"].reindex(seg).ffill(), "H", on1, deposit_at_start=True, reserve_days=20, keep=True)
    if not r:
        return {}
    i2 = r["idx"]
    eq = r["eq"] - core._dca_equity(px["QQQ"].reindex(i2).ffill(), 24, 0.0025) + mix_dca(px, w, i2)
    net = eq - r["dep"]
    return {"final": float((eq[-1] - ptp_cut(px, w, i2)) / r["dep"][-1]), "worst_net": float(net.min()),
            "mdd": float((eq / np.maximum.accumulate(eq) - 1).min())}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    sox = close("^SOX", False)
    qqq = close("QQQ", True)
    gold = gold_spliced()
    px = {"QQQ": qqq, "QLD": core.synth_leveraged(qqq, 2.0, 0.0095, rate), "UGL": core.synth_leveraged(gold, 2.0, 0.0095, rate),
          "GLD": gold}   # GLD 가격 자체(보수 이미 반영) · 2004 전은 금 선물
    idx = qqq.index.intersection(px["UGL"].dropna().index)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    on1 = core.trend_signal(sox)
    sidx = idx.intersection(s1.dropna().index)
    res = {}
    for name, w in MIXES.items():
        slot = {f"{y}년": slot_stats(px, w, idx, y) for y in (5, 10)}
        slot_cr = {}
        for c, d in CRISES.items():
            seg = idx[idx >= d][:1260]
            if len(seg) >= 60 and (seg[0] - pd.Timestamp(d)).days <= 10:
                eq = mix_dca(px, w, seg)
                slot_cr[c] = {"final": float(eq[-1] - ptp_cut(px, w, seg)), "low": float(eq.min()), "years": round(len(seg) / 252, 1)}
        rows = []
        for s in range(0, len(sidx) - 1260, 21):
            r = set_run(s1, on1, px, w, sidx[s:s + 1260])
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        set5 = {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
                "loss_share": float((df["final"] < 1).mean()), "worst_net": float(df["worst_net"].min()),
                "median_mdd": float(df["mdd"].median())}
        set_cr = {}
        for c, d in CRISES.items():
            seg = sidx[sidx >= d][:504]
            if len(seg) >= 60 and (seg[0] - pd.Timestamp(d)).days <= 10:
                set_cr[c] = set_run(s1, on1, px, w, seg)
        res[name] = {"slot": slot, "slot_crises": slot_cr, "set5": set5, "set_crises": set_cr}
        print(name, slot["5년"], slot["10년"]["median"], set5)
    corr = px["QQQ"].reindex(idx).pct_change().corr(px["UGL"].reindex(idx).pct_change())
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from": str(idx[0].date()),
           "gold_from_gld": str(close("GLD", True).index[0].date()), "corr_qqq_gold": float(corr), "mixes": res}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
