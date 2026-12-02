"""판정 장부: 미국 장 마감 전(장중) 시나리오·다시 사기 판정을 수정 불가 기록으로 남겨요.

valhalla_verdict_log 는 DB 트리거로 수정·삭제가 막혀 있고, 기록 시각은 서버가 정해요.
같은 날·같은 종류는 한 번만 기록돼요(먼저 남긴 판정이 정답 기준)."""
from __future__ import annotations

import datetime as dt
import os
import sys
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402

ET = ZoneInfo("America/New_York")


def _js(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        try:
            out[k] = None if v is None or (isinstance(v, float) and v != v) else (float(v) if hasattr(v, "__float__") and not isinstance(v, (str, bool)) else v)
        except Exception:
            out[k] = str(v)
    return out


def with_today(ticker: str) -> pd.DataFrame:
    """일봉 + 오늘 장중(30분봉)으로 만든 오늘 줄."""
    df = core.clean_ohlcv(yf.download(ticker, period="2y", interval="1d", auto_adjust=False, progress=False, threads=False))
    try:
        intr = core.clean_ohlcv(yf.download(ticker, period="2d", interval="30m", prepost=False, auto_adjust=False,
                                            progress=False, threads=False))
        today = core.intraday_to_daily(intr)
        df = pd.concat([df[~df.index.isin(today.index)], today]).sort_index()
    except Exception:
        traceback.print_exc()
    return df


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    now_et = dt.datetime.now(ET)
    if now_et.weekday() >= 5:
        print("주말이라 기록 안 함")
        return 0
    day = pd.Timestamp(now_et.date())
    rows = core._rows(sb.table(core.PORTFOLIO_SETTINGS).select("*").eq("key", core.SETTINGS_KEY_PLAN).execute())
    plan = rows[0]["value"] if rows else {}
    s = core.scenario_settings(plan)
    soxl = with_today("SOXL")
    if soxl.index[-1] != day:
        print(f"오늘({day.date()}) 장중 가격이 없어요 (휴장?) — 마지막 {soxl.index[-1].date()}")
        return 0
    sox = with_today("^SOX")
    ins = core._rows(sb.table(core.INSIGHT_TABLE).select("*").order("day", desc=True).limit(1).execute())
    payload = (ins[0].get("payload") if ins else {}) or {}
    reb = (payload.get("rebound") or {}).get("latest") or {}
    sox_line = float(reb["prior_low"]) if reb.get("prior_low") else float("nan")
    v1_on = (payload.get("scenario") or {}).get("v1_on")
    now_kst = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)
    snap = core.scenario_snapshot(soxl, float(sox["Close"].iloc[-1]), sox_line, s, v1_on, reb.get("outcome"), now_kst)
    fx = 1350.0
    try:
        fx = float(core._rows(sb.table(core.FX_STD_TABLE).select("usdkrw").order("day", desc=True).limit(1).execute())[0]["usdkrw"])
    except Exception:
        pass
    rb = core.rebuy_method(snap, 0.0, fx)
    # 장 마감(동부 16:00) 전에 돌았으면 장중 기록, GitHub 예약이 늦어 마감 뒤에 돌았으면 intraday=False로 표시
    in_session = now_et.time() < dt.time(16, 0)
    base = {"day": day.strftime("%Y-%m-%d"), "price": round(snap["price"], 4), "intraday": bool(in_session)}
    recs = [
        {**base, "kind": "scenario", "verdict": snap["code"], "reason": snap["why"],
         "payload": _js({"low": snap["low"], "res_low": snap["res_low"], "resistance": snap["resistance"],
                                    "week_close": snap["week_close"], "gate": snap["gate"]["state"],
                                    "event": snap["gate"]["event"], "et": now_et.strftime("%H:%M")})},
        {**base, "kind": "rebuy", "verdict": rb["mode"], "reason": rb["why"],
         "payload": _js({"wait": rb["wait"], "scenario": snap["code"], "et": now_et.strftime("%H:%M")})},
    ]
    # H안 추세 상태 (어제까지의 종가 기준 — 오늘 장중 줄은 빼고) · 실행 가격 = 지금 SOXL
    sox_done = sox[sox.index < day]
    tst = core.trend_state(sox_done["Close"])
    if tst:
        recs.append({**base, "kind": "trend", "verdict": "on" if tst["on"] else "off",
                     "reason": f"반도체 지수 {tst['close']:,.0f} · 200일선 {tst['ma200']:,.0f} ({tst['gap200']:+.1f}%) · 50일선 {tst['ma50']:,.0f}",
                     "payload": _js({"sox": tst["close"], "ma200": tst["ma200"], "ma50": tst["ma50"], "since": tst["since"],
                                     "asof": tst["date"], "et": now_et.strftime("%H:%M")})})
    # 금 추세 (세 번째 세트 대기금용) — GLD 어제까지 종가 기준 · 실행 가격 = 지금 UGL(금 2배)
    try:
        gld = with_today("GLD")
        ugl = with_today("UGL")
        gst = core.trend_state(gld[gld.index < day]["Close"])
        if gst and not ugl.empty:
            recs.append({**base, "price": round(float(ugl["Close"].iloc[-1]), 4), "kind": "trend_gold",
                         "verdict": "on" if gst["on"] else "off",
                         "reason": f"금(GLD) {gst['close']:,.2f} · 200일선 {gst['ma200']:,.2f} ({gst['gap200']:+.1f}%) · 50일선 {gst['ma50']:,.2f}",
                         "payload": _js({"gld": gst["close"], "ma200": gst["ma200"], "ma50": gst["ma50"], "since": gst["since"],
                                         "asof": gst["date"], "et": now_et.strftime("%H:%M")})})
    except Exception:
        traceback.print_exc()
    sb.table(core.VERDICT_TABLE).upsert(recs, on_conflict="day,kind", ignore_duplicates=True).execute()
    print(f"{day.date()} {now_et:%H:%M} ET · SOXL ${snap['price']:.2f} · 시나리오 {snap['code']} · 다시 사기 {rb['mode']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# kick: 2026-12-02 수동 실행 (GitHub 예약 누락)
