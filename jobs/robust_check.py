"""규칙 믿을 만한지 검증 (매달 1일). 원자료: 야후 일봉(^SOX·QQQ·GLD), FRED 3개월 국채금리(DTB3)·원/달러 환율(DEXKOUS).

1) 세금·환전·환율: 해마다 실현 이익 − 250만 공제 → 22%를 다음 해 5월에 냄 · 환전 비용 0.2%씩 · 원화 기준 평가
2) 앞 구간으로 고르고 뒤 구간에 시험: 2005-10~2013 시작 창으로 1등 고르기 → 2016~ 시작 창에서 몇 등인지
3) 추세 기준 바꿔 보기: 50/200일선 대신 40/150 · 60/250 · 50/150 · 30/100 · 100/300
결과 → valhalla_portfolio_settings 'robust_check'."""
from __future__ import annotations

import datetime as dt
import io
import os
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valhalla_core as core  # noqa: E402
from stress_test import close, fred_rate, r4  # noqa: E402


def fred(series: str) -> pd.Series:
    raw = urllib.request.urlopen(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}", timeout=30).read().decode()
    df = pd.read_csv(io.StringIO(raw))
    df.columns = ["date", "v"]
    return pd.Series(pd.to_numeric(df["v"], errors="coerce").values, index=pd.to_datetime(df["date"])).dropna()


