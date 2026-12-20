"""공격 칸 후보 비교 (새 돈 매달 적립): SOXL vs TQQQ vs 반반, 규칙 v2 · 팔고 현금 중심.

매달 첫 거래일에 1씩. 방법: 그냥 보유 / v2 · 팔고 현금 / v2 · 사기만 멈춤 / 추세(기초지수 50·200일선) · 팔고 현금.
반반 = 매달 절반씩 SOXL·TQQQ에 각자 같은 방법으로.
합성 3배(보수 0.95%, 차입 2%): SOXL ← ^SOX, TQQQ ← QQQ. 규칙 v2는 실제 SOXL·TQQQ 주봉 신호(2010~)를 다음 날 적용.
현금 이자 연 2%, 거래 비용 0.25%. 반도체 몫과 함께 빠지는지 보려고 '본체(SOXL)가 −50% 이상 빠진 구간'의 공격 칸 성적도 셈.
결과 → valhalla_portfolio_settings 'dca_compare'."""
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
from reserve_timing import rule_on  # noqa: E402
from stress_test import CRISES, close, r4  # noqa: E402

KEY = "dca_compare"
RATE, FEE = 0.02, 0.0025


def path(px: np.ndarray, on: np.ndarray, dep: np.ndarray, mode: str, amt: float = 1.0) -> np.ndarray:
    cash, qty = 0.0, 0.0
    out = np.empty(len(px))
    for i in range(len(px)):
        cash *= 1 + RATE / 252
        if dep[i]:
            cash += amt
        if mode == "hold" or on[i]:
            if cash > 1e-12:
                qty += cash * (1 - FEE) / px[i]
                cash = 0.0
        elif mode == "sell" and qty > 0:
            cash += qty * px[i] * (1 - FEE)
            qty = 0.0
        out[i] = cash + qty * px[i]
    return out


def stats(v: np.ndarray, deposited: np.ndarray) -> dict:
    peak = np.maximum.accumulate(v)
    return {"final": float(v[-1] / deposited[-1]), "worst_loss": float((v / deposited - 1).min()),
            "mdd": float(np.nanmin(np.where(peak > 0, v / np.where(peak > 0, peak, 1) - 1, 0)))}


