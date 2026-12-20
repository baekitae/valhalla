import numpy as np
import pandas as pd

import valhalla_core as core


def _daily(n=3000, seed=0, drift=0.0004, vol=0.03):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2012-01-02", periods=n)
    close = 50 * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    high = close * (1 + rng.uniform(0, 0.02, n))
    low = close * (1 - rng.uniform(0, 0.02, n))
    return pd.DataFrame({"Open": close, "High": high, "Low": low, "Close": close,
                         "Volume": rng.integers(1e6, 2e6, n)}, index=idx)


def _macro(seed):
    d = _daily(seed=seed, drift=0, vol=0.01)
    return {t: d for t in core.MACRO_TICKERS_SIGNAL.values()}


def test_history_has_scores_and_forward_returns():
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    assert h["chart_score"].between(0, len(core.CHART_SIGNALS)).all()
    assert h["macro_score"].between(0, len(core.MACRO_SIGNALS)).all()
    # 마지막 4주는 미래 수익률이 없어야 함 (누수 없음)
    assert h["ret_4w"].iloc[-4:].isna().all() and h["ret_4w"].iloc[-5:-4].notna().all()


def test_signals_do_not_use_future_data():
    d = _daily()
    full = core.chart_signal_table(d)
    cut = d.iloc[:2000]
    part = core.chart_signal_table(cut)
    keys = [k for k, _, _ in core.CHART_SIGNALS if k != "soxx_up"]
    common = part.index[:-1]          # 잘린 마지막 주는 미완성일 수 있음
    pd.testing.assert_frame_equal(full.loc[common, keys].astype(float), part.loc[common, keys].astype(float))


def test_backtest_split_and_probability():
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    bt = core.score_backtest(h)
    assert bt["train_4"]["표본(주)"].sum() > bt["test_4"]["표본(주)"].sum() > 0
    p, n = core.shrunk_probability(bt["train_4"], 3)
    assert 0 <= p <= 100


def test_prediction_and_grading_and_calibration():
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    preds = []
    for i in range(400, len(h) - 15):
        p = core.make_prediction(h.iloc[: i + 1])
        preds.append(p)
    ledger = pd.DataFrame(preds)
    graded = core.grade_predictions(ledger.assign(ret_4w=np.nan, ret_12w=np.nan), h["close"])
    assert graded["ret_4w"].notna().all()
    table, summary = core.calibration(graded, 4)
    assert summary["n"] == len(graded) and 0 <= summary["brier"] <= 1
    assert table["예측수"].sum() == len(graded)


def test_action_signals_edges_and_backtest():
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    sig = core.action_signals(h)
    acts = sig.loc[sig["action"] != "", "action"].tolist()
    # 같은 신호가 연달아 두 번 나오지 않음 (매수→매도→매수 …)
    assert all(a != b for a, b in zip(acts, acts[1:]))
    # 신호가 켜진 주는 반드시 조건을 만족
    assert sig.loc[sig["action"] == "매수", "buy_on"].all()
    assert sig.loc[sig["action"] == "매도", "sell_on"].all()
    bt = core.action_backtest(sig)
    assert {"train_buy", "test_sell", "equity", "summary"} <= set(bt)
    assert 0 <= bt["summary"]["exposure"] <= 100


def test_action_signals_no_future_leak():
    d = _daily()
    full = core.action_signals(core.build_signal_history(d, None, {}))
    part = core.action_signals(core.build_signal_history(d.iloc[:2000], None, {}))
    common = part.index[:-1]
    assert (full.loc[common, "action"] == part.loc[common, "action"]).all()


def test_universe_grid_and_compare_tables():
    assert set(core.CATEGORIES) == {v[1] for v in core.SIGNAL_UNIVERSE.values()}
    assert core.partner_of("SOXL") == "SOXX" and core.partner_of("SOXX") == "QQQ" and core.partner_of("JPM") == "XLF"
    assert core.sector_of("FAS") == "금융" and core.category_of("FAS") == "3배 ETF"
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    rows = [dict(core.ticker_summary(core.action_signals(h), t)) for t in ("SOXL", "USD", "SOXX", "NVDA", "FAS", "XLF")]
    t = core.compare_tables(pd.DataFrame(rows))
    assert set(t["grid"].index) == {"반도체", "금융"} and 0 <= t["plus_share"] <= 100


def test_app_and_core_versions_match():
    import re
    from pathlib import Path
    app = Path(__file__).resolve().parents[1].joinpath("valhalla.py").read_text(encoding="utf-8")
    assert re.search(r'REQUIRED_CORE_VERSION = "([^"]+)"', app).group(1) == core.CORE_VERSION


def test_daily_report_helpers():
    h = core.build_signal_history(_daily(), _daily(seed=1), _macro(2))
    sig = core.action_signals(h)
    rows = []
    for day in ("2026-11-18", "2026-11-19"):
        for t in ("SOXL", "FAS", "NVDA"):
            r = core.report_row(sig, t, day)
            assert r and r["category"] == core.category_of(t) and isinstance(r["test_n"], int)
            rows.append(r)
    rep = pd.DataFrame(rows)
    cmp_df = core.report_to_compare(rep[rep["date"] == "2026-11-19"])
    assert len(cmp_df) == 3 and "검증 차이(%p)" in cmp_df
    assert core.compare_tables(cmp_df)["grid"].shape[0] >= 2
    trend = core.plus_share_trend(rep)
    assert len(trend) == 2 and "전체" in trend
    ledger = pd.DataFrame({"ticker": ["SOXL"] * 25, "p_up_4w": [60.0] * 25, "base_4w": [50.0] * 25,
                           "ret_4w": [1.0] * 20 + [-1.0] * 5})
    health = {h["유형"]: h["상태"] for h in core.live_health(ledger)}
    assert health["3배 ETF"] == "정상" and health["1배 ETF"] == "표본 부족"


def test_rule_review_picks_by_train_and_judges_on_test():
    hs = {f"T{i}": core.build_signal_history(_daily(seed=i), _daily(seed=i + 50), _macro(2)) for i in range(3)}
    cands = core.candidate_rules()[:12]
    assert len(core.candidate_rules()) == 4 * 3 * 4 * 3 * 3 * 2
    res = core.review_rules(hs, core.ACTION_RULES, cands, thresholds={"min_signals": 1})
    assert res["candidate"] is not None and res["candidate_test"] is not None
    assert isinstance(res["adopt"], bool) and res["reasons"]
    # 지금 규칙과 같은 후보는 고르지 않음
    assert core._rule_key(res["candidate"]) != core._rule_key(core.ACTION_RULES)
    txt = core.rule_text({"buy": {"chart_min": 4, "weeks": 1, "macro_min": 0},
                          "sell": {"chart_max": 2, "weeks": 3, "below_ma": False}})
    assert "4점 이상이 1주" in txt["매수"] and "거시" not in txt["매수"] and "20일선" not in txt["매도"]


def test_player_positions_backtest_and_ensemble():
    d, ref = _daily(), _daily(seed=1)
    h = core.build_signal_history(d, ref, _macro(2))
    pos = core.player_positions(h, d, ref, [(1, core.ACTION_RULES)])
    assert {"rule_v1", "trend200", "voltarget", "hold"} == set(pos.columns)
    assert pos["voltarget"].dropna().between(0, 1).all() and set(pos["trend200"].dropna().unique()) <= {0.0, 1.0}
    bt = core.backtest_players(pos, h["close"])
    assert set(bt["id"]) == set(pos.columns)
    hold_row = bt.set_index("id").loc["hold"]
    # 그냥 보유의 누적 = 주봉 단순 보유 (첫 매수 비용만 차이)
    raw = (h["close"].iloc[-1] / h["close"].iloc[0] - 1) * 100
    assert abs(hold_row["전체 누적(%)"] - raw) / max(abs(raw), 1) < 0.05
    # 실전 기록 형태로 바꿔 채점·경기표·앙상블
    rows = []
    for wk in h.index[-60:-1]:
        for pid in pos.columns:
            rows.append({"player": pid, "ticker": "SOXL", "week": wk.strftime("%Y-%m-%d"), "position": float(pos.loc[wk, pid]) if pd.notna(pos.loc[wk, pid]) else 0.0})
    g = core.grade_positions(pd.DataFrame(rows), h["close"])
    assert g["ret_1w"].notna().all()
    arena = core.arena_table(g)
    assert "그냥 보유" in set(arena["선수"]) and abs(arena.set_index("id").loc["hold", "보유 대비(%p)"]) < 1e-9
    w = core.ensemble_weights(g, h.index[-1])
    assert set(w) == {"rule_v1", "trend200", "voltarget"} and abs(sum(w.values()) - 1) < 1e-6 and max(w.values()) <= 0.5 + 1e-9
    assert 0 <= core.ensemble_position({"rule_v1": 1.0, "trend200": 0.0, "voltarget": 0.5}, w) <= 1
    # 표본 부족이면 균등
    w2 = core.ensemble_weights(g[g["week"] > g["week"].max()[:8] + "01"], h.index[-1])
    assert len(set(round(v, 4) for v in w2.values())) <= 1


def test_lab_techniques_only_on_leveraged_etfs():
    daily = _daily(seed=3, n=1500)
    hist = core.complete_weeks(core.build_signal_history(daily, daily, {}), daily.index[-1])
    lev = core.player_positions(hist, daily, daily, [(1, core.ACTION_RULES)], "SOXL")
    stock = core.player_positions(hist, daily, daily, [(1, core.ACTION_RULES)], "NVDA")
    for pid in core.TECHNIQUE_PLAYERS:
        assert pid in lev and pid not in stock
        v = lev[pid].dropna()
        assert len(v) > 50 and v.between(0, 1).all()
    assert abs(lev["rebal50"].dropna().median() - 0.5) < 0.1          # 50:50은 비중 절반 근처
    assert core.player_label("inf_v2_safe").startswith("④")
    ch = lev["charles"].dropna()
    assert ch.between(0, 1).all() and set(ch.round(2).unique()) <= {0.0, 0.15, 0.25, 0.35, 0.4, 0.7}
    bt = core.backtest_players(lev, hist["close"])
    assert set(core.TECHNIQUE_PLAYERS) <= set(bt["id"])


