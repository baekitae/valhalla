"""새로 넣을 돈 · 매달 같은 금액 적립: SOXL 그냥 보유 vs 규칙 v2 vs H안(반도체 지수 추세) vs QQQ(참고).

매달 첫 거래일에 1씩 넣음. 방법:
  그냥 보유        : 넣는 즉시 SOXL
  ○○ · 사기만 멈춤 : 신호 켜짐이면 넣은 돈 + 모아 둔 현금으로 SOXL, 꺼짐이면 현금으로 모음(이미 산 건 계속 보유)
  ○○ · 팔고 현금   : 켜짐이면 위와 같음, 꺼짐이 되면 들고 있던 SOXL도 전부 팔아 현금
현금에는 연 2% 이자(3개월 국채 대용), 거래 비용 편도 0.25%. SOXL은 반도체 지수 합성 3배(보수 0.95%).
구간: 1999~ 긴 역사(추세 방법만) / 2010~ (규칙 v2 포함) · 5년·10년 창 21일 간격 · 위기 직전 시작.
결과 → valhalla_portfolio_settings 'dca_timing'."""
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
from reserve_timing import above_ma, rule_on  # noqa: E402
from stress_test import CRISES, close, r4  # noqa: E402

KEY = "dca_timing"
RATE, FEE = 0.02, 0.0025


def sim(px: np.ndarray, on: np.ndarray, dep_day: np.ndarray, mode: str) -> dict:
    cash, qty, deposited = 0.0, 0.0, 0.0
    worst_loss, peak, mdd = 0.0, 0.0, 0.0
    for i in range(len(px)):
        cash *= 1 + RATE / 252
        if dep_day[i]:
            cash += 1.0
            deposited += 1.0
        if mode == "hold" or on[i]:
            if cash > 1e-12:
                qty += cash * (1 - FEE) / px[i]
                cash = 0.0
        elif mode == "sell" and qty > 0:
            cash += qty * px[i] * (1 - FEE)
            qty = 0.0
        v = cash + qty * px[i]
        if deposited > 0:
            worst_loss = min(worst_loss, v / deposited - 1)
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1) if peak > 0 else mdd
    return {"final": (cash + qty * px[-1]) / deposited, "worst_loss": worst_loss, "mdd": mdd}


def windows(px: pd.Series, on: pd.Series, idx, mode: str, years: int) -> dict:
    n = 252 * years
    p, o = px.reindex(idx).ffill().values, on.reindex(idx).fillna(False).astype(bool).values
    month = pd.Series(idx.to_period("M"), index=idx)
    first = (month != month.shift(1)).values
    rows = []
    for s in range(0, len(idx) - n, 21):
        d = first[s:s + n].copy()
        d[0] = True
        rows.append(sim(p[s:s + n], o[s:s + n], d, mode))
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    return {"n": int(len(df)), "median": float(df["final"].median()), "p5": float(df["final"].quantile(0.05)),
            "p95": float(df["final"].quantile(0.95)), "loss_share": float((df["final"] < 1).mean()),
            "worst_final": float(df["final"].min()), "median_worst_loss": float(df["worst_loss"].median()),
            "worst_loss": float(df["worst_loss"].min()), "median_mdd": float(df["mdd"].median())}


def crisis(px, on, idx, mode, years=5) -> dict:
    out = {}
    month = pd.Series(idx.to_period("M"), index=idx)
    first = (month != month.shift(1))
    for c, d in CRISES.items():
        seg = idx[idx >= d][:252 * years]
        if len(seg) < 120 or (seg[0] - pd.Timestamp(d)).days > 10:
            continue
        dd = first.reindex(seg).values.copy()
        dd[0] = True
        r = sim(px.reindex(seg).ffill().values, on.reindex(seg).fillna(False).astype(bool).values, dd, mode)
        r["years"] = round(len(seg) / 252, 1)
        out[c] = r
    return out


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    sox = close("^SOX", False)
    qqq = close("QQQ", True)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, 0.02)
    idx = s1.dropna().index.intersection(qqq.index)
    always = pd.Series(True, index=idx)
    signals = {"H안": core.trend_signal(sox), "200일선": above_ma(sox, 200)}
    soxl, soxx = download("SOXL", True), download("SOXX", True)
    macro = {t: download(t, False) for t in core.MACRO_TICKERS_SIGNAL.values()}
    hist = core.build_signal_history(soxl, soxx, macro)
    hist = hist[hist["chart_valid"] >= len(core.CHART_SIGNALS) - 1]
    for v, rule in core.load_challengers(sb):
        if v == 2:
            signals["규칙 v2"] = rule_on(hist, rule, idx)
    v2_start = signals["규칙 v2"].first_valid_index() if "규칙 v2" in signals else idx[0]
    idx_a = idx[idx >= v2_start]

    methods = {"그냥 보유 (SOXL)": (s1, always, "hold"), "참고: QQQ 적립": (qqq, always, "hold")}
    for name, on in signals.items():
        on = on.where(on.notna(), False).astype(bool)
        methods[f"{name} · 사기만 멈춤"] = (s1, on, "pause")
        methods[f"{name} · 팔고 현금"] = (s1, on, "sell")
    res = {}
    for name, (px, on, mode) in methods.items():
        is_v2 = name.startswith("규칙 v2")
        res[name] = {"A_2010_5y": windows(px, on, idx_a, mode, 5), "A_2010_10y": windows(px, on, idx_a, mode, 10),
                     "B_long_5y": {} if is_v2 else windows(px, on, idx, mode, 5),
                     "B_long_10y": {} if is_v2 else windows(px, on, idx, mode, 10),
                     "crises_5y": crisis(px, on, idx_a if is_v2 else idx, mode)}
        print(name, res[name]["A_2010_5y"].get("median"), res[name]["B_long_10y"].get("median"),
              res[name]["B_long_5y"].get("loss_share"))
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "from_long": str(idx[0].date()),
           "from_2010": str(idx_a[0].date()), "to": str(idx[-1].date()),
           "note": "매달 1씩 적립, 배수 = 평가액 ÷ 넣은 돈, 현금 이자 연 2%, 비용 0.25%, SOXL 합성 3배", "methods": res}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