def summarize(rows: list[dict]) -> dict:
    df = pd.DataFrame(rows)
    return {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
            "p95": float(df["final"].quantile(0.95)), "loss_share": float((df["final"] < 1).mean()),
            "worst_final": float(df["final"].min()), "median_worst_loss": float(df["worst_loss"].median()),
            "worst_loss": float(df["worst_loss"].min()), "median_mdd": float(df["mdd"].median())}


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    sox, qqq = close("^SOX", False), close("QQQ", True)
    lev = {"SOXL": core.synth_leveraged(sox, 3.0, 0.0095, 0.02), "TQQQ": core.synth_leveraged(qqq, 3.0, 0.0095, 0.02)}
    under = {"SOXL": sox, "TQQQ": qqq}
    idx = lev["SOXL"].dropna().index.intersection(lev["TQQQ"].dropna().index)
    macro = {t: download(t, False) for t in core.MACRO_TICKERS_SIGNAL.values()}
    v2 = dict(core.load_challengers(sb)).get(2)
    real = {"SOXL": (download("SOXL", True), download("SOXX", True)), "TQQQ": (download("TQQQ", True), download("QQQ", True))}
    sig = {}
    for tk, (d, p) in real.items():
        hist = core.build_signal_history(d, p, macro)
        hist = hist[hist["chart_valid"] >= len(core.CHART_SIGNALS) - 1]
        on_v2 = rule_on(hist, v2, idx)
        sig[tk] = {"v2": on_v2, "trend": core.trend_signal(under[tk]).reindex(idx).fillna(False).astype(bool)}
    start = max(sig[t]["v2"].first_valid_index() for t in sig)
    idx_a = idx[idx >= start]
    month = pd.Series(idx.to_period("M"), index=idx)
    first = (month != month.shift(1)).values

    methods = {"그냥 보유": ("hold", None), "v2 · 팔고 현금": ("sell", "v2"), "v2 · 사기만 멈춤": ("pause", "v2"),
               "추세 50·200 · 팔고 현금": ("sell", "trend")}

    def run_seg(seg_idx, mode, key, tickers):
        lo, hi = idx.get_loc(seg_idx[0]), idx.get_loc(seg_idx[-1]) + 1
        dep = first[lo:hi].copy()
        dep[0] = True
        amt = 1.0 / len(tickers)
        v = 0.0
        for tk in tickers:
            on = (np.ones(hi - lo, bool) if key is None else
                  sig[tk][key].reindex(seg_idx).where(lambda s: s.notna(), False).astype(bool).values)
            v = v + path(lev[tk].reindex(seg_idx).ffill().values, on, dep, mode, amt)
        return v, np.cumsum(dep).astype(float)

    res = {}
    soxl_hold_dd = None
    for combo, tks in (("SOXL", ["SOXL"]), ("TQQQ", ["TQQQ"]), ("반반 (SOXL+TQQQ)", ["SOXL", "TQQQ"])):
        for mname, (mode, key) in methods.items():
            out = {}
            for yrs in (5, 10):
                n = 252 * yrs
                rows = []
                for s in range(0, len(idx_a) - n, 21):
                    v, d = run_seg(idx_a[s:s + n], mode, key, tks)
                    rows.append(stats(v, d))
                out[f"{yrs}y"] = summarize(rows) if rows else {}
            cr = {}
            for c, d0 in CRISES.items():
                seg = idx_a[idx_a >= d0][:1260]
                if len(seg) >= 120 and (seg[0] - pd.Timestamp(d0)).days <= 10:
                    v, d = run_seg(seg, mode, key, tks)
                    cr[c] = {**stats(v, d), "years": round(len(seg) / 252, 1)}
            out["crises_5y"] = cr
            if key == "trend":   # 긴 역사(1999~)는 추세·보유만 가능
                pass
            res[f"{combo} | {mname}"] = out
            print(combo, mname, out["5y"].get("median"), out["5y"].get("loss_share"), out["10y"].get("median"))
    # 긴 역사 (1999~): 보유·추세만
    long = {}
    for combo, tks in (("SOXL", ["SOXL"]), ("TQQQ", ["TQQQ"]), ("반반 (SOXL+TQQQ)", ["SOXL", "TQQQ"])):
        for mname in ("그냥 보유", "추세 50·200 · 팔고 현금"):
            mode, key = methods[mname]
            o = {}
            for yrs in (5, 10):
                n = 252 * yrs
                rows = [stats(*run_seg(idx[s:s + n], mode, key, tks)) for s in range(0, len(idx) - n, 21)]
                o[f"{yrs}y"] = summarize(rows)
            long[f"{combo} | {mname}"] = o
    # 본체(SOXL 보유 적립)가 고점 대비 −50% 이상인 날, 공격 칸 후보의 같은 날 낙폭 (같이 빠지는지)
    s_close = lev["SOXL"].reindex(idx_a)
    dd = s_close / s_close.cummax() - 1
    bad = dd < -0.5
    together = {}
    for tk in ("SOXL", "TQQQ"):
        t_close = lev[tk].reindex(idx_a)
        tdd = t_close / t_close.cummax() - 1
        together[tk] = {"median_dd_when_soxl_below_-50": float(tdd[bad].median()), "share_days": float(bad.mean())}
    corr = lev["SOXL"].reindex(idx_a).pct_change().corr(lev["TQQQ"].reindex(idx_a).pct_change())
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from_2010": str(idx_a[0].date()),
           "from_long": str(idx[0].date()), "to": str(idx[-1].date()), "corr_soxl_tqqq": float(corr),
           "together": together, "methods_2010": res, "long_1999": long,
           "note": "매달 1 적립, 배수 = 평가액 ÷ 넣은 돈, 현금 2%, 비용 0.25%, 합성 3배, v2는 실제 주봉 신호 다음 날 적용"}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
