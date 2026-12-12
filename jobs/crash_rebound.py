"""SOXL '하루 −10% 이상 폭락 → 다음 날 +10% 이상 반등' 사례 전수 조사 (2010-03 상장 이후 실제 가격).

각 사례: 폭락일(D) 종가 · 반등일(D+1) 종가 · 반등 다음 날 방향 · 21거래일 안에 D 종가 아래로 재하락했는지(언제) ·
반등일 종가 기준 5·21·63거래일 수익률 · 63거래일 안 최저(반등일 종가 대비).
기준을 조금 바꾼 변형(−8%/+8%, −12%/+12%)도 같이. 2년물 금리 자료(야후 2YY=F · FRED DGS2)가 받아지는지도 점검.
결과 → valhalla_portfolio_settings 'crash_rebound'."""
from __future__ import annotations

import datetime as dt
import io
import os
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import r4  # noqa: E402

KEY = "crash_rebound"


def events(c: pd.Series, down: float, up: float) -> list[dict]:
    r = c.pct_change()
    out = []
    for i in range(1, len(c) - 1):
        if r.iloc[i] <= -down and r.iloc[i + 1] >= up:
            d, b = c.index[i], c.index[i + 1]
            crash_close, reb_close = float(c.iloc[i]), float(c.iloc[i + 1])
            fut = c.iloc[i + 2:]
            nxt = float(fut.iloc[0] / reb_close - 1) if len(fut) else None
            w21 = fut.iloc[:21]
            below = w21[w21 < crash_close]
            row = {"crash": str(d.date()), "rebound": str(b.date()), "crash_ret": float(r.iloc[i]), "rebound_ret": float(r.iloc[i + 1]),
                   "crash_close": crash_close, "rebound_close": reb_close, "next_day": nxt,
                   "days_seen": int(len(w21)),
                   "below_21": (bool(len(below)) if len(w21) >= 21 or len(below) else None),
                   "below_day": int(w21.index.get_loc(below.index[0]) + 1) if len(below) else None}
            for n in (5, 21, 63):
                row[f"ret_{n}"] = float(fut.iloc[n - 1] / reb_close - 1) if len(fut) >= n else None
            w63 = fut.iloc[:63]
            row["low_63"] = float(w63.min() / reb_close - 1) if len(w63) else None
            out.append(row)
    return out


def summary(ev: list[dict]) -> dict:
    done = [e for e in ev if e["below_21"] is not None]
    nd = [e["next_day"] for e in ev if e["next_day"] is not None]

    def med(k):
        v = [e[k] for e in ev if e[k] is not None]
        return float(np.median(v)) if v else None

    def pos(k):
        v = [e[k] for e in ev if e[k] is not None]
        return (sum(x > 0 for x in v) / len(v)) if v else None
    return {"n": len(ev), "judged": len(done), "below_21": sum(e["below_21"] for e in done),
            "below_21_share": (sum(e["below_21"] for e in done) / len(done)) if done else None,
            "next_up": sum(x > 0 for x in nd), "next_down": sum(x < 0 for x in nd), "next_flat": sum(x == 0 for x in nd),
            "ret_5_med": med("ret_5"), "ret_21_med": med("ret_21"), "ret_63_med": med("ret_63"),
            "ret_21_pos": pos("ret_21"), "ret_63_pos": pos("ret_63"), "low_63_med": med("low_63")}


def probe_2y() -> dict:
    out = {}
    try:
        d = core.clean_ohlcv(yf.download("2YY=F", period="1y", interval="1d", auto_adjust=False, progress=False, threads=False))
        out["yahoo_2YY=F"] = {"rows": int(len(d)), "last": float(d["Close"].dropna().iloc[-1]) if len(d) else None,
                              "last_date": str(d.index[-1].date()) if len(d) else None}
    except Exception as exc:
        out["yahoo_2YY=F"] = {"error": str(exc)[:200]}
    try:
        raw = urllib.request.urlopen("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2", timeout=30).read().decode()
        df = pd.read_csv(io.StringIO(raw))
        s = pd.to_numeric(df.iloc[:, 1], errors="coerce").dropna()
        out["fred_DGS2"] = {"rows": int(len(s)), "last": float(s.iloc[-1]), "last_date": str(df.iloc[s.index[-1], 0])}
    except Exception as exc:
        out["fred_DGS2"] = {"error": str(exc)[:200]}
    return out


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    soxl = core.clean_ohlcv(yf.download("SOXL", period="max", interval="1d", auto_adjust=True, progress=False, threads=False))["Close"].dropna()
    main_ev = events(soxl, 0.10, 0.10)
    var = {f"−{int(a * 100)}% → +{int(b * 100)}%": summary(events(soxl, a, b)) for a, b in ((0.08, 0.08), (0.12, 0.12))}
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from": str(soxl.index[0].date()),
           "to": str(soxl.index[-1].date()), "main": {"rule": "−10% → +10%", "summary": summary(main_ev), "events": main_ev},
           "variants": var, "probe_2y": probe_2y()}
    print(r4({k: v for k, v in out.items() if k != "main"}), r4(out["main"]["summary"]))
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