def test_charles_rules_follow_signal_index():
    n = 900
    idx = pd.bdate_range("2020-01-01", periods=n)
    up = pd.DataFrame({"Close": 100 * np.exp(np.linspace(0, 0.6, n))}, index=idx)      # 잔잔한 상승
    down = pd.DataFrame({"Close": 100 * np.exp(np.linspace(0, -0.6, n))}, index=idx)   # 꾸준한 하락
    soxl = pd.DataFrame({"Close": 30 * np.exp(np.linspace(0, 1.8, n))}, index=idx)
    assert abs(core.charles_exposure(soxl, up).iloc[-1] - 0.70) < 1e-9          # 큰 규칙: 70% 보유(과열 아님)
    assert core.charles_exposure(soxl, down).iloc[-1] == 0.0                     # 200일선 아래면 쉼
    # 과열: 평균선보다 25% 넘게 위면 절반(35%)
    hotc = pd.DataFrame({"Close": 100 * np.exp(np.linspace(0, 3.0, n))}, index=idx)
    assert abs(core.charles_exposure(soxl, hotc).iloc[-1] - 0.35) < 1e-9


def test_breakeven_needed_index():
    # 첨부 예시: SOX 9,419.72 · SOXL $45.30 · 평단 $163.41 → 즉시 기준 약 14,447 (+53.4%)
    assert abs(core.needed_index(9419.72, 45.30, 163.41, 3) - 14447) < 2
    later = core.needed_index(9419.72, 45.30, 163.41, 3, years=1, vol=0.30)
    assert 16000 < later < 16600                          # 1년 뒤면 변동성·비용 때문에 더 올라야 함
    t = core.breakeven_table(9419.72, 45.30, {"평단": 163.41, "최종": 200.0}, 3, 0.35)
    assert list(t["지금 즉시 상승률(%)"].round(0)) == [53.0, 64.0]
    assert (t["1년 뒤"] > t["지금 즉시"]).all() and (t["2년 뒤"] > t["1년 뒤"]).all()
    idx = pd.bdate_range("2026-01-01", periods=3)
    h = core.needed_gain_history(pd.Series([100, 100, 100.0], idx), pd.Series([50, 40, 60.0], idx), 100)
    assert h.iloc[1] > h.iloc[0] > h.iloc[2]


def test_position_moves_marks_only_meaningful_changes():
    idx = pd.date_range("2026-01-02", periods=8, freq="W-FRI")
    rule = pd.Series([1, 1, 0, 0, 1, 1, 1, 0], idx, dtype=float)
    m = core.position_moves(rule)
    assert list(m["action"]) == ["매도", "매수", "매도"]
    wobble = pd.Series([0.5, 0.55, 0.45, 0.6, 0.8, 0.79, 0.5, 0.52], idx)   # 잔떨림은 무시
    m2 = core.position_moves(wobble)
    assert list(m2["action"]) == ["매수", "매도"] and m2["to"].iloc[0] == 0.8


def _crash_then(path_after):
    """300일 상승 → 30% 급락 → +6% 반등일 → 이후 경로."""
    up = list(np.linspace(100, 130, 300))
    down = list(np.linspace(130, 91, 15))
    pre = up + down + [91 * 1.06]
    vals = pre + [pre[-1] * x for x in path_after]
    idx = pd.bdate_range("2020-01-01", periods=len(vals))
    return pd.Series(vals, idx)


def test_rebound_reversal_vs_temporary():
    rise = _crash_then(list(np.linspace(1.0, 1.25, 80)))          # 저점 안 깨고 계속 상승 → 추세 전환
    ev = core.detect_rebounds(rise)
    assert len(ev) == 1 and ev["trigger"].iloc[0].startswith("하루")
    lab = core.label_rebounds(ev, rise)
    assert lab["outcome"].iloc[0] == 1.0
    fall = _crash_then(list(np.linspace(1.0, 0.8, 80)))           # 저점(91) 다시 깸 → 일시 반등
    lab2 = core.label_rebounds(core.detect_rebounds(fall), fall)
    assert lab2["outcome"].iloc[0] == 0.0
    short = _crash_then([1.01, 1.02])                               # 아직 13주 안 지남 → 대기
    lab3 = core.label_rebounds(core.detect_rebounds(short), short)
    assert np.isnan(lab3["outcome"].iloc[0])
    calm = pd.Series(np.linspace(100, 200, 400), pd.bdate_range("2020-01-01", periods=400))
    assert core.detect_rebounds(calm).empty                         # 급락 없는 장에서는 사건 없음


def test_rebound_scoreboard_and_base_rate():
    weeks = pd.date_range("2020-01-03", periods=4, freq="W-FRI")
    lab = pd.DataFrame({"week": weeks, "outcome": [1.0, 0.0, 1.0, np.nan],
                        "resolved_on": [weeks[1], weeks[2], weeks[3], None]})
    base = core.rebound_base_rates(lab)
    assert base.iloc[0] == 0.5 and base.iloc[2] > 0.5 - 0.2
    calls = pd.DataFrame({"good": [0.9, 0.1, 0.8, 0.5], "bad": [0.0, 1.0, 0.0, 0.5],
                          core.REBOUND_BASE_PLAYER: base.to_numpy()}, index=weeks)
    t = core.rebound_scoreboard(lab, calls)
    assert t.iloc[0]["id"] == "good" and t.set_index("id").loc["bad", "적중률(%)"] == 0.0
    assert t.set_index("id").loc["good", "사건 수"] == 3


def test_rebound_new_event_after_failed_one():
    up = list(np.linspace(100, 130, 300)) + list(np.linspace(130, 91, 15))
    vals = up + [96.5, 95, 93, 88, 85, 84] + [84 * 1.08] + list(np.linspace(90.7, 100, 40))
    c = pd.Series(vals, pd.bdate_range("2020-01-01", periods=len(vals)))
    ev = core.detect_rebounds(c)
    assert len(ev) == 2                       # 첫 반등이 저점을 깨며 실패 → 1~2주 뒤 반등도 새 사건
    lab = core.label_rebounds(ev, c)
    assert lab["outcome"].iloc[0] == 0.0


def test_backtest_metrics_and_experiment_rule():
    daily = _daily(seed=5, n=1500)
    hist = core.complete_weeks(core.build_signal_history(daily, daily, {}), daily.index[-1])
    v2 = {"buy": {"chart_min": 2, "weeks": 3, "macro_min": 3}, "sell": {"chart_max": 0, "weeks": 3, "below_ma": True}}
    exps = core.experiment_rules(core.ACTION_RULES, [(2, v2)])
    assert exps["exp_v3"]["buy"] == v2["buy"] and exps["exp_v3"]["sell"] == core.ACTION_RULES["sell"]
    assert core.experiment_rules(core.ACTION_RULES, []) == {}
    pos = core.player_positions(hist, daily, daily, [(1, core.ACTION_RULES)])
    pos["exp_v3"] = core.rule_positions(core.action_signals(hist, exps["exp_v3"]))
    bt = core.backtest_players(pos, hist["close"]).set_index("id")
    for col in ("연평균(%)", "칼마", "최장 회복(주)", "연 매매(회)", "최근 2년 칼마"):
        assert col in bt.columns
    assert bt.loc["hold", "연 매매(회)"] == 0 and bt.loc["hold", "최장 회복(주)"] > 0
    assert "실험" in core.player_label("exp_v3")


def test_macro_checklist_player():
    idx = pd.bdate_range("2020-01-01", periods=200)
    tnx = pd.Series(np.linspace(5.2, 4.0, 200), idx)          # 금리 하락 → 4.5 아래로
    vix = pd.Series(np.r_[np.full(100, 35.0), np.full(100, 18.0)], idx)
    credit = pd.Series(np.linspace(2.5, 2.0, 200), idx)        # 스프레드 축소
    ck = core.check_conditions(tnx, vix, credit)
    assert np.isnan(ck["prob"].iloc[10])                       # 비교할 과거가 없으면 판단 보류
    assert ck["met"].iloc[-1] == 4 and abs(ck["prob"].iloc[-1] - 0.8) < 1e-9
    assert ck["met"].iloc[80] == 2                             # 금리 높고 VIX 35 → 하락·스프레드만 충족
    wk = pd.Series(pd.to_datetime(["2020-06-05", "2020-10-02"]))
    calls = core.check_calls_at(ck, wk)
    assert calls.iloc[-1] == ck["prob"].dropna().iloc[-1]
    snap = core.checklist_snapshot(tnx, vix, credit, pd.Series([3.2], [idx[-1]]),
                                   pd.Series(np.linspace(100, 104, 20), pd.date_range("2019-01-01", periods=20, freq="MS")))
    names = [r["지표"] for r in snap]
    assert "하이일드 스프레드" in names and "근원 PCE 물가 (전년 대비)" in names
    assert {r["상태"] for r in snap} <= {"ok", "warn", "stop"}
    ev = core.upcoming_events(pd.Timestamp("2026-11-25 01:00"))
    assert ev["일정"].iloc[0].startswith("미국 10월 PCE") and (~ev["확정"]).any()


def test_fill_missing_day_from_intraday():
    daily = pd.DataFrame({"Open": [1.0, 2.0], "High": [1.0, 2.0], "Low": [1.0, 2.0], "Close": [1.0, 43.21],
                          "Volume": [1, 1]}, index=pd.to_datetime(["2026-11-20", "2026-11-23"]))
    idx = pd.to_datetime(["2026-11-23 15:30", "2026-11-24 09:30", "2026-11-24 12:00", "2026-11-24 15:30"])
    intr = pd.DataFrame({"Open": [43, 39, 37, 35.5], "High": [44, 40, 38, 36], "Low": [42, 38, 34, 35],
                         "Close": [43.21, 38, 35, 35.33], "Volume": [5, 1, 2, 3]}, index=idx)
    out = core.fill_missing_days(daily, core.intraday_to_daily(intr))
    assert out.index[-1] == pd.Timestamp("2026-11-24") and out["Close"].iloc[-1] == 35.33
    assert out["Low"].iloc[-1] == 34 and out["Volume"].iloc[-1] == 6 and len(out) == 3
    assert core.fill_missing_days(daily, None) is daily