def main() -> int:
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rate = fred_rate()
    rate = rate if len(rate) else 0.02
    try:
        fx = fred("DEXKOUS")
    except Exception as exc:
        print("환율 실패", exc)
        fx = pd.Series(dtype=float)
    sox = close("^SOX", False)
    sox = sox[sox.index >= "1999-01-01"]
    qqq, gld = close("QQQ", True), close("GLD", True)
    s1 = core.synth_leveraged(sox, 3.0, 0.0095, rate)
    g2 = core.synth_leveraged(gld, 2.0, 0.0095, rate)

    def configs(fast: int, slow: int) -> dict:
        on1 = core.trend_signal(sox, fast, slow)
        ong = core.trend_signal(gld, fast, slow)
        S = lambda rd=1, st=False: {"lev": s1, "on": on1, "reserve_days": rd, "stagger": st}
        G = lambda: {"lev": g2, "on": ong, "reserve_days": 20, "stagger": True}
        SG = lambda: {"lev": s1, "on": ong, "reserve": g2, "reserve_days": 20, "stagger": True}
        return {
            "한 세트 · 대기금 한 번에": [S()],
            "한 세트 · 대기금 20일 분할": [S(20)],
            "세 세트 · 전부 SOXL · 같은 날 · 한 번에": [S(), S(), S()],
            "세 세트 · 전부 SOXL · 엇갈림 · 2·3 분할": [S(), S(20, True), S(20, True)],
            "제안안: 3세트만 대기금 금": [S(), S(20, True), SG()],
            "대안1: 3세트 전부 금": [S(), S(20, True), G()],
            "대안2: 2세트 대기금 금 · 3세트 전부 금": [S(), SG(), G()],
            "대안3: 2·3세트 대기금만 금": [S(), SG(), SG()],
        }

    ix = s1.index[s1.index >= "2005-10-01"].intersection(qqq.index).intersection(g2.dropna().index)
    bq = qqq.reindex(ix)

    def run(sets: list) -> pd.DataFrame:
        rows = []
        for st0 in range(0, len(ix) - 504, 21):
            seg = ix[st0:st0 + 504]
            ss = [{**x, "lev": x["lev"].reindex(seg), **({"reserve": x["reserve"].reindex(seg)} if x.get("reserve") is not None else {})}
                  for x in sets]
            r = core.sim_multi_sets(bq.reindex(seg), ss, keep=True)
            if not r:
                continue
            a = core.after_tax_krw(r["eq"], r["dep"], r["realized"], r["idx"], fx)
            rows.append({"start": seg[0], "net": r["net"], "worst_net": r["worst_net"], "final": r["final"],
                         "kr_net": a["net"], "kr_worst": a["worst_net"], "kr_final": a["final"], "tax": a["tax"],
                         "fx_change": a["fx_change"], "dep": float(r["dep"][-1])})
        return pd.DataFrame(rows)

    def summ(df: pd.DataFrame) -> dict:
        if df.empty:
            return {}
        return {"n": int(len(df)), "deposited": float(df["dep"].median()),
                "pre_median_net": float(df["net"].median()), "pre_p5_worst": float(df["worst_net"].quantile(0.05)),
                "pre_loss_share": float((df["final"] < 1).mean()),
                "median_net": float(df["kr_net"].median()), "p5_worst": float(df["kr_worst"].quantile(0.05)),
                "worst": float(df["kr_worst"].min()), "loss_share": float((df["kr_final"] < 1).mean()),
                "median_tax": float(df["tax"].median()), "p95_tax": float(df["tax"].quantile(0.95))}

    score = lambda m: (m.get("median_net") or 0) + 0.5 * (m.get("p5_worst") or 0)
    base_cfg = configs(50, 200)
    full, train, test = {}, {}, {}
    for name, sets in base_cfg.items():
        df = run(sets)
        full[name] = summ(df)
        train[name] = summ(df[df["start"] < "2014-01-01"])
        test[name] = summ(df[df["start"] >= "2016-01-01"])
        print(name, {k: full[name].get(k) for k in ("pre_median_net", "median_net", "pre_p5_worst", "p5_worst", "loss_share", "median_tax")},
              "train", round(score(train[name]), 3), "test", round(score(test[name]), 3))

    def ranks(d: dict, names: list) -> dict:
        order = sorted(names, key=lambda k: score(d[k]), reverse=True)
        return {k: order.index(k) + 1 for k in names}

    groups = {"한 세트": [k for k in base_cfg if k.startswith("한 세트")], "세 세트": [k for k in base_cfg if not k.startswith("한 세트")]}
    wf = {}
    for gname, names in groups.items():
        tr, te = ranks(train, names), ranks(test, names)
        pre_rank = {k: i + 1 for i, k in enumerate(sorted(names, key=lambda k: (full[k].get("pre_median_net") or 0)
                                                           + 0.5 * (full[k].get("pre_p5_worst") or 0), reverse=True))}
        after_rank = ranks(full, names)
        pick = min(tr, key=tr.get)
        a = np.array([tr[k] for k in names], float)
        b = np.array([te[k] for k in names], float)
        rho = float(np.corrcoef(a, b)[0, 1]) if len(names) > 2 else None
        wf[gname] = {"train_rank": tr, "test_rank": te, "pre_rank": pre_rank, "after_rank": after_rank,
                     "pick": pick, "pick_test_rank": te[pick], "rank_corr": rho,
                     "train_score": {k: score(train[k]) for k in names}, "test_score": {k: score(test[k]) for k in names}}
        print(gname, "앞 구간 1등", pick, "→ 뒤 구간", te[pick], "등 · 순위 상관", rho)

    sens = {}
    keep_names = ["한 세트 · 대기금 한 번에", "한 세트 · 대기금 20일 분할", "세 세트 · 전부 SOXL · 엇갈림 · 2·3 분할", "제안안: 3세트만 대기금 금",
                  "대안2: 2세트 대기금 금 · 3세트 전부 금"]
    for fast, slow in [(50, 200), (40, 150), (60, 250), (50, 150), (30, 100), (100, 300)]:
        cfg = configs(fast, slow)
        key = f"{fast}/{slow}"
        sens[key] = {}
        for name in keep_names:
            m = full[name] if (fast, slow) == (50, 200) else summ(run(cfg[name]))
            sens[key][name] = {k: m.get(k) for k in ("median_net", "p5_worst", "worst", "loss_share", "median_tax")}
        print("기준", key, {n: round(v["median_net"], 2) for n, v in sens[key].items()})

    run_at = dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"
    fx_info = {"from": str(fx.index[0].date()), "last": float(fx.iloc[-1])} if len(fx) else {}
    sb.table(core.PORTFOLIO_SETTINGS).upsert({"key": core.ROBUST_KEY, "value": r4({
        "run_at": run_at, "from": str(ix[0].date()), "fx": fx_info, "full": full, "train": train, "test": test,
        "walk_forward": wf, "sensitivity": sens,
        "assumptions": {"tax_rate": 0.22, "deduction_krw": 2_500_000, "fx_cost": 0.002, "unit_krw": 10_000_000}})},
        on_conflict="key").execute()
    print("검증 저장", run_at)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
