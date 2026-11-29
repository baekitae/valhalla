"""스트레스 테스트 · 비교 상대 (원자료: 야후 ^SOX·SOXL·SOXX·QQQ 일봉, FRED 3개월 국채금리, 서울외국환중개 기준환율).

결과는 valhalla_portfolio_settings 'stress_test' 에 저장 → 연구실 페이지에 표시."""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402

CRISES = {"닷컴 붕괴 (2000-03)": "2000-03-10", "금융위기 (2007-10)": "2007-10-31", "리먼 (2008-09)": "2008-09-02",
          "코로나 (2020-02)": "2020-02-19", "2022 반도체 하락 (2021-12)": "2021-12-27", "2024 여름 고점 (2024-07)": "2024-07-10",
          "2026 6월 고점": "2026-06-24"}


def close(tk: str, adj: bool) -> pd.Series:
    df = core.clean_ohlcv(yf.download(tk, period="max", interval="1d", auto_adjust=adj, progress=False, threads=False))
    return df["Close"].dropna()


def fred_rate() -> pd.Series:
    try:
        raw = urllib.request.urlopen("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", timeout=30).read().decode()
        df = pd.read_csv(io.StringIO(raw))
        df.columns = ["date", "v"]
        s = pd.to_numeric(df["v"], errors="coerce")
        return pd.Series(s.values / 100, index=pd.to_datetime(df["date"])).dropna()
    except Exception as exc:
        print("FRED 실패:", exc)
        return pd.Series(dtype=float)