def test_daily_version_of_rules():
    daily = _daily(seed=7, n=900)
    dh = core.build_daily_signal_history(daily, daily, {})
    assert len(dh) > 600 and dh.index.is_monotonic_increasing and not dh.index.duplicated().any()
    # 마지막 날 행 = '마지막 날로 끝나는 5거래일 묶음'으로 만든 주봉의 마지막 행과 같아야 함
    idx = daily.index
    ends = idx[[(len(idx) - 1 - i) % 5 == 0 for i in range(len(idx))]]
    ref = core.build_signal_history(daily, daily, {}, ends)
    assert dh.loc[idx[-1], "chart_score"] == ref["chart_score"].iloc[-1]
    assert dh.loc[idx[-1], "close"] == daily["Close"].iloc[-1]
    act = core.action_signals(dh, core.ACTION_RULES, step=5)
    assert set(act["action"].unique()) <= {"", "매수", "매도"}
    # 주봉 버전 결과는 그대로(ends 없음 = 금요일 주봉)
    wk = core.build_signal_history(daily, daily, {})
    assert wk.index.dayofweek.unique().tolist() == [4]
    pos_d = core.rule_positions(act)
    pos_w = core.weekly_to_daily_positions(core.rule_positions(core.action_signals(wk)), daily.index)
    bt = core.backtest_daily(pd.DataFrame({"daily": pos_d, "weekly": pos_w, "hold": 1.0}, index=daily.index),
                             daily["Close"]).set_index("전략")
    assert {"daily", "weekly", "hold"} <= set(bt.index) and bt.loc["hold", "연 매매(회)"] == 0


def test_daily_league_players_and_grading():
    daily = _daily(seed=9, n=1500)
    dh = core.build_daily_signal_history(daily, daily, {})
    lev = core.daily_player_positions(daily, daily, dh, [(1, core.ACTION_RULES)], "SOXL")
    stk = core.daily_player_positions(daily, daily, dh, [(1, core.ACTION_RULES)], "NVDA")
    for pid in ("rule_v1", "trend200", "voltarget", "hold", "inf_mine", "charles"):
        assert pid in lev.columns and lev[pid].dropna().between(0, 1).all()
    assert "inf_mine" not in stk.columns
    today = core.daily_today(lev).set_index("id")
    assert today.loc["hold", "오늘 비중"] == 1.0 and today.loc["hold", "오늘 신호"] == ""
    days = daily.index[-3:]
    rows = pd.DataFrame([{"player": p, "ticker": "SOXL", "day": d.strftime("%Y-%m-%d"), "position": pos}
                         for d in days for p, pos in (("hold", 1.0), ("cash", 0.0))])
    g = core.grade_daily(rows, daily["Close"])
    assert g["ret_1d"].notna().sum() == 4                       # 마지막 날은 다음 날이 없어 대기
    t = core.daily_league_table(g).set_index("id")
    assert t.loc["cash", "누적(%)"] == 0 and "보유 대비(%p)" in t.columns


def test_expected_session():
    import datetime as _dt
    assert core.expected_session(_dt.datetime(2026, 11, 24, 20, 0)) == pd.Timestamp("2026-11-24")   # 화 저녁
    assert core.expected_session(_dt.datetime(2026, 11, 24, 10, 0)) == pd.Timestamp("2026-11-23")   # 화 장중
    assert core.expected_session(_dt.datetime(2026, 11, 23, 9, 0)) == pd.Timestamp("2026-11-20")    # 월 개장 전 → 금
    assert core.expected_session(_dt.datetime(2026, 11, 22, 12, 0)) == pd.Timestamp("2026-11-20")   # 일요일


def test_portfolio_model_pieces():
    idx = pd.bdate_range("2019-01-01", periods=400)
    rng = np.random.default_rng(4)
    closes = {t: pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, 400))), idx) for t in core.THEME_ETFS}
    closes["소비재"] = pd.Series(100 * np.exp(0.006 * np.arange(400)), idx)    # 꾸준히 1등
    late = np.r_[np.linspace(100, 60, 370), np.linspace(60, 72, 30)]           # 꼴찌권에서 최근 반등 → 떠오르는 테마
    closes["사이버보안"] = pd.Series(late, idx)
    weeks = pd.date_range("2019-07-05", idx[-1], freq="W-FRI")
    rk = core.theme_rank_history(closes, weeks)
    lead, rising = core.pick_themes(rk["rank"].iloc[-1], rk["rank_prev"].iloc[-1], rk["above50"].iloc[-1])
    assert lead == "소비재"
    chg = (rk["rank_prev"].iloc[-1] - rk["rank"].iloc[-1]).drop("반도체")
    assert rising != lead and (chg[rising] >= 3 or chg.max() < 3)
    prices = {"WANT": pd.Series(1.0, idx), "XLY": closes["소비재"]}
    tg = core.portfolio_targets(weeks[-1], rk, prices, core_on=0.0)
    assert tg["CASH"] >= 0.5 - 1e-9 and tg.get("WANT") == 0.25          # 규칙 v1이 쉬면 핵심은 현금, 소비재는 3배
    assert abs(sum(tg.values()) - 1) < 1e-9
    wk = pd.DataFrame({"SOXL": np.linspace(10, 20, 30), "WANT": np.linspace(10, 12, 30)},
                      index=pd.date_range("2020-01-03", periods=30, freq="W-FRI"))
    tgts = {d: {"SOXL": 0.5, "WANT": 0.5} for d in wk.index}
    for pol in ("week", "month", "band", "none"):
        sim = core.simulate_portfolio(wk, tgts, pol)
        assert sim["value"].iloc[-1] > 1.3
    none = core.simulate_portfolio(wk, tgts, "none")
    week = core.simulate_portfolio(wk, tgts, "week")
    assert none["turnover"].sum() < week["turnover"].sum()
    st_ = core.portfolio_stats(week["value"], "2020-05-01")
    assert {"연평균(%)", "칼마", "실전(%)"} <= set(st_)
    hold = pd.DataFrame({"ticker": ["SOXL"], "shares": [10.0]})
    o = core.rebalance_orders(hold, {"SOXL": 30.0, "WANT": 50.0}, {"SOXL": 0.5, "WANT": 0.5}, new_cash=100,
                              buy_only=True).set_index("종목")
    assert o.loc["WANT", "주문"] == "매수" and o.loc["SOXL", "주문"] != "매도"
    o2 = core.rebalance_orders(hold, {"SOXL": 30.0, "WANT": 50.0}, {"SOXL": 0.5, "WANT": 0.5}).set_index("종목")
    assert o2.loc["SOXL", "주문"] == "매도" and abs(o2.loc["WANT", "금액($)"] - 150) < 1e-6


def test_sleeve_swap_without_full_rebalance():
    wk = pd.DataFrame({"A": [10, 20, 20, 20.0], "B": [10, 10, 10, 10.0], "C": [10, 10, 10, 10.0]},
                      index=pd.date_range("2020-01-03", periods=4, freq="W-FRI"))
    t = {wk.index[0]: {"A": 0.5, "B": 0.5}, wk.index[1]: {"A": 0.5, "B": 0.5},
         wk.index[2]: {"A": 0.5, "C": 0.5}, wk.index[3]: {"A": 0.5, "C": 0.5}}
    sim = core.simulate_portfolio(wk, t, "none")
    w = sim["weights"].iloc[2]
    assert "B" not in w and abs(w["A"] - 2 / 3) < 1e-9 and abs(w["C"] - 1 / 3) < 1e-9   # A는 불어난 비중 그대로
    full = core.simulate_portfolio(wk, t, "week")["weights"].iloc[2]
    assert abs(full["A"] - 0.5) < 1e-9


def test_theme_schedule_holds():
    weeks = pd.date_range("2020-01-03", periods=6, freq="W-FRI")
    themes = list(core.THEME_ETFS)
    rk = pd.DataFrame([[i + 1 for i in range(len(themes))]] * 6, index=weeks, columns=themes, dtype=float)
    rk.loc[weeks[2], ["금융", "리츠"]] = rk.loc[weeks[2], ["리츠", "금융"]].to_numpy()   # 순위가 잠깐 뒤바뀜
    ranks = {"rank": rk, "rank_prev": rk.shift(1).fillna(rk), "above50": rk.notna()}
    sch = core.theme_schedule(weeks, ranks)
    assert sch["lead"].nunique() == 1                      # 5위 안이면 주도 테마 유지


def test_harvest_rebalancing():
    wk = pd.DataFrame({"A": [10, 15, 15, 9, 9.0], "B": [10, 10, 10, 10, 10.0]},
                      index=pd.date_range("2020-01-03", periods=5, freq="W-FRI"))
    t = {d: core.with_cash_buffer({"A": 0.5, "B": 0.5}, 0.2) for d in wk.index}
    assert abs(t[wk.index[0]]["CASH"] - 0.2) < 1e-9 and abs(t[wk.index[0]]["A"] - 0.4) < 1e-9
    sim = core.simulate_portfolio(wk, t, "harvest", band=0.25)
    w1 = sim["weights"].iloc[1]
    assert abs(w1["A"] - 0.4) < 1e-9 and w1["CASH"] > 0.2          # A가 50% 올라 초과분을 현금화
    w3 = sim["weights"].iloc[3]
    assert w3["A"] >= 0.4 - 1e-9                                       # 40% 떨어진 뒤 현금으로 다시 채움
    hold = pd.DataFrame({"ticker": ["A", "OLD"], "shares": [100.0, 1.0]})
    o = core.harvest_orders(hold, {"A": 10.0, "B": 10.0, "OLD": 50.0}, {"A": 0.4, "B": 0.4, "CASH": 0.2},
                            cash=0, new_cash=200).set_index("종목")
    assert o.loc["A", "주문"] == "매도" and o.loc["B", "주문"] == "매수" and o.loc["OLD", "주문"] == "유지"


def test_portfolio_method_champion():
    idx = pd.date_range("2026-11-27", periods=60, freq="W-FRI")
    curves = pd.DataFrame({"pf_harvest": np.linspace(1, 1.1, 60), "pf_month": np.linspace(1, 1.3, 60),
                           "bm_soxl": np.linspace(1, 2, 60)}, index=idx)
    v = core.portfolio_verdicts(curves, "pf_harvest")
    assert v["pf_month"][0] == "promote" and "bm_soxl" not in v
    short = core.portfolio_verdicts(curves.iloc[:10], "pf_harvest")
    assert short["pf_month"][0] == "short"
    assert core.PORTFOLIO_MODE[core.PORTFOLIO_CHAMPION] == "수익 실현형"


