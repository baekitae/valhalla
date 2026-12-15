"""여름방학(약 140거래일)까지 새 무한매수 1,000만(60분할)으로 실현 이익이 얼마나 나왔나 — 합성 SOXL, 과거 모든 시작점.
대기금은 빼고(추세 신호를 항상 꺼짐으로) 무한매수 칸만. 지금처럼 2년 고점 대비 −80% 아래에서 시작한 경우를 따로.
결과 → valhalla_portfolio_settings 'summer_goal'."""
from __future__ import annotations
import datetime as dt, os, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import close, fred_rate, r4  # noqa: E402

KEY, DAYS, SET = "summer_goal", 140, 40_000_000


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate(); rate = rate if len(rate) else 0.02
    sox = close("^SOX", False); sox = sox[sox.index >= "1995-01-01"]
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    base = sox  # QQQ 칸은 팔지 않으니 실현 이익에 영향 없음
    off = pd.Series(False, index=s1.index)
    dd = s1 / s1.rolling(504, min_periods=1).max() - 1
    rows = []
    idx = s1.index
    for st in range(250, len(idx) - DAYS, 5):
        seg = idx[st:st + DAYS]
        r = core.sim_plan(s1.reindex(seg), base.reindex(seg), "H", off, deposit_at_start=True, keep=True)
        if not r:
            continue
        real = float(r["realized"][-1] / r["dep"][-1] * SET)   # 무한매수 1,000만 칸의 실현 이익(원)
        unreal = float((r["eq"][-1] - r["dep"][-1]) / r["dep"][-1] * SET)
        rows.append({"start": str(seg[0].date()), "real": real, "total": unreal, "dd": float(dd.loc[seg[0]])})
    df = pd.DataFrame(rows)

    def summ(d):
        return {"n": int(len(d)), "median": float(d["real"].median()), "p25": float(d["real"].quantile(0.25)),
                "p75": float(d["real"].quantile(0.75)), "p10": float(d["real"].quantile(0.10)), "p90": float(d["real"].quantile(0.90)),
                "ge600": float((d["real"] >= 6_000_000).mean()), "ge300": float((d["real"] >= 3_000_000).mean()),
                "total_med": float(d["total"].median())}
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "days": DAYS, "all": summ(df),
           "after_crash": summ(df[df["dd"] <= -0.80]), "recent": rows[-5:]}
    print(r4(out))
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