def r4(x):
    if isinstance(x, dict):
        return {k: r4(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [r4(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), 4)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    sox, soxl, soxx, qqq = close("^SOX", False), close("SOXL", True), close("SOXX", True), close("QQQ", True)
    rate = fred_rate()
    print(f"^SOX {sox.index[0].date()}~ {len(sox)}일 · SOXL {soxl.index[0].date()}~ · QQQ {qqq.index[0].date()}~ · 금리 {len(rate)}일")
    sox = sox[sox.index >= "1999-01-01"]
    synth = core.synth_leveraged(sox, 3.0, 0.0095, rate if len(rate) else 0.02)
    soxx1 = core.synth_leveraged(sox, 1.0, 0.0035, 0.0)

    # 1) 합성 검증: 실제 SOXL과 비교 (겹치는 기간)
    ov = synth.index.intersection(soxl.index)
    a, b = synth.reindex(ov).pct_change().dropna(), soxl.reindex(ov).pct_change().dropna()
    yrs = (ov[-1] - ov[0]).days / 365.25
    val = {"from": str(ov[0].date()), "corr": float(a.corr(b)),
           "cagr_synth": float((synth.reindex(ov).iloc[-1] / synth.reindex(ov).iloc[0]) ** (1 / yrs) - 1),
           "cagr_soxl": float((soxl.reindex(ov).iloc[-1] / soxl.reindex(ov).iloc[0]) ** (1 / yrs) - 1)}
    print("합성 검증", val)

    # 2) 위기 구간 (2년) — 무한매수 40분할 +10%
    crises = {}
    for name, d in CRISES.items():
        seg = synth[synth.index >= d].iloc[:504]
        if len(seg) < 60:
            continue
        r = core.sim_infinite(seg)
        q = core.sim_dca(qqq[qqq.index >= d].iloc[:504], 24) if qqq.index[0] <= pd.Timestamp(d) else {}
        crises[name] = {**{k: v for k, v in r.items() if k != "equity"}, "days": len(seg),
                        "underlying": float(seg.iloc[-1] / seg.iloc[0]), "qqq_dca_final": q.get("final")}
    print("위기", json.dumps(r4(crises), ensure_ascii=False)[:600])

    # 3) 롤링 2년 — 무한매수 vs 매달 나눠 사기(SOXX·QQQ·3배)
    synth2k = synth[synth.index >= "2000-01-01"]
    roll = {"무한매수 SOXL(합성) 40분할 +10%": core.summarize_runs(core.rolling_windows(synth2k, 504, 21)),
            "매달 나눠 사기 SOXX(합성 1배)": core.summarize_runs(core.rolling_windows(soxx1[soxx1.index >= "2000-01-01"], 504, 21, core.sim_dca, months=24)),
            "매달 나눠 사기 QQQ": core.summarize_runs(core.rolling_windows(qqq[qqq.index >= "2000-01-01"], 504, 21, core.sim_dca, months=24)),
            "매달 나눠 사기 SOXL(합성 3배)": core.summarize_runs(core.rolling_windows(synth2k, 504, 21, core.sim_dca, months=24))}
    print("롤링", json.dumps(r4(roll), ensure_ascii=False)[:800])

    # 4) 구간별 파라미터 (걸어가기 검증): 앞 구간 1등을 다음 구간에 썼다면
    eras = [("2000-2009", "2000-01-01", "2009-12-31"), ("2010-2019", "2010-01-01", "2019-12-31"), ("2020-", "2020-01-01", "2100-01-01")]
    grid = [(sp, tg) for sp in (20, 40, 60) for tg in (0.05, 0.10, 0.15)]
    era_tbl = []
    best_prev = None
    for name, s0, s1 in eras:
        seg = synth[(synth.index >= s0) & (synth.index <= s1)]
        res = {}
        for sp, tg in grid:
            df = core.rolling_windows(seg, 504, 42, splits=sp, target=tg)
            res[(sp, tg)] = float(df["final"].median()) if len(df) else np.nan
        best = max(res, key=lambda k: res[k] if np.isfinite(res[k]) else -9)
        era_tbl.append({"구간": name, "40분할+10%": res[(40, 0.10)], "구간 1등": f"{best[0]}분할 +{best[1]*100:.0f}%",
                        "1등 값": res[best], "앞 구간 1등을 썼다면": res.get(best_prev) if best_prev else None,
                        "40/10 순위": int(sorted(res.values(), reverse=True).index(res[(40, 0.10)]) + 1)})
        best_prev = best
    print("구간", era_tbl)

    # 5) 블록 부트스트랩 몬테카를로 (2년 · 1000개)
    bs = core.block_bootstrap(sox[sox.index >= "2000-01-01"].pct_change(), 1000, 504, 20)
    rmean = float(rate[rate.index >= "2000-01-01"].mean()) if len(rate) else 0.02
    runs = []
    for path in bs:
        lr = np.clip(3 * path - 0.0095 / 252 - 2 * rmean / 252, -0.99, None)
        px = pd.Series(np.cumprod(1 + lr))
        r = core.sim_infinite(px)
        runs.append({k: v for k, v in r.items() if k != "equity"})
    boot = core.summarize_runs(pd.DataFrame(runs))
    print("부트스트랩", boot)

    # 6) 내 실제 입출금으로 QQQ·SOXX를 샀다면 (원)
    bench = {}
    try:
        st = core._rows(sb.table(core.PORTFOLIO_SETTINGS).select("*").eq("key", core.CASHFLOW_KEY).execute())
        store = st[0]["value"] if st else {}
        flows = pd.DataFrame(store.get("rows") or [], columns=core.CASHFLOW_COLS)
        fxr = core._rows(sb.table(core.FX_STD_TABLE).select("day,usdkrw").order("day").limit(5000).execute())
        fx = pd.Series([float(x["usdkrw"]) for x in fxr], index=pd.to_datetime([x["day"] for x in fxr]))
        fx_now = float(fx.iloc[-1])
        bench = core.cashflow_benchmark(flows, {"QQQ": qqq, "SOXX": soxx, "SOXL": soxl}, fx, fx_now)
        j = pd.DataFrame(core.sb_fetch_all(sb, "trade_journal"))
        j["Qty"] = j["Qty"].astype(float)
        j["Price"] = j["Price"].astype(float)
        pos = core.positions_by_account(j)
        pos = pos[pos["Qty"] > 1e-9]
        last = {"SOXL": float(soxl.iloc[-1])}
        stock = float(sum(q * last.get(t, np.nan) for t, q in zip(pos["Ticker"], pos["Qty"]) if t in last)) * fx_now
        cash = sum(float(b.get("krw", 0)) + float(b.get("usd", 0)) * fx_now for b in (store.get("balances") or {}).values())
        net = float(flows.loc[flows["Kind"] == "입금", "Amount"].sum() - flows.loc[flows["Kind"] == "출금", "Amount"].sum())
        bench = {"실제 키움 (무한매수)": stock + cash, **{f"같은 돈으로 {k} 매수·보유": v for k, v in bench.items()},
                 "_net_principal": net, "_fx": fx_now, "_asof": str(soxl.index[-1].date())}
        print("비교 상대", bench)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        bench = {"_error": str(exc)}

    result = r4({"run_at": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z", "validation": val, "crises": crises,
                 "rolling": roll, "eras": era_tbl, "bootstrap": boot, "benchmark": bench,
                 "assumptions": {"lev": 3, "expense": 0.0095, "borrow": "FRED DTB3 × 2", "fee": 0.0025, "window_days": 504,
                                 "rule": "40분할·매일 종가 매수·평단+10% 전량 익절·분할 소진 시 보유", "ruin": "자금 20% 이하"}})
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.STRESS_KEY, "value": result}, on_conflict="key").execute()
    print("저장 완료")

    # === 2027 계획 시뮬레이션 ===
    def summ(df, extra=None):
        out = core.summarize_runs(df)
        if extra and len(df):
            for k, f in extra.items():
                out[k] = f(df)
        return out

    crisis_keys = ["닷컴 붕괴 (2000-03)", "리먼 (2008-09)", "2022 반도체 하락 (2021-12)", "2026 6월 고점"]
    # ① 계좌 운용: 고정 · 복리 · 추격(익절 2번마다 새 돈으로 계좌 추가)
    sizing = {}
    for mode, label in (("fixed", "계좌 1개 고정 · 이익은 빼 둠"), ("compound", "계좌 1개 · 이익까지 굴림"),
                        ("chase", "익절 2번마다 새 돈으로 계좌 추가 (2026 방식)")):
        df = core.rolling_windows(synth2k, 504, 21, core.sim_sizing, mode=mode)
        cr = {}
        for name in crisis_keys:
            seg = synth[synth.index >= CRISES[name]].iloc[:504]
            r = core.sim_sizing(seg, mode)
            cr[name] = {"final": r["final"], "worst_loss_units": r["worst_loss_units"], "deposited": r["deposited"], "ruin": r["ruin"]}
        sizing[label] = {**summ(df, {"median_deposited": lambda d: float(d["deposited"].median()),
                                     "worst_loss_units": lambda d: float(d["worst_loss_units"].min()),
                                     "median_worst_loss_units": lambda d: float(d["worst_loss_units"].median())}), "crises": cr}
    print("① 계좌", json.dumps(r4(sizing), ensure_ascii=False)[:600])

    # ② 분할 수 (목표 +10%)
    splits = {}
    for sp in (20, 40, 60, 80):
        df = core.rolling_windows(synth2k, 504, 21, splits=sp)
        bt = []
        for path in bs[:500]:
            lr = np.clip(3 * path - 0.0095 / 252 - 2 * rmean / 252, -0.99, None)
            rr = core.sim_infinite(pd.Series(np.cumprod(1 + lr)), splits=sp)
            bt.append({k: v for k, v in rr.items() if k != "equity"})
        bt = pd.DataFrame(bt)
        cr = {name: core.sim_infinite(synth[synth.index >= CRISES[name]].iloc[:504], splits=sp) for name in crisis_keys}
        splits[f"{sp}분할 (하루 ≈{10_000_000 // sp // 10000}만 원)"] = {
            **summ(df, {"cycles_per_year": lambda d: float(d["cycles"].mean() / 2)}),
            "boot_ruin": float(bt["ruin"].mean()), "boot_loss": float((bt["final"] < 1).mean()), "boot_median": float(bt["final"].median()),
            "crises": {k: {"final": v["final"], "ruin": v["ruin"]} for k, v in cr.items()}}
    print("② 분할", json.dumps(r4(splits), ensure_ascii=False)[:600])

    # ③ 새 돈 나누기: 무한매수 SOXL 비중 × 1배 상품(QQQ·SOXX) 매달 나눠 사기
    mix = {}
    for base_name, base in (("QQQ", qqq[qqq.index >= "2000-01-01"]), ("SOXX", soxx1[soxx1.index >= "2000-01-01"])):
        for w in (1.0, 0.7, 0.5, 0.3, 0.0):
            df = core.rolling_pair(synth2k, base, core.sim_mix, 504, 21, w_lev=w)
            cr = {}
            for name in crisis_keys:
                d0 = CRISES[name]
                a = synth[synth.index >= d0].iloc[:504]
                r = core.sim_mix(a, base[base.index >= d0].reindex(a.index).ffill(), w)
                cr[name] = {"final": r.get("final"), "ruin": r.get("ruin")}
            mix[f"무한매수 {w * 100:.0f}% + {base_name} {100 - w * 100:.0f}%"] = {**summ(df), "base": base_name, "w": w, "crises": cr}
    print("③ 섞기", json.dumps(r4(mix), ensure_ascii=False)[:600])
    plans = r4({"run_at": result["run_at"], "sizing": sizing, "splits": splits, "mix": mix,
                "notes": {"unit": "계좌 1개 = 1,000만 원 = 1", "window": "2년(504거래일) 롤링, 2000~", "target": "+10% 전량 익절"}})
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.STRESS_PLANS_KEY, "value": plans}, on_conflict="key").execute()
    print("계획 시뮬레이션 저장 완료")

    # === 최종 비교: 2026 방식 vs 2027 조합 ===
    q2k = qqq[qqq.index >= "2000-01-01"]
    joint = pd.concat([sox.pct_change(), qqq.pct_change()], axis=1, keys=["s", "q"]).dropna()
    joint = joint[joint.index >= "2000-01-01"].values
    rng = np.random.default_rng(11)
    nb = int(np.ceil(504 / 20))
    paths = []
    for _ in range(500):
        st_ = rng.integers(0, len(joint) - 20, nb)
        seg = np.concatenate([joint[x:x + 20] for x in st_])[:504]
        paths.append(seg)
    pidx = pd.bdate_range("2001-01-01", periods=504)
    combo = {}
    for name, cfg in core.COMBOS.items():
        df = core.rolling_pair(synth2k, q2k, core.sim_combo, 504, 21, **cfg)
        cr = {}
        for cname in crisis_keys:
            a = synth[synth.index >= CRISES[cname]].iloc[:504]
            r = core.sim_combo(a, qqq.reindex(a.index).ffill(), **cfg)
            cr[cname] = {k: r.get(k) for k in ("final", "ruin", "worst_loss_units", "deposited")}
        real = synth  # 실제 기간 재현: 2025-03-04(첫 계좌 시작) ~ 지금, 실제 SOXL·QQQ
        rs = soxl[soxl.index >= "2025-03-04"]
        rr = core.sim_combo(rs, qqq.reindex(rs.index).ffill(), **cfg)
        bt = []
        for seg in paths:
            lr = np.clip(3 * seg[:, 0] - 0.0095 / 252 - 2 * rmean / 252, -0.99, None)
            a = pd.Series(np.cumprod(1 + lr), index=pidx)
            b = pd.Series(np.cumprod(1 + seg[:, 1]), index=pidx)
            bt.append(core.sim_combo(a, b, **cfg))
        bt = pd.DataFrame(bt)
        combo[name] = {**summ(df, {"median_worst_loss_units": lambda d: float(d["worst_loss_units"].median()),
                                   "worst_loss_units": lambda d: float(d["worst_loss_units"].min()),
                                   "median_deposited": lambda d: float(d["deposited"].median())}),
                       "boot_ruin": float(bt["ruin"].mean()), "boot_loss": float((bt["final"] < 1).mean()),
                       "boot_median": float(bt["final"].median()), "boot_p5": float(bt["final"].quantile(0.05)),
                       "real_2025": {k: rr.get(k) for k in ("final", "worst_loss_units", "deposited", "min")}, "crises": cr, **cfg}
        print(name, {k: combo[name].get(k) for k in ("loss_share", "median_final", "ruin_share", "boot_ruin", "median_worst_loss_units")})
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.COMBO_KEY, "value": r4({"run_at": result["run_at"], "combos": combo})},
                                              on_conflict="key").execute()
    print("최종 비교 저장 완료")

    # === 매달 수익 나오는 구조: QQQ(1배) 무한매수 vs QQQ 적립 vs SOXL 무한매수 ===
    income = {}
    for label, px, sp, tg in (("QQQ 무한매수 40분할 +5%", q2k, 40, 0.05), ("QQQ 무한매수 40분할 +10%", q2k, 40, 0.10),
                              ("QQQ 무한매수 20분할 +5%", q2k, 20, 0.05), ("QQQ 무한매수 60분할 +5%", q2k, 60, 0.05),
                              ("SOXL 무한매수 60분할 +10% (비교)", synth2k, 60, 0.10)):
        df = core.rolling_windows(px, 504, 21, splits=sp, target=tg)
        months_profit = []
        for st0 in range(0, len(px) - 504, 63):
            seg = px.iloc[st0:st0 + 504].values
            cash, qty, cost, buys, unit = 1.0, 0.0, 0.0, 0, 1.0 / sp
            mon = np.zeros(25)
            for i, v in enumerate(seg):
                if qty > 0 and v >= cost / qty * (1 + tg):
                    mon[min(i // 21, 24)] += qty * v * 0.9975 - cost
                    cash += qty * v * 0.9975
                    qty = cost = 0.0
                    buys = 0
                    unit = cash / sp
                elif buys < sp and cash > 1e-12:
                    sp_ = min(unit, cash)
                    qty += sp_ * 0.9975 / v
                    cost += sp_
                    cash -= sp_
                    buys += 1
            months_profit.append(float((mon[:24] > 0).mean()))
        cr = {n: core.sim_infinite(px[px.index >= CRISES[n]].iloc[:504], splits=sp, target=tg) for n in crisis_keys}
        income[label] = {**summ(df, {"realized_per_month": lambda d: float(d["realized"].median() / 24),
                                     "cycles_per_year": lambda d: float(d["cycles"].mean() / 2)}),
                         "months_with_profit": float(np.median(months_profit)),
                         "crises": {k: {"final": v.get("final"), "ruin": v.get("ruin")} for k, v in cr.items()}}
        print(label, {k: income[label].get(k) for k in ("loss_share", "median_final", "ruin_share", "realized_per_month",
                                                         "cycles_per_year", "months_with_profit", "worst_mdd")})
    income["QQQ 적립만 (참고)"] = {**roll["매달 나눠 사기 QQQ"], "realized_per_month": 0.0, "months_with_profit": 0.0}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": "stress_income", "value": r4({"run_at": result["run_at"], "income": income})},
                                              on_conflict="key").execute()
    print("월 수익 구조 저장 완료")

    # === G안: 추세 확인될 때만 키우기 vs A·D ===
    on_all = core.trend_signal(sox)
    plans_ = {"A. 2026 방식 (40분할 · 익절 2번마다 계좌 추가)": "A", "D. 60분할 SOXL 1계좌 고정 + QQQ 적립": "D",
              "G. D + 추세 켜지면 SOXL 무한매수 계좌 최대 2개 추가 · 꺼지면 정리": "G",
              "H. D + 추세 켜지면 대기금 2를 SOXL 한 번에 · 꺼지면 전부 팔기": "H",
              "I. SOXL 무한매수 1 + 꺼짐일 때만 SOXL 사 모으기 3 (팔지 않음)": "I",
              "J. 혼합: D + 대기금 1은 H · 1은 꺼짐일 때 사 모으다 켜지면 H로 합침(꺼지면 같이 매도)": "J",
              "K. 혼합: D + 대기금 1은 H · 1은 꺼짐일 때 사 모아 계속 보유": "K"}
    periods = {"실제 2025-03~지금": ("2025-03-04", None), "2026 상승 (1월~6월 고점)": ("2026-01-02", "2026-06-24"),
               "2026 하락 (6월 고점~지금)": ("2026-06-24", None)}
    jr = pd.concat([sox.pct_change(), qqq.pct_change()], axis=1, keys=["s", "q"]).dropna()
    jr = jr[jr.index >= "2000-01-01"].values
    rng2 = np.random.default_rng(23)
    tpaths = []
    for _ in range(300):
        st_ = rng2.integers(0, len(jr) - 20, int(np.ceil(704 / 20)))
        tpaths.append(np.concatenate([jr[x:x + 20] for x in st_])[:704])
    tidx = pd.bdate_range("2001-01-01", periods=704)
    trend = {}
    for name, code in plans_.items():
        rows = []
        for st0 in range(0, len(synth2k) - 504, 21):
            seg = synth2k.iloc[st0:st0 + 504]
            r = core.sim_plan(seg, qqq.reindex(seg.index).ffill(), code, on_all)
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        cr = {}
        for cname in crisis_keys:
            a = synth[synth.index >= CRISES[cname]].iloc[:504]
            r = core.sim_plan(a, qqq.reindex(a.index).ffill(), code, on_all)
            cr[cname] = {k: r.get(k) for k in ("final", "net", "worst_net", "ruin", "deposited")}
        real = {}
        for pname, (p0, p1) in periods.items():
            rs = soxl[(soxl.index >= p0) & ((soxl.index <= p1) if p1 else True)]
            r = core.sim_plan(rs, qqq.reindex(rs.index).ffill(), code, on_all)
            real[pname] = {k: r.get(k) for k in ("final", "net", "worst_net", "deposited", "max_accounts")}
        bt = []
        for seg in tpaths:
            u = pd.Series(np.cumprod(1 + seg[:, 0]), index=tidx)
            lr = np.clip(3 * seg[:, 0] - 0.0095 / 252 - 2 * rmean / 252, -0.99, None)
            a = pd.Series(np.cumprod(1 + lr), index=tidx)
            b = pd.Series(np.cumprod(1 + seg[:, 1]), index=tidx)
            on_p = core.trend_signal(u)
            bt.append(core.sim_plan(a.iloc[200:], b.iloc[200:], code, on_p))
        bt = pd.DataFrame(bt)
        trend[name] = {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
                       "p5_final": float(df["final"].quantile(0.05)), "ruin_share": float(df["ruin"].mean()),
                       "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
                       "median_worst_net": float(df["worst_net"].median()), "worst_net": float(df["worst_net"].min()),
                       "median_deposited": float(df["deposited"].median()),
                       "boot_ruin": float(bt["ruin"].mean()), "boot_loss": float((bt["final"] < 1).mean()),
                       "boot_median_net": float(bt["net"].median()), "boot_worst_net_p5": float(bt["worst_net"].quantile(0.05)),
                       "crises": cr, "real": real, "trend_on_share": float(on_all[on_all.index >= "2000-01-01"].mean())}
        print(name, {k: trend[name][k] for k in ("loss_share", "median_final", "ruin_share", "median_net", "p95_net",
                                                 "median_worst_net", "boot_ruin")}, trend[name]["real"])
    regime = {"합성 SOXL 2000~": core.regime_returns(synth2k, on_all),
              "실제 SOXL 2010~": core.regime_returns(soxl, on_all),
              "실제 SOXL 최근 2년": core.regime_returns(soxl[soxl.index >= soxl.index[-1] - pd.Timedelta(days=730)], on_all)}
    print("추세별 20일 뒤", regime)
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.TREND_KEY, "value": r4({"run_at": result["run_at"], "plans": trend, "regime": regime})},
                                              on_conflict="key").execute()
    print("G안 저장 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