def test_principles_risk_tax_cycle():
    j = pd.DataFrame({"Date": ["2026-03-02", "2026-03-02", "2026-03-03", "2026-03-04", "2025-12-01"],
                      "Time": ["10:00:00"] * 5, "Account": ["A", "A", "A", "A", "A"], "Ticker": ["SOXL"] * 5,
                      "Action": ["Buy", "Buy", "Buy", "Sell", "Buy"], "Qty": [1.0, 1.0, 2.0, 2.0, 1.0],
                      "Price": [100.0, 100.0, 100.0, 120.0, 90.0], "Format": ["x"] * 5})
    amt = core.daily_buy_amounts(j, 1000)
    chk = core.check_buy_principle(amt, 250_000, 300_000)
    assert len(chk["over_hard"]) == 0 and chk["days"] == 3
    chk2 = core.check_buy_principle(amt, 150_000, 180_000)
    assert len(chk2["over_hard"]) == 2
    assert core.buy_qty_for_budget(35.0, 1350, 250_000, 300_000)["qty"] == 5
    real = core.realized_by_year(j, 2026).set_index("Account")
    assert real.loc["A", "realized_usd"] > 0 and real.loc["A", "sells"] == 1
    exp = core.exposure_table([{"ticker": "SOXL", "qty": 10, "price": 30}, {"ticker": "SPY", "qty": 1, "price": 600}])
    st_ = core.stress_test(exp, shocks=(-0.30,)).set_index("시나리오")
    assert st_.loc["반도체만 -30%", "예상 손실($)"] == -270 and st_.loc["시장 전체 -30%", "예상 손실($)"] == -450
    acc = pd.DataFrame({"Account": ["X", "Y"], "Qty": [38, 38], "Avg": [164.0, 160.0]})
    hp = core.harvest_plan(27_790_000, acc, 35.0, 1340)
    assert hp["taxable_krw"] == 25_290_000 and hp["shares"] == 76          # 두 계좌로는 모자람 → 전부
    hp2 = core.harvest_plan(5_000_000, acc, 35.0, 1340)
    assert hp2["covered_krw"] >= hp2["taxable_krw"] and hp2["shares"] == 15
    cs = core.cycle_status(38, 164.23, 26, 35.0, "①", 10_000_000, 250_000, 1340)
    assert cs["목표가($)"] == round(164.23 * 1.1, 2) and cs["남은 예산(원)"] >= 0


def test_scenario_engine():
    import numpy as np
    import pandas as pd
    import valhalla_core as core
    idx = pd.bdate_range("2025-06-02", periods=300)
    close = pd.Series(np.r_[np.linspace(60, 48, 100), np.full(100, 48.0), np.linspace(48, 33, 100)], index=idx)
    vol = pd.Series(np.r_[np.full(100, 1e6), np.full(100, 9e6), np.full(100, 1e6)], index=idx)
    df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": vol})
    vr = core.volume_resistance(df, 33.0)
    assert 47 < vr["resistance"] < 49            # 거래가 몰린 48 근처가 매물대 중심
    assert vr["res_low"] < 48 < vr["res_high"] and vr["res_high"] - vr["res_low"] < 4   # 좁은 띠
    s = core.scenario_settings({})
    assert core.pick_scenario(33, 30, 8500, 8409, 48, 34, 70)[0] == "B"
    assert core.pick_scenario(29, 30, 8500, 8409, 48, 34, 70)[0] == "A"
    assert core.pick_scenario(33, 30, 8300, 8409, 48, 34, 70)[0] == "A"
    assert core.pick_scenario(50, 30, 9000, 8409, 48, 49, 70)[0] == "C"
    assert core.pick_scenario(50, 30, 9000, 8409, 48, 46, 70)[0] == "B"   # 주간 종가 확인 전
    assert "띠" in core.pick_scenario(47, 30, 9000, 8409, 48, 46, 70, 46.5)[1]
    assert core.pick_scenario(75, 30, 9900, 8409, 48, 74, 70)[0] == "D"
    cal = [("2026-12-10 04:00", "FOMC 금리 결정", "", True), ("2026-12-10 15:00", "TSMC 매출", "", False)]
    g = core.event_gate(pd.Timestamp("2026-12-09 10:00"), 24, 12, cal)
    assert g["state"] == "wait" and "FOMC" in g["event"]
    assert core.event_gate(pd.Timestamp("2026-12-10 08:00"), 24, 12, cal)["state"] == "settle"
    assert core.event_gate(pd.Timestamp("2026-12-11 09:00"), 24, 12, cal)["state"] == "after"
    assert core.event_gate(pd.Timestamp("2026-12-20 09:00"), 24, 12, cal)["state"] == "clear"
    acts = core.scenario_actions("B", "wait", s, 33.0, 48.0, 250_000, 300_000, 1350)
    assert any("발표" in a for a in acts)
    cyc = pd.DataFrame([{"계좌": "a", "보유 수량": 38, "평단($)": 164.23}])
    acc = core.scenario_accounts(cyc, s, 33.0, 1350, 250_000)
    assert set(acc["다시 사기"]) == {"전부", "절반", "70%"}
    whole, half = acc.set_index("다시 사기").loc["전부"], acc.set_index("다시 사기").loc["절반"]
    accts = pd.DataFrame({"Account": list("abcdefgh"), "Qty": [38] * 8, "Avg": [164.23] * 8})
    sl = core.shares_for_loss(27_750_000, accts, 32.60, 1344)
    assert sl["shares"] == 157 and sl["covered_krw"] >= 27_750_000              # 사용자 예시: 2,775만 원 → 157주
    assert acc.set_index("다시 사기").loc["70%"]["보유(주)"] == 26
    assert whole["남은 총알(발)"] == 2 and half["남은 총알(발)"] > 2
    snap = core.scenario_snapshot(df, 8500.0, 8409.0, s, False, None, pd.Timestamp("2026-11-25 13:00"))
    assert snap["code"] in "ABCD" and len(snap["checks"]) >= 6
    gr = core.grade_scenarios(pd.Series({idx[100]: "B", idx[200]: "A"}), close)
    assert gr["맞음"].tolist() == [True, True]


def test_agent_players():
    import numpy as np
    import pandas as pd
    import valhalla_core as core
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2016-01-01", periods=900)
    c = pd.Series(30 * np.exp(np.cumsum(rng.normal(0, 0.04, len(idx)))), index=idx)
    d = pd.DataFrame({"Open": c, "High": c * 1.03, "Low": c * 0.97, "Close": c, "Volume": 1e6}, index=idx)
    core.set_agents([{"rank": 1, "genes": core.DEFAULT_GENES, "ticker": "SOXL", "trained_at": "2018-06-01", "years": 1}])
    assert core.player_label("agent_1") == "🤖 AI 요원 1위"
    e = core.agent_exposure(d, core.DEFAULT_GENES)
    assert e.dropna().between(0, 1).all() and e.dropna().max() > 0
    hist = pd.DataFrame({"close": c.resample("W-FRI").last()})
    wk = core.agent_positions(hist.index, d, "SOXL")
    assert "agent_1" in wk and wk["agent_1"].notna().sum() > 50
    assert core.agent_positions(hist.index, d, "TQQQ").empty
    pos = pd.DataFrame({"agent_1": wk["agent_1"], "hold": 1.0}, index=hist.index)
    segs = core.agent_segments(core.AGENT_PLAYERS["agent_1"], pd.Timestamp("2019-06-01"))
    assert [s_[0][:2] for s_ in segs] == ["훈련", "훈련", "훈련"]
    cmp_ = core.segment_compare(pos, hist["close"], ["agent_1", "hold"], segs)
    assert set(cmp_["id"]) == {"agent_1", "hold"} and cmp_["구간"].nunique() >= 2
    core.set_agents([])


def test_price_checks_and_shares():
    import pandas as pd
    import valhalla_core as core
    idx = pd.bdate_range("2026-11-23", "2026-12-04")
    close = pd.Series([30, 29, 32, 33, 34, 37, 36, 35, 36, 38], index=idx, dtype=float)
    t = core.evaluate_price_checks(close, core.DEFAULT_PRICE_CHECKS, pd.Timestamp("2026-12-04"))
    st = t.set_index("점검")["상태"]
    assert st.iloc[0].startswith("✅")          # 11/30~12/2 중 12/1 37 ≥ 36
    assert st.iloc[1].startswith("⏳")          # $45 미달, 기한 전
    assert st.iloc[2].startswith("✅")          # $25 아래 없음
    t2 = core.evaluate_price_checks(close[:5], core.DEFAULT_PRICE_CHECKS, pd.Timestamp("2026-11-28"))
    assert t2.set_index("점검")["상태"].iloc[0] == "📅 시작 전"
    t3 = core.evaluate_price_checks(close, core.DEFAULT_PRICE_CHECKS, pd.Timestamp("2026-12-20"))
    assert t3.set_index("점검")["상태"].iloc[1] == "❌ 기한 내 미달"
    rows = pd.DataFrame({"day": pd.bdate_range("2026-11-20", periods=8).strftime("%Y-%m-%d"),
                         "shares": [390, 395, 397, 397, 396, 394, 392, 390]})
    tr = core.shares_trend(rows)
    assert tr["falling"] and tr["latest"] == 390 and tr["from_peak"] < 0


def test_diversification():
    import pandas as pd
    import valhalla_core as core
    hold = pd.DataFrame({"ticker": ["NVDA", "MRVL", "META", "KO", "SOXL", "VOO"], "shares": [10, 10, 2, 10, 10, 1],
                         "avg_price": [60, 70, 400, 70, 150, 500]})
    px = {"NVDA": 150, "MRVL": 130, "META": 600, "KO": 90, "SOXL": 35, "VOO": 600}
    hv = core.holdings_values(hold, px)
    lim = core.DIVERSIFY_DEFAULT
    chk = core.diversification_check(hv, 0, lim).set_index("점검")
    assert chk.loc["한 업종", "상태"].startswith("⚠️") and "반도체" in chk.loc["한 업종", "가장 큰 것"]
    plan = core.new_money_plan(hv, 0, 1000, lim)
    assert "IT" not in set(plan["업종"]) and abs(plan["넣을 금액($)"].sum() - 1000) < 60
    trim = core.tax_free_trim(hv, 2_500_000, 1400, ["NVDA"]).iloc[0]
    assert abs(trim["실현 이익(원)"] - 2_500_000) < 2 or trim["팔 금액(원)"] == round(1500 * 1400)
    assert core.div_sector("CURE")[0] == "헬스케어" and core.div_sector("UCYB")[0] == "사이버보안"


