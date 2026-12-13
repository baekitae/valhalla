"""세트 후보 발굴 (매달 1일). 원자료: 야후 일봉 — 기초지수/ETF 수정종가, 실제 레버리지 ETF 거래량, FRED 3개월 국채금리.

후보마다:
  · 무한매수 그 자체 성적 (60분할 +10%, 2년 롤링): SOXL이 무한매수에 제일 맞는지
  · 두 번째 세트로 넣었을 때 3가지 구조 (첫 세트 = SOXL H안, 두 번째는 첫 세트 30회차쯤 시작 + 대기금 20일 분할)
      a) 전부 SOXL   b) 무한매수 SOXL + 대기금만 후보   c) 무한매수·대기금 전부 후보
  · SOXL과 상관, 반도체 급락일 상관, 하루 거래대금, 지금 추세
단일종목 2배(엔비디아·테슬라)는 주식 수정종가로 합성.
결과 → valhalla_portfolio_settings 'set_scout'."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import CRISES, close, fred_rate, r4  # noqa: E402

CRISIS_USE = ["닷컴 붕괴 (2000-03)", "리먼 (2008-09)", "코로나 (2020-02)", "2022 반도체 하락 (2021-12)", "2026 6월 고점"]
REAL_FROM = "2025-03-04"


def dollar_volume(tk: str) -> float | None:
    try:
        df = core.clean_ohlcv(yf.download(tk, period="6mo", interval="1d", auto_adjust=False, progress=False, threads=False))
        return float((df["Close"] * df["Volume"]).tail(63).mean())
    except Exception:
        return None


def summarize(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    return {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
            "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
            "median_worst_net": float(df["worst_net"].median()), "p5_worst_net": float(df["worst_net"].quantile(0.05)),
            "worst_net": float(df["worst_net"].min()), "worst_ratio_p5": float(df["min"].quantile(0.05)),
            "ruin_share": float(df["ruin"].mean())}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    sox = close("^SOX", False)
    sox = sox[sox.index >= "1999-01-01"]
    qqq = close("QQQ", True)
    soxl_real = close("SOXL", True)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    on1 = core.trend_signal(sox)
    r1 = s1.pct_change()
    first = {"lev": s1, "on": on1}

    def run_sets(second: dict, ix: pd.DatetimeIndex, real: bool = False) -> tuple[dict, dict]:
        bq = qqq.reindex(ix)
        rows = []
        for st0 in range(0, len(ix) - 504, 21):
            seg = ix[st0:st0 + 504]
            sets = [{**first, "lev": s1.reindex(seg)}, {**second, "lev": second["lev"].reindex(seg),
                                                         **({"reserve": second["reserve"].reindex(seg)} if second.get("reserve") is not None else {})}]
            r = core.sim_multi_sets(bq.reindex(seg), sets)
            if r:
                rows.append(r)
        cr = {}
        for cname in CRISIS_USE:
            seg = ix[ix >= CRISES[cname]][:504]
            if len(seg) < 200 or (seg[0] - pd.Timestamp(CRISES[cname])).days > 10:
                continue
            sets = [{**first, "lev": s1.reindex(seg)}, {**second, "lev": second["lev"].reindex(seg),
                                                         **({"reserve": second["reserve"].reindex(seg)} if second.get("reserve") is not None else {})}]
            r = core.sim_multi_sets(bq.reindex(seg), sets)
            if r:
                cr[cname] = {"worst_net": r["worst_net"], "net": r["net"]}
        return summarize(pd.DataFrame(rows)), cr

    base_cache: dict = {}
    out = {}
    for name, (under, etf, lev, exp, cat) in core.SCOUT_UNIVERSE.items():
        try:
            u = sox if under == "^SOX" else close(under, True)
            u = u[u.index >= "1999-01-01"]
            if len(u) < 800:
                raise ValueError("자료 부족")
            L = s1 if under == "^SOX" else core.synth_leveraged(u, float(lev), exp, rate)
            on = on1 if under == "^SOX" else core.trend_signal(u)
            try:
                real = close(etf, True)
            except Exception:
                real = pd.Series(dtype=float)
        except Exception as exc:
            print(name, "건너뜀", exc)
            continue
        rr = L.pct_change()
        both = pd.concat([r1, rr], axis=1, keys=["a", "b"]).dropna()
        both = both[both.index >= "2000-01-01"]
        recent = both[both.index >= both.index[-1] - pd.Timedelta(days=730)]
        down = both[both["a"] < both["a"].quantile(0.1)]
        # 무한매수 그 자체 (60분할 +10%, 2년 롤링)
        Lw = L[L.index >= "2000-01-01"]
        inf_rows = []
        for st0 in range(0, len(Lw) - 504, 21):
            r = core.sim_infinite(Lw.iloc[st0:st0 + 504], splits=60, target=0.10)
            if r:
                inf_rows.append({"final": r["final"], "ruin": r["ruin"], "cycles": r["cycles"], "realized": r["realized"], "mdd": r["mdd"]})
        idf = pd.DataFrame(inf_rows)
        inf = {"loss_share": float((idf["final"] < 1).mean()), "median_final": float(idf["final"].median()),
               "p5_final": float(idf["final"].quantile(0.05)), "ruin_share": float(idf["ruin"].mean()),
               "cycles_per_year": float(idf["cycles"].median() / 2), "realized_per_month": float(idf["realized"].median() / 24),
               "median_mdd": float(idf["mdd"].median())} if len(idf) else {}
        vol = float(rr[rr.index >= "2000-01-01"].std() * np.sqrt(252))
        # 두 번째 세트 3가지 구조 (같은 기간)
        start = max(pd.Timestamp("2000-01-01"), L.dropna().index[0] + pd.Timedelta(days=300))   # 추세 계산(200일) 여유
        ix = s1.index[s1.index >= start].intersection(L.dropna().index).intersection(qqq.index)
        key = str(ix[0].date())
        if key not in base_cache:
            base_cache[key] = run_sets({"lev": s1, "on": on1, "reserve_days": 20, "stagger": True}, ix)
        a_sum, a_cr = base_cache[key]
        structs = {"a": {"summary": a_sum, "crises": a_cr}}
        if under != "^SOX":
            tax = core.PTP_SELL_TAX if etf in core.PTP_TICKERS else 0.0     # PTP: 팔 때 매도 금액 10%
            b_sum, b_cr = run_sets({"lev": s1, "on": on, "reserve": L, "reserve_days": 20, "stagger": True, "res_sell_tax": tax}, ix)
            c_sum, c_cr = run_sets({"lev": L, "on": on, "reserve_days": 20, "stagger": True,
                                    "inf_sell_tax": tax, "res_sell_tax": tax}, ix)
            structs["b"] = {"summary": b_sum, "crises": b_cr}
            structs["c"] = {"summary": c_sum, "crises": c_cr}
        # 실제 가격 (2025-03~)
        realr = {}
        if len(real) > 60:
            ri = soxl_real.index.intersection(real.index).intersection(qqq.index)
            ri = ri[ri >= REAL_FROM]
            for sk, sec in {"a": {"lev": soxl_real, "on": on1}, "b": {"lev": soxl_real, "on": on, "reserve": real},
                            "c": {"lev": real, "on": on}}.items():
                if sk != "a" and under == "^SOX":
                    continue
                sets = [{"lev": soxl_real.reindex(ri), "on": on1},
                        {**sec, "lev": sec["lev"].reindex(ri), "reserve_days": 20, "stagger": True,
                         **({"reserve": sec["reserve"].reindex(ri)} if sec.get("reserve") is not None else {})}]
                r = core.sim_multi_sets(qqq.reindex(ri), sets)
                realr[sk] = r.get("net") if r else None
        dv = dollar_volume(etf)
        rules = core.SCOUT_RULES
        passes = {}
        for sk in ("b", "c"):
            sm = (structs.get(sk) or {}).get("summary") or {}
            if not sm or not a_sum:
                continue
            passes[sk] = bool(sm["p5_worst_net"] > a_sum["p5_worst_net"] and sm["median_net"] >= rules["net_keep"] * a_sum["median_net"])
        out[name] = {"category": cat, "underlying": under, "etf": etf, "lev": lev, "from": key, "vol": vol,
                     "corr": float(both["a"].corr(both["b"])), "corr_recent": float(recent["a"].corr(recent["b"])),
                     "corr_down": float(down["a"].corr(down["b"])), "dollar_vol": dv,
                     "liquid": bool(dv is not None and dv >= rules["dollar_vol_min"]),
                     "low_corr": bool(both["a"].corr(both["b"]) < rules["corr_max"]),
                     "trend_on_now": bool(on.iloc[-1]), "ptp": etf in core.PTP_TICKERS, "infinite": inf, "structs": structs, "real": realr, "passes": passes}
        print(name, key, f"corr {out[name]['corr']:.2f}", f"vol {vol:.2f}", f"dv {dv}", inf.get("median_final"),
              {k: (v.get("summary") or {}).get("p5_worst_net") for k, v in structs.items()},
              {k: (v.get("summary") or {}).get("median_net") for k, v in structs.items()}, passes, realr)
    run_at = dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.SCOUT_KEY, "value": r4({"run_at": run_at, "rules": core.SCOUT_RULES,
                                                                                 "candidates": out})}, on_conflict="key").execute()
    print("세트 후보 발굴 저장", run_at, len(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
