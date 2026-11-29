"""세금 검증 리포트: 기준환율(결제일)·선입선출/이동평균으로 2026 실현손익과 12월 손절 수량을 다시 계산해 출력."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 20)


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    j = pd.DataFrame(core.sb_fetch_all(sb, "trade_journal"))
    j["Qty"] = j["Qty"].astype(float)
    j["Price"] = j["Price"].astype(float)
    fx = pd.DataFrame(core._rows(sb.table(core.FX_STD_TABLE).select("*").order("day").limit(5000).execute()))
    fx = pd.Series(fx["usdkrw"].astype(float).values, index=pd.to_datetime(fx["day"])).sort_index()
    plan = core._rows(sb.table(core.PORTFOLIO_SETTINGS).select("*").eq("key", core.SETTINGS_KEY_PLAN).execute())[0]["value"]
    toss = float(plan.get("realized_toss_krw", 0) or 0)
    price = float(os.environ.get("PRICE", "36.57"))
    fx_sell = float(fx.iloc[-1])
    fee = float(os.environ.get("FEE", "0.0025"))
    print(f"journal {len(j)}줄 · 기준환율 {len(fx)}일 (최근 {fx.index[-1].date()} {fx_sell:,.2f}) · 토스 2026 실현 {toss:,.0f}원 · 수수료율 {fee}")
    for method in ("fifo", "avg"):
        for fr in (0.0, fee):
            sells, lots = core.tax_ledger(j, fx, method, fr)
            sm = core.tax_year_summary(sells, 2026)
            total = sm["gain"] + toss
            need = max(0.0, total - core.TAX["deduction_krw"])
            print(f"\n=== {method} · 수수료 {fr} === 키움 2026 실현 {sm['gain']:,.0f}원 · +토스 = {total:,.0f} · "
                  f"손절 필요 {need:,.0f} · 누락수량 {sm['missing']}")
            if fr == 0.0:
                print(sm["by_account"].round(0).to_string(index=False))
            soxl = lots[lots["Ticker"] == "SOXL"]
            per = soxl.groupby("Account").apply(lambda g: pd.Series({"qty": g["Qty"].sum(),
                                                                       "costKRW/주": (g["CostKRW"] * g["Qty"]).sum() / g["Qty"].sum()}))
            print(per.round(0).to_string())
            h = core.harvest_fifo(need, lots, price, fx_sell, "SOXL", fr)
            print(h.to_string(index=False))
            print(f"합계 {int(h['팔 주식'].sum())}주 · 손실 {h['확정 손실(원)'].sum():,.0f} · 현금 {h['들어오는 돈(원)'].sum():,.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