def test_realized_krw():
    import pandas as pd
    import valhalla_core as core
    j = pd.DataFrame({"Date": ["2026-01-05", "2026-01-06", "2026-02-02", "2026-03-02"], "Time": ["", "", "", ""],
                      "Account": ["a"] * 4, "Ticker": ["SOXL"] * 4, "Action": ["Buy", "Buy", "Sell", "Sell"],
                      "Qty": [10, 10, 10, 15], "Price": [10, 20, 30, 30], "Format": [""] * 4})
    fx = pd.Series([1400.0, 1300.0], index=pd.to_datetime(["2026-01-01", "2026-02-01"]))
    r = core.realized_by_year(j, 2026, fx).iloc[0]
    assert r["realized_usd"] == 150 + 150                 # 평단 15, 10주 + 10주(보유 한도)
    assert r["realized_krw"] == round(30 * 20 * 1300 - 15 * 20 * 1400)   # 매도일 환율 매도액 − 매수일 환율 원가
    assert r["oversold"] == 5 and r["sells"] == 2


def test_performance_book():
    import pandas as pd
    import valhalla_core as core
    j = pd.DataFrame({"Date": ["2026-01-05", "2026-01-20", "2026-02-10", "2026-03-02"], "Time": [""] * 4,
                      "Account": ["a"] * 4, "Ticker": ["SOXL"] * 4, "Action": ["Buy", "Buy", "Sell", "Buy"],
                      "Qty": [10, 10, 20, 5], "Price": [10, 20, 18, 16], "Format": [""] * 4})
    idx = pd.bdate_range("2026-01-02", "2026-03-31")
    close = pd.Series(15.0, index=idx)
    close[idx >= "2026-01-20"] = 20.0
    close[idx >= "2026-02-10"] = 18.0
    close[idx >= "2026-03-02"] = 16.0
    book = core.daily_book(j, {"SOXL": close})
    m = core.period_table(book, "ME")
    assert list(m["기간"]) == ["2026-01", "2026-02", "2026-03"]
    assert abs(m["손익($)"].sum() - (20 * 18 - 300 + 0)) < 1e-6        # 실현 60 + 3월 미실현 0
    assert abs(m.loc[1, "실현($)"] - 60) < 1e-6
    sells, cy = core.trade_events(j)
    assert len(sells) == 1 and len(cy) == 2 and cy.iloc[0]["끝"] == "2026-02-10" and cy.iloc[1]["끝"] == "진행 중"
    notes = core.feedback_notes(m, cy, {"days": 3, "share_ok": 66.7, "over_hard": pd.DataFrame([1])}, 2026)
    assert any("원칙" in n for n in notes) and any("사이클" in n for n in notes)


def test_principal_table_counts_only_external_flows():
    flows = pd.DataFrame([
        {"Account": "1", "Date": "2026-01-01", "Time": "", "Currency": "KRW", "Memo": "이체입금(지급결제)", "Amount": 1_000_000, "Kind": "입금"},
        {"Account": "1", "Date": "2026-01-02", "Time": "", "Currency": "KRW", "Memo": "대체출금", "Amount": 300_000, "Kind": "이동출"},
        {"Account": "2", "Date": "2026-01-02", "Time": "", "Currency": "KRW", "Memo": "대체입금", "Amount": 300_000, "Kind": "이동입"},
        {"Account": "1", "Date": "2026-01-03", "Time": "", "Currency": "KRW", "Memo": "예탁금이용료(이자)입금", "Amount": 50, "Kind": "기타"},
        {"Account": "1", "Date": "2026-02-01", "Time": "", "Currency": "KRW", "Memo": "이체오픈뱅킹출금", "Amount": 200_000, "Kind": "출금"},
    ])
    t = core.principal_table(flows, {"1": {"date": "2026-02-01", "krw": 100_000, "usd": 0}}, {"2": 250_000}, 1300.0).set_index("계좌")
    assert t.loc["1", "순원금"] == 500_000 and t.loc["2", "순원금"] == 300_000
    assert t["순원금"].sum() == 800_000          # 계좌 간 이동은 합치면 0
    assert t.loc["1", "손익"] == 100_000 - 500_000
    assert core.cashflow_kind("대체TOSS출금") == "출금" and core.cashflow_kind("대체외화입금") == "이동입"


def test_harvest_by_account_whole_first():
    acc = pd.DataFrame({"Account": list("ABCD"), "Qty": [38] * 4, "AvgUSD": [160, 164, 150, 162], "CostKRW": [np.nan] * 4})
    h = core.harvest_by_account(10_000_000, acc, 40.0, 1300.0)
    assert h["whole"][0] == "B" and h["part"] is not None
    assert h["loss"] >= 10_000_000 and h["short"] <= 0


def test_rebuy_method_by_scenario():
    base = {"price": 36.57, "res_low": 46.37, "gate": {"state": "clear"}}
    assert core.rebuy_method({**base, "code": "B"}, 6_600_000, 1334)["mode"] == "무한매수"
    assert core.rebuy_method({**base, "code": "C", "price": 58}, 6_600_000, 1334)["mode"].startswith("절반")
    assert core.rebuy_method({**base, "code": "B", "price": 24}, 6_600_000, 1334)["mode"] == "무한매수"
    assert core.rebuy_method({**base, "code": "B", "gate": {"state": "wait"}}, 6_600_000, 1334)["wait"]


def test_harvest_window_task_phases():
    t = lambda d: core.harvest_window_task(pd.Timestamp(d))
    assert t("2026-11-10") is None
    assert "대기" in t("2026-11-29")[1]
    assert "1차 기간" in t("2026-12-14")[1]
    assert "데드라인 D-3" in t("2026-12-25")[1]
    assert t("2026-12-29") is None
    assert core.harvest_window_task(pd.Timestamp("2026-12-14"), done=True) is None


def test_tax_ledger_fifo_vs_avg_and_smbs():
    fx = core.parse_smbs_xml("<c><set label='26.01.02' value='1,400.00'/><set label='26.02.02' value='1,500'/><set label='26.03.02' value='1300'/></c>")
    assert fx.iloc[0] == 1400 and len(fx) == 3
    j = pd.DataFrame([
        {"Date": "2026-01-02", "Time": "08:00:00", "Account": "A", "Ticker": "SOXL", "Action": "Buy", "Qty": 1, "Price": 100, "Format": "3row"},
        {"Date": "2026-02-02", "Time": "08:00:00", "Account": "A", "Ticker": "SOXL", "Action": "Buy", "Qty": 1, "Price": 50, "Format": "3row"},
        {"Date": "2026-03-02", "Time": "08:00:00", "Account": "A", "Ticker": "SOXL", "Action": "Sell", "Qty": 1, "Price": 80, "Format": "3row"},
    ])
    fifo, lf = core.tax_ledger(j, fx, "fifo")
    avg, la = core.tax_ledger(j, fx, "avg")
    assert round(fifo["손익"].iloc[0]) == 80 * 1300 - 100 * 1400
    assert round(avg["손익"].iloc[0]) == 80 * 1300 - (100 * 1400 + 50 * 1500) / 2
    assert lf["CostKRW"].iloc[0] == 50 * 1500


def test_principle_monthly_flags_account_increase():
    amt = pd.DataFrame([
        {"Account": "A", "Date": "2026-01-05", "Ticker": "SOXL", "usd": 1, "krw": 250_000},
        {"Account": "A", "Date": "2026-02-05", "Ticker": "SOXL", "usd": 1, "krw": 400_000},
        {"Account": "B", "Date": "2026-02-05", "Ticker": "SOXL", "usd": 1, "krw": 250_000},
    ])
    pm = core.principle_monthly(amt, 250_000, 300_000).set_index("월")
    assert pm.loc["2026-02", "계좌 변화"] == 1 and pm.loc["2026-02", "준수율(%)"] == 50.0
    assert "계좌 1→2" in pm.loc["2026-02", "경고"]


def test_reconcile_tax_matches_fifo_lot():
    j = pd.DataFrame([
        {"Date": "2026-03-05", "Time": "08:00:00", "Account": "1682", "Ticker": "SOXL", "Action": "Buy", "Qty": 2, "Price": 53.42, "Format": "3row"},
        {"Date": "2026-04-10", "Time": "08:00:00", "Account": "1682", "Ticker": "SOXL", "Action": "Sell", "Qty": 2, "Price": 66.22, "Format": "3row"},
    ])
    kw = pd.DataFrame([{"Account": "1682", "Ticker": "SOXL", "Qty": 2.0, "SellDate": "2026-04-10", "SellPrice": 66.22, "SellKRW": 196156,
                        "BuyDate": "2026-03-05", "BuyPrice": 53.42, "BuyKRW": 157994, "Fee": 888, "Gain": 37274,
                        "SellFX": 1481.10, "BuyFX": 1478.80}])
    fx = pd.Series([1478.80, 1481.10], index=pd.to_datetime(["2026-03-05", "2026-04-10"]))
    r = core.reconcile_tax(kw, j, fx)
    assert r["lot_ok"] == 1 and r["fx_ok"] == 1 and abs(r["gain_v"] - r["gain_kw"]) < 10


