"""두 번째 세트 비교 (원자료: 야후 일봉 — 기초지수/ETF 수정종가, 실제 레버리지 ETF, FRED 3개월 국채금리).

첫 세트 = SOXL H안(무한매수 1,000만 + QQQ 1,000만 + 대기금 2,000만, 반도체 지수 추세).
두 번째 세트 = 같은 H안 구조, 종목만 후보로 바꿈(추세는 그 종목 기초지수의 200일선).
SOXL 두 번째 세트 시점 엇갈리기(같은 날 / 30회차 / 30회차+대기금 20일 나눠 사기)도 함께.
결과 → valhalla_portfolio_settings 'stress_second'."""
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
REAL_PERIODS = {"실제 2025-03~지금": ("2025-03-04", None), "2026 하락 (6월 고점~지금)": ("2026-06-24", None)}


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
    out, corr_tbl = {}, {}
    for name, (under, real_tk, exp, desc) in core.SECOND_SET_CANDIDATES.items():
        try:
            u = sox if under == "^SOX" else close(under, True)
            u = u[u.index >= "1999-01-01"]
            s2 = s1 if under == "^SOX" else core.synth_leveraged(u, 3.0, exp, rate)
            on2 = on1 if under == "^SOX" else core.trend_signal(u)
            try:
                real = close(real_tk, True)
            except Exception:
                real = pd.Series(dtype=float)
        except Exception as exc:
            print(name, "실패", exc)
            continue
        r2 = s2.pct_change()
        both = pd.concat([r1, r2], axis=1, keys=["a", "b"]).dropna()
        both = both[both.index >= "2000-01-01"]
        down = both[both["a"] < both["a"].quantile(0.1)]          # 반도체가 크게 빠진 날(하위 10%)
        sox_m = sox.resample("ME").last().pct_change()
        u_m = u.resample("ME").last().pct_change()
        bad_m = sox_m[sox_m < -0.10].index                         # 반도체 지수 한 달 -10% 넘게 빠진 달
        valid = {}
        if len(real) > 250:
            ov = s2.index.intersection(real.index)
            valid = {"from": str(ov[0].date()), "corr": float(s2.reindex(ov).pct_change().corr(real.reindex(ov).pct_change()))}
        # 롤링 2년 (같은 날 시작)
        start = max(s1.index[0], s2.index[0], pd.Timestamp("2000-01-01"))
        idx = s1.index[s1.index >= start].intersection(s2.index).intersection(qqq.index)
        a1, a2, b = s1.reindex(idx), s2.reindex(idx), qqq.reindex(idx)
        rows = []
        for st0 in range(0, len(idx) - 504, 21):
            sl = slice(st0, st0 + 504)
            r = core.sim_two_sets(a1.iloc[sl], b.iloc[sl], on1, a2.iloc[sl], b.iloc[sl], on2)
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        cr = {}
        for cname in CRISIS_USE:
            d0 = CRISES[cname]
            seg = idx[idx >= d0][:504]
            if len(seg) < 60:
                continue
            r = core.sim_two_sets(a1.reindex(seg), b.reindex(seg), on1, a2.reindex(seg), b.reindex(seg), on2)
            cr[cname] = {k: r.get(k) for k in ("final", "net", "worst_net", "net1", "net2", "ruin")}
        realr = {}
        for pname, (p0, p1) in REAL_PERIODS.items():
            if len(real) < 60:
                break
            ri = soxl_real.index.intersection(real.index)
            ri = ri[(ri >= p0) & ((ri <= p1) if p1 else True)]
            if len(ri) < 30:
                continue
            r = core.sim_two_sets(soxl_real.reindex(ri), qqq.reindex(ri).ffill(), on1, real.reindex(ri), qqq.reindex(ri).ffill(), on2)
            realr[pname] = {k: r.get(k) for k in ("final", "net", "worst_net", "net1", "net2")}
        out[name] = {
            "desc": desc, "underlying": under, "etf": real_tk, "from": str(idx[0].date()), "n": int(len(df)),
            "corr": float(both["a"].corr(both["b"])), "corr_down": float(down["a"].corr(down["b"])),
            "down_day_mean": float(down["b"].mean()), "bad_month_mean": float(u_m.reindex(bad_m).mean()),
            "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
            "p5_final": float(df["final"].quantile(0.05)), "ruin_share": float(df["ruin"].mean()),
            "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
            "median_worst_net": float(df["worst_net"].median()), "worst_net": float(df["worst_net"].min()),
            "p5_worst_net": float(df["worst_net"].quantile(0.05)), "median_mdd": float(df["mdd"].median()),
            "both_down_share": float(df["both_down"].mean()),
            "crises": cr, "real": realr, "validation": valid,
            "trend_on_now": bool(on2.iloc[-1]) if len(on2) else None,
        }
        print(name, {k: out[name][k] for k in ("from", "corr", "corr_down", "loss_share", "median_final", "ruin_share",
                                              "median_net", "p5_worst_net", "both_down_share")}, valid)
    # === SOXL 두 번째 세트: 시점 엇갈리기 3가지 ===
    variants = {"① 같은 날 시작": (None, 1), "② 첫 세트 30회차쯤 시작": (30, 1),
                "③ 30회차 시작 + 대기금 20거래일에 나눠 사기": (30, 20)}
    idx = s1.index[s1.index >= "2000-01-01"].intersection(qqq.index)
    a1, b = s1.reindex(idx), qqq.reindex(idx)
    stagger = {}
    for vname, (at, rd) in variants.items():
        rows = []
        for st0 in range(0, len(idx) - 504, 21):
            sl = slice(st0, st0 + 504)
            r = core.sim_two_sets(a1.iloc[sl], b.iloc[sl], on1, a1.iloc[sl], b.iloc[sl], on1, start2_at=at, reserve_days2=rd)
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        cr = {}
        for cname in CRISIS_USE:
            seg = idx[idx >= CRISES[cname]][:504]
            if len(seg) < 60:
                continue
            r = core.sim_two_sets(a1.reindex(seg), b.reindex(seg), on1, a1.reindex(seg), b.reindex(seg), on1, start2_at=at, reserve_days2=rd)
            cr[cname] = {k: r.get(k) for k in ("final", "net", "worst_net", "start2_day")} if r else {}
        realr = {}
        for pname, (p0, p1) in REAL_PERIODS.items():
            ri = soxl_real.index.intersection(qqq.index)
            ri = ri[(ri >= p0) & ((ri <= p1) if p1 else True)]
            r = core.sim_two_sets(soxl_real.reindex(ri), qqq.reindex(ri), on1, soxl_real.reindex(ri), qqq.reindex(ri), on1,
                                  start2_at=at, reserve_days2=rd)
            realr[pname] = {k: r.get(k) for k in ("final", "net", "worst_net", "start2_day")} if r else {}
        stagger[vname] = {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
                          "p5_final": float(df["final"].quantile(0.05)), "ruin_share": float(df["ruin"].mean()),
                          "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
                          "median_worst_net": float(df["worst_net"].median()), "p5_worst_net": float(df["worst_net"].quantile(0.05)),
                          "worst_net": float(df["worst_net"].min()), "median_mdd": float(df["mdd"].median()),
                          "worst_ratio_p5": float(df["min"].quantile(0.05)),
                          "median_start2": float(df["start2_day"].median()), "crises": cr, "real": realr}
        print(vname, {k: stagger[vname][k] for k in ("n", "loss_share", "median_final", "median_net", "median_worst_net",
                                                     "p5_worst_net", "worst_net", "worst_ratio_p5", "median_start2")}, cr, realr)
    # === 한 세트 대기금 분할 · 세 세트 비교 ===
    gld, iyr = close("GLD", True), close("IYR", True)
    g3 = core.synth_leveraged(gld, 3.0, 0.0095, rate)
    g2 = core.synth_leveraged(gld, 2.0, 0.0095, rate)     # 실제 상품 UGL(금 2배)
    d3 = core.synth_leveraged(iyr[iyr.index >= "1999-01-01"], 3.0, 0.0099, rate)
    on_g, on_d = core.trend_signal(gld), core.trend_signal(iyr)
    S = lambda rd=1, st=False: {"lev": s1, "on": on1, "reserve_days": rd, "stagger": st}
    multi_v = {
        "한 세트 · 대기금 한 번에 (지금 규칙)": [S()],
        "한 세트 · 대기금 20일 분할": [S(20)],
        "세 세트 · 같은 날 · 전부 한 번에": [S(), S(), S()],
        "세 세트 · 30회차씩 엇갈림 · 첫 세트만 한 번에, 2·3은 분할": [S(), S(20, True), S(20, True)],
        "세 세트 · 30회차씩 엇갈림 · 전부 분할": [S(20), S(20, True), S(20, True)],
        "세 세트 · 엇갈림 · 세 번째는 금 3배": [S(), S(20, True), {"lev": g3, "on": on_g, "reserve_days": 20, "stagger": True}],
        "세 세트 · 엇갈림 · 세 번째는 부동산 3배": [S(), S(20, True), {"lev": d3, "on": on_d, "reserve_days": 20, "stagger": True}],
        "제안안: 1·2 전부 SOXL · 3은 무한매수 SOXL + 대기금 금 2배":
            [S(), S(20, True), {"lev": s1, "on": on_g, "reserve": g2, "reserve_days": 20, "stagger": True}],
        "대안1: 1·2 전부 SOXL · 3은 전부 금 2배":
            [S(), S(20, True), {"lev": g2, "on": on_g, "reserve_days": 20, "stagger": True}],
        "대안2: 1 전부 SOXL · 2는 대기금 금 2배 · 3은 전부 금 2배":
            [S(), {"lev": s1, "on": on_g, "reserve": g2, "reserve_days": 20, "stagger": True},
             {"lev": g2, "on": on_g, "reserve_days": 20, "stagger": True}],
        "대안3: 1 전부 SOXL · 2·3 모두 대기금만 금 2배":
            [S(), {"lev": s1, "on": on_g, "reserve": g2, "reserve_days": 20, "stagger": True},
             {"lev": s1, "on": on_g, "reserve": g2, "reserve_days": 20, "stagger": True}],
    }

    def run_multi(sets, since):
        ix = qqq.index[qqq.index >= since]
        for x in sets:
            ix = ix.intersection(x["lev"].dropna().index)
            if x.get("reserve") is not None:
                ix = ix.intersection(x["reserve"].dropna().index)
        bq = qqq.reindex(ix)
        rows = []
        for st0 in range(0, len(ix) - 504, 21):
            seg = ix[st0:st0 + 504]
            r = core.sim_multi_sets(bq.reindex(seg), [{**x, "lev": x["lev"].reindex(seg)} for x in sets])
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        if df.empty:
            return {}
        cr = {}
        for cname in CRISIS_USE:
            seg = ix[ix >= CRISES[cname]][:504]
            if len(seg) < 200 or (seg[0] - pd.Timestamp(CRISES[cname])).days > 10:   # 자료가 위기 뒤에 시작하면 빼기
                continue
            r = core.sim_multi_sets(bq.reindex(seg), [{**x, "lev": x["lev"].reindex(seg)} for x in sets])
            if r:
                cr[cname] = {"worst_net": r["worst_net"], "net": r["net"]}
        return {"n": int(len(df)), "from": str(ix[0].date()), "deposited": float(4 * len(sets)),
                "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
                "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
                "median_worst_net": float(df["worst_net"].median()), "p5_worst_net": float(df["worst_net"].quantile(0.05)),
                "worst_net": float(df["worst_net"].min()), "worst_ratio_p5": float(df["min"].quantile(0.05)),
                "ruin_share": float(df["ruin"].mean()), "crises": cr}

    multi = {}
    for vname, sets in multi_v.items():
        multi[vname] = {"full": run_multi(sets, "2000-01-01"), "since2005": run_multi(sets, "2005-01-01")}
        realr = {}
        for pname, (p0, p1) in REAL_PERIODS.items():
            ri = soxl_real.index.intersection(qqq.index)
            ri = ri[(ri >= p0) & ((ri <= p1) if p1 else True)]
            rs = []
            for x in sets:
                lv = soxl_real if x["lev"] is s1 else x["lev"]
                y = {**x, "lev": lv.reindex(ri)}
                if x.get("reserve") is not None:
                    y["reserve"] = x["reserve"].reindex(ri)
                rs.append(y)
            r = core.sim_multi_sets(qqq.reindex(ri), rs)
            realr[pname] = {"net": r.get("net"), "worst_net": r.get("worst_net")} if r else {}
        multi[vname]["real"] = realr
        print(vname, {k: multi[vname]["full"].get(k) for k in ("from", "loss_share", "median_net", "p95_net", "median_worst_net",
                                                               "p5_worst_net", "worst_net", "worst_ratio_p5")},
              {k: multi[vname]["since2005"].get(k) for k in ("median_net", "p5_worst_net", "worst_net")}, realr)
    # === 대기금 돌리기: 반도체 꺼지면 현금 vs 금 2배 (한 세트, H안) ===
    try:
        ugl_real = close("UGL", True)
    except Exception:
        ugl_real = pd.Series(dtype=float)
    rot_v = {"지금 H안 · 꺼지면 현금": dict(),
             "꺼지면 금 2배 (금 추세 켜졌을 때만) · 둘 다 꺼지면 현금": dict(alt=g2, alt_on=on_g),
             "꺼지면 금 2배 (금 추세 상관없이)": dict(alt=g2, alt_on=None),
             "지금 H안 · 대기금 20일 분할": dict(reserve_days=20),
             "꺼지면 금 2배 (금 추세) · 20일 분할": dict(alt=g2, alt_on=on_g, reserve_days=20)}
    rix = s1.index[s1.index >= "2005-10-01"].intersection(qqq.index).intersection(g2.dropna().index)
    gon_share = float(on_g.reindex(rix).fillna(False).mean())
    both_off = float((~on1.reindex(rix).fillna(False) & ~on_g.reindex(rix).fillna(False)).mean())
    sox_off_gold_on = float((~on1.reindex(rix).fillna(False) & on_g.reindex(rix).fillna(False)).mean())
    rotation = {}
    for vname, kw in rot_v.items():
        rows = []
        for st0 in range(0, len(rix) - 504, 21):
            seg = rix[st0:st0 + 504]
            r = core.sim_plan(s1.reindex(seg), qqq.reindex(seg), "H", on1, deposit_at_start=True, **kw)
            if r:
                rows.append(r)
        df = pd.DataFrame(rows)
        cr = {}
        for cname in ["리먼 (2008-09)", "코로나 (2020-02)", "2022 반도체 하락 (2021-12)", "2026 6월 고점"]:
            seg = rix[rix >= CRISES[cname]][:504]
            if len(seg) < 60:
                continue
            r = core.sim_plan(s1.reindex(seg), qqq.reindex(seg), "H", on1, deposit_at_start=True, **kw)
            cr[cname] = {"net": r.get("net"), "worst_net": r.get("worst_net")}
        realr = {}
        if len(ugl_real) > 60:
            for pname, (p0, p1) in REAL_PERIODS.items():
                ri = soxl_real.index.intersection(qqq.index).intersection(ugl_real.index)
                ri = ri[(ri >= p0) & ((ri <= p1) if p1 else True)]
                kw2 = {**kw, **({"alt": ugl_real.reindex(ri)} if "alt" in kw else {})}
                r = core.sim_plan(soxl_real.reindex(ri), qqq.reindex(ri), "H", on1, deposit_at_start=True, **kw2)
                realr[pname] = {"net": r.get("net"), "worst_net": r.get("worst_net")} if r else {}
        rotation[vname] = {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
                           "median_net": float(df["net"].median()), "p95_net": float(df["net"].quantile(0.95)),
                           "median_worst_net": float(df["worst_net"].median()), "p5_worst_net": float(df["worst_net"].quantile(0.05)),
                           "worst_net": float(df["worst_net"].min()), "switches_per_year": float(df["switches"].median() / 2),
                           "crises": cr, "real": realr}
        print(vname, {k: rotation[vname][k] for k in ("loss_share", "median_net", "p95_net", "p5_worst_net", "worst_net",
                                                     "switches_per_year")}, cr, realr)
    rotation_meta = {"from": str(rix[0].date()), "gold_on_share": gon_share, "both_off_share": both_off,
                     "sox_off_gold_on_share": sox_off_gold_on}
    print("대기금 돌리기", rotation_meta)
    run_at = dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.SECOND_KEY, "value": r4({"run_at": run_at, "unit_krw": 10_000_000,
                                                                                  "sets": out, "stagger": stagger, "multi": multi,
                                                                                  "rotation": rotation, "rotation_meta": rotation_meta})}, on_conflict="key").execute()
    print("두 번째 세트 비교 저장 완료", run_at)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
