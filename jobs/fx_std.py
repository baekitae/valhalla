"""서울외국환중개 기준환율(원/달러) 수집 → valhalla_fx_std. 매수·매도 날짜 검증도 함께 출력.

세금(소득세법 시행령 제178조의5)은 결제일 기준환율을 써요. 야후 USDKRW 종가가 아니에요."""
from __future__ import annotations

import datetime as dt
import os
import sys
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402


def fetch_smbs(start: str, end: str) -> pd.Series:
    url = core.SMBS_URL.format(start=start, end=end)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=30).read()
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return core.parse_smbs_xml(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return pd.Series(dtype=float)


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    today = dt.date.today()
    first = int(os.environ.get("FX_FROM_YEAR", "2024"))
    got = []
    for y in range(first, today.year + 1):
        s = fetch_smbs(f"{y}-01-01", f"{y}-12-31" if y < today.year else today.isoformat())
        print(f"{y}: 기준환율 {len(s)}일 · {s.index.min().date() if len(s) else '-'} ~ {s.index.max().date() if len(s) else '-'}")
        got.append(s)
    fx = pd.concat(got).sort_index() if got else pd.Series(dtype=float)
    fx = fx[~fx.index.duplicated(keep="last")]
    if fx.empty:
        print("기준환율을 받지 못했어요")
        return 1
    rows = [{"day": d.strftime("%Y-%m-%d"), "usdkrw": float(v), "source": "smbs"} for d, v in fx.items()]
    for i in range(0, len(rows), 500):
        sb.table(core.FX_STD_TABLE).upsert(rows[i:i + 500]).execute()
    print(f"저장 {len(rows)}일 · 최근 {fx.index[-1].date()} {fx.iloc[-1]:,.2f}원")

    # 날짜 뜻 검증: 일지 날짜(=결제일 가정)의 직전 미국 거래일 고가~저가 안에 체결가가 있는지
    if os.environ.get("CHECK_DATES", "1") == "1":
        import yfinance as yf
        j = core._rows(sb.table("trade_journal").select("Date,Account,Ticker,Action,Price").eq("Ticker", "SOXL").execute())
        j = pd.DataFrame(j)
        px = core.clean_ohlcv(yf.download("SOXL", start="2024-12-01", auto_adjust=False, progress=False, threads=False))
        same = prev = both = none = 0
        for r in j.itertuples(index=False):
            d = pd.Timestamp(r.Date)
            p = float(r.Price)
            i = px.index.searchsorted(d)
            in_same = i < len(px) and px.index[i] == d and px["Low"].iloc[i] - 0.02 <= p <= px["High"].iloc[i] + 0.02
            k = i - 1
            in_prev = k >= 0 and px["Low"].iloc[k] - 0.02 <= p <= px["High"].iloc[k] + 0.02
            if in_same and in_prev:
                both += 1
            elif in_prev:
                prev += 1
            elif in_same:
                same += 1
            else:
                none += 1
        print(f"날짜 검증 SOXL {len(j)}건: 직전 미국 거래일 범위만 {prev} · 같은 날만 {same} · 둘 다 {both} · 어느 쪽도 아님 {none}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