def test_recovery_plan_and_checklist():
    rp = core.recovery_plan(175, 36.57, 1342.7)
    assert rp["팔 주식"].sum() == 175 and rp["새 계좌 여력"].iloc[-1] == 2
    j = pd.DataFrame([
        {"Date": "2026-12-14", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Sell", "Qty": 38, "Price": 40, "Format": "3row"},
        {"Date": "2026-12-14", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Buy", "Qty": 5, "Price": 40, "Format": "3row"},
    ])
    st_ = core.harvest_checklist(j, None, {}, 2026, -1000.0)
    assert st_[0]["됨"] and st_[1]["됨"] and st_[4]["됨"] and not st_[3]["됨"] and not st_[5]["됨"]
    roles, active = core.account_roles({})
    assert roles["9801"] == "새 사이클" and not active


def test_sim_infinite_takes_profit_and_dca():
    px = pd.Series([100, 95, 90, 99, 105, 110], index=pd.bdate_range("2026-01-01", periods=6), dtype=float)
    r = core.sim_infinite(px, splits=4, target=0.10, fee=0.0)
    assert r["cycles"] == 1 and r["final"] > 1
    d = core.sim_dca(px, 1, fee=0.0)
    assert abs(d["final"] - 1.10) < 1e-9


def test_sim_sizing_modes_and_mix():
    px = pd.Series([100, 95, 90, 99, 105, 110, 100, 95, 105, 116], index=pd.bdate_range("2026-01-01", periods=10), dtype=float)
    f = core.sim_sizing(px, "fixed", splits=4, fee=0.0)
    c = core.sim_sizing(px, "chase", splits=4, fee=0.0, add_after=1)
    assert f["deposited"] == 1 and c["deposited"] > 1
    long = pd.Series(np.linspace(100, 130, 40), index=pd.bdate_range("2026-01-01", periods=40))
    m = core.sim_mix(long, long, 0.5, months=1, splits=4, fee=0.0)
    assert m["final"] > 1


def test_sim_plan_trend_variants():
    idx = pd.bdate_range("2018-01-01", periods=400)
    up = pd.Series(np.linspace(100, 200, 400), index=idx)
    on = core.trend_signal(up)
    s = core.synth_leveraged(up)
    g = core.sim_plan(s, up, "G", on)
    d = core.sim_plan(s, up, "D", on)
    assert g["max_accounts"] >= 2 and d["max_accounts"] == 1 and g["net"] > d["net"]


def test_trend_state_and_h_action():
    idx = pd.bdate_range("2025-01-01", periods=480)
    x = pd.Series(np.r_[np.linspace(5000, 12000, 360), np.linspace(12000, 8000, 120)], index=idx)
    stt = core.trend_state(x)
    assert stt["on"] is False and stt["gap200"] < 0
    a = core.h_action({**stt, "on": True}, {"reserve_cash_krw": 5_000_000, "hold_shares": 0}, 36.57, 1342.7)
    assert a["level"] == "stop" and a["buy"] > 0
    b = core.h_action(stt, {"reserve_cash_krw": 0, "hold_shares": 50}, 36.57, 1342.7)
    assert b["sell"] == 50
    p = core.h_progress({"reserve_cash_krw": 5_000_000}, 36.57, 1342.7, 6_000_000)
    assert p.iloc[-1]["지금(원)"] == 11_000_000


def test_principle_history_and_trend_log():
    amt = pd.DataFrame([{"Account": "A", "Date": "2026-06-01", "Ticker": "SOXL", "usd": 1, "krw": 280_000},
                        {"Account": "A", "Date": "2026-12-15", "Ticker": "SOXL", "usd": 1, "krw": 280_000}])
    a = core.apply_principles(amt)
    chk = core.check_buy_principle(a, 0, 0)
    assert len(chk["over_hard"]) == 1 and chk["over_hard"]["Date"].iloc[0] == "2026-12-15"
    close = pd.Series(np.linspace(30, 60, 60), index=pd.bdate_range("2026-12-01", periods=60))
    log = pd.DataFrame([{"day": "2026-12-01", "kind": "trend", "verdict": "on", "price": 30.0},
                        {"day": "2026-12-02", "kind": "trend", "verdict": "on", "price": 30.5}])
    g = core.grade_trend_log(log, close)
    assert g["paper_krw"] > g["cash_krw"] and g["holding"]
    rr = core.regime_returns(close, pd.Series(True, index=close.index))
    assert rr["avg_on"] > 0


def test_sim_plan_mix_variants_deposit_four():
    idx = pd.bdate_range("2018-01-01", periods=400)
    up = pd.Series(np.r_[np.linspace(100, 60, 200), np.linspace(60, 160, 200)], index=idx)
    on = core.trend_signal(up)
    s = core.synth_leveraged(up)
    for p in ("J", "K"):
        r = core.sim_plan(s, up, p, on)
        assert r["deposited"] == 4.0 and r["final"] > 0


def test_carry_buy_and_five_day_eval():
    j = pd.DataFrame([
        {"Date": "2026-12-14", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Sell", "Qty": 38, "Price": 40, "Format": "3row"},
        {"Date": "2026-12-16", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Buy", "Qty": 1, "Price": 186, "Format": "3row"},
    ])
    assert core.carry_buy(100, 1343, 170_000, j, "9801", "2026-12-17") is None          # 1주 13만 → 평소대로
    cb = core.carry_buy(186, 1343, 170_000, j, "9801", "2026-12-17", hard=200_000)      # 1주 25만
    assert cb["qty"] == 1 and "적립" in cb["text"]
    c9 = core.carry_buy(67, 1343, 170_000, j.iloc[:1], "9801", "2026-12-16", hard=200_000, always=True)   # 1주 9만, 2일째
    assert c9["qty"] == 2 and c9["krw"] <= 200_000
    amt = pd.DataFrame([{"Account": "A", "Date": "2026-12-15", "Ticker": "SOXL", "usd": 186, "qty": 1, "krw": 250_000},
                        {"Account": "A", "Date": "2026-12-17", "Ticker": "SOXL", "usd": 186, "qty": 1, "krw": 250_000}])
    a = core.apply_principles(amt)
    assert (a["판정"] == "5일 평균").all() and a["eval_krw"].iloc[-1] == 100_000
    assert core.check_buy_principle(a, 0, 0)["share_ok"] == 100.0


def test_carry_allows_two_shares_with_five_day_cap():
    j = pd.DataFrame([
        {"Date": "2026-12-14", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Sell", "Qty": 38, "Price": 40, "Format": "3row"},
        {"Date": "2026-12-15", "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Buy", "Qty": 1, "Price": 78.2, "Format": "3row"},
    ])
    c = core.carry_buy(78.2, 1343, 170_000, j, "9801", "2026-12-16", hard=200_000, always=True)   # 1주 ≈10.5만, 적립 ≈23.5만
    assert c["qty"] == 2 and c["five_day"]
    amt = pd.DataFrame([{"Account": "A", "Date": "2026-12-15", "Ticker": "SOXL", "usd": 78.2, "qty": 1, "krw": 105_000},
                        {"Account": "A", "Date": "2026-12-16", "Ticker": "SOXL", "usd": 156.4, "qty": 2, "krw": 210_000}])
    a = core.apply_principles(amt)
    assert a["판정"].iloc[-1] == "5일 평균" and core.check_buy_principle(a, 0, 0)["share_ok"] == 100.0


def test_two_sets_same_equals_double():
    idx = pd.bdate_range("2001-01-01", periods=600)
    rng = np.random.default_rng(5)
    u = pd.Series(np.cumprod(1 + rng.normal(0.0005, 0.02, 600)), idx)
    q = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 600)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02)
    on = core.trend_signal(u)
    r = core.sim_two_sets(s.iloc[:504], q.iloc[:504], on, s.iloc[:504], q.iloc[:504], on)
    one = core.sim_plan(s.iloc[:504], q.iloc[:504], "H", on)
    assert r["deposited"] == 2 * one["deposited"] and abs(r["net"] - 2 * one["net"]) < 1e-9


def test_stagger_and_reserve_split():
    idx = pd.bdate_range("2001-01-01", periods=600)
    rng = np.random.default_rng(7)
    u = pd.Series(np.cumprod(1 + rng.normal(0.0005, 0.02, 600)), idx)
    q = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 600)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02)
    on = core.trend_signal(u)
    k = core.stagger_start(s, at=30)
    assert k is not None and k >= 30
    r = core.sim_two_sets(s.iloc[:504], q.iloc[:504], on, s.iloc[:504], q.iloc[:504], on, start2_at=30, reserve_days2=20)
    assert r and r["start2_day"] >= 30 and r["deposited"] <= 8
    h1 = core.sim_plan(s, q, "H", on)
    h20 = core.sim_plan(s, q, "H", on, reserve_days=20)
    assert h1["deposited"] == h20["deposited"] and h1["net"] != h20["net"]


def test_multi_sets_matches_two_sets():
    idx = pd.bdate_range("2001-01-01", periods=600)
    rng = np.random.default_rng(9)
    u = pd.Series(np.cumprod(1 + rng.normal(0.0005, 0.02, 600)), idx)
    q = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 600)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02).iloc[:504]
    on = core.trend_signal(u)
    two = core.sim_two_sets(s, q.iloc[:504], on, s, q.iloc[:504], on, start2_at=30, reserve_days2=20)
    m = core.sim_multi_sets(q.iloc[:504], [{"lev": s, "on": on}, {"lev": s, "on": on, "stagger": True, "reserve_days": 20}])
    assert abs(two["net"] - m["net"]) < 1e-9 and m["starts"][1] == two["start2_day"]
    m3 = core.sim_multi_sets(q.iloc[:504], [{"lev": s, "on": on}, {"lev": s, "on": on, "stagger": True},
                                            {"lev": s, "on": on, "stagger": True}])
    assert m3["deposited"] == 12 and m3["starts"][2] > m3["starts"][1] > 0


def test_reserve_instrument():
    idx = pd.bdate_range("2001-01-01", periods=600)
    rng = np.random.default_rng(11)
    u = pd.Series(np.cumprod(1 + rng.normal(0.0005, 0.02, 600)), idx)
    g = pd.Series(np.cumprod(1 + rng.normal(0.0003, 0.01, 600)), idx)
    q = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 600)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02)
    on = core.trend_signal(u)
    same = core.sim_plan(s, q, "H", on)
    expl = core.sim_plan(s, q, "H", on, reserve=s)
    assert abs(same["net"] - expl["net"]) < 1e-12
    other = core.sim_plan(s, q, "H", core.trend_signal(g), reserve=core.synth_leveraged(g, 2, 0.0095, 0.02))
    assert other["deposited"] == same["deposited"] and other["net"] != same["net"]


