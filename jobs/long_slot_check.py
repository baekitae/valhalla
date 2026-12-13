"""장기 칸 앞으로 검증: QQQ 100 vs QQQ 50 · QLD 25 · 금1배(GLD) 25 — 실제 ETF 가격으로 매주.

1) 모의 장기 칸: 시작일부터 1,000만을 24개월 나눠 사고 보유(둘 다 같은 날, 같은 방식)
2) 전제 점검: 나스닥(QQQ)과 금(GLD)의 하루 수익률 상관 — 최근 1년·3개월 (과거 평균 ≈ 0)
3) 과거 범위: 합성으로 구한 '1년 뒤' 나쁜 5% 선과 실제 모의 결과 비교
경고: ① 1년 상관 > 0.5 (주의: 과거 1년 상관의 95% 선 초과) ② 둘 다 빠지는 달이 최근 6개월 중 4번 이상 ③ 1년 이상 지났는데 과거 나쁜 5%보다 나쁨
결과 → valhalla_portfolio_settings 'long_slot_check'."""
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
from qqq_mix import gold_spliced, mix_dca  # noqa: E402

KEY = "long_slot_check"
START = "2026-12-08"
MIX = {"QQQ": 0.5, "QLD": 0.25, "GLD": 0.25}   # 기본 조합 · 금은 1배(GLD, PTP 아님)


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    qqq, qld, ugl, gld = close("QQQ", True), close("QLD", True), close("UGL", True), close("GLD", True)
    real = {"QQQ": qqq, "QLD": qld, "UGL": ugl, "GLD": gld}
    # 1) 모의 장기 칸 (실제 ETF)
    idx = qqq.index.intersection(qld.index).intersection(gld.index)
    seg = idx[idx >= START]
    paper = {}
    if len(seg) >= 1:
        a, b = mix_dca(real, {"QQQ": 1.0}, seg), mix_dca(real, MIX, seg)
        paper = {"days": int(len(seg)), "from": str(seg[0].date()), "to": str(seg[-1].date()),
                 "QQQ": float(a[-1]), "MIX": float(b[-1]),
                 "QQQ_mdd": float((a / np.maximum.accumulate(a) - 1).min()), "MIX_mdd": float((b / np.maximum.accumulate(b) - 1).min()),
                 "series": [{"d": str(d.date()), "QQQ": float(x), "MIX": float(y)} for d, x, y in zip(seg[::5], a[::5], b[::5])]}
    # 2) 전제: 나스닥·금 상관
    r = pd.DataFrame({"q": qqq.pct_change(), "g": gld.pct_change()}).dropna()
    corr = {"1y": float(r["q"].iloc[-252:].corr(r["g"].iloc[-252:])), "3m": float(r["q"].iloc[-63:].corr(r["g"].iloc[-63:])),
            "all": float(r["q"].corr(r["g"]))}
    roll = r["q"].rolling(252).corr(r["g"]).dropna()
    corr["hist_p95_1y"] = float(roll.quantile(0.95))
    m = pd.DataFrame({"q": qqq.resample("ME").last().pct_change(), "g": gld.resample("ME").last().pct_change()}).dropna()
    both_down_6m = int(((m["q"] < 0) & (m["g"] < 0)).iloc[-6:].sum())
    # 3) 과거 범위 (합성, 2000-08~): 시작 뒤 1년 · 2년
    px = {"QQQ": qqq, "QLD": core.synth_leveraged(qqq, 2.0, 0.0095, rate),
          "UGL": core.synth_leveraged(gold_spliced(), 2.0, 0.0095, rate), "GLD": gold_spliced()}
    hidx = qqq.index.intersection(px["UGL"].dropna().index)
    hist = {}
    for y in (1, 2):
        n = 252 * y
        fa = [mix_dca(px, MIX, hidx[s:s + n])[-1] for s in range(0, len(hidx) - n, 21)]
        fq = [mix_dca(px, {"QQQ": 1.0}, hidx[s:s + n])[-1] for s in range(0, len(hidx) - n, 21)]
        hist[f"{y}년"] = {"MIX_p5": float(np.quantile(fa, 0.05)), "MIX_med": float(np.median(fa)),
                         "QQQ_p5": float(np.quantile(fq, 0.05)), "QQQ_med": float(np.median(fq))}
    warn = []
    if corr["1y"] > 0.5:
        warn.append(f"나스닥·금 최근 1년 상관 {corr['1y']:.2f} — 0.5를 넘었어요(과거 평균 {corr['all']:.2f}). 금이 받쳐 주는 효과가 약해졌을 수 있어요.")
    elif corr["1y"] > corr["hist_p95_1y"]:
        warn.append(f"주의: 나스닥·금 최근 1년 상관 {corr['1y']:.2f} — 과거 1년 상관의 95%보다 높아요(기준 {corr['hist_p95_1y']:.2f}). "
                    "지금은 금이 나스닥을 받쳐 주는 힘이 평소보다 약해요.")
    if both_down_6m >= 4:
        warn.append(f"최근 6개월 중 {both_down_6m}달이 나스닥·금 둘 다 내렸어요.")
    if paper and paper["days"] >= 252:
        yk = "2년" if paper["days"] >= 504 else "1년"
        if paper["MIX"] < hist[yk]["MIX_p5"]:
            warn.append(f"모의 장기 칸이 {yk} 지났는데 {paper['MIX']:.2f}배 — 과거 나쁜 5%({hist[yk]['MIX_p5']:.2f}배)보다 나빠요. 정기 점검에서 따져 봐요.")
    out = {"ran": dt.datetime.utcnow().isoformat(timespec="seconds"), "start": START, "mix": MIX, "paper": paper,
           "corr": corr, "both_down_6m": both_down_6m, "hist": hist, "warn": warn}
    print({k: v for k, v in out.items() if k != "paper"}, paper.get("QQQ"), paper.get("MIX"))
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": KEY, "value": r4(out)}, on_conflict="key").execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