def test_scout_rank():
    A = {"median_net": 2.0, "p5_worst_net": -3.0}
    mk = lambda b, c, **kw: {"underlying": "X", "low_corr": True, "liquid": True, "lev": 2, "trend_on_now": False,
                             "structs": {"a": {"summary": A}, "b": {"summary": b}, "c": {"summary": c}}, **kw}
    cands = {"SOXL": {"underlying": "^SOX", "structs": {"a": {"summary": A}}},
             "금": mk({"median_net": 2.4, "p5_worst_net": -2.4}, {"median_net": 2.2, "p5_worst_net": -1.8}),
             "국채": mk({"median_net": 1.7, "p5_worst_net": -2.7}, {"median_net": 1.5, "p5_worst_net": -2.0}),
             "비슷": mk({"median_net": 2.4, "p5_worst_net": -2.4}, {"median_net": 2.2, "p5_worst_net": -1.8}, low_corr=False, corr=0.85),
             "나쁨": mk({"median_net": 2.0, "p5_worst_net": -3.5}, {"median_net": 2.0, "p5_worst_net": -3.2})}
    r = core.scout_rank(cands)
    assert r["금"]["rank"] == 1 and r["금"]["struct"] == "c" and r["국채"]["rank"] == 2
    assert r["비슷"]["rank"] is None and "비슷" in r["비슷"]["note"]
    assert "손실 방어" in r["나쁨"]["note"] and r["SOXL"]["note"].startswith("기준")


def test_second_set_gap_and_recovery_column():
    g = core.second_set_gap(15_000_000, 40_000_000, 5_000_000)
    assert g["left"] == 20_000_000 and "2,000만 남음" in g["text"]
    assert core.second_set_gap(30_000_000, 40_000_000, 12_000_000)["left"] == 0
    rp = core.recovery_plan(90, 40, 1470, [70, 85, 102], set_krw=40_000_000, saved_krw=0)
    assert "두 번째 세트까지(원)" in rp and rp["두 번째 세트까지(원)"].is_monotonic_decreasing


def test_reserve_rotation_to_alt():
    idx = pd.bdate_range("2001-01-01", periods=800)
    rng = np.random.default_rng(13)
    u = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.02, 800)), idx)
    g = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 800)), idx)
    q = pd.Series(np.cumprod(1 + rng.normal(0.0004, 0.01, 800)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02)
    g2 = core.synth_leveraged(g, 2, 0.0095, 0.02)
    on, gon = core.trend_signal(u), core.trend_signal(g)
    base = core.sim_plan(s, q, "H", on, deposit_at_start=True)
    rot = core.sim_plan(s, q, "H", on, alt=g2, alt_on=gon, deposit_at_start=True)
    assert base["deposited"] == rot["deposited"] == 4 and rot["net"] != base["net"] and rot["switches"] >= base["switches"]
    # alt 없으면 예전과 같음
    assert core.sim_plan(s, q, "H", on)["net"] == core.sim_plan(s, q, "H", on, alt=None)["net"]


def test_grade_trend_log_kind():
    log = pd.DataFrame([{"day": "2026-11-02", "kind": "trend_gold", "verdict": "on", "price": 10.0},
                        {"day": "2026-11-03", "kind": "trend", "verdict": "off", "price": 30.0},
                        {"day": "2026-11-04", "kind": "trend_gold", "verdict": "off", "price": 11.0}])
    close = pd.Series([10.0, 10.5, 11.0, 11.2], index=pd.to_datetime(["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]))
    g = core.grade_trend_log(log, close, kind="trend_gold")
    assert len(g["rows"]) == 2 and len(g["trades"]) == 2 and g["paper_krw"] > 20_000_000


def test_h_action_set_and_progress_names():
    stt = {"on": True, "since": "2026-12-01", "need": ""}
    x = {**core.h_set_default(3, "UGL"), "reserve_cash_krw": 20_000_000}
    a = core.h_action_set(stt, x, 50.0, 1400, "UGL", "gold", 20)
    assert a["level"] == "stop" and a["buy"] == int(1_000_000 * 0.9975 // 70_000) and "금" in a["text"]
    off = core.h_action_set({**stt, "on": False}, {**x, "hold_shares": 100, "reserve_cash_krw": 0}, 50.0, 1400, "UGL", "gold", 20)
    assert off["sell"] == 100
    pr = core.h_progress({**x, "hold_shares": 10}, 40.0, 1400, inf_name="SOXL", res_name="UGL", res_price=50.0)
    assert "UGL" in pr["칸"].iloc[2] and pr["지금(원)"].iloc[2] == 20_000_000 + 10 * 50 * 1400


def test_signals_job_overdue_weekend():
    T = pd.Timestamp
    # 토 13:02 마지막 → 월 13:37: 일·월은 예정 없음 → 정상
    assert not core.signals_job_overdue(T("2026-11-28 13:02"), T("2026-11-30 13:37"))
    # 화 07:30 예정 + 지연 → 화 12:00엔 아직 여유
    assert not core.signals_job_overdue(T("2026-11-28 13:02"), T("2026-12-01 12:00"))
    # 화 16:00까지 기록 없으면 놓침
    assert core.signals_job_overdue(T("2026-11-28 13:02"), T("2026-12-01 16:00"))
    assert not core.signals_job_overdue(T("2026-12-01 13:10"), T("2026-12-01 16:00"))


def test_after_tax_krw():
    idx = pd.bdate_range("2024-01-02", "2026-12-31")
    n = len(idx)
    eq = np.linspace(1.0, 2.0, n)
    dep = np.ones(n)
    realized = np.zeros(n)
    realized[idx.searchsorted(pd.Timestamp("2024-06-03")):] = 0.5     # 2024년 실현 이익 0.5 (=500만)
    r = core.after_tax_krw(eq, dep, realized, idx, None, fx_cost=0.0)
    assert abs(r["tax"] - 0.22 * (0.5 - 0.25)) < 1e-12 and abs(r["net"] - (1.0 - r["tax"])) < 1e-9
    fx = pd.Series(np.linspace(1300, 1430, n), idx)                   # 환율 +10%
    r2 = core.after_tax_krw(eq, dep, np.zeros(n), idx, fx, fx_cost=0.0)
    assert abs(r2["net"] - (2.0 * 1.1 - 1.0)) < 1e-6 and r2["tax"] == 0
    # 실현 기록이 시뮬레이션에서 쌓이는지
    q = pd.Series(np.cumprod(1 + np.random.default_rng(3).normal(0.0004, 0.01, n)), idx)
    u = pd.Series(np.cumprod(1 + np.random.default_rng(4).normal(0.0006, 0.02, n)), idx)
    s = core.synth_leveraged(u, 3, 0.0095, 0.02)
    k = core.sim_plan(s, q, "H", core.trend_signal(u), keep=True)
    assert k["realized"][-1] != 0


def test_paper_set_rules():
    idx = pd.bdate_range("2026-06-01", "2027-06-30")
    rng = np.random.default_rng(21)
    soxl = pd.Series(40 * np.cumprod(1 + rng.normal(0.002, 0.04, len(idx))), idx)
    qqq = pd.Series(500 * np.cumprod(1 + rng.normal(0.0005, 0.01, len(idx))), idx)
    sox = pd.Series(9000 * np.cumprod(1 + rng.normal(0.0007, 0.013, len(idx))), idx)
    p = core.paper_set(soxl, qqq, sox, 1400.0, start="2026-12-01")
    r, a = p["rows"], p["actions"]
    assert r.index[0] >= pd.Timestamp("2026-12-01") and abs(r["합계(원)"].iloc[0] - 40_000_000) < 300_000
    # 무한매수 하루 매수액: 최대 20만 이하 (2주 허용 날 제외는 5일 평균 판정이라 여기선 1주 값 + 20만 이하)
    px_krw = soxl.reindex(pd.to_datetime(a["day"])).values * 1400 * 1.002
    krw = a["inf_buy"].values * px_krw
    assert (krw <= 200_000 + px_krw + 1).all()
    # QQQ는 달마다 1번(+이익) · 대기금은 추세 따라
    assert (a["qqq_buy_krw"] > 0).sum() >= 6
    assert (a["res_sell"] > 0).sum() <= (a["res_buy"] > 0).sum()   # 분할이라 매수 날이 매도 날보다 많음
    j = pd.DataFrame([{"Date": a["day"].iloc[0], "Time": "08:00:00", "Account": "9801", "Ticker": "SOXL", "Action": "Buy",
                       "Qty": int(a["inf_buy"].iloc[0]), "Price": 40, "Format": "3row"}])
    c = core.compare_paper_actual(p, j, ["9801"])
    assert c["rows"]["같음"].iloc[0] and c["days"] == len(a)


FP_V2027_2 = "cac45c2ecf31f278"


def test_ruleset_fixed():
    assert core.RULESETS[0]["version"] == "v2027.1" and core.ruleset_fingerprint(core.RULESETS[0]) == "f9774274fb5059f3"
    R = core.RULESET_CURRENT
    assert R["version"] == "v2027.2" and R["params"]["reserve_days"] == 20
    assert core.ruleset_fingerprint() == FP_V2027_2              # 판정 장부에 고정한 지문 — 규칙을 바꾸면 새 버전으로
    payload = {k: R[k] for k in ("rules", "change_when", "not_reasons", "params")}
    assert core.ruleset_matches(payload) and not core.ruleset_matches({**payload, "rules": R["rules"][:-1]})


def test_h_reserve_positions():
    idx = pd.bdate_range("2020-01-01", periods=700)
    sox = pd.Series(np.r_[np.linspace(100, 200, 450), np.linspace(200, 120, 250)], idx)
    wk = pd.date_range("2020-01-03", periods=140, freq="W-FRI")
    a = core.h_reserve_positions(wk, sox, 1)
    b = core.h_reserve_positions(wk, sox, 20)
    assert a.max() == 1.0 and a.dropna().iloc[-1] == 0.0
    first_on = a[a > 0].index[0]
    assert b[first_on] < 1.0 and b.max() == 1.0          # 분할은 천천히 채워짐
    assert core.player_label("h_reserve20").startswith("H안 대기금 (20일 분할")


def test_paper_reserve_split_20():
    idx = pd.bdate_range("2026-06-01", "2027-06-30")
    soxl = pd.Series(np.linspace(40, 80, len(idx)), idx)
    qqq = pd.Series(np.linspace(500, 560, len(idx)), idx)
    sox = pd.Series(np.linspace(8000, 12000, len(idx)), idx)       # 계속 오름 → 추세 켜짐
    p = core.paper_set(soxl, qqq, sox, 1400.0, start="2026-12-01")
    buys = p["actions"]["res_buy"]
    assert (buys > 0).sum() >= 15 and buys.max() < 300           # 한 번에가 아니라 여러 날에 나눠
    assert p["rows"]["대기금 보유(주)"].iloc[80] > p["rows"]["대기금 보유(주)"].iloc[70] > 0


def test_recovery_goal():
    sells = pd.DataFrame([
        {"Date": "2026-08-04", "Account": "9801", "Ticker": "SOXL", "Qty": 10, "손익": 500_000},
        {"Date": "2026-12-14", "Account": "9801", "Ticker": "SOXL", "Qty": 38, "손익": -6_300_000},
        {"Date": "2026-12-15", "Account": "1682", "Ticker": "SOXL", "Qty": 38, "손익": -6_200_000},
        {"Date": "2027-02-10", "Account": "9801", "Ticker": "SOXL", "Qty": 20, "손익": 1_000_000},
        {"Date": "2027-03-10", "Account": "9801", "Ticker": "SOXL", "Qty": 20, "손익": 1_500_000},
    ])
    hv = core.harvest_realized_loss(sells, "2026-12-11", "2026-12-28")
    assert hv["loss_krw"] == -12_500_000 and hv["accounts"] == ["1682", "9801"] and hv["last"] == "2026-12-15"
    pr = core.recovery_goal_progress(sells, {"amount_krw": 12_500_000, "date": hv["last"]})
    assert pr["got"] == 2_500_000 and pr["left"] == 10_000_000 and abs(pr["pct"] - 0.2) < 1e-9 and not pr["done"]


def test_backtest_daily_lag():
    idx = pd.bdate_range("2022-01-03", periods=400)
    rng = np.random.default_rng(31)
    r = rng.normal(0, 0.03, 400)
    close = pd.Series(100 * np.cumprod(1 + r), idx)
    # 미래를 아는 선수: 내일 오르면 오늘 100% → 하루 늦으면 성적이 크게 나빠짐
    cheat = pd.Series((np.r_[r[1:], 0] > 0).astype(float), idx)
    slow = (close > close.rolling(50).mean()).astype(float).where(close.rolling(50).mean().notna())
    P = pd.DataFrame({"cheat": cheat, "slow": slow})
    a = core.backtest_daily(P, close).set_index("전략")
    b = core.backtest_daily(P, close, lag=1).set_index("전략")
    assert a.loc["cheat", "연평균(%)"] - b.loc["cheat", "연평균(%)"] > 100
    assert abs(a.loc["slow", "연평균(%)"] - b.loc["slow", "연평균(%)"]) < abs(a.loc["cheat", "연평균(%)"] - b.loc["cheat", "연평균(%)"])


def test_daily_league_late_and_candidate():
    days = [f"2026-12-0{i}" for i in range(1, 5)]
    rows = []
    for d, ret in zip(days, [10.0, -5.0, 4.0, 2.0]):
        rows.append({"player": "hold", "ticker": "SOXL", "day": d, "position": 1.0, "ret_1d": ret})
        rows.append({"player": "x", "ticker": "SOXL", "day": d, "position": 1.0 if d == "2026-12-01" else 0.0, "ret_1d": ret})
    t = core.daily_league_table(pd.DataFrame(rows), ["SOXL"]).set_index("id")
    assert abs(t.loc["x", "누적(%)"] - 10.0) < 1e-9                 # 그날 종가 체결이면 +10% 하루를 먹음
    assert abs(t.loc["x", "하루 늦게 누적(%)"] - (-5.0)) < 1e-9      # 하루 늦으면 다음 날 −5%를 맞음
    r = t.reset_index().set_index("id").loc["x"].copy(); r["id"] = "x"
    assert core.live_candidate_status(r, 1.2, 0.8).startswith("⏳ 실전 기록 4/63일 · 과거 ✅")
    assert core.live_candidate_status(r, 0.5, 0.8).startswith("❌")
    r["채점 일수"] = 70; r["하루 늦게 보유 대비(%p)"] = 3.0
    assert core.live_candidate_status(r, 1.2, 0.8) == "✅ 실전 후보"


def test_recovery_split_and_band():
    rp = core.recovery_plan(175, 40, 1330, [70, 85, 98, 110], weights=[1 / 3, 1 / 3, 1 / 6, 1 / 6])
    assert rp["팔 주식"].sum() == 175 and rp["단계"].iloc[3] == "3단계 (벽 위)" and rp["팔 주식"].iloc[2] in (29, 30)
    assert core.recovery_plan(175, 40, 1330)["팔 주식"].tolist() == [59, 58, 58]
    idx = pd.bdate_range("2026-06-01", periods=126)
    close = pd.Series(np.r_[np.full(60, 104.0), np.linspace(104, 40, 66)], idx)
    vol = pd.Series(np.r_[np.full(60, 5e6), np.full(66, 1e6)], idx)
    b = core.supply_band(close, vol, 42.0)
    assert b["low"] <= 104 <= b["high"]
    t, w = core.recovery_tranches_of({"recovery_tranches": [70, 85, 98, 110], "recovery_weights": [1 / 3, 1 / 3, 1 / 6, 1 / 6]})
    assert len(t) == 4 and len(w) == 4


def test_funding_split_rules():
    h = core.H_DEFAULT
    assert core.funding_split(1_000_000, 0, 0, h, "infinite") == {"QQQ": 500_000, "대기금": 500_000, "2세트 모으는 돈": 0}
    assert core.funding_split(1_000_000, 0, 0, h, "outside") == {"QQQ": 0, "대기금": 1_000_000, "2세트 모으는 돈": 0}
    assert core.funding_split(1_000_000, 0, 0, h, "reserve_gain") == {"QQQ": 1_000_000, "대기금": 0, "2세트 모으는 돈": 0}
    # QQQ 거의 참 → 넘친 몫은 대기금
    assert core.funding_split(1_000_000, 9_800_000, 0, h, "infinite") == {"QQQ": 200_000, "대기금": 800_000, "2세트 모으는 돈": 0}
    # 대기금 거의 참 → 넘친 몫은 QQQ
    assert core.funding_split(1_000_000, 0, 19_900_000, h, "outside") == {"QQQ": 900_000, "대기금": 100_000, "2세트 모으는 돈": 0}
    # 둘 다 참 → 2세트
    assert core.funding_split(1_000_000, 10_000_000, 20_000_000, h, "infinite") == {"QQQ": 0, "대기금": 0, "2세트 모으는 돈": 1_000_000}


def test_tax_cover_alert():
    assert core.tax_cover_alert(3_000_000, 5_000_000) is None
    assert core.tax_cover_alert(0, 0) is None
    assert core.tax_cover_alert(6_000_000, 4_504_000) == {"tax": 6_000_000, "cash": 4_504_000, "gap": 1_496_000}


def test_long_slot_recommend():
    chk = {"corr": {"1y": 0.37, "hist_p95_1y": 0.30}, "warn": ["주의: ..."]}
    r = core.long_slot_recommend(chk, {"QQQ": 0, "QLD": 0, "GLD": 0})
    assert r["regime"] == "기본" and r["new_slot"] == {"QQQ": 0.5, "QLD": 0.25, "GLD": 0.25}
    # 이미 QQQ가 1,000만 있으면 새 칸은 QLD·금 쪽으로
    r2 = core.long_slot_recommend(chk, {"QQQ": 10_000_000, "QLD": 0, "GLD": 0})
    assert r2["new_slot"] == {"QLD": 0.5, "GLD": 0.5} and r2["after"] == {"QQQ": 0.5, "QLD": 0.25, "GLD": 0.25}
    assert core.long_slot_recommend({"corr": {"1y": 0.6}, "warn": ["나스닥·금 상관 0.6"]})["regime"] == "방어"
    assert core.long_slot_recommend({"corr": {"1y": 0.05, "hist_p95_1y": 0.3}, "warn": []})["regime"] == "공격"


def test_two_year_peak_states():
    idx = pd.bdate_range("2026-01-01", periods=200)
    up = pd.Series(np.linspace(3.5, 4.8, 200), idx)
    assert core.two_year_peak(up)["state"].startswith("고점 근처")
    v = np.r_[np.linspace(3.5, 4.8, 140), np.linspace(4.8, 4.4, 60)]
    t = core.two_year_peak(pd.Series(v, idx))
    assert t["state"] == "고점 꺾임 확인" and t["days_since_peak"] == 60
    v2 = np.r_[np.linspace(3.5, 4.8, 185), np.linspace(4.78, 4.66, 15)]
    assert core.two_year_peak(pd.Series(v2, idx))["state"].startswith("꺾이는 중")


def test_trim_old_shares():
    r = core.trim_old_shares(1_000_000, 35.0, 164.2326, 1320)
    assert r["shares"] == 5 and r["loss"] <= 1_000_000          # 주당 약 17.06만 → 5주
    assert core.trim_old_shares(1_000_000, 200, 164.23, 1320)["shares"] == 0   # 손실 아님
    assert core.trim_old_shares(10_000_000, 35.0, 164.2326, 1320, held=10)["shares"] == 10


def test_ptp_sell_tax_lowers_result():
    idx = pd.bdate_range("2020-01-01", periods=600)
    rng = np.random.default_rng(3)
    lev = pd.Series(100 * np.cumprod(1 + rng.normal(0.001, 0.04, len(idx))), idx)
    base = pd.Series(100 * np.cumprod(1 + rng.normal(0.0004, 0.01, len(idx))), idx)
    on = pd.Series(np.tile([True] * 30 + [False] * 30, 10), idx)
    a = core.sim_plan(lev, base, "H", on)
    b = core.sim_plan(lev, base, "H", on, inf_sell_tax=0.10, res_sell_tax=0.10)
    assert b["final"] < a["final"]
    assert "UGL" in core.PTP_TICKERS and "SOXL" not in core.PTP_TICKERS


def test_attack_slot_action():
    f = core.attack_slot_action
    assert "모은 현금 전부" in f("매수", "매도", 100.0, 0.0)
    assert "바로" in f("매수", "매수", 0.0, 5.0)
    assert "전부 팔고" in f("매도", "매수", 0.0, 5.0)
    assert "모으기" in f("매도", "매도", 50.0, 0.0)
    assert core.FUNDING_RULES["version"] == "자금 v1.2" and len(core.FUNDING_RULES["rules"]) == 12
