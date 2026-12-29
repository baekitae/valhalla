"""Valhalla 핵심 계산 모듈.

Streamlit에 의존하지 않는 순수 계산 로직만 모아 두었습니다.
(평단/손익 계산, 키움 CSV 파싱, 지표, AI 전략 엔진, 시뮬레이션, 유전 알고리즘, 검증)
→ pytest로 단위 테스트할 수 있습니다.
"""
from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np
import pandas as pd

# 앱(valhalla.py)이 이 값과 다르면 모듈을 다시 불러옵니다. 계산 모듈을 바꿀 때마다 올려 주세요.
CORE_VERSION = "2026.12.20-1"

# ==========================================================================
# 1. 테이블 스키마 & 정규화
# ==========================================================================
JOURNAL_COLUMNS = ["Date", "Time", "Account", "Ticker", "Action", "Qty", "Price", "Format"]
LEDGER_COLUMNS = ["Date", "Agent", "Ticker", "Action", "Qty", "Price", "Capital", "Profit"]
TABLE_COLUMNS = {"trade_journal": JOURNAL_COLUMNS, "ai_ledger": LEDGER_COLUMNS}
NUMERIC_COLUMNS = ("Qty", "Price", "Capital", "Profit")
TRADE_KEY = ["Date", "Time", "Account", "Ticker", "Action", "Qty", "Price"]
COLUMN_DEFAULTS = {"Time": "00:00:00", "Account": "Default", "Format": "unknown",
                   "Capital": 0.0, "Profit": 0.0}

_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?")
_DATE_RE = re.compile(r"(\d{4})\D?(\d{1,2})\D?(\d{1,2})")


def normalize_time(value) -> str:
    """'9:5', '09:05:00', '090500' → 'HH:MM:SS'. 해석 불가 시 '00:00:00'."""
    text = "" if value is None else str(value).strip()
    match = _TIME_RE.match(text)
    if match:
        h, m, s = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    elif re.fullmatch(r"\d{6}", text):
        h, m, s = int(text[:2]), int(text[2:4]), int(text[4:])
    elif re.fullmatch(r"\d{4}", text):
        h, m, s = int(text[:2]), int(text[2:]), 0
    else:
        return "00:00:00"
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60):
        return "00:00:00"
    return f"{h:02d}:{m:02d}:{s:02d}"


def normalize_date(value) -> str | None:
    """'2026/05/14', '2026.5.14', '20260514', Timestamp → 'YYYY-MM-DD'. 실패 시 None."""
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).strftime("%Y-%m-%d")
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    match = _DATE_RE.search(str(value).strip())
    if not match:
        return None
    y, m, d = (int(g) for g in match.groups())
    try:
        return pd.Timestamp(year=y, month=m, day=d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _text(series: pd.Series) -> pd.Series:
    out = series.astype("object").where(series.notna(), "").astype(str).str.strip()
    return out.replace({"nan": "", "None": "", "NaT": ""})


def empty_table(table: str) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="float64" if c in NUMERIC_COLUMNS else "object")
                         for c in TABLE_COLUMNS[table]})


def coerce_table(table: str, frame: pd.DataFrame | None) -> pd.DataFrame:
    """DB에서 읽은 데이터를 표준 스키마/타입으로 맞춥니다 (검증 없이 관대하게)."""
    if table not in TABLE_COLUMNS:
        raise ValueError(f"지원하지 않는 테이블입니다: {table}")
    if frame is None or frame.empty:
        return empty_table(table)
    df = frame.copy()
    for col in TABLE_COLUMNS[table]:
        if col not in df.columns:
            df[col] = COLUMN_DEFAULTS.get(col, "")
    df = df[TABLE_COLUMNS[table]].copy()
    for col in TABLE_COLUMNS[table]:
        if col in NUMERIC_COLUMNS:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = _text(df[col])
    if "Ticker" in df:
        df["Ticker"] = df["Ticker"].str.upper()
    if "Time" in df:
        df["Time"] = df["Time"].map(normalize_time)
    if "Date" in df:
        df["Date"] = df["Date"].map(lambda v: normalize_date(v) or "")
    return df.reset_index(drop=True)


def validate_table(table: str, frame: pd.DataFrame) -> pd.DataFrame:
    """저장 직전 엄격 검증. 문제가 있으면 행 번호와 함께 ValueError."""
    if table not in TABLE_COLUMNS:
        raise ValueError(f"지원하지 않는 테이블입니다: {table}")
    required = {"Date", "Ticker", "Action", "Qty", "Price"} | ({"Agent"} if table == "ai_ledger" else set())
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"필수 열이 없습니다: {', '.join(sorted(missing))}")
    df = coerce_table(table, frame.dropna(how="all"))
    problems: list[str] = []

    def _report(mask: pd.Series, message: str) -> None:
        rows = (np.flatnonzero(mask.to_numpy()) + 1).tolist()
        if rows:
            shown = ", ".join(map(str, rows[:10])) + (" …" if len(rows) > 10 else "")
            problems.append(f"{message} (행 {shown})")

    _report(df["Date"] == "", "날짜 형식이 올바르지 않습니다")
    _report(df["Ticker"] == "", "티커가 비어 있습니다")
    _report(~df["Action"].isin(["Buy", "Sell"]), "구분은 Buy 또는 Sell이어야 합니다")
    for col in ("Qty", "Price"):
        _report(df[col].isna() | (df[col] <= 0), f"{col}은 0보다 큰 숫자여야 합니다")
    if table == "trade_journal":
        df["Account"] = df["Account"].replace("", "Default")
        df["Format"] = df["Format"].replace("", "manual")
    else:
        _report(df["Agent"] == "", "Agent 이름이 비어 있습니다")
        df["Capital"] = df["Capital"].fillna(0.0)
        df["Profit"] = df["Profit"].fillna(0.0)
    if problems:
        raise ValueError(" / ".join(problems))
    return df


def sort_trades(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return df.sort_values(["Date", "Time"], kind="stable").reset_index(drop=True)


# ==========================================================================
# 2. 포지션 & 손익 (부분 매도 지원, 이동평균 원가법)
# ==========================================================================
@dataclass
class Position:
    qty: float = 0.0
    cost: float = 0.0
    buy_count: int = 0            # 현재 사이클에서 매수한 '날짜 수' (같은 날 분할 체결은 1회차)
    realized: float = 0.0         # 실현 손익 누계
    cycle_start: str | None = None
    closed_cycles: int = 0
    unmatched_sell_qty: float = 0.0  # 보유량보다 많이 판 수량 (데이터 누락 신호)

    @property
    def avg(self) -> float:
        return self.cost / self.qty if self.qty > 1e-12 else 0.0

    def unrealized(self, price: float) -> float:
        return (price - self.avg) * self.qty if self.qty > 0 else 0.0


def compute_position(trades: pd.DataFrame) -> Position:
    pos = Position()
    last_buy_date = None
    if trades is None or trades.empty:
        return pos
    for row in sort_trades(trades).itertuples(index=False):
        qty, price, date = float(row.Qty), float(row.Price), row.Date
        if not (qty > 0 and price > 0):
            continue
        if row.Action == "Buy":
            pos.qty += qty
            pos.cost += qty * price
            if pos.cycle_start is None:
                pos.cycle_start = date
            if date != last_buy_date:
                pos.buy_count += 1
                last_buy_date = date
        elif row.Action == "Sell":
            if pos.qty <= 1e-12:
                pos.unmatched_sell_qty += qty
                continue
            sell_qty = min(qty, pos.qty)
            pos.unmatched_sell_qty += qty - sell_qty
            avg = pos.avg
            pos.realized += (price - avg) * sell_qty
            pos.cost -= avg * sell_qty          # 평단은 유지, 원가만 비례 차감
            pos.qty -= sell_qty
            if pos.qty <= 1e-9:                 # 전량 매도 → 사이클 종료
                pos.qty, pos.cost, pos.buy_count = 0.0, 0.0, 0
                pos.cycle_start, last_buy_date = None, None
                pos.closed_cycles += 1
    return pos


def positions_by_account(journal: pd.DataFrame) -> pd.DataFrame:
    """계좌·종목별 포지션 (계좌마다 평단이 다르므로 분리 계산)."""
    rows = []
    if journal is None or journal.empty:
        return pd.DataFrame(columns=["Account", "Ticker", "Qty", "Avg", "Cost", "Realized"])
    for (account, ticker), group in journal.groupby(["Account", "Ticker"], sort=True):
        pos = compute_position(group)
        rows.append({"Account": account, "Ticker": ticker, "Qty": pos.qty, "Avg": pos.avg,
                     "Cost": pos.cost, "Realized": pos.realized})
    return pd.DataFrame(rows)


# ==========================================================================
# 3. 키움증권 CSV 파서
# ==========================================================================
ENCODINGS = ("utf-8-sig", "cp949", "euc-kr")   # UTF-8을 먼저 시도해야 한글이 깨지지 않습니다.
_SKIP_SIDE_WORDS = ("정정", "취소", "거부", "확인")


def extract_account_tag(filename: str) -> str:
    """파일명에서 계좌번호 후보 추출. 날짜처럼 보이는 숫자(20260514, 260514)는 제외."""
    stem = re.sub(r"\.[^.]+$", "", filename or "")
    candidates = []
    for token in re.findall(r"\d+", stem):
        is_date8 = len(token) == 8 and normalize_date(token) is not None and token[:2] in ("19", "20")
        is_date6 = len(token) == 6 and normalize_date("20" + token) is not None
        if len(token) >= 4 and not is_date8 and not is_date6:
            candidates.append(token)
    return max(candidates, key=len) if candidates else "Default"


def _num(value) -> float:
    text = str(value).replace(",", "").replace("$", "").replace("'", "").strip()
    return float(text)


def _side(text) -> str | None:
    text = str(text)
    if any(word in text for word in _SKIP_SIDE_WORDS):
        return None
    if "매수" in text:
        return "Buy"
    if "매도" in text:
        return "Sell"
    return None


def parse_kiwoom_csv(file_bytes: bytes, filename: str, account_override: str | None = None):
    """키움 해외주식 거래/주문 내역 CSV → (거래 DataFrame, 통계 dict)."""
    stats = {"format": None, "parsed": 0, "skipped": 0, "encoding": None}
    raw = None
    for enc in ENCODINGS:
        try:
            raw = pd.read_csv(io.BytesIO(file_bytes), encoding=enc, header=None, names=range(80),
                              engine="python", dtype=str, keep_default_na=False)
            stats["encoding"] = enc
            break
        except (UnicodeDecodeError, pd.errors.ParserError, ValueError):
            continue
    if raw is None or raw.empty:
        return empty_table("trade_journal"), stats

    account = (account_override or "").strip() or extract_account_tag(filename)
    format_type, start = None, 0
    for idx, first in enumerate(raw[0].astype(str).str.strip()):
        if first == "주문일자":
            format_type, start = "2row", idx + 2
            break
        if first == "거래일자":
            format_type, start = "3row", idx + 3
            break
    stats["format"] = format_type
    if format_type is None:
        return empty_table("trade_journal"), stats

    rows = raw.iloc[start:].reset_index(drop=True)
    trades = []
    # 2row: 머리글 이름으로 열 위치를 찾음 (키움이 열 순서를 바꿔도 읽히게). 못 찾으면 예전 위치.
    col = {"ticker": 2, "qty": 6, "side": 3, "price": 6}
    if format_type == "2row":
        h1 = [str(x).strip() for x in raw.iloc[start - 2]]
        h2 = [str(x).strip() for x in raw.iloc[start - 1]]
        for key, names, row in (("ticker", ("종목번호", "종목코드"), h1), ("qty", ("체결수량",), h1),
                                ("side", ("매도수", "매매구분"), h2), ("price", ("체결단가",), h2)):
            for n in names:
                if n in row:
                    col[key] = row.index(n)
                    break

    def _blank(value) -> bool:
        return str(value).strip() in ("", "nan")

    step = 2 if format_type == "2row" else 3
    for i in range(0, len(rows) - (step - 1), step):
        r1, r2 = rows.iloc[i], rows.iloc[i + 1]
        if _blank(r1[0]):
            continue
        try:
            if format_type == "2row":
                date, time_raw, ticker, side = r1[0], r2[0], r1[col["ticker"]], _side(r2[col["side"]])
                qty, price = _num(r1[col["qty"]]), _num(r2[col["price"]])
            else:
                if str(r1[1]).strip() != "매매":
                    stats["skipped"] += 1
                    continue
                date, time_raw, ticker, side = r1[0], r2[10], r2[0], _side(r2[1])
                qty, price = _num(r1[3]), _num(r2[2])
        except (ValueError, KeyError, IndexError):
            stats["skipped"] += 1
            continue
        date = normalize_date(date)
        ticker = str(ticker).replace("'", "").strip().upper()
        if side is None or date is None or not ticker or qty <= 0 or price <= 0:
            stats["skipped"] += 1
            continue
        trades.append({"Date": date, "Time": normalize_time(time_raw), "Account": account,
                       "Ticker": ticker, "Action": side, "Qty": qty, "Price": price,
                       "Format": format_type})
    stats["parsed"] = len(trades)
    return coerce_table("trade_journal", pd.DataFrame(trades)), stats


def _with_occurrence(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["_qk"] = out["Qty"].round(6)
    out["_pk"] = out["Price"].round(6)
    key = ["Date", "Time", "Account", "Ticker", "Action", "_qk", "_pk"]
    out["_n"] = out.groupby(key, sort=False).cumcount()
    return out


def merge_journal(existing: pd.DataFrame, incoming: pd.DataFrame) -> pd.DataFrame:
    """기존 일지 + 새 업로드 병합.

    * 같은 파일을 다시 올려도 중복되지 않고,
    * 같은 초·같은 가격의 '진짜' 분할 체결 여러 건은 보존합니다.
      (키별 건수 = max(기존 건수, 새 건수) 인 멀티셋 합집합)
    * 같은 날/계좌/종목/구분에 체결내역(2row)이 있으면 거래내역(3row) 요약은 버립니다.
    """
    old = coerce_table("trade_journal", existing)
    new = coerce_table("trade_journal", incoming)
    combined = pd.concat([old.assign(_src=0), new.assign(_src=1)], ignore_index=True)
    if combined.empty:
        return empty_table("trade_journal")
    group = combined["Date"] + "|" + combined["Account"] + "|" + combined["Ticker"] + "|" + combined["Action"]
    has_2row = set(group[combined["Format"] == "2row"])
    combined = combined[~(group.isin(has_2row) & (combined["Format"] == "3row"))]

    old_part = _with_occurrence(combined[combined["_src"] == 0])
    new_part = _with_occurrence(combined[combined["_src"] == 1])
    key = ["Date", "Time", "Account", "Ticker", "Action", "_qk", "_pk", "_n"]
    merged = pd.concat([old_part, new_part], ignore_index=True).drop_duplicates(subset=key, keep="first")
    return sort_trades(merged[JOURNAL_COLUMNS])


# ==========================================================================
# 4. 기술적 지표
# ==========================================================================
FEATURE_NAMES = ["MA20 이격도(%)", "RSI(14)", "거래량 배수", "변동성(20일, %)"]
FEATURE_WARMUP = 21
NEUTRAL_FEATURES = np.array([0.0, 50.0, 1.0, 2.0])


def wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """HTS와 같은 Wilder 방식 RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rsi = 100 - 100 / (1 + gain / loss)
    rsi = rsi.where(loss != 0, 100.0)
    rsi = rsi.where(~((gain == 0) & (loss == 0)), 50.0)
    return rsi.where(gain.notna())


def compute_features(close, volume) -> np.ndarray:
    """(T, 4) 배열: [MA20 이격도, RSI, 거래량 배수, 변동성]. 초기 구간은 NaN."""
    c = pd.Series(np.asarray(close, dtype=float))
    v = pd.Series(np.asarray(volume, dtype=float))
    ma20 = c.rolling(20).mean()
    feats = pd.DataFrame({
        "ma": (c / ma20 - 1) * 100,
        "rsi": wilder_rsi(c),
        "volr": v / v.rolling(20).mean().replace(0, np.nan),
        "vola": c.pct_change().rolling(20).std() * 100,
    })
    return feats.replace([np.inf, -np.inf], np.nan).to_numpy()


def sanitize_features(x) -> np.ndarray:
    arr = np.asarray(x, dtype=float).reshape(-1)[:4]
    return np.where(np.isfinite(arr), arr, NEUTRAL_FEATURES)


# ==========================================================================
# 5. AI 전략 엔진 (Titan Rest V3 유전자 8개)
# ==========================================================================
GENE_NAMES = ["기본 목표수익", "이격도 가중", "RSI 가중", "변동성 가중",
              "리스크 회피", "매수 할인율", "공포 매수배수", "분할 횟수"]
GENE_BOUNDS = np.array([[5, 20], [-5, 5], [-5, 5], [-5, 5], [0, 10], [0, 5], [-2, 5], [20, 40]], dtype=float)
DEFAULT_GENES = [10.0, 2.0, -3.0, 1.5, 5.0, 1.0, 1.0, 40.0]
MAX_BUY_MULTIPLIER = 3.0
MAX_DISCOUNT_PCT = 15.0


def pad_genes(genes) -> list[float]:
    values = [float(v) for v in list(genes)[:8]]
    values += DEFAULT_GENES[len(values):]
    return values


def action_params(genes, x) -> dict[str, np.ndarray]:
    """유전자(N,8)와 지표(4,)로 매도 목표/매수 계획 계산. 모든 값은 (N,) 배열."""
    g = np.atleast_2d(np.asarray(genes, dtype=float))
    ma, rsi, _volr, vola = sanitize_features(x)
    ma_n = np.clip(ma / 10.0, -1.0, 1.0)
    rsi_n = (rsi - 50.0) / 50.0
    vol_n = np.clip(vola / 5.0, 0.0, 2.0)
    w = g.T
    target_r = np.clip(w[0] + w[1] * ma_n + w[2] * rsi_n + w[3] * vol_n - 0.5 * w[4], 3.0, 30.0)
    fear = -rsi_n - ma_n
    return {
        "target_r": target_r,
        "buy_mult": np.clip(1.0 + fear * w[6], 0.0, MAX_BUY_MULTIPLIER),
        "discount": np.clip(w[5] * (1.0 + vol_n), 0.0, MAX_DISCOUNT_PCT),
        "split": np.round(np.clip(w[7], 20.0, 40.0)),
    }


def agent_params(genes, x) -> dict[str, float]:
    p = action_params(pad_genes(genes), x)
    return {k: float(v[0]) for k, v in p.items()}


# ==========================================================================
# 6. 벡터화 백테스트 (훈련·리그·검증 모두 같은 규칙)
#   * t일의 주문은 t-1일까지의 정보(지표, 종가)로만 결정 → 미래 정보 사용 없음
#   * 매도: 지정가(평단×(1+r)). 시가가 더 높게 갭상승하면 시가 체결
#   * 매수: 지정가(전일 종가×(1-할인)). 시가가 더 낮으면 시가 체결
#   * 분할 횟수·잔여 예수금 가드레일, 매매 수수료 반영
# ==========================================================================
@dataclass
class SimResult:
    final_equity: np.ndarray
    return_pct: np.ndarray
    realized: np.ndarray
    mdd_pct: np.ndarray
    n_trades: np.ndarray
    qty: np.ndarray
    cost: np.ndarray
    cash: np.ndarray
    equity_curve: np.ndarray | None = None
    trades: pd.DataFrame | None = None


def simulate(genes, open_, high, low, close, feats, start: int, capital: float = 10_000.0,
             fee_rate: float = 0.001, record: bool = False, dates: Iterable[str] | None = None,
             agent_names: list[str] | None = None, ticker: str = "", keep_curve: bool = False) -> SimResult:
    G = np.atleast_2d(np.asarray(genes, dtype=float))
    n = G.shape[0]
    o, h, l, c = (np.asarray(a, dtype=float) for a in (open_, high, low, close))
    T = len(c)
    start = max(int(start), 1)
    cash = np.full(n, float(capital))
    qty, cost, buys = np.zeros(n), np.zeros(n), np.zeros(n)
    realized, peak, mdd, n_trades = np.zeros(n), np.full(n, float(capital)), np.zeros(n), np.zeros(n)
    dates = list(dates) if dates is not None else None
    names = agent_names or [f"Agent_{i}" for i in range(n)]
    log: list[dict] = []
    curve = np.full((max(T - start, 0), n), np.nan) if keep_curve else None

    for t in range(start, T):
        p = action_params(G, feats[t - 1])
        holding = qty > 1e-12
        avg = np.where(holding, cost / np.maximum(qty, 1e-12), 0.0)
        target = avg * (1.0 + p["target_r"] / 100.0)
        sell = holding & (h[t] >= target)
        if sell.any():
            fill = np.maximum(target, o[t])
            proceeds = qty * fill * (1.0 - fee_rate)
            pnl = proceeds - cost
            if record:
                for i in np.flatnonzero(sell):
                    log.append({"Date": dates[t], "Agent": names[i], "Ticker": ticker, "Action": "Sell",
                                "Qty": round(qty[i], 6), "Price": round(fill[i], 4),
                                "Capital": capital, "Profit": round(pnl[i], 2)})
            realized += np.where(sell, pnl, 0.0)
            cash += np.where(sell, proceeds, 0.0)
            qty, cost, buys = (np.where(sell, 0.0, arr) for arr in (qty, cost, buys))
            n_trades += sell

        limit = c[t - 1] * (1.0 - p["discount"] / 100.0)
        amount = np.minimum(capital / p["split"] * p["buy_mult"], cash)
        buy = (~sell) & (buys < p["split"]) & (amount >= 1.0) & (l[t] <= limit)
        if buy.any():
            fill = np.minimum(limit, o[t])
            add = amount * (1.0 - fee_rate) / fill
            if record:
                for i in np.flatnonzero(buy):
                    log.append({"Date": dates[t], "Agent": names[i], "Ticker": ticker, "Action": "Buy",
                                "Qty": round(add[i], 6), "Price": round(fill[i], 4),
                                "Capital": capital, "Profit": 0.0})
            qty = qty + np.where(buy, add, 0.0)
            cost = cost + np.where(buy, amount, 0.0)
            cash = cash - np.where(buy, amount, 0.0)
            buys = buys + buy
            n_trades += buy

        equity = cash + qty * c[t]
        peak = np.maximum(peak, equity)
        mdd = np.maximum(mdd, 1.0 - equity / peak)
        if curve is not None:
            curve[t - start] = equity

    final = cash + qty * c[-1] if T else cash
    trades = pd.DataFrame(log, columns=LEDGER_COLUMNS) if record else None
    return SimResult(final, (final / capital - 1) * 100, realized, mdd * 100, n_trades,
                     qty, cost, cash, curve, trades)


def buy_and_hold(close, start: int, fee_rate: float = 0.001) -> tuple[float, float]:
    """기준선: 시작일 종가에 전액 매수 후 보유. (수익률 %, MDD %)"""
    c = np.asarray(close, dtype=float)[max(start - 1, 0):]
    if len(c) < 2:
        return 0.0, 0.0
    equity = c / c[0] * (1 - fee_rate)
    mdd = (1 - equity / np.maximum.accumulate(equity)).max() * 100
    return float((equity[-1] - 1) * 100), float(mdd)


# ==========================================================================
# 7. 시나리오 생성 (블록 부트스트랩) & 유전 알고리즘
# ==========================================================================
def bootstrap_paths(ohlcv: pd.DataFrame, n_days: int, n_paths: int, rng: np.random.Generator,
                    block: int = 5) -> list[pd.DataFrame]:
    """실제 하루 단위 (수익률, 갭, 고가폭, 저가폭, 거래량)를 블록째로 재표집.
    정규분포 가정보다 레버리지 ETF의 급락(두꺼운 꼬리)과 변동성 군집을 잘 보존합니다."""
    df = ohlcv[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    prev = df["Close"].shift(1)
    parts = pd.DataFrame({
        "ret": np.log(df["Close"] / prev),
        "gap": np.log(df["Open"] / prev),
        "hi": np.log(df["High"] / df["Close"]),
        "lo": np.log(df["Low"] / df["Close"]),
        "vol": df["Volume"],
    }).replace([np.inf, -np.inf], np.nan).dropna()
    m = len(parts)
    if m < block + 1 or n_days <= 0:
        return []
    values = parts.to_numpy()
    last_close = float(df["Close"].iloc[-1])
    last_date = pd.Timestamp(ohlcv.index[-1])
    future_index = pd.bdate_range(last_date + pd.Timedelta(days=1), periods=n_days)
    paths = []
    for _ in range(n_paths):
        idx: list[int] = []
        while len(idx) < n_days:
            s = int(rng.integers(0, m - block + 1))
            idx.extend(range(s, s + block))
        sample = values[np.array(idx[:n_days])]
        close = last_close * np.exp(np.cumsum(sample[:, 0]))
        prev_close = np.concatenate([[last_close], close[:-1]])
        open_ = prev_close * np.exp(sample[:, 1])
        high = np.maximum.reduce([close * np.exp(sample[:, 2]), open_, close])
        low = np.minimum.reduce([close * np.exp(sample[:, 3]), open_, close])
        paths.append(pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close,
                                   "Volume": sample[:, 4]}, index=future_index))
    return paths


@dataclass
class Scenario:
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    f: np.ndarray


def _scenario(df: pd.DataFrame) -> Scenario:
    return Scenario(df["Open"].to_numpy(float), df["High"].to_numpy(float), df["Low"].to_numpy(float),
                    df["Close"].to_numpy(float), compute_features(df["Close"], df["Volume"]))


def evaluate_population(G: np.ndarray, scenarios: list[Scenario], capital: float, fee_rate: float,
                        risk_penalty: float, n_real: int = 1) -> dict[str, np.ndarray]:
    """적합도 = (평균 수익 + 최악 시나리오 수익) / 2 − 낙폭 페널티 × 평균 MDD.

    평균만 보면 한 차트에서 크게 번 요원이 뽑히기 쉬워서, 가장 나빴던 시나리오 성적을 절반 반영합니다.
    scenarios[0] 은 실제 학습 차트 전체, 앞쪽 n_real 개는 실제 차트(전체·구간), 나머지는 가상 차트입니다.
    """
    rets, mdds, trades = [], [], []
    for sc in scenarios:
        r = simulate(G, sc.o, sc.h, sc.l, sc.c, sc.f, FEATURE_WARMUP + 1, capital, fee_rate)
        rets.append(r.return_pct)
        mdds.append(r.mdd_pct)
        trades.append(r.n_trades)
    rets, mdds = np.array(rets), np.array(mdds)
    ret, mdd, worst = rets.mean(axis=0), mdds.mean(axis=0), rets.min(axis=0)
    return {"fitness": 0.5 * (ret + worst) - risk_penalty * mdd, "ret": ret, "mdd": mdd, "worst": worst,
            "real_ret": rets[0], "real_mdd": mdds[0], "synthetic_ret": rets[n_real:].mean(axis=0) if len(rets) > n_real else ret,
            "trades": np.mean(trades, axis=0)}


def build_scenarios(train: pd.DataFrame, n_scenarios: int, mc_days: int, rng: np.random.Generator,
                    block: int = 10) -> tuple[list[Scenario], int]:
    """평가용 시나리오: 실제 학습 차트(전체 + 앞/뒤 절반) + 서로 독립된 가상 차트.

    가상 차트는 실제 차트 뒤에 이어 붙이지 않고, 짧은 준비 구간(지표 계산용) 뒤에 학습 기간의
    하루 단위 움직임을 블록째 재표집해 처음부터 새로 만든 차트입니다.
    → 모든 시나리오가 같은 실제 상승장을 공유하던 문제(실제 차트를 외우는 과적합)를 막습니다.
    """
    scenarios = [_scenario(train)]
    n = len(train)
    w = FEATURE_WARMUP + 1
    if n >= 2 * (w + 60):
        half = n // 2
        scenarios.append(_scenario(train.iloc[:half]))
        scenarios.append(_scenario(train.iloc[half - w:]))
    n_real = len(scenarios)
    seed = train.iloc[:w]
    length = max(int(mc_days), 120)
    last_close = float(train["Close"].iloc[-1])
    for path in bootstrap_paths(train, length, max(int(n_scenarios) - 1, 0), rng, block):
        # 가상 차트는 학습 마지막 종가에서 출발하므로, 준비 구간 마지막 종가 수준으로 옮깁니다 (전략은 % 기준이라 영향 없음)
        path = path.copy()
        path[["Open", "High", "Low", "Close"]] *= float(seed["Close"].iloc[-1]) / last_close
        path.index = pd.bdate_range(seed.index[-1] + pd.Timedelta(days=1), periods=len(path))
        scenarios.append(_scenario(pd.concat([seed, path])))
    return scenarios, n_real


def run_evolution(history: pd.DataFrame, population: int = 200, generations: int = 15,
                  n_scenarios: int = 6, mc_days: int = 200, train_ratio: float = 0.8,
                  fee_bps: float = 10.0, capital: float = 10_000.0, risk_penalty: float = 0.5,
                  seed: int = 42, seed_genes: list[list[float]] | None = None,
                  progress_cb: Callable[[int, int, float], None] | None = None) -> dict:
    """진짜 유전 알고리즘: 엘리트 보존 + 토너먼트 선택 + 교차 + 변이, 세대 반복.

    * 학습 구간(앞 train_ratio)의 실제 차트 1개 + 부트스트랩 미래 시나리오 여러 개의 '평균'으로 평가
      → 운 좋은 경로 하나에 과적합되는 것을 줄입니다.
    * 학습에 쓰지 않은 뒤쪽 구간(Out-of-sample)으로 최종 성적을 따로 검증합니다.
    """
    hist = history[["Open", "High", "Low", "Close", "Volume"]].dropna().astype(float)
    n = len(hist)
    split = int(n * train_ratio)
    if split < 120 or n - split < 40:
        raise ValueError("학습/검증에 필요한 데이터가 부족합니다. 기간을 늘려 주세요.")
    rng = np.random.default_rng(seed)
    fee = fee_bps / 10_000
    train = hist.iloc[:split]
    scenarios, n_real = build_scenarios(train, n_scenarios, mc_days, rng)

    lo, hi = GENE_BOUNDS[:, 0], GENE_BOUNDS[:, 1]
    span = hi - lo
    P = max(int(population), 10)
    G = lo + rng.random((P, 8)) * span
    if seed_genes:
        seeds = np.clip(np.array([pad_genes(s) for s in seed_genes])[: P // 4], lo, hi)
        G[: len(seeds)] = seeds
    n_elite = max(2, P // 10)
    progress = []
    scores = None
    for gen in range(int(generations)):
        scores = evaluate_population(G, scenarios, capital, fee, risk_penalty, n_real)
        order = np.argsort(-scores["fitness"])
        progress.append({"세대": gen + 1, "최고 적합도": float(scores["fitness"][order[0]]),
                         "평균 적합도": float(np.mean(scores["fitness"])),
                         "최고 평균수익(%)": float(scores["ret"][order[0]])})
        if progress_cb:
            progress_cb(gen + 1, int(generations), float(scores["fitness"][order[0]]))
        if gen == generations - 1:
            break
        elite = G[order[:n_elite]]
        fit = scores["fitness"]

        def tournament() -> np.ndarray:
            cand = rng.integers(0, P, size=3)
            return G[cand[np.argmax(fit[cand])]]

        children = []
        for _ in range(P - n_elite):
            a, b = tournament(), tournament()
            u = rng.random(8)
            child = u * a + (1 - u) * b
            mutate = rng.random(8) < 0.2
            child = child + mutate * rng.normal(0, 0.1, 8) * span
            children.append(np.clip(child, lo, hi))
        G = np.vstack([elite, np.array(children)])

    order = np.argsort(-scores["fitness"])[:3]
    top_g = G[order]

    full = _scenario(hist)
    test_start = max(split, FEATURE_WARMUP + 1)
    oos = simulate(top_g, full.o, full.h, full.l, full.c, full.f, test_start, capital, fee)
    bh_ret, bh_mdd = buy_and_hold(full.c, test_start, fee)
    top = []
    for rank, i in enumerate(order):
        top.append({"rank": rank + 1, "genes": [round(float(v), 4) for v in G[i]],
                    "fitness": float(scores["fitness"][i]), "train_ret": float(scores["real_ret"][i]),
                    "train_avg": float(scores["ret"][i]), "synthetic_ret": float(scores["synthetic_ret"][i]),
                    "train_mdd": float(scores["mdd"][i]), "train_worst": float(scores["worst"][i]),
                    "test_ret": float(oos.return_pct[rank]), "test_mdd": float(oos.mdd_pct[rank]),
                    "test_trades": int(oos.n_trades[rank])})
    idx = hist.index
    return {"top": top, "progress": pd.DataFrame(progress),
            "buy_hold_test_ret": bh_ret, "buy_hold_test_mdd": bh_mdd,
            "train_period": (str(idx[0].date()), str(idx[split - 1].date())),
            "test_period": (str(idx[split].date()), str(idx[-1].date())),
            "n_scenarios": len(scenarios)}


# ==========================================================================
# 8. 확률/매물대/워크포워드 검증
# ==========================================================================
def touch_probability(high, close, rise_pct: float, horizon: int) -> tuple[float, int]:
    """과거에 '종가 대비 rise_pct% 이상'을 horizon 거래일 안에 고가로 터치한 비율 (경험적 확률)."""
    h = pd.Series(np.asarray(high, dtype=float))
    c = pd.Series(np.asarray(close, dtype=float))
    if rise_pct <= 0:
        return 100.0, int(len(c))
    future_max = h[::-1].rolling(horizon, min_periods=horizon).max()[::-1].shift(-1)
    ratio = (future_max / c - 1).dropna()
    if ratio.empty:
        return float("nan"), 0
    return float((ratio >= rise_pct / 100).mean() * 100), int(len(ratio))


def volume_profile(close, volume, bins: int = 24) -> pd.DataFrame:
    c = pd.Series(np.asarray(close, dtype=float))
    v = pd.Series(np.asarray(volume, dtype=float))
    valid = c.notna() & v.notna()
    c, v = c[valid], v[valid]
    if c.empty or c.min() == c.max():
        return pd.DataFrame(columns=["low", "high", "mid", "volume", "share"])
    cats = pd.cut(c, bins=bins)
    prof = v.groupby(cats, observed=False).sum()
    out = pd.DataFrame({"low": [iv.left for iv in prof.index], "high": [iv.right for iv in prof.index],
                        "volume": prof.to_numpy()})
    out["mid"] = (out["low"] + out["high"]) / 2
    out["share"] = out["volume"] / out["volume"].sum() * 100
    return out


def key_levels(profile: pd.DataFrame, current: float) -> tuple[float | None, float | None]:
    """(현재가 위 최대 매물대 = 저항, 현재가 아래 최대 매물대 = 지지)."""
    if profile.empty:
        return None, None
    above = profile[profile["low"] > current]
    below = profile[profile["high"] < current]
    res = float(above.loc[above["volume"].idxmax(), "mid"]) if not above.empty else None
    sup = float(below.loc[below["volume"].idxmax(), "mid"]) if not below.empty else None
    return res, sup


def walk_forward(close: pd.Series, horizon: int = 20, lookback: int = 60, fee_bps: float = 10,
                 n_sims: int = 10_000, seed: int = 42) -> dict | None:
    close = close.dropna().astype(float)
    if len(close) < lookback + horizon + 100:
        return None
    log_c = np.log(close)
    model_log = ((log_c - log_c.shift(lookback)) / lookback * horizon).clip(-0.30, 0.30)
    res = pd.DataFrame({"price": close, "model_return": np.exp(model_log) - 1,
                        "actual_return": close.shift(-horizon) / close - 1}).dropna()
    if res.empty:
        return None
    res["model_price"] = res["price"] * (1 + res["model_return"])
    res["future_price"] = res["price"] * (1 + res["actual_return"])
    hit = (np.sign(res["model_return"]) == np.sign(res["actual_return"])).mean() * 100
    always_up = (res["actual_return"] > 0).mean() * 100
    naive_mae = (res["future_price"] - res["price"]).abs().mean()
    model_mae = (res["future_price"] - res["model_price"]).abs().mean()

    trades = res.iloc[::horizon].copy()
    trades["position"] = (trades["model_return"] > 0).astype(float)
    trades["turnover"] = trades["position"].diff().abs().fillna(trades["position"])
    fee = fee_bps / 10_000
    trades["strategy_return"] = trades["position"] * trades["actual_return"] - trades["turnover"] * fee
    trades["strategy_equity"] = (1 + trades["strategy_return"]).cumprod()
    trades["buyhold_equity"] = (1 + trades["actual_return"]).cumprod() * (1 - fee)

    def _mdd(eq: pd.Series) -> float:
        return float(((eq / eq.cummax()) - 1).min() * 100)

    daily_log = np.log(close).diff().dropna().tail(252).to_numpy()
    rng = np.random.default_rng(seed)
    sims = rng.choice(daily_log, size=(n_sims, horizon), replace=True).sum(axis=1)
    current = float(close.iloc[-1])
    prices = current * np.exp(sims)
    return {
        "results": res, "trades": trades, "current_price": current, "horizon": horizon,
        "hit_rate": float(hit), "always_up_rate": float(always_up),
        "naive_mae": float(naive_mae), "model_mae": float(model_mae),
        "avg_return": float(trades["strategy_return"].mean() * 100),
        "mdd": _mdd(trades["strategy_equity"]), "buyhold_mdd": _mdd(trades["buyhold_equity"]),
        "strategy_total": float((trades["strategy_equity"].iloc[-1] - 1) * 100),
        "buyhold_total": float((trades["buyhold_equity"].iloc[-1] - 1) * 100),
        "periods": int(len(trades)), "exposures": int(trades["position"].sum()),
        "median": float(np.median(prices)), "p25": float(np.percentile(prices, 25)),
        "p75": float(np.percentile(prices, 75)), "p05": float(np.percentile(prices, 5)),
        "p95": float(np.percentile(prices, 95)),
        "loss_probability": float((prices < current).mean() * 100),
    }


# ==========================================================================
# 8-1. 시세 정리 · 실전 리그 계산 · 요원 검증 (앱과 자동 실행 스크립트가 함께 사용)
# ==========================================================================
OHLCV = ["Open", "High", "Low", "Close", "Volume"]


def clean_ohlcv(raw: pd.DataFrame | None) -> pd.DataFrame | None:
    """yfinance 결과 → 표준 OHLCV (MultiIndex·시간대·결측 정리)."""
    if raw is None or raw.empty:
        return None
    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.loc[:, ~df.columns.duplicated()]
    if any(c not in df.columns for c in OHLCV):
        return None
    index = pd.to_datetime(df.index)
    df.index = index.tz_localize(None) if index.tz is not None else index
    df = df[OHLCV].apply(pd.to_numeric, errors="coerce").dropna(subset=["Close"])
    df["Volume"] = df["Volume"].fillna(0)
    for col in ("Open", "High", "Low"):
        df[col] = df[col].fillna(df["Close"])
    return None if df.empty else df


def expected_session(now_et) -> pd.Timestamp:
    """미국 동부 시각 기준, 일봉이 있어야 하는 마지막 거래일(주말 제외, 휴장일은 모름)."""
    day = pd.Timestamp(now_et.date())
    if now_et.hour < 16 or (now_et.hour == 16 and now_et.minute < 15):
        day -= pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day -= pd.Timedelta(days=1)
    return day


def intraday_to_daily(intraday: pd.DataFrame | None) -> pd.DataFrame | None:
    """분·시간봉 → 날짜별 일봉 (정규장 봉만 들어온다고 가정)."""
    if intraday is None or intraday.empty:
        return None
    g = intraday.groupby(intraday.index.normalize())
    return pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                         "Close": g["Close"].last(), "Volume": g["Volume"].sum()})


def fill_missing_days(daily: pd.DataFrame, patch: pd.DataFrame | None) -> pd.DataFrame:
    """일봉 끝에 빠진 날(야후가 마감 직후 종가를 비워 보내는 경우)을 분봉으로 만든 일봉으로 채움."""
    if patch is None or patch.empty or daily is None or daily.empty:
        return daily
    extra = patch[patch.index > daily.index[-1]]
    return pd.concat([daily, extra[daily.columns]]) if not extra.empty else daily


def league_period(start: str, today: pd.Timestamp | None = None) -> str:
    days = ((today or pd.Timestamp.now()) - pd.Timestamp(start)).days
    return "2y" if days < 550 else "5y" if days < 1700 else "max"


def league_run(df: pd.DataFrame, start: str, capital: float, fee_bps: float, genes, names: list[str],
               ticker: str) -> dict | None:
    """리그 시작일부터 오늘까지 요원들을 실제 일봉에 적용. 같은 입력이면 언제 돌려도 같은 결과."""
    idx = df.index
    start_i = max(int(idx.searchsorted(pd.Timestamp(start))), FEATURE_WARMUP + 1)
    if start_i >= len(df):
        return None
    feats = compute_features(df["Close"], df["Volume"])
    fee = fee_bps / 10_000
    res = simulate(np.array(genes), df["Open"], df["High"], df["Low"], df["Close"], feats, start_i,
                   capital, fee, record=True, dates=list(idx.strftime("%Y-%m-%d")),
                   agent_names=list(names), ticker=ticker, keep_curve=True)
    close = df["Close"].to_numpy()
    curve = pd.DataFrame(res.equity_curve, index=idx[start_i:], columns=list(names))
    curve["Buy & Hold"] = capital * close[start_i:] / close[start_i - 1] * (1 - fee)
    bh_ret, bh_mdd = buy_and_hold(close, start_i, fee)
    summary = pd.DataFrame({
        "요원": list(names), "총자산": res.final_equity, "수익률(%)": res.return_pct,
        "실현손익": res.realized, "평가손익": res.qty * close[-1] - res.cost,
        "MDD(%)": res.mdd_pct, "체결수": res.n_trades.astype(int), "보유수량": res.qty,
    })
    return {"summary": summary, "trades": res.trades, "curve": curve, "bh_ret": bh_ret, "bh_mdd": bh_mdd,
            "start": str(idx[start_i].date()), "end": str(idx[-1].date()), "last_close": float(close[-1]),
            "days": int(len(df) - start_i)}


def rolling_validation(df: pd.DataFrame, genes, names: list[str], window: int = 126, capital: float = 10_000.0,
                       fee_bps: float = 10.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """기간별 안정성 검증: 전체 기간을 겹치지 않는 window 거래일 구간으로 잘라 각 구간을 처음부터 따로 매매.

    반환: (구간별 수익률 표, 요원별 요약 표)
    요약: 수익 구간 비율, 보유 대비 우세 구간 비율, 최악 구간 수익, 평균 수익, 평균 MDD
    """
    G = np.array(genes, dtype=float)
    feats = compute_features(df["Close"], df["Volume"])
    o, h, l, c = (df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    fee = fee_bps / 10_000
    rows = []
    first = FEATURE_WARMUP + 1
    for s in range(first, len(df) - window + 1, window):
        e = s + window
        r = simulate(G, o[:e], h[:e], l[:e], c[:e], feats[:e], s, capital, fee)
        bh, bh_mdd = buy_and_hold(c[:e], s, fee)
        row = {"구간": f"{df.index[s]:%Y-%m} ~ {df.index[e - 1]:%Y-%m}", "보유(%)": round(bh, 1)}
        for name, ret, mdd in zip(names, r.return_pct, r.mdd_pct):
            row[name] = round(float(ret), 1)
            row[f"{name}__mdd"] = float(mdd)
        rows.append(row)
    table = pd.DataFrame(rows)
    if table.empty:
        return table, pd.DataFrame()
    summary = []
    for name in names:
        rets = table[name]
        summary.append({
            "요원": name, "구간 수": len(rets),
            "수익 구간(%)": round((rets > 0).mean() * 100, 0),
            "보유 대비 우세(%)": round((rets > table["보유(%)"]).mean() * 100, 0),
            "평균 수익(%)": round(rets.mean(), 1), "최악 구간(%)": round(rets.min(), 1),
            "평균 MDD(%)": round(table[f"{name}__mdd"].mean(), 1),
        })
    table = table.drop(columns=[c for c in table.columns if c.endswith("__mdd")])
    return table, pd.DataFrame(summary)


# 판정 기준 (화면에도 그대로 표시)
TRAIN_RULES = ("검증 구간(학습에 안 쓴 기간) 수익 > 0", "기간별 안정성: 수익 구간 비율 ≥ 50%",
               "검증 구간 낙폭(MDD)이 그냥 보유했을 때보다 작을 것")
LIVE_MIN_DAYS = 20


def judge_training(test_ret: float, train_ret: float, positive_ratio: float | None,
                   test_mdd: float | None = None, bh_mdd: float | None = None) -> tuple[str, list[str]]:
    """훈련 결과 판정 → ('pass' | 'fail', 사유 목록). 학습→검증 성적 하락은 참고 경고로만 붙입니다."""
    reasons = []
    if test_ret <= 0:
        reasons.append(f"검증 구간 손실 ({test_ret:+.1f}%)")
    if positive_ratio is not None and positive_ratio < 50:
        reasons.append(f"수익 구간 비율 {positive_ratio:.0f}% < 50%")
    if test_mdd is not None and bh_mdd is not None and test_mdd >= bh_mdd:
        reasons.append(f"검증 낙폭 {test_mdd:.0f}% ≥ 보유 낙폭 {bh_mdd:.0f}%")
    verdict = "fail" if reasons else "pass"
    if train_ret - test_ret > 100:
        reasons.append(f"참고: 학습 {train_ret:+.0f}% → 검증 {test_ret:+.0f}% (과적합 가능성)")
    return verdict, reasons


def judge_live(live_ret: float, live_mdd: float, bh_ret: float, days: int, test_mdd: float | None) -> tuple[str, str]:
    """실전 리그 판정 → (상태, 설명). 상태: watch / ok / warn / retire"""
    if days < LIVE_MIN_DAYS:
        return "watch", f"관찰 중 ({days}/{LIVE_MIN_DAYS}거래일)"
    mdd_limit = max(1.5 * (test_mdd or 0), 30.0)
    if live_ret < 0 and live_mdd > mdd_limit:
        return "retire", f"손실 중이고 MDD {live_mdd:.0f}% > 허용 {mdd_limit:.0f}% → 교체 권고"
    if live_ret >= bh_ret - 10 and live_mdd <= mdd_limit:
        return "ok", "보유 대비 −10%p 이내 성적 · 낙폭 허용 범위"
    return "warn", f"보유 대비 {live_ret - bh_ret:+.1f}%p · MDD {live_mdd:.0f}% → 지켜보기"


# ==========================================================================
# 9. 뉴스 키워드 센티먼트
# ==========================================================================
POS_WORDS = ["surge", "surges", "beat", "beats", "rally", "rallies", "strong", "growth", "gain", "gains",
             "jump", "jumps", "upgrade", "upgraded", "record", "boost", "bullish", "soar", "soars",
             "outperform", "raises", "tops"]
NEG_WORDS = ["miss", "misses", "drop", "drops", "weak", "fall", "falls", "slump", "lawsuit", "cut", "cuts",
             "downgrade", "downgraded", "loss", "losses", "plunge", "plunges", "delay", "delays", "sink",
             "sinks", "bearish", "probe", "tariff", "tariffs", "ban", "slides", "tumble", "tumbles"]
_POS_RE = re.compile(r"\b(" + "|".join(POS_WORDS) + r")\b", re.IGNORECASE)
_NEG_RE = re.compile(r"\b(" + "|".join(NEG_WORDS) + r")\b", re.IGNORECASE)


def analyze_sentiment(text: str) -> tuple[str, int, list[str], list[str]]:
    pos = sorted({m.lower() for m in _POS_RE.findall(text or "")})
    neg = sorted({m.lower() for m in _NEG_RE.findall(text or "")})
    score = len(pos) - len(neg)
    label = "호재" if score > 0 else "악재" if score < 0 else "중립"
    return label, score, pos, neg


def highlight_keywords(text: str) -> str:
    """HTML 이스케이프 후 키워드만 <span>으로 강조 (외부 문자열 주입 방지)."""
    safe = html.escape(text or "")
    safe = _POS_RE.sub(r'<span class="kw-pos">\1</span>', safe)
    return _NEG_RE.sub(r'<span class="kw-neg">\1</span>', safe)


# ==========================================================================
# 10. 반등 신호 관제 (주봉 체크리스트 · 거시 신호 · 점수별 과거 확률 · 예측 장부)
#   - 모든 신호는 '그 주 금요일까지의 데이터'만 사용합니다 (미래 데이터 누수 없음).
#   - 확률은 공식이 아니라 과거에 같은 점수가 나왔던 주의 실제 결과 비율입니다.
#   - 최근 2년은 학습에 쓰지 않는 검증 구간으로 따로 보여 줍니다 (과최적화 점검).
# ==========================================================================
CHART_SIGNALS = [
    ("low_hold", "저점 유지", "이번 주 저가가 직전 8주 최저가보다 높음 (신저가 갱신 멈춤)"),
    ("weekly_up", "주봉 상승", "이번 주 종가가 지난주 종가보다 높음"),
    ("macd_up", "MACD 개선", "주봉 MACD 히스토그램이 지난주보다 커짐 (하락 힘 약화)"),
    ("rsi_up", "RSI 상승", "주봉 RSI(14)가 지난주보다 높음"),
    ("above_ma20d", "20일선 회복", "금요일 종가가 일봉 20일 이동평균선 위"),
    ("soxx_up", "1배 지수 동행", "SOXX(레버리지 없는 반도체 ETF)도 이번 주 상승"),
]
MACRO_SIGNALS = [
    ("rate_down", "금리 하락", "미국 10년물 금리가 4주 전보다 낮음", "^TNX"),
    ("dollar_down", "달러 약세", "달러 인덱스가 4주 전보다 낮음", "DX-Y.NYB"),
    ("oil_calm", "유가 안정", "WTI 유가 4주 상승률이 +10% 미만", "CL=F"),
    ("fear_easing", "공포 진정", "VIX가 이번 주 하락했고 8주 고점보다 15% 이상 낮음", "^VIX"),
]
MACRO_TICKERS_SIGNAL = {key: ticker for key, _, _, ticker in MACRO_SIGNALS}
HORIZONS = (4, 12)          # 주 단위 예측 기간
TEST_WEEKS = 104            # 최근 2년 = 검증 구간
SHRINK_K = 10               # 표본이 적은 점수는 전체 평균 쪽으로 당겨 과신을 막음


def signal_on(value) -> bool:
    return bool(pd.notna(value) and bool(value))


def bucket_labels(dates: pd.DatetimeIndex, ends: pd.DatetimeIndex) -> pd.Series:
    """각 날짜 → 그 날짜를 포함하는 묶음의 마지막 날(ends 중 같거나 뒤의 첫 날). 마지막 묶음 뒤 날짜는 NaT."""
    pos = ends.searchsorted(dates, side="left")
    lab = pd.Series(pd.NaT, index=dates, dtype="datetime64[ns]")
    ok = pos < len(ends)
    lab[ok] = ends[pos[ok]]
    return lab


def _group_last(series: pd.Series, ends: pd.DatetimeIndex | None, index: pd.DatetimeIndex) -> pd.Series:
    """주(금요일) 또는 사용자 묶음 단위의 마지막 값."""
    if ends is None:
        return series.resample("W-FRI").last().reindex(index)
    lab = bucket_labels(series.index, ends)
    return series.groupby(lab.to_numpy()).last().reindex(index)


def to_weekly(daily: pd.DataFrame, ends: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """일봉 OHLCV → 주봉 (금요일 기준 라벨). ends를 주면 '그 날짜로 끝나는 5거래일 묶음' 단위."""
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    if ends is None:
        w = daily.resample("W-FRI").agg(agg)
    else:
        lab = bucket_labels(daily.index, ends)
        w = daily[lab.notna().to_numpy()].groupby(lab.dropna().to_numpy()).agg(agg)
    return w.dropna(subset=["Close"])


def macd_hist(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    macd = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    return macd - macd.ewm(span=signal, adjust=False).mean()


def chart_signal_table(daily: pd.DataFrame, partner_daily: pd.DataFrame | None = None,
                       ends: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """주별 차트 신호(True/False)와 점수. partner_daily 는 SOXX 같은 1배 지수."""
    w = to_weekly(daily, ends)
    close = w["Close"]
    out = pd.DataFrame(index=w.index)
    out["close"] = close
    prior_low = w["Low"].shift(1).rolling(8, min_periods=8).min()
    out["low_hold"] = (w["Low"] > prior_low).where(prior_low.notna())
    out["weekly_up"] = (close > close.shift(1)).where(close.shift(1).notna())
    hist = macd_hist(close)
    out["macd_up"] = (hist > hist.shift(1)).where(close.index >= close.index[min(len(close) - 1, 34)])
    rsi = wilder_rsi(close)
    out["rsi_up"] = (rsi > rsi.shift(1)).where(rsi.shift(1).notna())
    ma20 = daily["Close"].rolling(20).mean()
    above = (daily["Close"] > ma20).where(ma20.notna())
    out["above_ma20d"] = _group_last(above, ends, out.index)
    if partner_daily is not None and not partner_daily.empty:
        pc = to_weekly(partner_daily, ends)["Close"].reindex(out.index)
        out["soxx_up"] = (pc > pc.shift(1)).where(pc.notna() & pc.shift(1).notna())
    else:
        out["soxx_up"] = np.nan
    keys = [k for k, _, _ in CHART_SIGNALS]
    out["chart_score"] = out[keys].apply(lambda r: int(sum(bool(v) for v in r if pd.notna(v))), axis=1)
    out["chart_valid"] = out[keys].notna().sum(axis=1)
    out["weekly_rsi"] = rsi
    out["macd_hist"] = hist
    for h in HORIZONS:
        out[f"ret_{h}w"] = (close.shift(-h) / close - 1) * 100
    return out


def macro_signal_table(macro_daily: dict[str, pd.DataFrame | None], index: pd.DatetimeIndex,
                       ends: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """주별 거시 신호. macro_daily = {ticker: 일봉 DataFrame}. 없는 지표는 NaN."""
    out = pd.DataFrame(index=index)

    def weekly_close(ticker):
        df = macro_daily.get(ticker)
        if df is None or df.empty:
            return None
        return _group_last(df["Close"], ends, index).ffill(limit=1)

    tnx, dxy, oil, vix = (weekly_close(MACRO_TICKERS_SIGNAL[k]) for k in
                          ("rate_down", "dollar_down", "oil_calm", "fear_easing"))
    out["rate_down"] = (tnx < tnx.shift(4)).where(tnx.shift(4).notna()) if tnx is not None else np.nan
    out["dollar_down"] = (dxy < dxy.shift(4)).where(dxy.shift(4).notna()) if dxy is not None else np.nan
    if oil is not None:
        chg = oil / oil.shift(4) - 1
        out["oil_calm"] = (chg < 0.10).where(chg.notna())
    else:
        out["oil_calm"] = np.nan
    if vix is not None:
        peak = vix.rolling(8, min_periods=8).max()
        out["fear_easing"] = ((vix < vix.shift(1)) & (vix <= peak * 0.85)).where(peak.notna() & vix.shift(1).notna())
    else:
        out["fear_easing"] = np.nan
    keys = [k for k, _, _, _ in MACRO_SIGNALS]
    out["macro_score"] = out[keys].apply(lambda r: int(sum(bool(v) for v in r if pd.notna(v))), axis=1)
    out["macro_valid"] = out[keys].notna().sum(axis=1)
    return out


def build_signal_history(daily: pd.DataFrame, partner_daily: pd.DataFrame | None,
                         macro_daily: dict[str, pd.DataFrame | None] | None,
                         ends: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    chart = chart_signal_table(daily, partner_daily, ends)
    macro = macro_signal_table(macro_daily or {}, chart.index, ends)
    return chart.join(macro)


def build_daily_signal_history(daily: pd.DataFrame, partner_daily: pd.DataFrame | None,
                               macro_daily: dict[str, pd.DataFrame | None] | None) -> pd.DataFrame:
    """일봉 버전: 매일 '오늘로 끝나는 최근 5거래일'을 한 주로 보고 같은 신호를 계산.
    5가지 시작점(위상)으로 주봉을 만들어 계산한 뒤 날짜순으로 합침 → 하루마다 한 줄."""
    idx = daily.index
    n = len(idx)
    parts = []
    for phase in range(5):
        ends = idx[[(n - 1 - i) % 5 == phase for i in range(n)]]
        if len(ends) < 40:
            continue
        parts.append(build_signal_history(daily, partner_daily, macro_daily, ends))
    return pd.concat(parts).sort_index() if parts else pd.DataFrame()


def _bucket_stats(frame: pd.DataFrame, score_col: str, horizon: int, max_score: int) -> pd.DataFrame:
    col = f"ret_{horizon}w"
    data = frame.dropna(subset=[col])
    base = float((data[col] > 0).mean() * 100) if len(data) else float("nan")
    rows = []
    for s in range(max_score + 1):
        g = data.loc[data[score_col] == s, col]
        rows.append({"점수": s, "표본(주)": int(len(g)),
                     "상승 확률(%)": round(float((g > 0).mean() * 100), 1) if len(g) else None,
                     "평균 수익(%)": round(float(g.mean()), 1) if len(g) else None,
                     "중앙값(%)": round(float(g.median()), 1) if len(g) else None})
    table = pd.DataFrame(rows)
    table.attrs["base"] = base
    table.attrs["n"] = int(len(data))
    return table


def score_backtest(history: pd.DataFrame, score_col: str = "chart_score", min_valid: int | None = None,
                   test_weeks: int = TEST_WEEKS) -> dict:
    """점수별 과거 성적. 학습 구간(최근 2년 제외)과 검증 구간(최근 2년)을 나눠 계산."""
    max_score = len(CHART_SIGNALS) if score_col == "chart_score" else len(MACRO_SIGNALS)
    valid_col = "chart_valid" if score_col == "chart_score" else "macro_valid"
    need = max_score - 1 if min_valid is None else min_valid   # 신호가 대부분 계산된 주만 사용
    h = history[history[valid_col] >= need]
    cut = h.index[-1] - pd.Timedelta(weeks=test_weeks) if len(h) else None
    train = h[h.index <= cut] if cut is not None else h
    test = h[h.index > cut] if cut is not None else h.iloc[0:0]
    out = {"cutoff": cut, "start": h.index[0] if len(h) else None}
    for hz in HORIZONS:
        out[f"train_{hz}"] = _bucket_stats(train, score_col, hz, max_score)
        out[f"test_{hz}"] = _bucket_stats(test, score_col, hz, max_score)
    return out


def shrunk_probability(table: pd.DataFrame, score: int, k: float = SHRINK_K) -> tuple[float, int]:
    """해당 점수의 상승 확률 (표본이 적으면 전체 평균 쪽으로 보정). (확률%, 표본 수)"""
    base = table.attrs.get("base", float("nan"))
    row = table[table["점수"] == score]
    if row.empty or not np.isfinite(base):
        return base, 0
    n = int(row["표본(주)"].iloc[0])
    p = row["상승 확률(%)"].iloc[0]
    if n == 0 or p is None or pd.isna(p):
        return float(base), 0
    return float((p * n + base * k) / (n + k)), n


def complete_weeks(history: pd.DataFrame, asof: pd.Timestamp) -> pd.DataFrame:
    """asof(미국 날짜) 기준으로 마감된 주만 남김."""
    return history[history.index <= pd.Timestamp(asof).normalize()]


def make_prediction(history: pd.DataFrame, ticker: str = "SOXL") -> dict | None:
    """가장 최근 '마감된' 주의 신호로 예측 1건 생성 (과거 확률표는 그 주 이전 데이터만 사용)."""
    if history is None or history.empty:
        return None
    last = history.iloc[-1]
    week = history.index[-1]
    n_rows = len(history)
    pred = {"week": week.strftime("%Y-%m-%d"), "ticker": ticker, "close": round(float(last["close"]), 4),
            "chart_score": int(last["chart_score"]), "macro_score": int(last["macro_score"]),
            "signals": ",".join(lbl for key, lbl, _ in CHART_SIGNALS if signal_on(last.get(key))),
            "macro_signals": ",".join(lbl for key, lbl, _, _ in MACRO_SIGNALS if signal_on(last.get(key)))}
    for hz in HORIZONS:
        # 예측 시점에 이미 결과가 확정된 주만 사용 (j + hz <= 예측 주) → 미래 정보 누수 방지
        past = history.iloc[: max(n_rows - hz, 0)]
        table = _bucket_stats(past[past["chart_valid"] >= len(CHART_SIGNALS) - 1], "chart_score", hz,
                              len(CHART_SIGNALS))
        p, n = shrunk_probability(table, pred["chart_score"])
        pred[f"p_up_{hz}w"] = round(p, 1) if np.isfinite(p) else None
        pred[f"base_{hz}w"] = round(table.attrs["base"], 1) if np.isfinite(table.attrs["base"]) else None
        pred[f"n_{hz}w"] = n
    return pred


def grade_predictions(ledger: pd.DataFrame, weekly_close: pd.Series) -> pd.DataFrame:
    """예측 장부에 실제 결과(4·12주 뒤 수익률)를 채움. 기간이 안 지난 건 비워 둠."""
    if ledger is None or ledger.empty:
        return ledger
    out = ledger.copy()
    wc = weekly_close.dropna()
    for i, row in out.iterrows():
        week = pd.Timestamp(row["week"])
        if week not in wc.index:
            continue
        pos = wc.index.get_loc(week)
        for hz in HORIZONS:
            col = f"ret_{hz}w"
            if col in out.columns and pd.notna(row.get(col)):
                continue
            if pos + hz < len(wc):
                out.at[i, col] = round(float((wc.iloc[pos + hz] / wc.iloc[pos] - 1) * 100), 2)
    return out


def calibration(ledger: pd.DataFrame, horizon: int = 4) -> tuple[pd.DataFrame, dict]:
    """'AI가 60%라고 한 예측이 실제로 60% 맞았나' 표 + 요약(브라이어 점수 vs 기준선)."""
    pcol, rcol, bcol = f"p_up_{horizon}w", f"ret_{horizon}w", f"base_{horizon}w"
    if ledger is None or ledger.empty or rcol not in ledger:
        return pd.DataFrame(), {}
    d = ledger.dropna(subset=[pcol, rcol]).copy()
    if d.empty:
        return pd.DataFrame(), {"n": 0}
    d["hit"] = (d[rcol] > 0).astype(float)
    bins = [0, 40, 50, 60, 70, 101]
    labels = ["40% 미만", "40~50%", "50~60%", "60~70%", "70% 이상"]
    d["구간"] = pd.cut(d[pcol], bins=bins, labels=labels, right=False)
    table = (d.groupby("구간", observed=False)
               .agg(예측수=("hit", "size"), 예측확률평균=(pcol, "mean"), 실제상승비율=("hit", "mean"))
               .reset_index())
    table["예측확률평균"] = table["예측확률평균"].round(1)
    table["실제상승비율"] = (table["실제상승비율"] * 100).round(1)
    brier = float(((d[pcol] / 100 - d["hit"]) ** 2).mean())
    base = d[bcol].fillna(d[pcol]) / 100 if bcol in d else pd.Series(d["hit"].mean(), index=d.index)
    brier_base = float(((base - d["hit"]) ** 2).mean())
    direction_hit = float(((d[pcol] >= 50) == (d["hit"] == 1)).mean() * 100)
    return table, {"n": int(len(d)), "brier": brier, "brier_base": brier_base,
                   "direction_hit": direction_hit, "up_rate": float(d["hit"].mean() * 100)}


# ==========================================================================
# 11. 매수 · 매도 행동 신호 (규칙을 먼저 정하고, 과거 성적을 함께 보여 줌)
#   - 규칙은 결과를 보고 맞춘 값이 아니라 처음에 정한 단순한 기준입니다 (과최적화 방지).
#   - 신호는 '마감된 주봉'에서 조건이 처음 충족된 주에만 한 번 표시합니다.
# ==========================================================================
ACTION_RULES = {
    "buy": {"chart_min": 3, "weeks": 2, "macro_min": 2},
    "sell": {"chart_max": 1, "weeks": 2, "below_ma": True},
}
ACTION_RULE_TEXT = {
    "매수": "차트 신호 3점 이상이 2주 연속 + 거시 신호 2점 이상",
    "매도": "차트 신호 1점 이하가 2주 연속 + 금요일 종가가 20일선 아래",
}


def _lagged(series: pd.Series, n: int, step: int, how: str) -> pd.Series:
    """최근 n주 값의 최소/최대. step=1은 주봉(연속 행), step=5는 일봉 버전(5거래일 간격)."""
    if step == 1:
        r = series.rolling(n)
        return r.min() if how == "min" else r.max()
    lagged = pd.concat([series.shift(step * j) for j in range(n)], axis=1)
    out = lagged.min(axis=1) if how == "min" else lagged.max(axis=1)
    return out.where(lagged.notna().all(axis=1))


def action_signals(history: pd.DataFrame, rules: dict | None = None, step: int = 1) -> pd.DataFrame:
    """주별 행동 신호. action: '매수' / '매도' / '' (조건이 처음 켜진 주에만), state: 신호 이후 상태.
    step=5면 일봉 버전 기록(하루 한 줄)에서 'n주 연속'을 5거래일 간격으로 확인."""
    r = rules or ACTION_RULES
    b, s = r["buy"], r["sell"]
    out = history.copy()
    chart = out["chart_score"].astype(float)
    buy_on = (_lagged(chart, b["weeks"], step, "min") >= b["chart_min"]) & (out["macro_score"] >= b["macro_min"])
    above = out["above_ma20d"].map(lambda v: bool(v) if pd.notna(v) else True)
    sell_on = _lagged(chart, s["weeks"], step, "max") <= s["chart_max"]
    if s.get("below_ma", True):
        sell_on = sell_on & ~above
    out["buy_on"], out["sell_on"] = buy_on.fillna(False), sell_on.fillna(False)
    action, state, cur = [], [], ""
    prev_buy = prev_sell = False
    for bo, so in zip(out["buy_on"], out["sell_on"]):
        a = ""
        if bo and not prev_buy and cur != "매수":
            a, cur = "매수", "매수"
        elif so and not prev_sell and cur != "매도":
            a, cur = "매도", "매도"
        action.append(a)
        state.append(cur)
        prev_buy, prev_sell = bool(bo), bool(so)
    out["action"], out["state"] = action, state
    return out


def _action_stats(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
    rows = []
    for hz in HORIZONS:
        col = f"ret_{hz}w"
        all_ret = frame[col].dropna()
        g = frame.loc[frame["action"] == kind, col].dropna()
        good = (g > 0) if kind == "매수" else (g < 0)
        base_good = (all_ret > 0) if kind == "매수" else (all_ret < 0)
        rows.append({"기간": f"{hz}주 뒤", "신호 수": int(len(g)),
                     "적중률(%)": round(float(good.mean() * 100), 1) if len(g) else None,
                     "평소 확률(%)": round(float(base_good.mean() * 100), 1) if len(all_ret) else None,
                     "평균 수익(%)": round(float(g.mean()), 1) if len(g) else None,
                     "평소 평균(%)": round(float(all_ret.mean()), 1) if len(all_ret) else None})
    return pd.DataFrame(rows)


def action_backtest(sig: pd.DataFrame, test_weeks: int = TEST_WEEKS, fee_bps: float = 10) -> dict:
    """매수·매도 신호의 과거 적중률(학습/검증 분리) + '신호대로 했다면' 누적 수익."""
    h = sig[sig["chart_valid"] >= len(CHART_SIGNALS) - 1]
    if h.empty:
        return {}
    cut = h.index[-1] - pd.Timedelta(weeks=test_weeks)
    out = {"cutoff": cut, "start": h.index[0]}
    for name, part in (("train", h[h.index <= cut]), ("test", h[h.index > cut])):
        out[f"{name}_buy"] = _action_stats(part, "매수")
        out[f"{name}_sell"] = _action_stats(part, "매도")
    # 신호 전략: 매수 신호 다음 주부터 보유, 매도 신호 다음 주부터 현금 (처음엔 보유 상태로 시작)
    weekly_ret = h["close"].pct_change().fillna(0)
    pos = h["state"].map({"매수": 1.0, "매도": 0.0, "": 1.0}).shift(1).fillna(1.0)
    turn = pos.diff().abs().fillna(0)
    strat = (1 + pos * weekly_ret - turn * fee_bps / 10_000).cumprod()
    hold = (1 + weekly_ret).cumprod()

    def mdd(eq):
        return float(((eq / eq.cummax()) - 1).min() * 100)

    out["equity"] = pd.DataFrame({"신호대로": strat, "계속 보유": hold})
    out["summary"] = {"strategy": float((strat.iloc[-1] - 1) * 100), "hold": float((hold.iloc[-1] - 1) * 100),
                      "strategy_mdd": mdd(strat), "hold_mdd": mdd(hold),
                      "exposure": float(pos.mean() * 100), "trades": int((h["action"] != "").sum())}
    return out


# ==========================================================================
# 12. 유형별 추적 종목 (3배 · 2배 · 1배 ETF · 개별 종목은 결과를 섞지 않고 따로 봄)
# ==========================================================================
CATEGORIES = ["3배 ETF", "2배 ETF", "1배 ETF", "개별 종목"]
# 섹터 × 레버리지 격자. 섹터마다 (3배, 2배, 1배, 개별 종목들, 1배 ETF의 비교 지수)
#  - 레버리지 ETF·개별 종목의 비교 지수 = 같은 섹터의 1배 ETF
#  - 해당 레버리지 상품이 없는 섹터는 None (예: 에너지 3배는 상장폐지)
SECTOR_GRID = {
    "반도체": ("SOXL", "USD", "SOXX", ["NVDA", "AVGO", "MU", "MRVL"], "QQQ"),
    "나스닥100": ("TQQQ", "QLD", "QQQ", ["AAPL"], "SPY"),
    "S&P500": ("UPRO", "SSO", "SPY", ["BRK-B"], "IWM"),
    "기술": ("TECL", "ROM", "XLK", ["MSFT"], "SPY"),
    "금융": ("FAS", "UYG", "XLF", ["JPM"], "SPY"),
    "헬스케어": ("CURE", "RXL", "XLV", ["LLY"], "SPY"),
    "바이오": ("LABU", "BIB", "XBI", ["VRTX"], "SPY"),
    "소형주": ("TNA", "UWM", "IWM", ["CROX"], "SPY"),
    "산업재": ("DUSL", "UXI", "XLI", ["CAT"], "SPY"),
    "부동산": ("DRN", "URE", "XLRE", ["PLD"], "SPY"),
    "유틸리티": ("UTSL", "UPW", "XLU", ["NEE"], "SPY"),
    "에너지": (None, "ERX", "XLE", ["XOM"], "SPY"),
    "금광": (None, "NUGT", "GDX", ["NEM"], "SPY"),
}


def _build_universe(grid: dict) -> dict[str, tuple[str, str, str]]:
    uni = {}
    for sector, (x3, x2, x1, stocks, bench) in grid.items():
        for t, cat in ((x3, "3배 ETF"), (x2, "2배 ETF")):
            if t:
                uni[t] = (x1, cat, sector)
        uni[x1] = (bench, "1배 ETF", sector)
        for t in stocks:
            uni[t] = (x1, "개별 종목", sector)
    return uni


SIGNAL_UNIVERSE = _build_universe(SECTOR_GRID)      # 티커: (비교 지수, 유형, 섹터)
SECTORS = list(SECTOR_GRID)


def category_of(ticker: str) -> str:
    return SIGNAL_UNIVERSE.get(str(ticker).upper(), (None, "기타", "기타"))[1]


def sector_of(ticker: str) -> str:
    return SIGNAL_UNIVERSE.get(str(ticker).upper(), (None, "기타", "기타"))[2]


def partner_of(ticker: str, default: str = "SOXX") -> str:
    return SIGNAL_UNIVERSE.get(str(ticker).upper(), (default, None, None))[0]


def ticker_summary(sig: pd.DataFrame, ticker: str) -> dict:
    """한 종목의 매수 신호 과거 성적 요약 (유형별 비교표용). 최근 2년 검증 구간 따로."""
    bt = action_backtest(sig)
    if not bt:
        return {}
    row = {"종목": ticker, "섹터": sector_of(ticker), "유형": category_of(ticker)}
    for part, label in (("train", "학습"), ("test", "검증")):
        t = bt[f"{part}_buy"].set_index("기간")
        r = t.loc["4주 뒤"] if "4주 뒤" in t.index else None
        row[f"{label} 신호 수"] = int(r["신호 수"]) if r is not None else 0
        hit, base = (r["적중률(%)"], r["평소 확률(%)"]) if r is not None else (None, None)
        row[f"{label} 4주 적중률(%)"] = hit
        row[f"{label} 평소(%)"] = base
        row[f"{label} 차이(%p)"] = round(hit - base, 1) if hit is not None and base is not None else None
    sm = bt["summary"]
    row["신호대로 누적(%)"] = round(sm["strategy"], 1)
    row["보유 누적(%)"] = round(sm["hold"], 1)
    row["신호대로 MDD(%)"] = round(sm["strategy_mdd"], 1)
    row["보유 MDD(%)"] = round(sm["hold_mdd"], 1)
    return row


def ledger_by_category(ledger: pd.DataFrame, horizon: int = 4) -> pd.DataFrame:
    """실전 예측 장부를 유형별로 채점 (저장된 실제 수익률 사용)."""
    if ledger is None or ledger.empty:
        return pd.DataFrame()
    d = ledger.copy()
    d["유형"] = d["ticker"].map(category_of)
    rows = []
    for cat in CATEGORIES + ["기타"]:
        g = d[d["유형"] == cat]
        if g.empty:
            continue
        _, summ = calibration(g, horizon)
        rows.append({"유형": cat, "종목 수": int(g["ticker"].nunique()), "예측 수": int(len(g)),
                     "채점 수": summ.get("n", 0),
                     "방향 적중률(%)": round(summ["direction_hit"], 1) if summ.get("n") else None,
                     "브라이어": round(summ["brier"], 3) if summ.get("n") else None,
                     "평소 확률 브라이어": round(summ["brier_base"], 3) if summ.get("n") else None})
    return pd.DataFrame(rows)


def ledger_by_sector(ledger: pd.DataFrame, horizon: int = 4) -> pd.DataFrame:
    """실전 예측 장부를 섹터별로 채점."""
    if ledger is None or ledger.empty:
        return pd.DataFrame()
    d = ledger.copy()
    d["섹터"] = d["ticker"].map(sector_of)
    rows = []
    for sec in SECTORS + ["기타"]:
        g = d[d["섹터"] == sec]
        if g.empty:
            continue
        _, summ = calibration(g, horizon)
        rows.append({"섹터": sec, "예측 수": int(len(g)), "채점 수": summ.get("n", 0),
                     "방향 적중률(%)": round(summ["direction_hit"], 1) if summ.get("n") else None,
                     "브라이어": round(summ["brier"], 3) if summ.get("n") else None,
                     "평소 확률 브라이어": round(summ["brier_base"], 3) if summ.get("n") else None})
    return pd.DataFrame(rows)


def compare_tables(cmp_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """종목별 비교표 → 유형별 요약, 섹터별 요약, 섹터×유형 격자(검증 구간 차이)."""
    if cmp_df is None or cmp_df.empty:
        return {}
    agg = dict(종목수=("종목", "count"), 학습_차이=("학습 차이(%p)", "mean"), 검증_차이=("검증 차이(%p)", "mean"),
               신호대로=("신호대로 누적(%)", "median"), 보유=("보유 누적(%)", "median"),
               신호대로_MDD=("신호대로 MDD(%)", "median"), 보유_MDD=("보유 MDD(%)", "median"))
    names = {"학습_차이": "학습 차이(%p)", "검증_차이": "검증 차이(%p)", "신호대로": "신호대로 누적(%)",
             "보유": "보유 누적(%)", "신호대로_MDD": "신호대로 MDD(%)", "보유_MDD": "보유 MDD(%)"}
    by_cat = (cmp_df.groupby("유형").agg(**agg).round(1).reindex(CATEGORIES).dropna(how="all")
                    .reset_index().rename(columns=names))
    by_sec = (cmp_df.groupby("섹터").agg(**agg).round(1).reindex(SECTORS).dropna(how="all")
                    .reset_index().rename(columns=names))
    grid = (cmp_df.pivot_table(index="섹터", columns="유형", values="검증 차이(%p)", aggfunc="mean")
                  .reindex(index=SECTORS, columns=CATEGORIES).dropna(how="all").round(1))
    plus_share = float((cmp_df["검증 차이(%p)"].dropna() > 0).mean() * 100) if cmp_df["검증 차이(%p)"].notna().any() else float("nan")
    return {"by_cat": by_cat, "by_sec": by_sec, "grid": grid, "plus_share": plus_share}


# ==========================================================================
# 13. 매일 자동 점검 (비교 결과 스냅샷 · 실전 건강 상태)
# ==========================================================================
REPORT_TABLE = "valhalla_signal_reports"
REPORT_MAP = {"train_n": "학습 신호 수", "train_hit": "학습 4주 적중률(%)", "train_base": "학습 평소(%)",
              "train_diff": "학습 차이(%p)", "test_n": "검증 신호 수", "test_hit": "검증 4주 적중률(%)",
              "test_base": "검증 평소(%)", "test_diff": "검증 차이(%p)", "strat_ret": "신호대로 누적(%)",
              "hold_ret": "보유 누적(%)", "strat_mdd": "신호대로 MDD(%)", "hold_mdd": "보유 MDD(%)"}


def _num_or_none(v):
    try:
        f = float(v)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def report_row(sig: pd.DataFrame, ticker: str, date: str) -> dict | None:
    """매일 저장할 종목별 스냅샷 (ticker_summary + 이번 주 상태)."""
    summ = ticker_summary(sig, ticker)
    if not summ:
        return None
    last = sig.iloc[-1]
    row = {"date": date, "ticker": ticker, "sector": summ["섹터"], "category": summ["유형"],
           "chart_score": int(last["chart_score"]), "macro_score": int(last["macro_score"]), "state": last["state"] or ""}
    for key, label in REPORT_MAP.items():
        v = _num_or_none(summ.get(label))
        row[key] = int(v) if v is not None and key.endswith("_n") else v
    return row


def report_to_compare(rows: pd.DataFrame) -> pd.DataFrame:
    """저장된 스냅샷 → 화면의 비교표(ticker_summary) 형식."""
    if rows is None or rows.empty:
        return pd.DataFrame()
    df = rows.rename(columns={"ticker": "종목", "sector": "섹터", "category": "유형", **REPORT_MAP})
    keep = ["종목", "섹터", "유형"] + list(REPORT_MAP.values())
    return df[[c for c in keep if c in df.columns]]


def plus_share_trend(reports: pd.DataFrame) -> pd.DataFrame:
    """날짜별 '검증 구간에서 평소보다 나았던 종목 비율' 추이 (전체·유형별)."""
    if reports is None or reports.empty:
        return pd.DataFrame()
    d = reports.dropna(subset=["test_diff"]).copy()
    d["plus"] = (d["test_diff"] > 0).astype(float) * 100
    total = d.groupby("date")["plus"].mean().rename("전체")
    by_cat = d.pivot_table(index="date", columns="category", values="plus", aggfunc="mean")
    out = pd.concat([total, by_cat.reindex(columns=[c for c in CATEGORIES if c in by_cat.columns])], axis=1)
    out.index = pd.to_datetime(out.index)
    return out.sort_index().round(1)


def live_health(ledger: pd.DataFrame, horizon: int = 4, min_n: int = 20) -> list[dict]:
    """실전 예측의 유형별 건강 상태: 표본 부족 / 정상(평소 확률보다 나음) / 주의(못함)."""
    out = []
    if ledger is None or ledger.empty:
        return out
    d = ledger.copy()
    d["유형"] = d["ticker"].map(category_of)
    for cat in CATEGORIES:
        g = d[d["유형"] == cat]
        _, summ = calibration(g, horizon) if not g.empty else (None, {})
        n = summ.get("n", 0) if summ else 0
        if n < min_n:
            status, msg = "표본 부족", f"채점 {n}건 / 판단에는 {min_n}건 이상 필요"
        elif summ["brier"] < summ["brier_base"]:
            status, msg = "정상", f"채점 {n}건 · 평소 확률보다 정확 (브라이어 {summ['brier']:.3f} < {summ['brier_base']:.3f})"
        else:
            status, msg = "주의", f"채점 {n}건 · 평소 확률보다 부정확 (브라이어 {summ['brier']:.3f} ≥ {summ['brier_base']:.3f})"
        out.append({"유형": cat, "상태": status, "설명": msg, "n": n})
    return out



# ==========================================================================
# 14. 규칙 개선 장치 (후보 규칙을 시험해서 '확실히 나을 때만' 교체 제안)
#   1) 후보 규칙 = 지금 규칙의 숫자를 조금씩 바꾼 조합
#   2) 학습 구간(최근 2년 제외)으로만 가장 좋은 후보 1개를 고름
#   3) 고를 때 쓰지 않은 최근 2년(검증 구간)에서 지금 규칙보다 분명히 나을 때만 '제안'
#   4) 적용은 사람이 화면에서 승인 → 버전 기록
# ==========================================================================
RULE_TABLE = "valhalla_signal_rules"
ADOPT_MIN = {"plus_share_gain": 10.0, "diff_gain": 3.0, "min_signals": 30, "mdd_slack": 5.0, "min_weeks": 8}


def rule_text(rules: dict | None = None) -> dict[str, str]:
    r = rules or ACTION_RULES
    b, s = r["buy"], r["sell"]
    macro = f" + 거시 신호 {b['macro_min']}점 이상" if b.get("macro_min", 0) > 0 else ""
    ma = " + 금요일 종가가 20일선 아래" if s.get("below_ma", True) else ""
    return {"매수": f"차트 신호 {b['chart_min']}점 이상이 {b['weeks']}주 연속{macro}",
            "매도": f"차트 신호 {s['chart_max']}점 이하가 {s['weeks']}주 연속{ma}"}


def normalize_rules(rules: dict | None) -> dict:
    base = {"buy": dict(ACTION_RULES["buy"]), "sell": dict(ACTION_RULES["sell"])}
    for side in ("buy", "sell"):
        base[side].update({k: v for k, v in ((rules or {}).get(side) or {}).items() if k in base[side]})
    return base


def candidate_rules() -> list[dict]:
    out = []
    for cmin in (2, 3, 4, 5):
        for bw in (1, 2, 3):
            for mmin in (0, 1, 2, 3):
                for smax in (0, 1, 2):
                    for sw in (1, 2, 3):
                        for below in (True, False):
                            out.append({"buy": {"chart_min": cmin, "weeks": bw, "macro_min": mmin},
                                        "sell": {"chart_max": smax, "weeks": sw, "below_ma": below}})
    return out


def _rule_key(rules: dict) -> tuple:
    r = normalize_rules(rules)
    return tuple(sorted(r["buy"].items())) + tuple(sorted(r["sell"].items()))


def evaluate_rule(histories: dict[str, pd.DataFrame], rules: dict, part: str = "train") -> dict:
    """여러 종목에 같은 규칙을 적용한 성적. part = 'train'(최근 2년 제외) 또는 'test'(최근 2년)."""
    diffs, signals, mdds, rets, holds, weeks = [], 0, [], [], [], set()
    for _, hist in histories.items():
        if hist is None or hist.empty:
            continue
        sig = action_signals(hist, rules)
        bt = action_backtest(sig)
        if not bt:
            continue
        buys = sig.index[(sig["action"] == "매수") & sig["ret_4w"].notna()]
        weeks.update(buys[buys > bt["cutoff"]] if part == "test" else buys[buys <= bt["cutoff"]])
        t = bt[f"{part}_buy"].set_index("기간")
        if "4주 뒤" not in t.index:
            continue
        r = t.loc["4주 뒤"]
        if r["신호 수"] > 0 and r["적중률(%)"] is not None and r["평소 확률(%)"] is not None:
            diffs.append(float(r["적중률(%)"]) - float(r["평소 확률(%)"]))
            signals += int(r["신호 수"])
        sm = bt["summary"]
        mdds.append(sm["strategy_mdd"])
        rets.append(sm["strategy"])
        holds.append(sm["hold"])
    if not diffs:
        return {"n_tickers": 0, "signals": 0, "weeks": 0, "avg_diff": None, "plus_share": None,
                "median_mdd": None, "median_ret": None, "median_hold": None}
    d = np.array(diffs)
    return {"n_tickers": int(len(d)), "signals": int(signals), "weeks": int(len(weeks)),
            "avg_diff": round(float(d.mean()), 2),
            "plus_share": round(float((d > 0).mean() * 100), 1),
            "median_mdd": round(float(np.median(mdds)), 1) if mdds else None,
            "median_ret": round(float(np.median(rets)), 1) if rets else None,
            "median_hold": round(float(np.median(holds)), 1) if holds else None}


def _train_score(ev: dict, min_signals: int, min_weeks: int = 0) -> float:
    """학습 구간 점수: 평균 차이 + 평소보다 나은 종목 비율 (신호가 너무 적거나 몰려 있으면 탈락)."""
    if not ev or ev["avg_diff"] is None or ev["signals"] < min_signals or ev.get("weeks", 0) < min_weeks:
        return -1e9
    return ev["avg_diff"] + (ev["plus_share"] - 50) * 0.2


def review_rules(histories: dict[str, pd.DataFrame], current: dict, candidates: list[dict] | None = None,
                 thresholds: dict | None = None, progress=None) -> dict:
    """규칙 점검: 학습 구간으로 최고 후보 1개 선택 → 검증 구간에서 지금 규칙보다 확실히 나을 때만 adopt=True."""
    th = {**ADOPT_MIN, **(thresholds or {})}
    current = normalize_rules(current)
    cands = candidates if candidates is not None else candidate_rules()
    min_train_signals = th["min_signals"] * 3
    best, best_score, best_train = None, -1e9, None
    for i, cand in enumerate(cands):
        if _rule_key(cand) == _rule_key(current):
            continue
        ev = evaluate_rule(histories, cand, "train")
        sc = _train_score(ev, min_train_signals, th["min_weeks"] * 3)
        if sc > best_score:
            best, best_score, best_train = cand, sc, ev
        if progress:
            progress(i + 1, len(cands))
    cur_train = evaluate_rule(histories, current, "train")
    cur_test = evaluate_rule(histories, current, "test")
    result = {"current": current, "current_train": cur_train, "current_test": cur_test,
              "candidate": best, "candidate_train": best_train, "candidate_test": None,
              "adopt": False, "reasons": [], "thresholds": th}
    if best is None:
        result["reasons"].append("조건을 만족하는 후보가 없습니다")
        return result
    cand_test = evaluate_rule(histories, best, "test")
    result["candidate_test"] = cand_test
    reasons, ok = [], True
    if cand_test["avg_diff"] is None or cur_test["avg_diff"] is None:
        return {**result, "reasons": ["검증 구간 신호가 없어 판단할 수 없습니다"]}
    if cand_test["signals"] < th["min_signals"]:
        ok = False
        reasons.append(f"검증 구간 신호 {cand_test['signals']}건 < {th['min_signals']}건")
    if cand_test.get("weeks", 0) < th["min_weeks"]:
        ok = False
        reasons.append(f"신호가 난 서로 다른 주 {cand_test.get('weeks', 0)}주 < {th['min_weeks']}주 (몇 번의 순간에 몰림)")
    gain_share = cand_test["plus_share"] - cur_test["plus_share"]
    gain_diff = cand_test["avg_diff"] - cur_test["avg_diff"]
    if gain_share < th["plus_share_gain"]:
        ok = False
        reasons.append(f"평소보다 나은 종목 비율 개선 {gain_share:+.1f}%p < +{th['plus_share_gain']:.0f}%p")
    if gain_diff < th["diff_gain"]:
        ok = False
        reasons.append(f"평균 적중률 차이 개선 {gain_diff:+.1f}%p < +{th['diff_gain']:.0f}%p")
    if (cand_test["median_mdd"] is not None and cur_test["median_mdd"] is not None
            and cand_test["median_mdd"] < cur_test["median_mdd"] - th["mdd_slack"]):
        ok = False
        reasons.append(f"최대 낙폭 악화 {cand_test['median_mdd']:.0f}% vs {cur_test['median_mdd']:.0f}%")
    if cand_test["plus_share"] < 50:
        ok = False
        reasons.append(f"후보도 평소보다 나은 종목이 절반 미만 ({cand_test['plus_share']:.0f}%)")
    result["adopt"] = ok
    result["reasons"] = reasons or [f"검증 구간에서 종목 비율 {gain_share:+.1f}%p, 평균 차이 {gain_diff:+.1f}%p 개선"]
    return result


# ---- 규칙 저장소 (Supabase 클라이언트를 받아 사용: 앱·자동 실행 공용) ----
def _rows(resp) -> list[dict]:
    return list(getattr(resp, "data", None) or [])


def load_active_rule(sb) -> tuple[int, dict]:
    """활성 규칙 (없으면 기본 규칙을 v1로 등록)."""
    rows = _rows(sb.table(RULE_TABLE).select("*").eq("status", "active").execute())
    if rows:
        row = sorted(rows, key=lambda r: r["version"])[-1]
        params = row["params"] if isinstance(row["params"], dict) else __import__("json").loads(row["params"])
        return int(row["version"]), normalize_rules(params)
    sb.table(RULE_TABLE).insert({"version": 1, "status": "active", "params": normalize_rules(ACTION_RULES),
                                 "reason": "처음 정한 기본 규칙"}).execute()
    return 1, normalize_rules(ACTION_RULES)


def pending_proposal(sb) -> dict | None:
    rows = _rows(sb.table(RULE_TABLE).select("*").eq("status", "proposed").execute())
    return sorted(rows, key=lambda r: r["id"])[-1] if rows else None


def rule_history(sb) -> list[dict]:
    return sorted(_rows(sb.table(RULE_TABLE).select("*").execute()), key=lambda r: r["id"])


def save_proposal(sb, result: dict) -> int:
    hist = rule_history(sb)
    version = max([int(r["version"]) for r in hist] or [1]) + 1
    ev = {k: result.get(k) for k in ("current_train", "current_test", "candidate_train", "candidate_test", "thresholds")}
    sb.table(RULE_TABLE).insert({"version": version, "status": "proposed", "params": normalize_rules(result["candidate"]),
                                 "reason": " · ".join(result["reasons"]), "evaluation": ev}).execute()
    return version


MAX_CHALLENGERS = 3


def decide_proposal(sb, proposal_id: int, decision, now_iso: str) -> None:
    """decision: True/'accept'(챔피언으로) · False/'reject'(거절) · 'challenge'(도전자로 경쟁) · 'retire'(경쟁 종료)."""
    decision = {True: "accept", False: "reject"}.get(decision, decision)
    old_versions = []
    if decision == "accept":
        for row in _rows(sb.table(RULE_TABLE).select("*").eq("status", "active").execute()):
            old_versions.append(int(row["version"]))
            sb.table(RULE_TABLE).update({"status": "retired", "decided_at": now_iso}).eq("id", row["id"]).execute()
    status = {"accept": "active", "reject": "rejected", "challenge": "challenger", "retire": "retired"}[decision]
    sb.table(RULE_TABLE).update({"status": status, "decided_at": now_iso}).eq("id", proposal_id).execute()
    if decision == "accept" and old_versions:
        # 경기장 챔피언이 옛 대표 규칙이었다면 새 대표 규칙이 자리를 이어받음
        try:
            new = _rows(sb.table(RULE_TABLE).select("version").eq("id", proposal_id).execute())
            cur = _rows(sb.table(CHAMPION_TABLE).select("*").eq("status", "champion").execute())
            if new and cur and cur[0]["player"] in {f"rule_v{v}" for v in old_versions}:
                crown_champion(sb, f"rule_v{new[0]['version']}",
                               f"대표 규칙 교체로 이어받음 (v{old_versions[0]} → v{new[0]['version']})", now_iso)
        except Exception:
            pass


def load_challengers(sb) -> list[tuple[int, dict]]:
    out = []
    for row in sorted(_rows(sb.table(RULE_TABLE).select("*").eq("status", "challenger").execute()),
                      key=lambda r: r["version"]):
        params = row["params"] if isinstance(row["params"], dict) else __import__("json").loads(row["params"])
        out.append((int(row["version"]), normalize_rules(params)))
    return out


# ---- 챔피언 vs 도전자: 실전 신호 기록·채점 ----
RULE_SIGNAL_TABLE = "valhalla_rule_signals"
PROMOTE_MIN = {"graded": 20, "weeks": 8, "hit_gain": 10.0}


def live_rule_row(sig: pd.DataFrame, ticker: str, version: int) -> dict | None:
    """가장 최근 마감 주에 이 규칙의 신호가 났으면 기록할 행."""
    if sig is None or sig.empty or not sig["action"].iloc[-1]:
        return None
    return {"rule_version": int(version), "ticker": ticker, "week": sig.index[-1].strftime("%Y-%m-%d"),
            "action": sig["action"].iloc[-1], "close": round(float(sig["close"].iloc[-1]), 4)}


def rule_competition(live: pd.DataFrame, versions: dict[int, str] | None = None) -> pd.DataFrame:
    """규칙 버전별 실전 성적. 매수 적중 = 4주 뒤 상승, 매도 적중 = 4주 뒤 하락."""
    if live is None or live.empty:
        return pd.DataFrame()
    rows = []
    for v, g in live.groupby("rule_version"):
        buy, sell = g[g["action"] == "매수"], g[g["action"] == "매도"]
        bg, sg = buy.dropna(subset=["ret_4w"]), sell.dropna(subset=["ret_4w"])
        rows.append({"버전": int(v), "역할": (versions or {}).get(int(v), ""),
                     "매수 신호": int(len(buy)), "매수 채점": int(len(bg)), "매수 신호 주 수": int(bg["week"].nunique()),
                     "매수 적중률(%)": round(float((bg["ret_4w"] > 0).mean() * 100), 1) if len(bg) else None,
                     "매수 뒤 4주 평균(%)": round(float(bg["ret_4w"].mean()), 2) if len(bg) else None,
                     "매도 신호": int(len(sell)), "매도 채점": int(len(sg)),
                     "매도 적중률(%)": round(float((sg["ret_4w"] < 0).mean() * 100), 1) if len(sg) else None,
                     "매도 뒤 4주 평균(%)": round(float(sg["ret_4w"].mean()), 2) if len(sg) else None})
    return pd.DataFrame(rows).sort_values("버전").reset_index(drop=True)


def promotion_verdicts(table: pd.DataFrame, champion: int, th: dict | None = None) -> dict[int, str]:
    """도전자별 판정: 표본 부족 / 승격 추천 / 열세 / 접전."""
    th = {**PROMOTE_MIN, **(th or {})}
    out = {}
    if table is None or table.empty:
        return out
    t = table.set_index("버전")
    champ_hit = t.loc[champion, "매수 적중률(%)"] if champion in t.index else None
    for v, r in t.iterrows():
        if v == champion:
            continue
        if r["매수 채점"] < th["graded"] or r["매수 신호 주 수"] < th["weeks"]:
            out[v] = f"표본 부족 (매수 채점 {r['매수 채점']}건 · {r['매수 신호 주 수']}주 / 필요 {th['graded']}건 · {th['weeks']}주)"
        elif champ_hit is None or pd.isna(champ_hit):
            out[v] = "챔피언 채점 기록이 없어 비교 대기"
        elif r["매수 적중률(%)"] >= champ_hit + th["hit_gain"]:
            out[v] = f"승격 추천 (매수 적중률 {r['매수 적중률(%)']:.0f}% vs 챔피언 {champ_hit:.0f}%)"
        elif r["매수 적중률(%)"] <= champ_hit - th["hit_gain"]:
            out[v] = f"열세 (매수 적중률 {r['매수 적중률(%)']:.0f}% vs 챔피언 {champ_hit:.0f}%) · 경쟁 종료 고려"
        else:
            out[v] = f"접전 (매수 적중률 {r['매수 적중률(%)']:.0f}% vs 챔피언 {champ_hit:.0f}%)"
    return out


# ==========================================================================
# 15. 선수 경기장: 모든 선수가 매주 종목별 '비중(0~1)'을 내고, 다음 주 수익률로 똑같이 채점
#   선수: 규칙(챔피언·도전자) · 추세 필터 · 변동성 조절 · 그냥 보유 · AI 위원회(Claude) · 앙상블
# ==========================================================================
POSITION_TABLE = "valhalla_positions"
MINUTES_TABLE = "valhalla_council_minutes"
COUNCIL_TICKERS = ["SOXL", "USD", "SOXX", "NVDA", "AVGO", "MRVL", "MU", "TQQQ", "QQQ", "SPY"]
BASE_PLAYERS = {"trend200": "추세 필터", "voltarget": "변동성 조절", "hold": "그냥 보유"}
LIVE_ONLY = {"ai_council": "AI 위원회", "ensemble": "앙상블"}
REBOUND_PLAYERS = {"rebound_base": "과거 확률 (기준)", "macro_check": "거시 체크리스트", "exp_v3": "🧪 실험 v3 (도전 규칙 매수 + 대표 규칙 매도)"}
ENSEMBLE_RULES = {"min_weeks": 20, "lookback": 26, "cap": 0.5, "shrink": 0.5}


H_PLAYERS = {"h_reserve": "H안 대기금 (한 번에 · 이전 v2027.1)", "h_reserve20": "H안 대기금 (20일 분할 · 지금 규칙)"}


def h_reserve_positions(index: pd.DatetimeIndex, sox_close: pd.Series, days: int = 1, fast: int = 50, slow: int = 200) -> pd.Series:
    """H안 대기금 비중 (SOXL): 반도체 지수 추세 켜짐 → 한 번에(days=1) 또는 days거래일에 나눠 100%까지, 꺼짐 → 0%.
    일봉으로 계산해서 금요일 값으로 주별 비중."""
    on = trend_signal(sox_close.dropna(), fast, slow)
    w, out = 0.0, []
    for v in on.values:
        w = min(1.0, w + 1.0 / max(1, days)) if v else 0.0
        out.append(w)
    return pd.Series(out, index=on.index).resample("W-FRI").last().reindex(index)


def player_label(pid: str) -> str:
    if pid.startswith("rule_v"):
        return f"규칙 {pid[5:]}"
    if pid.startswith("agent_"):
        return AGENT_PLAYERS.get(pid, {}).get("label") or f"🤖 AI 요원 {pid[6:]}위"
    return {**BASE_PLAYERS, **TECHNIQUE_PLAYERS, **LIVE_ONLY, **REBOUND_PLAYERS, **H_PLAYERS}.get(pid, pid)


def rule_positions(sig: pd.DataFrame) -> pd.Series:
    """규칙 신호 → 주별 비중 (매수 이후 1, 매도 이후 0, 첫 신호 전에는 보유 1)."""
    return sig["state"].map({"매수": 1.0, "매도": 0.0}).fillna(1.0)


def trend_positions(index: pd.DatetimeIndex, ref_daily: pd.DataFrame | None, ma: int = 200) -> pd.Series:
    """기준 지수 금요일 종가가 200일선 위면 1, 아래면 0 (기준 지수가 없으면 NaN)."""
    if ref_daily is None or ref_daily.empty:
        return pd.Series(np.nan, index=index)
    c = ref_daily["Close"]
    above = (c > c.rolling(ma).mean()).where(c.rolling(ma).mean().notna())
    return above.resample("W-FRI").last().reindex(index).astype(float)


def vol_positions(index: pd.DatetimeIndex, daily: pd.DataFrame, window: int = 20, base: int = 252) -> pd.Series:
    """변동성 조절: 비중 = 평소(1년 중앙값) 변동성 ÷ 최근 20일 변동성 (0~1). 평소보다 출렁이면 그만큼 줄임."""
    r = daily["Close"].pct_change()
    vol = r.rolling(window).std()
    normal = vol.rolling(base, min_periods=base // 2).median()
    pos = (normal / vol).clip(0, 1).where(normal.notna() & (vol > 0))
    return pos.resample("W-FRI").last().reindex(index)


# ---- 매매기법 연구소 선수들 (SOXL 매매기법 연구소 백테스트 엔진을 그대로 옮김) ----
#  일봉으로 계좌를 굴리고, 매주 금요일 종가 기준 '투자 비중(주식 평가액 ÷ 계좌 총액)'을 비중으로 냄.
#  분할매수 기법은 레버리지 ETF용이라 3배·2배 ETF에만 적용.
TECHNIQUE_PLAYERS = {"inf_mine": "① 내 방식 (40분할)", "inf_v2": "② V2형 (별지점)",
                     "inf_v2_safe": "④ V2+손절+200일선", "rebal50": "⑥ 50:50 리밸런싱",
                     "charles": "찰스 SOXL 시스템"}
TECHNIQUE_CATEGORIES = ("3배 ETF", "2배 ETF")
TECHNIQUE_START = "2016-01-01"
_FEE = 0.001


class _Acct:
    def __init__(self, cash):
        self.cash, self.sh, self.cost = cash, 0.0, 0.0

    @property
    def avg(self):
        return self.cost / self.sh if self.sh > 0 else 0.0

    def buy(self, px, usd):
        usd = min(usd, self.cash)
        if usd <= 1:
            return 0.0
        q = usd / (px * (1 + _FEE))
        self.cash -= q * px * (1 + _FEE); self.sh += q; self.cost += q * px * (1 + _FEE)
        return q

    def sell(self, px, q):
        q = min(q, self.sh)
        if q <= 1e-9:
            return 0.0
        c = self.avg * q
        self.cash += q * px * (1 - _FEE); self.sh -= q; self.cost -= c
        if self.sh < 1e-9:
            self.sh, self.cost = 0.0, 0.0
        return q

    def exposure(self, px):
        v = self.cash + self.sh * px
        return self.sh * px / v if v > 0 else 0.0


def _ohlc(daily: pd.DataFrame) -> pd.DataFrame:
    c = daily["Close"].astype(float)
    df = pd.DataFrame({"close": c,
                       "open": daily["Open"].astype(float) if "Open" in daily else c,
                       "high": daily["High"].astype(float) if "High" in daily else c}).dropna(subset=["close"])
    df["open"] = df["open"].fillna(df["close"]); df["high"] = df["high"].fillna(df["close"])
    df["ma200"] = df["close"].rolling(200).mean()
    return df


def infinite_exposure(daily: pd.DataFrame, splits: int = 40, target: float = 0.10, star: bool = False,
                      quarter_cut: bool = False, trend_filter: bool = False, start: str = TECHNIQUE_START) -> pd.Series:
    """무한매수법 계열 (연구소 엔진과 같은 규칙). 반환: 날짜별 투자 비중(0~1)."""
    df = _ohlc(daily)
    df = df[df.index >= pd.Timestamp(start)]
    a, T, unit, out = _Acct(10_000.0), 0.0, None, []
    for date, r in df.iterrows():
        px = r.close
        if a.sh == 0:
            T = 0
            if trend_filter and (np.isnan(r.ma200) or px < r.ma200):
                out.append(0.0); continue
            unit = a.cash / splits
        if a.sh > 0:
            lim = a.avg * (1 + target)
            fill = r.open if r.open >= lim else (lim if r.high >= lim else None)
            if fill:
                a.sell(fill, a.sh); T = 0
                out.append(a.exposure(px)); continue
            if star:
                sp = a.avg * (1 + target - T / 2 / 100 * (40 / splits))
                if px >= sp and T > 0:
                    a.sell(px, a.sh / 4); T *= 0.75
        if T < splits - 0.5 and a.cash > 1:
            if a.sh == 0:
                a.buy(px, unit); T += 1
            elif star:
                sp = a.avg * (1 + target - T / 2 / 100 * (40 / splits))
                n = 0.0
                if px <= a.avg:
                    a.buy(px, unit / 2); n += .5
                if px <= sp:
                    a.buy(px, unit / 2); n += .5
                T += n
            elif px <= a.avg * 1.05:
                a.buy(px, unit); T += 1
        elif a.sh > 0 and quarter_cut:
            a.sell(px, a.sh / 4); T *= 0.75
            unit = a.cash / (splits - T) if splits - T > 0 else unit
        out.append(a.exposure(px))
    return pd.Series(out, index=df.index, dtype=float)


def rebalance_exposure(daily: pd.DataFrame, w: float = 0.5, band: float = 0.10, every: int = 10,
                       start: str = TECHNIQUE_START) -> pd.Series:
    """고정 비중 리밸런싱: 2주마다 비중이 ±10% 넘게 벗어나면 50%로 맞춤."""
    df = _ohlc(daily)
    df = df[df.index >= pd.Timestamp(start)]
    a, out = _Acct(10_000.0), []
    for i, (date, r) in enumerate(df.iterrows()):
        v = a.cash + a.sh * r.close
        if i == 0:
            a.buy(r.close, v * w)
        elif i % every == 0:
            cur = a.sh * r.close / v
            if abs(cur - w) > band * w:
                diff = v * w - a.sh * r.close
                if diff > 0:
                    a.buy(r.close, diff)
                else:
                    a.sell(r.close, -diff / r.close)
        out.append(a.exposure(r.close))
    return pd.Series(out, index=df.index, dtype=float)


def _wilder_rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


CHARLES_RULES = {"ma": 200, "band": 2.0, "vol_out": 45.0, "vol_in": 30.0, "hot_trim": 25.0, "hot_back": 12.0,
                 "cap": 0.70, "fast": 20, "slope": 5, "st_band": 1.0, "st_pct": 0.25, "rsi_len": 14,
                 "rsi_low": 25.0, "rsi_back": 32.0, "rsi_exit": 55.0, "rb_max": 10, "rb_stop": 15.0,
                 "rb_pct": 0.15, "vol_len": 20}


def charles_exposure(daily: pd.DataFrame, sig_daily: pd.DataFrame | None, rules: dict | None = None) -> pd.Series:
    """찰스 SOXL 시스템 v5 (TradingView 공개 스크립트) 이식. 반환: 날짜별 보유 비중(신호 다음 날 종가 체결).
    큰 규칙: 신호 지수가 200일선 +2% 위·변동성 낮으면 70% 보유, 과열(+25%)이면 35%, 깨지면 0.
    큰 규칙이 쉴 때만 단기 1(20일선 위·상승 → 25%)과 단기 2(RSI 25 아래→32 회복 → 15%, 최대 10일)."""
    th = {**CHARLES_RULES, **(rules or {})}
    close = daily["Close"].astype(float).dropna()
    sig = (sig_daily["Close"].astype(float) if sig_daily is not None and not sig_daily.empty else close)
    sig = sig.reindex(close.index.union(sig.index)).ffill().reindex(close.index)
    s_ma = sig.rolling(th["ma"]).mean()
    dist = (sig / s_ma - 1) * 100
    s_vol = np.log(sig / sig.shift(1)).rolling(th["vol_len"]).std(ddof=0) * np.sqrt(252) * 100
    s_fast = sig.rolling(th["fast"]).mean()
    s_fast_prev = s_fast.shift(th["slope"])
    f_dist = (sig / s_fast - 1) * 100
    rsi = _wilder_rsi(close, th["rsi_len"])
    cross_up = (rsi > th["rsi_back"]) & (rsi.shift(1) <= th["rsi_back"])
    rsi_low5 = rsi.rolling(5).min().shift(1)
    trend_on = vol_off = hot = st_on = rb_on = False
    rb_bars, rb_entry, raw = 0, np.nan, []
    for i in range(len(close)):
        d, v, fd, px = dist.iloc[i], s_vol.iloc[i], f_dist.iloc[i], close.iloc[i]
        if pd.notna(d):
            if d > th["band"]:
                trend_on = True
            if d < -th["band"]:
                trend_on = False
            if d > th["hot_trim"]:
                hot = True
            if d < th["hot_back"]:
                hot = False
        if pd.notna(v):
            if v > th["vol_out"]:
                vol_off = True
            if v < th["vol_in"]:
                vol_off = False
        main = 0.0 if (not trend_on or vol_off) else (0.5 if hot else 1.0)
        main *= th["cap"]
        if pd.notna(fd) and pd.notna(s_fast_prev.iloc[i]):
            if fd > th["st_band"] and s_fast.iloc[i] > s_fast_prev.iloc[i]:
                st_on = True
            if fd < -th["st_band"]:
                st_on = False
        else:
            st_on = False
        trig = bool(cross_up.iloc[i]) and pd.notna(rsi_low5.iloc[i]) and rsi_low5.iloc[i] < th["rsi_low"]
        if not rb_on and trig:
            rb_on, rb_bars, rb_entry = True, 0, px
        elif rb_on:
            rb_bars += 1
            if rsi.iloc[i] > th["rsi_exit"] or rb_bars >= th["rb_max"] or px <= rb_entry * (1 - th["rb_stop"] / 100):
                rb_on = False
        sub = ((th["st_pct"] if st_on else 0.0) + (th["rb_pct"] if rb_on else 0.0)) if main == 0 else 0.0
        raw.append(min(1.0, main + sub))
    return pd.Series(raw, index=close.index).shift(1).fillna(0.0)   # 신호 다음 날 종가 체결


# ---- AI 요원 선수: 훈련된 유전자 그대로 (원칙을 덮어씌우지 않음) ----
#  simulate()와 같은 규칙: t일 주문은 t-1일 지표로 결정, 지정가 매수(전일 종가×(1-할인)), 평단×(1+목표) 지정가 매도,
#  1회분 = 예산 ÷ 분할 × 공포 매수배수(최대 3배), 분할 횟수·잔여 현금 한도. 매도하면 사이클 새로 시작.
AGENT_PLAYERS: dict[str, dict] = {}


def set_agents(models: list[dict], top: int = 3) -> None:
    """앱·자동 점검이 DB의 요원(순위순)을 선수로 등록. pid = agent_<순위>."""
    AGENT_PLAYERS.clear()
    for m in sorted(models or [], key=lambda m: int(m.get("rank") or 99))[:top]:
        r = int(m.get("rank") or 0)
        AGENT_PLAYERS[f"agent_{r}"] = {"genes": pad_genes(m.get("genes") or []), "label": f"🤖 AI 요원 {r}위",
                                       "ticker": str(m.get("ticker") or "SOXL").upper(),
                                       "trained_at": m.get("trained_at"), "years": m.get("years")}


def agents_for(ticker: str | None) -> dict[str, dict]:
    return {k: v for k, v in AGENT_PLAYERS.items() if ticker and v["ticker"] == str(ticker).upper()}


def agent_exposure(daily: pd.DataFrame, genes, start: str = TECHNIQUE_START, capital: float = 10_000.0,
                   fee: float = _FEE) -> pd.Series:
    """AI 요원 한 명의 날짜별 투자 비중(주식 평가액 ÷ 계좌 총액)."""
    d = daily.dropna(subset=["Close"])
    feats = compute_features(d["Close"], d["Volume"] if "Volume" in d else pd.Series(1.0, index=d.index))
    o = (d["Open"] if "Open" in d else d["Close"]).fillna(d["Close"]).to_numpy(float)
    h = (d["High"] if "High" in d else d["Close"]).fillna(d["Close"]).to_numpy(float)
    l = (d["Low"] if "Low" in d else d["Close"]).fillna(d["Close"]).to_numpy(float)
    c = d["Close"].to_numpy(float)
    g = pad_genes(genes)
    first = int(np.searchsorted(d.index.values, np.datetime64(pd.Timestamp(start))))
    first = max(first, 21)
    cash, qty, cost, buys = capital, 0.0, 0.0, 0
    out = np.full(len(c), np.nan)
    for t in range(first, len(c)):
        p = {k: float(v[0]) for k, v in action_params(g, feats[t - 1]).items()}
        sold = False
        if qty > 1e-12:
            target = cost / qty * (1 + p["target_r"] / 100)
            if h[t] >= target:
                cash += qty * max(target, o[t]) * (1 - fee)
                qty = cost = 0.0
                buys, sold = 0, True
        limit = c[t - 1] * (1 - p["discount"] / 100)
        amount = min(capital / p["split"] * p["buy_mult"], cash)
        if not sold and buys < p["split"] and amount >= 1.0 and l[t] <= limit:
            fill = min(limit, o[t])
            qty += amount * (1 - fee) / fill
            cost += amount
            cash -= amount
            buys += 1
        eq = cash + qty * c[t]
        out[t] = qty * c[t] / eq if eq > 0 else 0.0
    return pd.Series(out, index=d.index)


def agent_segments(meta: dict, today: pd.Timestamp | None = None) -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    """요원 성적을 나눠 볼 구간: 훈련 전(본 적 없는 과거) / 훈련에 쓴 기간 / 훈련 뒤(실전)."""
    today = today or pd.Timestamp.today().normalize()
    try:
        tr = pd.Timestamp(meta.get("trained_at"))
    except Exception:
        tr = pd.NaT
    if pd.isna(tr):
        return [("전체", pd.Timestamp(TECHNIQUE_START), today)]
    yrs = float(meta.get("years") or 5)
    t0 = tr - pd.DateOffset(days=int(yrs * 365.25))
    segs = [("훈련 전 (본 적 없는 과거)", pd.Timestamp(TECHNIQUE_START), t0), ("훈련에 쓴 기간", t0, tr)]
    if today > tr:
        segs.append(("훈련 뒤 (실전)", tr, today))
    return segs


def segment_compare(positions: pd.DataFrame, close: pd.Series, pids: list[str],
                    segments: list[tuple[str, pd.Timestamp, pd.Timestamp]], fee_bps: float = 10) -> pd.DataFrame:
    """같은 구간·같은 잣대(주별 비중 × 다음 주 수익률)로 선수 비교."""
    rows = []
    for name, a, b in segments:
        m = (positions.index >= a) & (positions.index < b)
        if m.sum() < 12:
            continue
        bt = backtest_players(positions.loc[m, [p for p in pids if p in positions]], close[m], test_weeks=0, fee_bps=fee_bps)
        for _, r in bt.iterrows():
            rows.append({"구간": f"{name} {a:%Y-%m}~{b:%Y-%m}", "선수": r["선수"], "id": r["id"],
                         "누적(%)": r["전체 누적(%)"], "연평균(%)": r["연평균(%)"], "MDD(%)": r["전체 MDD(%)"],
                         "칼마": r["칼마"], "평균 비중(%)": r["평균 비중(%)"], "주 수": r["주 수"]})
    return pd.DataFrame(rows)


def technique_positions(index: pd.DatetimeIndex, daily: pd.DataFrame,
                        ref_daily: pd.DataFrame | None = None) -> pd.DataFrame:
    """연구소 기법 4개 + 찰스 시스템의 주별 비중 (금요일 종가 시점의 투자 비중)."""
    series = {"inf_mine": infinite_exposure(daily),
              "inf_v2": infinite_exposure(daily, star=True),
              "inf_v2_safe": infinite_exposure(daily, star=True, quarter_cut=True, trend_filter=True),
              "rebal50": rebalance_exposure(daily),
              "charles": charles_exposure(daily, ref_daily)}
    return pd.DataFrame({k: v.resample("W-FRI").last().reindex(index).round(4) for k, v in series.items()},
                        index=index)


def agent_positions(index: pd.DatetimeIndex, daily: pd.DataFrame, ticker: str | None, weekly: bool = True) -> pd.DataFrame:
    out = {}
    for pid, a in agents_for(ticker).items():
        e = agent_exposure(daily, a["genes"])
        out[pid] = (e.resample("W-FRI").last() if weekly else e).reindex(index).round(4)
    return pd.DataFrame(out, index=index)


def player_positions(hist: pd.DataFrame, daily: pd.DataFrame, ref_daily: pd.DataFrame | None,
                     rules: list[tuple[int, dict]], ticker: str | None = None) -> pd.DataFrame:
    """주별 × 선수 비중표 (계산 가능한 선수만: 규칙들·추세·변동성·보유 + 레버리지 ETF면 연구소 기법)."""
    out = pd.DataFrame(index=hist.index)
    for version, rule in rules:
        out[f"rule_v{version}"] = rule_positions(action_signals(hist, rule))
    out["trend200"] = trend_positions(hist.index, ref_daily)
    out["voltarget"] = vol_positions(hist.index, daily)
    out["hold"] = 1.0
    if ticker is not None and category_of(ticker) in TECHNIQUE_CATEGORIES:
        out = out.join(technique_positions(hist.index, daily, ref_daily))
    if agents_for(ticker):
        out = out.join(agent_positions(hist.index, daily, ticker))
    return out


def position_moves(pos: pd.Series, step: float = 0.25) -> pd.DataFrame:
    """비중 변화 → 차트 표시용 매수(늘림)·매도(줄임) 시점.
    잘게 흔들리는 선수(변동성 조절 등)가 매주 표시되지 않도록, 마지막 표시 때보다 step 이상 바뀌었을 때만 표시."""
    p = pos.dropna().astype(float)
    rows, ref = [], None
    for t, v in p.items():
        if ref is None:
            ref = v
            continue
        if abs(v - ref) >= step - 1e-9:
            rows.append({"week": t, "action": "매수" if v > ref else "매도", "from": ref, "to": v})
            ref = v
    return pd.DataFrame(rows, columns=["week", "action", "from", "to"]).set_index("week")


def trend_reference(ticker: str, daily: pd.DataFrame, partner_daily: pd.DataFrame | None) -> pd.DataFrame | None:
    """추세 필터 기준: 1배 ETF는 자기 자신, 레버리지 ETF·개별 종목은 같은 섹터 1배 ETF."""
    return daily if category_of(ticker) in ("1배 ETF", "기타") else partner_daily


def backtest_players(positions: pd.DataFrame, close: pd.Series, test_weeks: int = TEST_WEEKS,
                     fee_bps: float = 10) -> pd.DataFrame:
    """선수별 과거 성적: 이번 주 비중 × 다음 주 수익률 (거래 비용 반영). 전체 기간과 최근 2년."""
    ret = close.pct_change().shift(-1)            # 이번 주 금요일 → 다음 주 금요일
    rows = []
    cut = close.index[-1] - pd.Timedelta(weeks=test_weeks)
    for pid in positions.columns:
        pos = positions[pid].astype(float)
        valid = pos.notna() & ret.notna()
        if valid.sum() < 10:
            continue
        p, r = pos[valid], ret[valid]
        cost = p.diff().abs().fillna(p.iloc[0]) * fee_bps / 10_000
        wr = p * r - cost

        def stats(x: pd.Series) -> tuple[float, float, float, float, int]:
            eq = (1 + x).cumprod()
            dd = eq / eq.cummax() - 1
            years = len(x) / 52
            cagr = float((eq.iloc[-1] ** (1 / years) - 1) * 100) if years > 0 and eq.iloc[-1] > 0 else float("nan")
            mdd = float(dd.min() * 100)
            calmar = cagr / abs(mdd) if mdd < 0 else float("nan")
            under = (dd < -1e-9).astype(int)
            longest = int(under.groupby((under == 0).cumsum()).sum().max()) if len(under) else 0
            return float((eq.iloc[-1] - 1) * 100), mdd, cagr, calmar, longest

        full_ret, full_mdd, full_cagr, full_calmar, full_under = stats(wr)
        recent = wr[wr.index > cut]
        if len(recent) > 4:
            rec_ret, rec_mdd, rec_cagr, rec_calmar, _ = stats(recent)
        else:
            rec_ret = rec_mdd = rec_cagr = rec_calmar = float("nan")
        trades = len(position_moves(p)) / max(len(p) / 52, 1e-9)
        rows.append({"선수": player_label(pid), "id": pid, "평균 비중(%)": round(float(p.mean() * 100), 0),
                     "전체 누적(%)": round(full_ret, 1), "연평균(%)": round(full_cagr, 1),
                     "전체 MDD(%)": round(full_mdd, 1), "칼마": round(full_calmar, 2),
                     "최장 회복(주)": full_under, "연 매매(회)": round(trades, 1),
                     "최근 2년 누적(%)": round(rec_ret, 1), "최근 2년 MDD(%)": round(rec_mdd, 1),
                     "최근 2년 칼마": round(rec_calmar, 2), "주 수": int(valid.sum())})
    return pd.DataFrame(rows)


# ---- 일봉 리그: 모든 선수가 매일 비중을 냄 (오늘 종가에 정한 비중 × 내일 수익률로 채점) ----
DAILY_TABLE = "valhalla_daily_positions"
DAILY_LIVE_START = "2026-11-24"


def daily_player_positions(daily: pd.DataFrame, ref_daily: pd.DataFrame | None, day_hist: pd.DataFrame,
                           rules: list[tuple[int, dict]], ticker: str | None = None) -> pd.DataFrame:
    """일봉 버전 선수들의 날짜별 비중표. 규칙은 '최근 5거래일' 일봉 버전, 추세·변동성은 매일 계산,
    레버리지 ETF면 매매기법 연구소 기법·찰스 시스템(원래 매일 매매)."""
    idx = daily.index
    out = pd.DataFrame(index=idx)
    for v, rule in rules:
        if not day_hist.empty:
            out[f"rule_v{v}"] = rule_positions(action_signals(day_hist, rule, step=5)).reindex(idx)
    if ref_daily is not None and not ref_daily.empty:
        c = ref_daily["Close"]
        ma = c.rolling(200).mean()
        tr = (c > ma).astype(float).where(ma.notna())
        out["trend200"] = tr.reindex(tr.index.union(idx)).ffill().reindex(idx)
    r = daily["Close"].pct_change()
    vol = r.rolling(20).std()
    normal = vol.rolling(252, min_periods=126).median()
    out["voltarget"] = (normal / vol).clip(0, 1).where(normal.notna() & (vol > 0))
    out["hold"] = 1.0
    if ticker is not None and category_of(ticker) in TECHNIQUE_CATEGORIES:
        out["inf_mine"] = infinite_exposure(daily).reindex(idx)
        out["inf_v2"] = infinite_exposure(daily, star=True).reindex(idx)
        out["inf_v2_safe"] = infinite_exposure(daily, star=True, quarter_cut=True, trend_filter=True).reindex(idx)
        out["rebal50"] = rebalance_exposure(daily).reindex(idx)
        out["charles"] = charles_exposure(daily, ref_daily).reindex(idx)
    if agents_for(ticker):
        out = out.join(agent_positions(idx, daily, ticker, weekly=False))
    return out.round(4)


def daily_today(pos: pd.DataFrame, step: float = 0.25) -> pd.DataFrame:
    """선수별 오늘 비중, 어제 대비 변화, 오늘 매수·매도 표시(마지막 표시 때보다 25%p 이상 바뀌면)."""
    rows = []
    day = pos.index[-1]
    for pid in pos.columns:
        s_ = pos[pid].dropna()
        if s_.empty:
            continue
        moves = position_moves(s_, step)
        today = moves[moves.index == day]
        last = moves.tail(1)
        rows.append({"id": pid, "오늘 비중": float(s_.iloc[-1]),
                     "어제 대비(%p)": round(float((s_.iloc[-1] - s_.iloc[-2]) * 100), 0) if len(s_) > 1 else 0.0,
                     "오늘 신호": today["action"].iloc[0] if not today.empty else "",
                     "마지막 신호": f"{last['action'].iloc[0]} {last.index[0]:%m/%d}" if not last.empty else "—"})
    return pd.DataFrame(rows)


def grade_daily(rows: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """일봉 리그 기록에 다음 거래일 수익률(ret_1d, %)을 채움."""
    if rows is None or rows.empty:
        return rows
    out = rows.copy()
    c = close.dropna()
    if "ret_1d" not in out:
        out["ret_1d"] = np.nan
    for i, row in out.iterrows():
        if pd.notna(row.get("ret_1d")):
            continue
        d = pd.Timestamp(row["day"])
        if d in c.index:
            k = c.index.get_loc(d)
            if k + 1 < len(c):
                out.at[i, "ret_1d"] = round(float((c.iloc[k + 1] / c.iloc[k] - 1) * 100), 4)
    return out


def daily_league_table(rows: pd.DataFrame, tickers: list[str] | None = None) -> pd.DataFrame:
    """실전 일봉 리그 경기표: 종목별 (비중×다음날 수익) 누적을 종목 평균, '그냥 보유' 대비."""
    if rows is None or rows.empty:
        return pd.DataFrame()
    d = rows.dropna(subset=["ret_1d"]).copy()
    if tickers:
        d = d[d["ticker"].isin(tickers)]
    if d.empty:
        return pd.DataFrame()
    d = d.sort_values(["player", "ticker", "day"])
    d["pr"] = d["position"].astype(float) * d["ret_1d"].astype(float) / 100
    # 하루 늦게: 장 마감 뒤 비중을 보고 다음 거래일 종가에 체결 → 전날 기록된 비중 × 오늘 다음날 수익률 (첫날은 0%)
    d["prev_pos"] = d.groupby(["player", "ticker"])["position"].shift(1).fillna(0.0).astype(float)
    d["pr_late"] = d["prev_pos"] * d["ret_1d"].astype(float) / 100
    res = []
    for p, g in d.groupby("player"):
        per = g.groupby("ticker")["pr"].apply(lambda x: float((1 + x).prod() - 1))
        per_l = g.groupby("ticker")["pr_late"].apply(lambda x: float((1 + x).prod() - 1))
        mdd_l = g.groupby("ticker")["pr_late"].apply(lambda x: float(((1 + x).cumprod() / (1 + x).cumprod().cummax() - 1).min()))
        res.append({"id": p, "선수": player_label(p), "누적(%)": round(float(per.mean() * 100), 2),
                    "하루 늦게 누적(%)": round(float(per_l.mean() * 100), 2),
                    "하루 늦게 최대 낙폭(%)": round(float(mdd_l.mean() * 100), 2),
                    "채점 일수": int(g["day"].nunique()), "종목 수": int(g["ticker"].nunique()),
                    "평균 비중(%)": round(float(g["position"].mean() * 100), 0)})
    t = pd.DataFrame(res).sort_values("하루 늦게 누적(%)", ascending=False).reset_index(drop=True)
    hold = t.loc[t["id"] == "hold", "누적(%)"]
    hold_l = t.loc[t["id"] == "hold", "하루 늦게 누적(%)"]
    t["보유 대비(%p)"] = (t["누적(%)"] - (float(hold.iloc[0]) if not hold.empty else np.nan)).round(2)
    t["하루 늦게 보유 대비(%p)"] = (t["하루 늦게 누적(%)"] - (float(hold_l.iloc[0]) if not hold_l.empty else np.nan)).round(2)
    return t


LIVE_CANDIDATE = {"min_days": 63, "budget_krw": (1_000_000, 2_000_000)}


def live_candidate_status(live: pd.Series, hist_late_calmar: float | None, hold_hist_late_calmar: float | None,
                          min_days: int = LIVE_CANDIDATE["min_days"]) -> str:
    """실전 후보 조건: ① 과거 성적(하루 늦게) 칼마 > 그냥 보유 ② 실전 기록 min_days 거래일 이상 ③ 실전(하루 늦게) 보유보다 나음."""
    if str(live.get("id")) == "hold":
        return "기준"
    hist_ok = None if hist_late_calmar is None or hold_hist_late_calmar is None or pd.isna(hist_late_calmar) \
        else bool(hist_late_calmar > hold_hist_late_calmar)
    days = int(live.get("채점 일수") or 0)
    vs = live.get("하루 늦게 보유 대비(%p)")
    if hist_ok is False:
        return "❌ 과거(하루 늦게)부터 보유보다 못함"
    if days < min_days:
        return f"⏳ 실전 기록 {days}/{min_days}일" + (" · 과거 ✅" if hist_ok else " · 과거 확인 전")
    if vs is None or pd.isna(vs) or vs <= 0:
        return "❌ 실전(하루 늦게) 보유보다 못함"
    return "✅ 실전 후보" if hist_ok else "△ 실전은 좋음 · 과거 확인 필요"


def backtest_daily(positions: pd.DataFrame, close: pd.Series, test_days: int = 504,
                   fee_bps: float = 10, lag: int = 0) -> pd.DataFrame:
    """일 단위 과거 성적: 오늘 종가 비중 × 내일 수익률 (거래 비용 반영). 주봉 전략은 금요일 비중을 다음 주 내내 유지.
    lag=0: 신호 나온 그날 종가에 체결(장중 신호를 받아 마감 직전에 주문하는 것과 거의 같음).
    lag=1: 장 마감 뒤 신호를 보고 다음 거래일 종가에 체결(한국에서 아침에 보고 LOC 주문하는 현실)."""
    if lag:
        positions = positions.shift(lag)
    ret = close.pct_change().shift(-1)
    cut = close.index[-1] - pd.Timedelta(days=int(test_days * 365 / 252))
    rows = []
    for pid in positions.columns:
        p_all = positions[pid].astype(float)
        valid = p_all.notna() & ret.notna()
        if valid.sum() < 50:
            continue
        p, r = p_all[valid], ret[valid]
        wr = p * r - p.diff().abs().fillna(p.iloc[0]) * fee_bps / 10_000

        def stats(x):
            eq = (1 + x).cumprod()
            dd = eq / eq.cummax() - 1
            yrs = len(x) / 252
            cagr = float((eq.iloc[-1] ** (1 / yrs) - 1) * 100) if eq.iloc[-1] > 0 else float("nan")
            mdd = float(dd.min() * 100)
            under = (dd < -1e-9).astype(int)
            longest = int(under.groupby((under == 0).cumsum()).sum().max())
            return float((eq.iloc[-1] - 1) * 100), mdd, cagr, (cagr / abs(mdd) if mdd < 0 else float("nan")), longest

        tot, mdd, cagr, calmar, longest = stats(wr)
        rec = wr[wr.index > cut]
        rtot, rmdd, _, rcal, _ = stats(rec) if len(rec) > 20 else (np.nan,) * 5
        trades = len(position_moves(p)) / max(len(p) / 252, 1e-9)
        rows.append({"전략": pid, "연평균(%)": round(cagr, 1), "최대 낙폭(%)": round(mdd, 1),
                     "칼마": round(calmar, 2), "최장 회복(주)": round(longest / 5), "연 매매(회)": round(trades, 1),
                     "최근 2년 누적(%)": round(rtot, 1), "최근 2년 MDD(%)": round(rmdd, 1),
                     "최근 2년 칼마": round(rcal, 2), "기간": f"{p.index[0]:%Y}~"})
    return pd.DataFrame(rows)


def weekly_to_daily_positions(weekly_pos: pd.Series, daily_index: pd.DatetimeIndex) -> pd.Series:
    """금요일 종가에 정한 비중을 다음 금요일 전까지 매일 유지."""
    return weekly_pos.reindex(weekly_pos.index.union(daily_index)).ffill().reindex(daily_index)


def experiment_rules(active: dict, challengers: list[tuple[int, dict]]) -> dict[str, dict]:
    """과거 성적 비교 전용 실험 규칙 (실전 장부에는 기록하지 않음).
    v3 = 도전 규칙(첫 번째)의 매수 조건 + 대표 규칙의 매도 조건."""
    if not challengers:
        return {}
    cv, crule = challengers[0]
    return {"exp_v3": {"buy": dict(crule["buy"]), "sell": dict(active["sell"])}}


def grade_positions(rows: pd.DataFrame, weekly_close: pd.Series) -> pd.DataFrame:
    """비중 기록에 다음 주 수익률(ret_1w, %)을 채움."""
    if rows is None or rows.empty:
        return rows
    out = rows.copy()
    wc = weekly_close.dropna()
    if "ret_1w" not in out:
        out["ret_1w"] = np.nan
    for i, row in out.iterrows():
        if pd.notna(row.get("ret_1w")):
            continue
        week = pd.Timestamp(row["week"])
        if week in wc.index:
            pos = wc.index.get_loc(week)
            if pos + 1 < len(wc):
                out.at[i, "ret_1w"] = round(float((wc.iloc[pos + 1] / wc.iloc[pos] - 1) * 100), 3)
    return out


def ensemble_weights(graded: pd.DataFrame, asof: pd.Timestamp, rules: dict | None = None) -> dict[str, float]:
    """앙상블 가중치: 이번 달 1일 이전 채점 기록만 사용(한 달에 한 번 바뀜).
    최근 26주 '보유 대비 초과수익'이 클수록 무겁게. 20주 미만이면 균등, 절반은 균등과 섞고, 한 선수 최대 50%."""
    th = {**ENSEMBLE_RULES, **(rules or {})}
    members = [p for p in (graded["player"].unique() if graded is not None and not graded.empty else [])
               if p not in ("ensemble", "hold")]
    if not members:
        return {}
    equal = {p: 1 / len(members) for p in members}
    month_start = pd.Timestamp(asof).to_period("M").start_time
    d = graded[(pd.to_datetime(graded["week"]) < month_start) & graded["ret_1w"].notna()]
    if d.empty:
        return equal
    hold = d[d["player"] == "hold"].set_index(["ticker", "week"])["ret_1w"]
    scores, enough = {}, True
    for p in members:
        g = d[d["player"] == p]
        weeks = sorted(g["week"].unique())[-th["lookback"]:]
        g = g[g["week"].isin(weeks)]
        if g["week"].nunique() < th["min_weeks"]:
            enough = False
        hr = hold.reindex(pd.MultiIndex.from_frame(g[["ticker", "week"]])).to_numpy()
        excess = g["position"].astype(float).to_numpy() * g["ret_1w"].to_numpy() - np.nan_to_num(hr, nan=0.0)
        scores[p] = float(np.nanmean(excess)) if len(excess) else 0.0
    if not enough:
        return equal
    raw = {p: max(s, 0.0) + 1e-6 for p, s in scores.items()}
    tot = sum(raw.values())
    w = {p: th["shrink"] * equal[p] + (1 - th["shrink"]) * raw[p] / tot for p in members}
    for _ in range(10):                                  # 상한 50% 적용 후 재분배
        over = {p: v for p, v in w.items() if v > th["cap"]}
        if not over:
            break
        extra = sum(v - th["cap"] for v in over.values())
        rest = [p for p in w if p not in over]
        for p in over:
            w[p] = th["cap"]
        for p in rest:
            w[p] += extra / len(rest)
    s = sum(w.values())
    return {p: round(v / s, 4) for p, v in w.items()}


def ensemble_position(member_positions: dict[str, float], weights: dict[str, float]) -> float | None:
    usable = {p: v for p, v in member_positions.items() if p in weights and v is not None and pd.notna(v)}
    if not usable:
        return None
    tot = sum(weights[p] for p in usable)
    return round(sum(weights[p] * v for p, v in usable.items()) / tot, 4) if tot > 0 else None


def arena_table(graded: pd.DataFrame, tickers: list[str] | None = None) -> pd.DataFrame:
    """실전 경기표: 선수별 누적 수익(종목 평균), 보유 대비, 평균 비중, 들어갔을 때 오른 비율, 빠졌을 때 피한 비율."""
    if graded is None or graded.empty:
        return pd.DataFrame()
    d = graded.dropna(subset=["ret_1w"]).copy()
    if tickers:
        d = d[d["ticker"].isin(tickers)]
    if d.empty:
        return pd.DataFrame()
    d["position"] = d["position"].astype(float)
    d["pr"] = d["position"] * d["ret_1w"] / 100
    hold = d[d["player"] == "hold"].set_index(["ticker", "week"])["ret_1w"] / 100
    rows = []
    for p, g in d.groupby("player"):
        per_ticker = g.sort_values("week").groupby("ticker")["pr"].apply(lambda x: float((1 + x).prod() - 1))
        h = hold.reindex(pd.MultiIndex.from_frame(g[["ticker", "week"]]))
        hold_ticker = (pd.Series(h.to_numpy(), index=g.index).groupby(g["ticker"])
                         .apply(lambda x: float((1 + x.fillna(0)).prod() - 1)))
        inn, out = g[g["position"] >= 0.5], g[g["position"] < 0.5]
        rows.append({"선수": player_label(p), "id": p, "채점 주 수": int(g["week"].nunique()), "종목 수": int(g["ticker"].nunique()),
                     "누적(%)": round(float(per_ticker.mean() * 100), 2),
                     "보유 대비(%p)": round(float((per_ticker - hold_ticker.reindex(per_ticker.index)).mean() * 100), 2),
                     "평균 비중(%)": round(float(g["position"].mean() * 100), 0),
                     "들어갔을 때 오른 비율(%)": round(float((inn["ret_1w"] > 0).mean() * 100), 1) if len(inn) else None,
                     "빠졌을 때 피한 비율(%)": round(float((out["ret_1w"] < 0).mean() * 100), 1) if len(out) else None})
    return pd.DataFrame(rows).sort_values("누적(%)", ascending=False).reset_index(drop=True)


# ---- 경기장 챔피언: 규칙뿐 아니라 모든 선수가 챔피언이 될 수 있음 ----
CHAMPION_TABLE = "valhalla_arena_champion"
ARENA_PROMOTE = {"weeks": 20, "gain": 3.0, "mdd_slack": 5.0}


def _curve_stats(rows: pd.DataFrame) -> tuple[float, float]:
    """종목별로 (비중×수익) 복리 누적·최대 낙폭을 구해 종목 평균 (%)."""
    rets, mdds = [], []
    for _, g in rows.sort_values("week").groupby("ticker"):
        eq = (1 + g["pr"]).cumprod()
        rets.append(float(eq.iloc[-1] - 1))
        mdds.append(float(((eq / eq.cummax()) - 1).min()))
    return (float(np.mean(rets) * 100), float(np.mean(mdds) * 100)) if rets else (float("nan"), float("nan"))


def arena_verdicts(graded: pd.DataFrame, champion: str, tickers: list[str] | None = None,
                   th: dict | None = None) -> dict[str, tuple[str, str]]:
    """챔피언과 '같은 종목·같은 주'만 맞대어 비교. 반환: 선수 → (코드, 설명).
    코드: short(표본 부족) · promote(승격 추천) · behind(열세) · close(접전) · wait(챔피언 기록 없음)."""
    th = {**ARENA_PROMOTE, **(th or {})}
    out: dict[str, tuple[str, str]] = {}
    if graded is None or graded.empty:
        return out
    d = graded.dropna(subset=["ret_1w"]).copy()
    if tickers:
        d = d[d["ticker"].isin(tickers)]
    if d.empty:
        return out
    d["pr"] = d["position"].astype(float) * d["ret_1w"].astype(float) / 100
    champ = d[d["player"] == champion][["ticker", "week", "pr"]]
    for p, g in d.groupby("player"):
        if p == champion:
            continue
        both = g[["ticker", "week", "pr"]].merge(champ, on=["ticker", "week"], suffixes=("", "_c"))
        weeks = int(both["week"].nunique())
        if champ.empty:
            out[p] = ("wait", "챔피언 채점 기록이 아직 없어 비교 대기")
            continue
        if weeks < th["weeks"]:
            out[p] = ("short", f"표본 부족 (챔피언과 맞대결 {weeks}주 / 필요 {th['weeks']}주)")
            continue
        r_p, m_p = _curve_stats(both[["ticker", "week", "pr"]])
        r_c, m_c = _curve_stats(both[["ticker", "week", "pr_c"]].rename(columns={"pr_c": "pr"}))
        gap = r_p - r_c
        detail = f"누적 {r_p:+.1f}% vs 챔피언 {r_c:+.1f}% · 최대 낙폭 {m_p:.1f}% vs {m_c:.1f}% ({weeks}주)"
        if gap >= th["gain"] and m_p >= m_c - th["mdd_slack"]:
            out[p] = ("promote", "승격 추천 · " + detail)
        elif gap <= -th["gain"]:
            out[p] = ("behind", "열세 · " + detail)
        else:
            out[p] = ("close", "접전 · " + detail)
    return out


def load_champion(sb, default: str | None = None) -> dict:
    """현재 경기장 챔피언. 기록이 없으면 활성 규칙을 챔피언으로 등록."""
    rows = _rows(sb.table(CHAMPION_TABLE).select("*").eq("status", "champion").order("id", desc=True).limit(1).execute())
    if rows:
        return rows[0]
    if default is None:
        version, _ = load_active_rule(sb)
        default = f"rule_v{version}"
    row = {"player": default, "status": "champion", "reason": "첫 챔피언 (기존 활성 규칙)"}
    sb.table(CHAMPION_TABLE).insert(row).execute()
    return row


def crown_champion(sb, player: str, reason: str, now_iso: str) -> None:
    """새 챔피언 등극. 이전 챔피언은 'former'로 남김(이력 보존)."""
    sb.table(CHAMPION_TABLE).update({"status": "former", "ended_at": now_iso}).eq("status", "champion").execute()
    sb.table(CHAMPION_TABLE).insert({"player": player, "status": "champion", "reason": reason}).execute()


def champion_history(sb) -> list[dict]:
    return _rows(sb.table(CHAMPION_TABLE).select("*").order("id", desc=True).limit(30).execute())


# ==========================================================================
# 16. 본전 거리: 레버리지 ETF 평단 회복에 필요한 기초 지수 수준
#   즉시 가정: 레버리지 L배면 가격 비율 = 지수 비율^L (출렁임 없이 바로 오를 때, 가장 낙관적)
#   시간 가정: 매년 (L(L-1)/2)·σ² (변동성 손실) + 비용(차입·운용보수)만큼 더 깎인다고 보고 필요 지수를 올림
# ==========================================================================
LEV_COST = 0.0875          # 연 비용 가정: 차입 약 2×금리(8%) + 운용보수(0.75%)
BREAKEVEN_HORIZONS = (0.0, 0.5, 1.0, 2.0)


def leverage_drag(vol: float, lev: int = 3, cost: float = LEV_COST) -> float:
    """연간 끌림(로그 기준): 변동성 손실 + 비용."""
    return lev * (lev - 1) / 2 * vol ** 2 + cost


def needed_index(index_now: float, price_now: float, target: float, lev: int = 3,
                 years: float = 0.0, vol: float = 0.0, cost: float = LEV_COST) -> float:
    ratio = target / price_now * np.exp(leverage_drag(vol, lev, cost) * years if years else 0.0)
    return float(index_now * ratio ** (1 / lev))


def breakeven_table(index_now: float, price_now: float, targets: dict[str, float], lev: int, vol: float,
                    horizons=BREAKEVEN_HORIZONS) -> pd.DataFrame:
    rows = []
    for name, tgt in targets.items():
        row = {"목표": name, "목표가": tgt}
        for h in horizons:
            need = needed_index(index_now, price_now, tgt, lev, h, vol)
            label = "지금 즉시" if h == 0 else (f"{int(h * 12)}개월 뒤" if h < 1 else f"{int(h)}년 뒤")
            row[label] = round(need, 0)
            row[f"{label} 상승률(%)"] = round((need / index_now - 1) * 100, 1)
        rows.append(row)
    return pd.DataFrame(rows)


def needed_gain_history(index_close: pd.Series, price_close: pd.Series, target: float, lev: int = 3) -> pd.Series:
    """날짜별 '지금 즉시' 기준 본전까지 필요한 지수 상승률(%). 줄어들면 본전이 가까워진 것."""
    both = pd.concat([index_close.rename("i"), price_close.rename("p")], axis=1).dropna()
    return ((target / both["p"]) ** (1 / lev) - 1) * 100


def realized_vol(close: pd.Series, days: int = 252) -> float:
    r = np.log(close / close.shift(1)).dropna().tail(days)
    return float(r.std() * np.sqrt(252)) if len(r) > 20 else float("nan")


# ==========================================================================
# 17. 반등 판별전: 큰 반등이 '추세 전환'인지 '일시 반등'인지 가리는 경기
#   사건: 반도체 지수(SOX)가 고점 대비 15% 이상 빠진 상태에서 하루 +5% 이상 또는 20일 저점 대비 +15% 반등
#   판정 시점: 사건이 있는 주의 금요일 종가 (선수들의 그 주 SOXL 비중 = '추세 전환' 확률)
#   정답: 13주 안에 직전 저점을 깨지 않고 13주 뒤 종가가 판정 시점보다 높으면 추세 전환, 아니면 일시 반등
#        (저점을 깨는 순간 바로 '일시 반등'으로 확정)
# ==========================================================================
REBOUND_TABLE = "valhalla_rebound_events"
REBOUND_RULES = {"day_jump": 5.0, "from_low": 15.0, "low_days": 20, "dd_min": 15.0,
                 "horizon_weeks": 13, "cooldown_weeks": 4}
REBOUND_LIVE_START = "2026-11-16"
REBOUND_BASE_PLAYER = "rebound_base"


def _friday(d: pd.Timestamp) -> pd.Timestamp:
    return d.to_period("W-FRI").end_time.normalize()


def detect_rebounds(close: pd.Series, rules: dict | None = None) -> pd.DataFrame:
    th = {**REBOUND_RULES, **(rules or {})}
    c = close.dropna().astype(float)
    ret = c.pct_change() * 100
    low = c.rolling(th["low_days"], min_periods=5).min()
    from_low = (c / low - 1) * 100
    high = c.rolling(252, min_periods=60).max()
    depth = (low / high - 1) * 100
    day_hit = ret >= th["day_jump"]
    low_hit = (from_low >= th["from_low"]) & (from_low.shift(1) < th["from_low"])
    cond = (day_hit | low_hit) & (depth <= -th["dd_min"])
    rows, last_week, last_day, last_low = [], None, None, None
    for d in c.index[cond.fillna(False).to_numpy()]:
        wk = _friday(d)
        if last_week is not None and wk == last_week:
            continue
        if last_week is not None and (wk - last_week).days < 7 * th["cooldown_weeks"]:
            # 쉬는 기간이라도 직전 사건이 이미 저점을 깨서 '일시 반등'으로 끝났다면 새 사건으로 봄
            between = c[(c.index > last_day) & (c.index < d)]
            if between.empty or between.min() >= last_low:
                continue
        last_week, last_day, last_low = wk, d, float(low[d])
        trig = f"하루 {ret[d]:+.1f}%" if day_hit[d] else f"20일 저점 대비 {from_low[d]:+.1f}%"
        rows.append({"week": wk, "event_date": d, "trigger": trig, "jump": round(float(ret[d]), 2),
                     "prior_low": float(low[d]), "depth": round(float(depth[d]), 1)})
    return pd.DataFrame(rows, columns=["week", "event_date", "trigger", "jump", "prior_low", "depth"])


def label_rebounds(events: pd.DataFrame, close: pd.Series, horizon_weeks: int | None = None) -> pd.DataFrame:
    """각 사건의 정답. outcome: 1=추세 전환, 0=일시 반등, NaN=판정 대기."""
    h = horizon_weeks or REBOUND_RULES["horizon_weeks"]
    c = close.dropna().astype(float)
    out = events.copy()
    for col in ("judge_close", "outcome", "resolved_on", "end_close"):
        out[col] = np.nan if col != "resolved_on" else None
    for i, r in out.iterrows():
        upto = c[c.index <= r["week"]]
        if upto.empty:
            continue
        judge_day, judge = upto.index[-1], float(upto.iloc[-1])
        out.at[i, "judge_close"] = judge
        end = judge_day + pd.Timedelta(weeks=h)
        after = c[(c.index > judge_day) & (c.index <= end)]
        broke = after[after < r["prior_low"]]
        if not broke.empty:
            out.at[i, "outcome"], out.at[i, "resolved_on"] = 0.0, broke.index[0]
        elif c.index[-1] >= end and not after.empty:
            out.at[i, "end_close"] = float(after.iloc[-1])
            out.at[i, "outcome"] = 1.0 if after.iloc[-1] > judge else 0.0
            out.at[i, "resolved_on"] = after.index[-1]
    return out


def rebound_base_rates(labeled: pd.DataFrame, prior: float = 2.0) -> pd.Series:
    """기준 선수: 그 사건 이전에 판정이 끝난 과거 사건들의 추세 전환 비율(0.5 쪽으로 살짝 당김)."""
    rates = []
    for _, r in labeled.iterrows():
        done = labeled[labeled["resolved_on"].notna() & (pd.to_datetime(labeled["resolved_on"]) <= r["week"])]
        n, k = len(done), float(done["outcome"].sum()) if len(done) else 0.0
        rates.append(round((k + prior) / (n + 2 * prior), 3))
    return pd.Series(rates, index=labeled.index)


def rebound_scoreboard(labeled: pd.DataFrame, calls: pd.DataFrame) -> pd.DataFrame:
    """calls: week × 선수 확률표(0~1). 판정 끝난 사건만 채점. 브라이어 낮을수록, 적중률 높을수록 좋음."""
    done = labeled.dropna(subset=["outcome"]).set_index("week")
    rows = []
    for pid in calls.columns:
        p = calls[pid].reindex(done.index)
        ok = p.notna()
        if not ok.any():
            continue
        y, q = done.loc[ok, "outcome"].astype(float), p[ok].astype(float)
        rows.append({"id": pid, "사건 수": int(ok.sum()), "브라이어": round(float(((q - y) ** 2).mean()), 3),
                     "적중률(%)": round(float(((q >= 0.5) == (y == 1)).mean() * 100), 1),
                     "전환 예상 평균(%)": round(float(q.mean() * 100), 0)})
    t = pd.DataFrame(rows)
    if t.empty:
        return t
    base = t.loc[t["id"] == REBOUND_BASE_PLAYER, "브라이어"]
    t["기준 대비"] = (t["브라이어"] - (float(base.iloc[0]) if not base.empty else np.nan)).round(3)
    return t.sort_values("브라이어").reset_index(drop=True)


# ==========================================================================
# 18. 반등 체크리스트 (거시 지표) + 일정 달력 + 반등 판별전 선수 '거시 체크리스트'
#   조건 4개: ① 10년물 금리 4.5% 미만 ② 10년물 금리가 한 달 전보다 낮음
#            ③ VIX 30 미만 ④ 신용 스프레드(무디스 BAA - 10년물)가 3개월 전보다 넓어지지 않음
#   선수 확률 = 0.2 + 0.6 × (충족 수 / 4)  → 0개 20%, 4개 80%
#   하이일드 스프레드(4% 기준)와 근원 PCE는 화면 표시용 (FRED의 하이일드 시계열은 최근 3년만 제공)
# ==========================================================================
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
FRED_SERIES = {"hy": "BAMLH0A0HYM2", "baa": "BAA10Y", "core_pce": "PCEPILFE", "us2y": "DGS2"}
MACRO_CHECK_PLAYER = "macro_check"
CHECK_RULES = {"tnx_max": 4.5, "vix_max": 30.0, "hy_max": 4.0, "tnx_days": 21, "credit_days": 63}

# 날짜는 한국 시간. confirmed=False는 요청·예정 단계(바뀔 수 있음).
EVENT_CALENDAR = [
    ("2026-11-25 22:30", "미국 10월 PCE 물가 · 3분기 GDP 수정치", "연준이 가장 중시하는 물가. 높으면 금리 인상 우려", True),
    ("2026-11-27 03:00", "추수감사절 휴장(26일) 뒤 반나절 장", "27일 금요일은 오후 1시(미국 동부) 조기 폐장", True),
    ("2026-12-01 00:00", "하원 위원회, 젠슨 황 출석 요청일 (12/1~2)", "비공개 증언 요청 단계 · 날짜 바뀔 수 있음", False),
    ("2026-12-03 00:00", "상원 은행위원회 청문회 (젠슨 황 출석 요청)", "출석 동의 보도는 있으나 날짜 미확정", False),
    ("2026-12-10 04:00", "FOMC 금리 결정 (12/8~9 회의)", "12월 금리 인상 여부 · 경제전망 발표", True),
    ("2026-12-10 06:00", "브로드컴 4분기 실적 (12/9 장 마감 뒤)", "맞춤형 AI 칩 수요 확인", True),
    ("2026-12-10 15:00", "TSMC 11월 매출 (무렵)", "AI 칩 생산 수요의 월간 확인", False),
    ("2026-12-18 06:00", "마이크론 실적 (12/17 장 마감 뒤)", "2027년 AI 메모리 가격 반영 첫 전망", True),
    ("2026-12-23 22:30", "미국 11월 PCE 물가", "연말 마지막 물가 지표", True),
]


TWO_YEAR_RULES = {"lookback": 126, "min_days": 20, "drop_confirm": 0.25, "drop_turn": 0.10, "ma": 20, "ma_lag": 10}


def two_year_peak(us2y: pd.Series, rules: dict | None = None) -> dict | None:
    """미국 2년물 금리 '고점 꺾임' 판단 (참고 지표 · 점수에는 안 넣음).
    1995년처럼 2년물은 연준의 마지막 인상보다 먼저 꺾이는 경향 → 금리 고점 신호.
    꺾임 확인: 6개월 고점이 20거래일 이상 지났고 · 고점보다 0.25%p 이상 낮고 · 20일 평균이 10일 전보다 낮음
    꺾이는 중: 고점이 10거래일 이상 지났고 0.10%p 이상 낮음 · 그 밖: 고점 근처/상승"""
    th = {**TWO_YEAR_RULES, **(rules or {})}
    s = us2y.dropna()
    if len(s) < th["lookback"] // 2:
        return None
    w = s.iloc[-th["lookback"]:]
    cur, hi = float(w.iloc[-1]), float(w.max())
    hi_d = w.idxmax()
    days = int(len(w.loc[hi_d:]) - 1)
    ma = s.rolling(th["ma"]).mean()
    ma_down = bool(ma.iloc[-1] < ma.iloc[-1 - th["ma_lag"]]) if len(ma.dropna()) > th["ma_lag"] else False
    drop = hi - cur
    if days >= th["min_days"] and drop >= th["drop_confirm"] and ma_down:
        state, kind = "고점 꺾임 확인", "ok"
    elif days >= th["ma_lag"] and drop >= th["drop_turn"]:
        state, kind = "꺾이는 중 · 확인 필요", "warn"
    else:
        state, kind = "고점 근처 · 아직 안 꺾임", "stop"
    ch20 = float(cur - s.iloc[-21]) if len(s) > 21 else float("nan")
    return {"current": cur, "peak": hi, "peak_date": hi_d, "days_since_peak": days, "drop": drop,
            "ch20": ch20, "ma_down": ma_down, "state": state, "kind": kind, "series": w}


def upcoming_events(now: pd.Timestamp, days: int = 45) -> pd.DataFrame:
    rows = []
    for when, name, note, ok in EVENT_CALENDAR:
        t = pd.Timestamp(when)
        if now - pd.Timedelta(hours=12) <= t <= now + pd.Timedelta(days=days):
            rows.append({"when": t, "일정": name, "메모": note, "확정": ok})
    return pd.DataFrame(rows, columns=["when", "일정", "메모", "확정"])


def check_conditions(tnx: pd.Series, vix: pd.Series, credit: pd.Series, rules: dict | None = None) -> pd.DataFrame:
    """날짜별 체크리스트 4조건(참/거짓)과 '거시 체크리스트' 선수 확률. 입력은 일별 시계열(%)."""
    th = {**CHECK_RULES, **(rules or {})}
    idx = tnx.dropna().index.union(vix.dropna().index)
    t = tnx.reindex(idx).ffill()
    v = vix.reindex(idx).ffill()
    c = credit.reindex(idx.union(credit.dropna().index)).ffill().reindex(idx)
    out = pd.DataFrame(index=idx)
    out["tnx_low"] = t < th["tnx_max"]
    out["tnx_falling"] = t < t.shift(th["tnx_days"])
    out["vix_calm"] = v < th["vix_max"]
    out["credit_ok"] = c <= c.shift(th["credit_days"])
    valid = t.notna() & v.notna() & c.notna() & t.shift(th["tnx_days"]).notna() & c.shift(th["credit_days"]).notna()
    k = out[["tnx_low", "tnx_falling", "vix_calm", "credit_ok"]].sum(axis=1)
    out["met"] = k.where(valid)
    out["prob"] = (0.2 + 0.6 * k / 4).where(valid)
    return out


def check_calls_at(checks: pd.DataFrame, weeks: pd.Series) -> pd.Series:
    """반등 사건 주(금요일)마다 그날까지의 마지막 체크리스트 확률."""
    p = checks["prob"].dropna()
    vals = []
    for wk in weeks:
        upto = p[p.index <= wk]
        vals.append(float(upto.iloc[-1]) if not upto.empty else np.nan)
    return pd.Series(vals, index=pd.DatetimeIndex(weeks))


def checklist_snapshot(tnx: pd.Series, vix: pd.Series, credit: pd.Series, hy: pd.Series | None,
                       core_pce: pd.Series | None) -> list[dict]:
    """화면용 현재 상태. status: ok / warn / stop."""
    def _ser(x):
        if isinstance(x, pd.DataFrame):
            x = x["Close"] if "Close" in x else x.iloc[:, 0]
        return pd.to_numeric(x, errors="coerce") if x is not None else x
    tnx, vix, credit, hy, core_pce = (_ser(x) for x in (tnx, vix, credit, hy, core_pce))
    th = CHECK_RULES
    rows = []
    t = tnx.dropna()
    if len(t) > th["tnx_days"]:
        now, before = float(t.iloc[-1]), float(t.iloc[-1 - th["tnx_days"]])
        rows.append({"지표": "미국 10년물 금리", "현재": f"{now:.2f}%", "기준": f"{th['tnx_max']}% 아래",
                     "상태": "ok" if now < th["tnx_max"] else ("warn" if now < 5.0 else "stop"),
                     "변화": f"{now - before:+.2f}%p (한 달)", "설명": "금리가 내려와야 성장주·레버리지 ETF 부담이 줄어요"})
        rows.append({"지표": "10년물 금리 방향", "현재": "하락" if now < before else "상승",
                     "기준": "한 달 전보다 낮음", "상태": "ok" if now < before else "stop",
                     "변화": f"{before:.2f}% → {now:.2f}%", "설명": "수준보다 방향이 먼저 바뀌는 경우가 많아요"})
    v = vix.dropna()
    if len(v):
        now = float(v.iloc[-1])
        rows.append({"지표": "VIX (공포 지수)", "현재": f"{now:.1f}", "기준": f"{th['vix_max']:.0f} 아래",
                     "상태": "ok" if now < 20 else ("warn" if now < th["vix_max"] else "stop"),
                     "변화": f"{now - float(v.iloc[max(0, len(v) - 6)]):+.1f} (5일)", "설명": "30 위는 패닉 구간"})
    c = credit.dropna()
    if len(c) > th["credit_days"]:
        now, before = float(c.iloc[-1]), float(c.iloc[-1 - th["credit_days"]])
        rows.append({"지표": "신용 스프레드 (BAA−10년물)", "현재": f"{now:.2f}%p", "기준": "3개월 전보다 좁거나 같음",
                     "상태": "ok" if now <= before else "warn", "변화": f"{now - before:+.2f}%p (3개월)",
                     "설명": "회사채 시장 불안이 번지는지 보는 지표"})
    if hy is not None and len(hy.dropna()):
        now = float(hy.dropna().iloc[-1])
        rows.append({"지표": "하이일드 스프레드", "현재": f"{now:.2f}%", "기준": f"{th['hy_max']}% 아래",
                     "상태": "ok" if now < 3.5 else ("warn" if now < th["hy_max"] else "stop"),
                     "변화": f"{hy.dropna().index[-1]:%m/%d} 기준", "설명": "4%를 넘으면 2018년 말 같은 신용 불안 경계"})
    if core_pce is not None and len(core_pce.dropna()) > 12:
        x = core_pce.dropna()
        yoy = float((x.iloc[-1] / x.iloc[-13] - 1) * 100)
        prev = float((x.iloc[-2] / x.iloc[-14] - 1) * 100)
        rows.append({"지표": "근원 PCE 물가 (전년 대비)", "현재": f"{yoy:.1f}%", "기준": "낮아지는 중",
                     "상태": "ok" if yoy < prev else ("warn" if yoy == prev else "stop"),
                     "변화": f"{prev:.1f}% → {yoy:.1f}% ({x.index[-1]:%Y-%m})", "설명": "연준이 가장 중시하는 물가"})
    return rows


# ==========================================================================
# 19. 포트폴리오 선수 · 리밸런싱 선수 (토스 장기 계좌용)
#   테마 순위: 타이탄봇과 같은 식(1주 20%·1달 30%·3달 50% 수익률 순위 가중합, 4주 전 순위와 비교)
#   주도 테마 = 순위 3위 안 + 50일선 위 중 1등, 떠오르는 테마 = 4주 전보다 3계단 이상 오른 테마 중 가장 많이 오른 것
#   핵심 = SOXL (규칙 v1 상태로 보유/현금), 테마 칸은 해당 테마의 레버리지 ETF(없으면 2배, 그것도 없으면 1배)
# ==========================================================================
THEME_ETFS = {   # 테마: (1배 대표 ETF, 레버리지 후보들(앞에서부터, 배수))
    "반도체": ("SOXX", [("SOXL", 3)]), "AI 소프트웨어": ("IGV", []), "AI 전력·인프라": ("GRID", []),
    "원전·우라늄": ("URA", []), "방산·우주": ("ITA", [("DFEN", 3)]), "사이버보안": ("CIBR", [("UCYB", 2)]),
    "바이오": ("XBI", [("LABU", 3)]), "헬스케어": ("XLV", [("CURE", 3)]), "금융": ("XLF", [("FAS", 3)]),
    "에너지": ("XLE", [("ERX", 2)]), "산업재": ("XLI", [("DUSL", 3)]), "소비재": ("XLY", [("WANT", 3)]),
    "금·귀금속": ("GDX", [("NUGT", 2)]), "크립토": ("IBIT", [("BITX", 2)]), "중국 인터넷": ("KWEB", [("CWEB", 2)]),
    "리츠": ("VNQ", [("DRN", 3)]),
}
THEME_WEIGHTS = {"ret_1w": (5, 0.2), "ret_1m": (21, 0.3), "ret_3m": (63, 0.5)}
PORTFOLIO_TARGET = {"core": 0.50, "lead": 0.25, "rising": 0.25}
PORTFOLIO_START = "2018-06-01"
PORTFOLIO_LIVE_START = "2026-11-27"
PORTFOLIO_TABLE = "valhalla_portfolio_holdings"
PORTFOLIO_SETTINGS = "valhalla_portfolio_settings"
HARVEST = {"cash": 0.20, "band": 0.25}
PORTFOLIO_PLAYERS = {
    "pf_harvest": "리밸런싱 · 수익 실현형 (오르면 팔아 현금, 떨어지면 다시 삼)",
    "pf_month": "포트폴리오 · 월간 리밸런싱", "pf_week": "리밸런싱 · 매주", "pf_band": "리밸런싱 · 밴드 ±5%p",
    "pf_none": "리밸런싱 · 안 함(테마 바뀔 때만)", "pf_trend": "포트폴리오 + 추세 필터 (월간)",
    "bm_soxl": "기준 · SOXL 그냥 보유", "bm_spy": "기준 · S&P500 그냥 보유",
}


def theme_rank_history(closes: dict[str, pd.Series], dates: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    """날짜별 테마 점수·순위·50일선 위 여부·4주 전 순위 (그날까지의 데이터만)."""
    frame = pd.DataFrame({k: v for k, v in closes.items()}).sort_index()
    score_parts = []
    for _, (n, w) in THEME_WEIGHTS.items():
        r = frame / frame.shift(n) - 1
        score_parts.append(r.rank(axis=1, pct=True) * w)
    score = sum(score_parts) * 100
    valid = frame.notna() & frame.shift(63).notna()
    score = score.where(valid)
    rank = score.rank(axis=1, ascending=False, method="min")
    rank_prev = rank.shift(20)
    above = (frame > frame.rolling(50).mean()).where(valid)
    pick = lambda df: df.reindex(frame.index.union(dates)).ffill(limit=3).reindex(dates)
    return {"score": pick(score), "rank": pick(rank), "rank_prev": pick(rank_prev), "above50": pick(above)}


def pick_themes(rank: pd.Series, rank_prev: pd.Series, above50: pd.Series, exclude: tuple = ("반도체",)) -> tuple:
    """(주도 테마, 떠오르는 테마). 반도체는 핵심(SOXL)과 겹치므로 제외."""
    r = rank.dropna()
    r = r[~r.index.isin(exclude)]
    if r.empty:
        return None, None
    lead_c = [t for t in r.sort_values().index if r[t] <= 3 + len(exclude) and bool(above50.get(t, False))]
    lead = lead_c[0] if lead_c else r.sort_values().index[0]
    chg = (rank_prev.reindex(r.index) - r).dropna()
    chg = chg[(chg >= 3) & (chg.index != lead)]
    if not chg.empty:
        best = chg[chg == chg.max()].index
        rising = min(best, key=lambda t: r[t])
    else:
        rest = [t for t in r.sort_values().index if t != lead]
        rising = rest[0] if rest else None
    return lead, rising


def theme_vehicle(theme: str | None, prices: dict[str, pd.Series], when: pd.Timestamp) -> tuple[str | None, int]:
    """그 날짜에 거래 가능한 테마 ETF (레버리지 우선)."""
    if theme is None:
        return None, 0
    base, levs = THEME_ETFS[theme]
    for t, k in levs:
        s_ = prices.get(t)
        if s_ is not None and not s_.dropna().empty and s_.dropna().index[0] <= when - pd.Timedelta(days=30):
            return t, k
    return base, 1


PORTFOLIO_HOLD = {"lead_keep_rank": 5, "rising_min_weeks": 4}


def theme_schedule(weeks: pd.DatetimeIndex, ranks: dict, rules: dict | None = None) -> pd.DataFrame:
    """주별 (주도, 떠오르는) 테마. 잦은 교체를 막는 유지 규칙:
    주도 테마는 순위 5위 안에 있는 동안 유지, 떠오르는 테마는 최소 4주 유지 후 다시 고름."""
    th = {**PORTFOLIO_HOLD, **(rules or {})}
    rows, lead, rising, held = [], None, None, 0
    for w in weeks:
        r, rp, ab = ranks["rank"].loc[w], ranks["rank_prev"].loc[w], ranks["above50"].loc[w]
        new_lead, new_rising = pick_themes(r, rp, ab)
        if lead is None or pd.isna(r.get(lead)) or r.get(lead) > th["lead_keep_rank"]:
            lead = new_lead
        held += 1
        if rising is None or rising == lead or held >= th["rising_min_weeks"] or pd.isna(r.get(rising)):
            cand = new_rising if new_rising != lead else None
            if cand is None:
                rest = [t for t in r.dropna().sort_values().index if t not in (lead, "반도체")]
                cand = rest[0] if rest else None
            if cand != rising:
                rising, held = cand, 0
            elif held >= th["rising_min_weeks"]:
                held = 0
        rows.append({"week": w, "lead": lead, "rising": rising})
    return pd.DataFrame(rows).set_index("week")


def portfolio_targets(week: pd.Timestamp, ranks: dict, prices: dict[str, pd.Series], core_on: float,
                      target: dict | None = None, trend: bool = False, themes: tuple | None = None) -> dict[str, float]:
    """한 주의 목표 비중 {티커 또는 'CASH': 비중}. themes=(주도, 떠오르는)를 주면 그대로 씀."""
    tg = {**PORTFOLIO_TARGET, **(target or {})}
    if themes is not None:
        lead, rising = themes
    else:
        lead, rising = pick_themes(ranks["rank"].loc[week], ranks["rank_prev"].loc[week], ranks["above50"].loc[week])
    out: dict[str, float] = {}

    def add(t, w):
        out[t] = out.get(t, 0.0) + w

    add("SOXL" if core_on >= 0.5 else "CASH", tg["core"])
    for theme, w in ((lead, tg["lead"]), (rising, tg["rising"])):
        vehicle, _ = theme_vehicle(theme, prices, week)
        if vehicle is None:
            add("CASH", w)
            continue
        if trend:
            base = THEME_ETFS[theme][0]
            b = prices.get(base, pd.Series(dtype=float)).dropna()
            b = b[b.index <= week]
            if len(b) < 200 or b.iloc[-1] < b.tail(200).mean():
                add("CASH", w)
                continue
        add(vehicle, w)
    cash_rest = 1 - sum(out.values())
    if cash_rest > 1e-9:
        add("CASH", cash_rest)
    return out


def simulate_portfolio(weekly: pd.DataFrame, targets: dict[pd.Timestamp, dict], policy: str,
                       band: float = 0.05, fee_bps: float = 10) -> pd.DataFrame:
    """주간 시뮬레이션. weekly = 주별 종가(열=티커). policy: week/month/band/none.
    반환: 주별 가치(value), 회전율(turnover), 보유 비중(weights)."""
    rets = weekly.pct_change()
    dates = [d for d in weekly.index if d in targets]
    hold: dict[str, float] = {}
    value, rows, prev_month = 1.0, [], None
    for i, d in enumerate(dates):
        if i > 0:
            grow = 0.0
            for t, w in hold.items():
                r = 0.0 if t == "CASH" else float(rets.at[d, t]) if pd.notna(rets.at[d, t]) else 0.0
                grow += w * (1 + r)
            hold = {t: w * (1 + (0.0 if t == "CASH" else float(rets.at[d, t]) if pd.notna(rets.at[d, t]) else 0.0)) / grow
                    for t, w in hold.items()}
            value *= grow
        tgt = targets[d]
        drift = max(abs(tgt.get(k, 0) - hold.get(k, 0)) for k in set(tgt) | set(hold)) if hold else 1.0
        full = (not hold or policy == "week"
                or (policy == "month" and d.month != prev_month)
                or (policy == "band" and drift > band))
        before = dict(hold)
        if policy == "harvest" and hold:
            # 수익 실현형: 목표보다 band(상대 25%) 넘게 커진 종목은 초과분을 팔아 현금으로,
            # 목표보다 band 넘게 작아진 종목은 현금으로 목표까지 다시 삼 (현금이 모자라면 있는 만큼)
            removed = {k: w for k, w in hold.items() if k not in tgt}
            if removed:          # 테마·핵심 상태 교체는 그 칸만 바꿈
                freed = sum(removed.values())
                hold = {k: w for k, w in hold.items() if k in tgt}
                added = [k for k in tgt if k not in hold and k != "CASH"]
                tw = sum(tgt[k] for k in added)
                for k in added:
                    hold[k] = freed * tgt[k] / tw
                if not added:
                    hold["CASH"] = hold.get("CASH", 0.0) + freed
            for k in [k for k in tgt if k != "CASH"]:
                w, t_ = hold.get(k, 0.0), tgt[k]
                if w > t_ * (1 + band):
                    hold["CASH"] = hold.get("CASH", 0.0) + (w - t_)
                    hold[k] = t_
            for k in [k for k in tgt if k != "CASH"]:
                w, t_ = hold.get(k, 0.0), tgt[k]
                if w < t_ * (1 - band) and hold.get("CASH", 0.0) > 1e-9:
                    buy = min(t_ - w, hold["CASH"])
                    hold[k] = w + buy
                    hold["CASH"] -= buy
        elif full:
            hold = dict(tgt)
        else:
            # 테마·핵심 상태가 바뀐 칸만 교체: 빠진 종목을 팔아 새 종목을 목표 비율대로 삼 (나머지는 그대로)
            removed = {k: w for k, w in hold.items() if k not in tgt}
            added = [k for k in tgt if k not in hold]
            if removed or added:
                freed = sum(removed.values())
                hold = {k: w for k, w in hold.items() if k in tgt}
                if added:
                    tw = sum(tgt[k] for k in added)
                    for k in added:
                        hold[k] = hold.get(k, 0.0) + freed * tgt[k] / tw
                elif freed > 0:
                    k = "CASH" if "CASH" in tgt else max(tgt, key=tgt.get)
                    hold[k] = hold.get(k, 0.0) + freed
        turnover = sum(abs(hold.get(k, 0) - before.get(k, 0)) for k in set(hold) | set(before) if k != "CASH")
        if turnover > 0:
            value *= 1 - turnover * fee_bps / 10_000
        prev_month = d.month
        rows.append({"week": d, "value": value, "turnover": turnover, "weights": dict(hold)})
    return pd.DataFrame(rows).set_index("week")


def portfolio_stats(value: pd.Series, live_start: str | None = None) -> dict:
    v = value.dropna()
    r = v.pct_change().dropna()
    yrs = len(r) / 52
    cagr = (v.iloc[-1] / v.iloc[0]) ** (1 / yrs) - 1 if yrs > 0 else np.nan
    dd = v / v.cummax() - 1
    under = (dd < -1e-9).astype(int)
    longest = int(under.groupby((under == 0).cumsum()).sum().max()) if len(under) else 0
    cut = v.index[-1] - pd.Timedelta(weeks=104)
    rv = v[v.index >= cut]
    out = {"연평균(%)": round(cagr * 100, 1), "최대 낙폭(%)": round(float(dd.min() * 100), 1),
           "칼마": round(cagr / abs(dd.min()), 2) if dd.min() < 0 else np.nan, "최장 회복(주)": longest,
           "최근 2년(%)": round(float((rv.iloc[-1] / rv.iloc[0] - 1) * 100), 1) if len(rv) > 4 else np.nan}
    if live_start:
        lv = v[v.index >= pd.Timestamp(live_start)]
        out["실전(%)"] = round(float((lv.iloc[-1] / lv.iloc[0] - 1) * 100), 2) if len(lv) > 1 else np.nan
    return out


PORTFOLIO_TICKERS = sorted({"SOXL", "SPY"} | {b for b, _ in THEME_ETFS.values()} |
                           {t for _, levs in THEME_ETFS.values() for t, _ in levs})


def portfolio_lab(daily: dict[str, pd.Series], core_state: pd.Series, asof: pd.Timestamp,
                  target: dict | None = None) -> dict:
    """테마 순위 재현 → 유지 규칙 → 주별 목표 비중 → 선수별 시뮬레이션. daily = {티커: 일별 종가}."""
    weeks = pd.date_range(PORTFOLIO_START, asof, freq="W-FRI")
    weeks = weeks[weeks <= asof]
    ranks = theme_rank_history({th: daily[b] for th, (b, _) in THEME_ETFS.items() if b in daily}, weeks)
    cs = core_state.reindex(core_state.index.union(weeks)).ffill().reindex(weeks).fillna(1.0)
    weekly = pd.DataFrame({t: s_.resample("W-FRI").last() for t, s_ in daily.items()}).reindex(weeks)
    sched = theme_schedule(weeks, ranks)
    th_of = {d: (sched.at[d, "lead"], sched.at[d, "rising"]) for d in weeks}
    base_t = {d: portfolio_targets(d, ranks, daily, float(cs.loc[d]), target, themes=th_of[d]) for d in weeks}
    trend_t = {d: portfolio_targets(d, ranks, daily, float(cs.loc[d]), target, trend=True, themes=th_of[d])
               for d in weeks}
    harvest_t = {d: with_cash_buffer(t, HARVEST["cash"]) for d, t in base_t.items()}
    runs = {"pf_harvest": (harvest_t, "harvest"), "pf_month": (base_t, "month"), "pf_week": (base_t, "week"),
            "pf_band": (base_t, "band"), "pf_none": (base_t, "none"), "pf_trend": (trend_t, "month"),
            "bm_soxl": ({d: {"SOXL": 1.0} for d in weeks}, "none"), "bm_spy": ({d: {"SPY": 1.0} for d in weeks}, "none")}
    curves, rows = {}, []
    for pid, (tg, pol) in runs.items():
        sim = simulate_portfolio(weekly, tg, pol, band=HARVEST["band"] if pol == "harvest" else 0.05)
        curves[pid] = sim["value"]
        rows.append({"id": pid, "선수": PORTFOLIO_PLAYERS[pid], **portfolio_stats(sim["value"], PORTFOLIO_LIVE_START),
                     "연 회전율(%)": round(float(sim["turnover"].sum() / max(len(sim) / 52, 1e-9) * 100), 0)})
    last = weeks[-1]
    lead, rising = th_of[last]
    raw = pick_themes(ranks["rank"].loc[last], ranks["rank_prev"].loc[last], ranks["above50"].loc[last])
    return {"table": pd.DataFrame(rows), "curves": pd.DataFrame(curves), "week": last,
            "base": base_t[last], "trend": trend_t[last], "harvest": harvest_t[last], "lead": lead, "rising": rising, "raw": raw,
            "core_on": float(cs.loc[last]),
            "vehicles": {th: theme_vehicle(th, daily, last) for th in (lead, rising) if th},
            "ranks": ranks["rank"].loc[last].dropna().sort_values(),
            "switches": int((sched["lead"] != sched["lead"].shift()).sum() + (sched["rising"] != sched["rising"].shift()).sum())}


def with_cash_buffer(target: dict[str, float], cash: float) -> dict[str, float]:
    """목표 비중에 현금 완충(예: 20%)을 넣음: 나머지 비중을 그만큼 줄이고 현금에 더함."""
    out = {k: v * (1 - cash) for k, v in target.items()}
    out["CASH"] = out.get("CASH", 0.0) + cash
    return out


def harvest_orders(holdings: pd.DataFrame, prices: dict[str, float], target: dict[str, float],
                   cash: float = 0.0, new_cash: float = 0.0, band: float | None = None) -> pd.DataFrame:
    """수익 실현형 리밸런싱 주문: 목표보다 band(상대) 넘게 커진 종목은 초과분 매도 → 현금,
    목표보다 band 넘게 작아진 종목(또는 아직 없는 목표 종목)은 현금+새 돈으로 목표까지 매수."""
    band = HARVEST["band"] if band is None else band
    cur = {r["ticker"]: float(r["shares"]) * prices.get(r["ticker"], np.nan) for _, r in holdings.iterrows()}
    cur = {k: v for k, v in cur.items() if pd.notna(v)}
    pool = cash + new_cash
    total = sum(cur.values()) + pool
    keys = sorted(set(cur) | {k for k in target if k != "CASH"})
    rows, sells = [], {}
    for k in keys:
        t_ = target.get(k, 0.0) * total
        v = cur.get(k, 0.0)
        if t_ == 0 and v > 0:
            sells[k] = 0.0          # 목표에 없는 종목은 자동으로 팔지 않음(장기 보유분) → 표시만
        elif v > t_ * (1 + band):
            sells[k] = v - t_
    pool += sum(sells.values())
    buys = {}
    need = {k: target.get(k, 0.0) * total - cur.get(k, 0.0) for k in keys
            if target.get(k, 0.0) > 0 and cur.get(k, 0.0) < target.get(k, 0.0) * total * (1 - band)}
    s_ = sum(need.values())
    scale = min(1.0, pool / s_) if s_ > 0 else 0.0
    for k, n in need.items():
        buys[k] = n * scale
    for k in keys:
        px = prices.get(k)
        v, tw = cur.get(k, 0.0), target.get(k, 0.0)
        amt = sells.get(k, 0.0) or buys.get(k, 0.0)
        if k in sells and sells[k] > 1:
            act, why = "매도", f"목표보다 {(v / (tw * total) - 1) * 100:.0f}% 커짐 → 초과분 현금화"
        elif k in buys and buys[k] > 1:
            act, why = "매수", "목표보다 많이 작아짐 → 현금으로 다시 채움" if v > 0 else "목표 종목 새로 담기"
        elif tw == 0 and v > 0:
            act, why = "유지", "목표에 없는 종목(장기 보유) · 자동 매도하지 않음"
        else:
            act, why = "유지", f"목표 ±{band * 100:.0f}% 안"
        rows.append({"종목": k, "지금 금액($)": round(v, 2), "지금 비중(%)": round(v / total * 100, 1) if total else 0,
                     "목표 비중(%)": round(tw * 100, 1), "주문": act if amt > 1 or act == "유지" else "유지",
                     "금액($)": round(amt, 2) if amt > 1 else np.nan,
                     "주식 수": round(amt / px, 4) if amt > 1 and px else np.nan, "이유": why})
    left = pool - sum(buys.values())
    rows.append({"종목": "현금", "지금 금액($)": round(cash + new_cash, 2),
                 "지금 비중(%)": round((cash + new_cash) / total * 100, 1) if total else 0,
                 "목표 비중(%)": round(target.get("CASH", 0.0) * 100, 1), "주문": "",
                 "금액($)": round(left, 2), "주식 수": np.nan, "이유": "주문 뒤 남는 현금"})
    return pd.DataFrame(rows)


PORTFOLIO_CHAMPION = "pf_harvest"
PORTFOLIO_PROMOTE = {"weeks": 52, "mdd_slack": 5.0}
PORTFOLIO_MODE = {"pf_harvest": "수익 실현형", "pf_month": "목표에 정확히", "pf_week": "목표에 정확히",
                  "pf_band": "목표에 정확히", "pf_none": "목표에 정확히", "pf_trend": "목표에 정확히"}
PORTFOLIO_TIMING = {"pf_harvest": "매주 확인: 목표보다 많이 커진 종목만 팔고, 많이 작아진 종목만 다시 삼",
                    "pf_month": "매달 첫 금요일에 목표 비중으로 맞춤 (그 사이엔 테마가 바뀐 칸만 교체)",
                    "pf_week": "매주 금요일 목표 비중으로 맞춤", "pf_band": "어느 종목이든 목표와 5%p 넘게 벌어지면 전체를 맞춤",
                    "pf_none": "테마가 바뀐 칸만 교체, 나머지는 그대로", "pf_trend": "매달 맞추되 200일선 아래 테마는 현금"}


def portfolio_verdicts(curves: pd.DataFrame, champion: str, live_start: str = PORTFOLIO_LIVE_START,
                       th: dict | None = None) -> dict[str, tuple[str, str]]:
    """리밸런싱 방식 교체 판정: 실전 기간(live_start 이후)만으로 챔피언과 비교.
    52주 이상 + 칼마가 더 높고 + 최대 낙폭이 5%p 넘게 나쁘지 않으면 '교체 추천'."""
    th = {**PORTFOLIO_PROMOTE, **(th or {})}
    live = curves[curves.index >= pd.Timestamp(live_start)]
    out = {}
    if champion not in live.columns:
        return out
    weeks = len(live) - 1

    def stat(v):
        v = v.dropna()
        if len(v) < 3:
            return np.nan, np.nan, np.nan
        yrs = (len(v) - 1) / 52
        cagr = (v.iloc[-1] / v.iloc[0]) ** (1 / yrs) - 1 if yrs > 0 else np.nan
        mdd = float((v / v.cummax() - 1).min() * 100)
        cal = cagr * 100 / abs(mdd) if mdd < 0 else (np.inf if cagr > 0 else np.nan)
        return cagr * 100, mdd, cal

    c_cagr, c_mdd, c_cal = stat(live[champion])
    for pid in live.columns:
        if pid == champion or pid.startswith("bm_"):
            continue
        if weeks < th["weeks"]:
            out[pid] = ("short", f"실전 {max(weeks, 0)}주 / 필요 {th['weeks']}주")
            continue
        cagr, mdd, cal = stat(live[pid])
        detail = f"실전 칼마 {cal:.2f} vs {c_cal:.2f} · 낙폭 {mdd:.1f}% vs {c_mdd:.1f}%"
        better = (cal > c_cal) or (np.isinf(cal) and np.isinf(c_cal) and cagr > c_cagr)
        if pd.notna(cal) and pd.notna(c_cal) and better and mdd >= c_mdd - th["mdd_slack"]:
            out[pid] = ("promote", "교체 추천 · " + detail)
        else:
            out[pid] = ("hold", "챔피언 유지 · " + detail)
    return out


def rebalance_orders(holdings: pd.DataFrame, prices: dict[str, float], target: dict[str, float],
                     new_cash: float = 0.0, buy_only: bool = False) -> pd.DataFrame:
    """현재 보유(ticker, shares) + 새로 넣을 돈 → 목표 비중에 맞추는 주문(소수점 주 허용).
    buy_only면 팔지 않고 새 돈으로 모자란 종목만 채움(세금이 생기는 매도 피하기)."""
    cur = {r["ticker"]: float(r["shares"]) * prices.get(r["ticker"], np.nan) for _, r in holdings.iterrows()}
    cur = {k: v for k, v in cur.items() if pd.notna(v)}
    total = sum(cur.values()) + new_cash
    keys = sorted(set(cur) | {k for k in target if k != "CASH"})
    want = {k: target.get(k, 0.0) * total for k in keys}
    diff = {k: want[k] - cur.get(k, 0.0) for k in keys}
    if buy_only:
        need = {k: max(d, 0.0) for k, d in diff.items()}
        s_ = sum(need.values())
        scale = min(1.0, new_cash / s_) if s_ > 0 else 0.0
        diff = {k: need[k] * scale for k in keys}
    rows = []
    for k in keys:
        px = prices.get(k)
        if px is None or not np.isfinite(px) or abs(diff[k]) < 1:
            act = "유지"
        else:
            act = "매수" if diff[k] > 0 else "매도"
        rows.append({"종목": k, "지금 금액($)": round(cur.get(k, 0.0), 2), "지금 비중(%)": round(cur.get(k, 0.0) / total * 100, 1) if total else 0,
                     "목표 비중(%)": round(target.get(k, 0.0) * 100, 1), "주문": act,
                     "금액($)": round(abs(diff[k]), 2), "주식 수": round(abs(diff[k]) / px, 4) if px else np.nan})
    cash_t = target.get("CASH", 0.0)
    rows.append({"종목": "현금", "지금 금액($)": round(new_cash, 2), "지금 비중(%)": round(new_cash / total * 100, 1) if total else 0,
                 "목표 비중(%)": round(cash_t * 100, 1), "주문": "", "금액($)": np.nan, "주식 수": np.nan})
    return pd.DataFrame(rows)


# ==========================================================================
# 20. 나의 투자 원칙 · 위험 관리 · 세금 장부 · 무한매수 사이클
# ==========================================================================
SETTINGS_KEY_PLAN = "plan"
INSIGHT_TABLE = "valhalla_insights"
DEFAULT_PRINCIPLES = {
    "buy_target_krw": 250_000, "buy_max_krw": 300_000,     # 사용자 원칙: 무한매수 1회(하루) 매수 25만 원, 최대 30만 원
    "extra": [],                                            # 사용자가 나중에 추가하는 원칙(문장)
}
TAX = {"deduction_krw": 2_500_000, "rate": 0.22}
CYCLE_METHODS = {"⑥": ("H안 60분할 +10% 전량 익절 · 이익 빼 둠", 60, 0.10, False),
                 "①": ("내 방식 40분할 +10% 전량 익절", 40, 0.10, False),
                 "②": ("V2형 별지점 1/4 분할 익절", 40, 0.10, True),
                 "④": ("V2형 + 쿼터 손절 + 200일선", 40, 0.10, True),
                 "기타": ("직접 관리", 40, 0.10, False)}


def daily_buy_amounts(journal: pd.DataFrame, fx) -> pd.DataFrame:
    """계좌·날짜별 매수 합계(원). 무한매수 1회 = 하루 매수로 봄. fx = 숫자(한 환율) 또는 날짜별 시리즈(그날 환율)."""
    if journal is None or journal.empty:
        return pd.DataFrame(columns=["Account", "Date", "Ticker", "usd", "krw"])
    b = journal[journal["Action"] == "Buy"].copy()
    b["usd"] = b["Qty"].astype(float) * b["Price"].astype(float)
    b["qty"] = b["Qty"].astype(float)
    g = b.groupby(["Account", "Date", "Ticker"], as_index=False)[["usd", "qty"]].sum()
    if isinstance(fx, pd.Series) and len(fx):
        fxs = fx.dropna().sort_index()
        g["krw"] = [round(u * fx_on(fxs, d)) for u, d in zip(g["usd"], g["Date"])]
    else:
        g["krw"] = (g["usd"] * float(fx)).round(0)
    return g.sort_values(["Date", "Account"])


PRINCIPLE_HISTORY_DEFAULT = [{"from": "2000-01-01", "target": 250_000, "max": 300_000, "splits": 40},
                             {"from": "2026-12-01", "target": 170_000, "max": 200_000, "splits": 60, "carry": True}]


def principle_on(day, history: list | None = None) -> dict:
    """그날 적용되는 하루 매수 원칙 (기간별)."""
    hist = sorted(history or PRINCIPLE_HISTORY_DEFAULT, key=lambda x: x["from"])
    cur = hist[0]
    for h in hist:
        if str(day)[:10] >= h["from"]:
            cur = h
    return cur


def apply_principles(amounts: pd.DataFrame, history: list | None = None) -> pd.DataFrame:
    """매수 표에 그날 원칙(목표·최대)을 붙여요 — 2026년 매수는 25만/30만, H안 뒤는 17만/20만으로 따로 채점."""
    a = amounts.copy()
    if a.empty:
        a["tgt"], a["hard"] = [], []
        return a
    ps = [principle_on(d, history) for d in a["Date"]]
    a["tgt"] = [p["target"] for p in ps]
    a["hard"] = [p["max"] for p in ps]
    # 1주 가격이 하루 목표보다 비싼 날 = 예산 이월 → 그 계좌의 최근 5거래일 평균으로 채점
    a["px_krw"] = a["krw"] / a["qty"].where(a["qty"] > 0) if "qty" in a else np.nan
    a["eval_krw"] = a["krw"].astype(float)
    a["판정"] = "하루"
    carry = a["px_krw"] > a["tgt"] if "qty" in a else pd.Series(False, index=a.index)
    # 적립 방식 기간: 적립금으로 하루 최대를 넘겨 산 날(예: 1주 10.5만 × 2주)도 5거래일 평균으로
    flag = pd.Series([bool(p.get("carry")) for p in ps], index=a.index)
    one_extra = (a["krw"] > a["hard"]) & ((a["krw"] - a["px_krw"]) < a["tgt"])   # 1주 더 산 날 (빼면 목표 미만)
    carry = carry | (flag & one_extra.fillna(False))
    if carry.any():
        a["_d"] = pd.to_datetime(a["Date"])
        for i in a.index[carry]:
            acc, d = a.at[i, "Account"], a.at[i, "_d"]
            lo = d - pd.offsets.BDay(4)
            win = a[(a["Account"] == acc) & (a["_d"] >= lo) & (a["_d"] <= d)]
            a.at[i, "eval_krw"] = float(win["krw"].sum()) / 5
            a.at[i, "판정"] = "5일 평균"
        a = a.drop(columns=["_d"])
    return a


def check_buy_principle(amounts: pd.DataFrame, target: float, hard: float) -> dict:
    """원칙 점검: 하루 매수가 최대치를 넘은 날, 목표를 넘은 날. 표에 tgt·hard 칸이 있으면 줄마다 그 원칙으로."""
    if amounts is None or amounts.empty:
        return {"days": 0, "over_hard": pd.DataFrame(), "over_target": 0, "share_ok": np.nan}
    h = amounts["hard"] if "hard" in amounts else hard
    t = amounts["tgt"] if "tgt" in amounts else target
    k = amounts["eval_krw"] if "eval_krw" in amounts else amounts["krw"]
    over_h = amounts[k > h]
    over_t = amounts[(k > t) & (k <= h)]
    return {"days": len(amounts), "over_hard": over_h, "over_target": len(over_t),
            "share_ok": round(float((k <= h).mean() * 100), 1)}


def buy_qty_for_budget(price_usd: float, fx: float, target: float, hard: float) -> dict:
    """원칙 금액 안에서 살 수 있는 주식 수(정수, 키움 LOC 기준)."""
    if not price_usd or price_usd <= 0:
        return {"qty": 0, "krw": 0}
    per = price_usd * fx
    q = int(target // per)
    if q == 0 and per <= hard:
        q = 1
    return {"qty": q, "krw": round(q * per), "per_share_krw": round(per)}


def leverage_of(ticker: str) -> int:
    cat = category_of(ticker) if ticker in SIGNAL_UNIVERSE else None
    if cat == "3배 ETF":
        return 3
    if cat == "2배 ETF":
        return 2
    for _, levs in THEME_ETFS.values():
        for t, k in levs:
            if t == ticker:
                return k
    return 1


SEMI_TICKERS = {"SOXL", "USD", "SOXX", "NVDA", "AVGO", "MU", "MRVL", "AMD", "TSM", "SMH", "SKHY"}


def exposure_table(rows: list[dict]) -> pd.DataFrame:
    """rows = [{account, ticker, qty, price}] → 금액·레버리지·반도체 여부."""
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["value"] = df["qty"].astype(float) * df["price"].astype(float)
    df["lev"] = df["ticker"].map(leverage_of)
    df["semi"] = df["ticker"].isin(SEMI_TICKERS)
    return df


def stress_test(exp: pd.DataFrame, shocks=(-0.10, -0.20, -0.30), cash: float = 0.0) -> pd.DataFrame:
    """기초자산이 하루에 shock만큼 빠질 때 예상 손실(레버리지 배수 × 하락, -100% 한도). 현금은 그대로."""
    total = float(exp["value"].sum()) + cash if not exp.empty else cash
    rows = []
    for sc in shocks:
        for name, mask in (("반도체만", exp["semi"]), ("시장 전체", pd.Series(True, index=exp.index))):
            loss = float((exp.loc[mask, "value"] * (exp.loc[mask, "lev"] * sc).clip(lower=-1.0)).sum())
            rows.append({"시나리오": f"{name} {sc * 100:.0f}%", "예상 손실($)": round(loss, 0),
                         "전체 자산 대비(%)": round(loss / total * 100, 1) if total else np.nan})
    return pd.DataFrame(rows)


def realized_by_year(journal: pd.DataFrame, year: int, fx: pd.Series | None = None) -> pd.DataFrame:
    """계좌별 그해 실현 손익 (이동평균 원가법).
    realized_usd = 달러 기준. realized_krw = 세금 계산 방식(매수일 환율로 원화 원가, 매도일 환율로 원화 매도액).
    fx = 날짜별 원/달러 환율(없으면 원화 칸은 비움). oversold = 일지에 없는 매수분을 판 수량(시작일 이전 매수 누락 신호)."""
    cols = ["Account", "Ticker", "realized_usd", "realized_krw", "sells", "oversold", "first", "last"]
    if journal is None or journal.empty:
        return pd.DataFrame(columns=cols)
    fxs = fx.dropna().sort_index() if fx is not None and len(fx) else None

    def rate(d):
        if fxs is None:
            return np.nan
        i = fxs.index.searchsorted(pd.Timestamp(d), side="right") - 1
        return float(fxs.iloc[max(i, 0)])
    rows = []
    for (acc, tk), g in journal.groupby(["Account", "Ticker"]):
        qty = cost = cost_k = 0.0
        real = real_k = over = 0.0
        n = 0
        for r in sort_trades(g).itertuples(index=False):
            q, pr = float(r.Qty), float(r.Price)
            if not (q > 0 and pr > 0):
                continue
            k = rate(r.Date)
            if r.Action == "Buy":
                qty += q
                cost += q * pr
                cost_k += q * pr * k
            elif r.Action == "Sell":
                if q > qty + 1e-9 and str(r.Date)[:4] == str(year):
                    over += q - qty
                if qty <= 1e-12:
                    continue
                sq = min(q, qty)
                avg, avg_k = cost / qty, cost_k / qty
                if str(r.Date)[:4] == str(year):
                    real += (pr - avg) * sq
                    real_k += pr * sq * k - avg_k * sq
                    n += 1
                cost -= avg * sq
                cost_k -= avg_k * sq
                qty -= sq
                if qty <= 1e-9:
                    qty = cost = cost_k = 0.0
        rows.append({"Account": acc, "Ticker": tk, "realized_usd": round(real, 2),
                     "realized_krw": round(real_k) if fxs is not None else np.nan, "sells": n, "oversold": round(over, 4),
                     "first": str(g["Date"].min())[:10], "last": str(g["Date"].max())[:10]})
    return pd.DataFrame(rows, columns=cols)


def harvest_plan(realized_krw: float, accounts: pd.DataFrame, price: float, fx: float) -> dict:
    """올해 과세 대상 이익을 0으로 만들려면 몇 주를 팔아야 하나 (같은 날 재매수 전제).
    accounts = [Account, Qty, Avg]. 손실이 큰 계좌부터 채움."""
    taxable = max(0.0, realized_krw - TAX["deduction_krw"])
    out = {"realized_krw": realized_krw, "taxable_krw": taxable, "tax_krw": round(taxable * TAX["rate"]),
           "rows": pd.DataFrame(), "shares": 0, "covered_krw": 0.0}
    if taxable <= 0 or accounts is None or accounts.empty or not price:
        return out
    acc = accounts.copy()
    acc["loss_per_share_krw"] = (acc["Avg"].astype(float) - price) * fx
    acc = acc[acc["loss_per_share_krw"] > 0].sort_values("loss_per_share_krw", ascending=False)
    need, rows = taxable, []
    for _, r in acc.iterrows():
        if need <= 0:
            break
        per = float(r["loss_per_share_krw"])
        q = int(min(float(r["Qty"]), np.ceil(need / per)))
        if q <= 0:
            continue
        rows.append({"계좌": r["Account"], "팔 주식 수": q, "주당 손실(원)": round(per), "실현 손실(원)": round(q * per)})
        need -= q * per
    df = pd.DataFrame(rows)
    out.update({"rows": df, "shares": int(df["팔 주식 수"].sum()) if not df.empty else 0,
                "covered_krw": float(df["실현 손실(원)"].sum()) if not df.empty else 0.0})
    return out


def cycle_status(qty: float, avg: float, t: float, price: float, method: str = "①", budget_krw: float = 0,
                 unit_krw: float = 250_000, fx: float = 1350.0) -> dict:
    """무한매수 사이클 상태: 회차, 목표가(①=평단+10%, V2형=별지점), 손익, 남은 예산."""
    _, splits, target, star = CYCLE_METHODS.get(method, CYCLE_METHODS["기타"])
    sell_px = avg * (1 + target) if avg else np.nan
    star_px = avg * (1 + target - t / 2 / 100 * (40 / splits)) if (star and avg) else np.nan
    invested_krw = qty * avg * fx
    return {"회차": round(t, 1), "진행률(%)": round(t / splits * 100, 0), "평단($)": round(avg, 2),
            "목표가($)": round(sell_px, 2) if pd.notna(sell_px) else np.nan,
            "별지점($)": round(star_px, 2) if pd.notna(star_px) else np.nan,
            "현재 손익(%)": round((price / avg - 1) * 100, 1) if avg else np.nan,
            "투입(원)": round(invested_krw), "남은 예산(원)": round(max(budget_krw - invested_krw, 0)) if budget_krw else np.nan,
            "남은 회차": int(max(budget_krw - invested_krw, 0) // unit_krw) if budget_krw and unit_krw else np.nan}


def sb_fetch_all(sb, table: str, eq: dict | None = None, page: int = 1000) -> list[dict]:
    """Supabase 1,000행 제한을 넘겨 끝까지 읽기."""
    rows, start = [], 0
    while True:
        q = sb.table(table).select("*")
        for k, v in (eq or {}).items():
            q = q.eq(k, v)
        batch = _rows(q.order("id").range(start, start + page - 1).execute())
        rows.extend(batch)
        if len(batch) < page:
            return rows
        start += page


# ==========================================================================
# 21. 내 상황 시나리오 관제 (자동 시나리오 판정 · 이벤트 관문 · 계좌별 대응)
#   시나리오: A 추가 하락 / B 박스권 / C 매물대 돌파 / D 강한 회복
#   이벤트 관문: 큰 발표 전에는 새 매수·매도를 미루고, 발표가 지나고 시장이 소화한 뒤 대응
#   예측 도구가 아니라 '미리 정한 대응을 지키게 하는' 도구. 원칙 금액을 넘는 제안은 만들지 않음.
# ==========================================================================
SCENARIO_KEY = "scenario"                 # plan 설정 안의 하위 키
SCENARIO_DEFAULTS = {
    "exit_target": 102.0,                 # 탈출 목표가 (올해 이익만큼만 손해 보고 나오는 가격)
    "tranches": [70.0, 85.0, 102.0],      # D 시나리오 단계적 탈출 가격 (각 1/3)
    "resistance": None,                   # 매물대 직접 입력 (None = 차트에서 자동 계산)
    "cash_per_account_krw": 500_000,      # 키움 계좌당 예수금
    "rebuy": "미정",                      # 12월 다시 사기: 미정 / 전부 / 절반 / 비율 직접
    "loss_krw": 0,                        # 12월에 손절(손실 실현)할 금액(원) → 팔 주식 수 계산
    "rebuy_pct": 70.0,                    # 비율 직접: 다시 살 비율(%)
    "rebought": False,                    # 12월 다시 사기 완료 여부
    "rebuy_price": None,                  # 다시 산 가격
    "dip_steps": [0.15, 0.30],            # 총알을 쓰는 하락폭 (다시 산 가격 또는 지금 가격 기준)
    "take_profit": 0.10,                  # 새 사이클 익절 (기법 ① = 평단 +10%)
    "wait_before_h": 24,                  # 큰 발표 몇 시간 전부터 보류
    "settle_after_h": 12,                 # 발표 뒤 몇 시간은 소화 시간 (다음 장 종가 확인)
}
REBUY_MODES = ["미정", "전부", "절반", "비율 직접"]


def shares_for_loss(loss_krw: float, accounts: pd.DataFrame, price: float, fx: float) -> dict:
    """손절할 금액(원) → 팔 주식 수. 1주당 손실이 큰 계좌부터, 필요한 만큼만. accounts = [Account, Qty, Avg]."""
    if not loss_krw or accounts is None or accounts.empty or not price:
        return {"shares": 0, "covered_krw": 0.0, "rows": pd.DataFrame()}
    hp = harvest_plan(float(loss_krw) + TAX["deduction_krw"], accounts, price, fx)
    return {"shares": hp["shares"], "covered_krw": hp["covered_krw"], "rows": hp["rows"]}


def allocate_cash_out(qtys: list[float], total_krw: float, price: float, fx: float) -> list[int]:
    """총 얼마치를 현금으로 남길지 → 계좌별로 다시 사지 않을 주식 수.
    보유 수량 비율로 나누고, 반올림 차이는 남는 몫이 큰 계좌부터 채움(최대한 목표 금액에 가깝게)."""
    q = [int(np.floor(x or 0)) for x in qtys]
    per = price * fx
    if per <= 0 or total_krw <= 0 or sum(q) == 0:
        return [0] * len(q)
    need = min(int(round(total_krw / per)), sum(q))
    raw = [need * x / sum(q) for x in q]
    out = [min(int(np.floor(r)), x) for r, x in zip(raw, q)]
    for i in sorted(range(len(q)), key=lambda i: -(raw[i] - out[i])):
        if sum(out) >= need:
            break
        if out[i] < q[i]:
            out[i] += 1
    return out


def rebuy_keep(qty: float, mode: str, s: dict, cash_krw: float, price: float, fx: float) -> int:
    """12월에 판 뒤 다시 살 주식 수. 손실 실현(세금 상쇄)은 다시 사는 양과 상관없이 판 순간 확정."""
    qty = int(np.floor(qty))
    if mode == "절반":
        return qty // 2
    if mode == "비율 직접":
        return int(np.floor(qty * min(max(float(s.get("rebuy_pct") or 0), 0), 100) / 100))
    return qty


def rebuy_label(mode: str, s: dict) -> str:
    if mode == "비율 직접":
        return f"{float(s.get('rebuy_pct') or 0):g}%"
    return mode


SCENARIO_NAMES = {"A": "A · 추가 하락", "B": "B · 박스권", "C": "C · 매물대 돌파", "D": "D · 강한 회복"}
BIG_EVENT_WORDS = ("FOMC", "PCE", "CPI", "고용", "실적", "청문회", "GDP")


def scenario_settings(plan: dict) -> dict:
    return {**SCENARIO_DEFAULTS, **((plan or {}).get(SCENARIO_KEY) or {})}


def volume_resistance(df: pd.DataFrame, price: float, lookback: int = 250, step_pct: float = 0.005,
                      smooth_pct: float = 0.03, band_share: float = 0.7) -> dict:
    """가격대별 거래량(매물대)을 띠로.
    - 칸 너비 = 지금 가격의 0.5% (예: $33이면 약 $0.17)
    - 하루 거래량을 그날 저가~고가에 고르게 나눠 담음(종가 한 점보다 실제에 가까움)
    - 약 3% 폭으로 부드럽게 한 뒤, 지금 가격 위에서 가장 두꺼운 곳 = 저항 중심
    - 중심 거래량의 70% 이상인 이어진 구간 = 저항 띠 (아래쪽도 같은 방식으로 지지 띠)"""
    nan = {"resistance": np.nan, "res_low": np.nan, "res_high": np.nan, "support": np.nan, "sup_low": np.nan, "sup_high": np.nan}
    d = df.dropna(subset=["Close"]).tail(lookback)
    if d.empty or "Volume" not in d or not price:
        return nan
    hi = d["High"].fillna(d["Close"]).to_numpy(float)
    lo = d["Low"].fillna(d["Close"]).to_numpy(float)
    vol = d["Volume"].fillna(0).to_numpy(float)
    step = max(price * step_pct, 0.01)
    base = float(lo.min())
    n = int(np.ceil((float(hi.max()) - base) / step)) + 1
    prof = np.zeros(n)
    for h, l, v in zip(hi, lo, vol):
        i0, i1 = int((l - base) // step), int((h - base) // step)
        prof[i0:i1 + 1] += v / (i1 - i0 + 1)
    k = max(1, int(round(price * smooth_pct / step)))
    sm = np.convolve(prof, np.ones(k) / k, mode="same")
    mids = base + (np.arange(n) + 0.5) * step

    def band(mask):
        if not mask.any() or sm[mask].max() <= 0:
            return np.nan, np.nan, np.nan
        idx = np.where(mask)[0]
        c = int(idx[np.argmax(sm[idx])])
        thr = sm[c] * band_share
        l_, r_ = c, c
        while l_ - 1 >= 0 and mask[l_ - 1] and sm[l_ - 1] >= thr:
            l_ -= 1
        while r_ + 1 < n and mask[r_ + 1] and sm[r_ + 1] >= thr:
            r_ += 1
        return round(float(mids[c]), 2), round(float(mids[l_] - step / 2), 2), round(float(mids[r_] + step / 2), 2)

    rc, rl, rh = band(mids > price * 1.03)
    sc, sl, sh = band(mids < price * 0.97)
    return {"resistance": rc, "res_low": rl, "res_high": rh, "support": sc, "sup_low": sl, "sup_high": sh}


def is_big_event(name: str) -> bool:
    return any(w in name for w in BIG_EVENT_WORDS)


def event_gate(now: pd.Timestamp, before_h: float = 24, after_h: float = 12, calendar=None) -> dict:
    """큰 발표 기준 지금 상태.
    wait   = 발표 before_h 시간 전 ~ 발표 시각: 새 매수·매도 보류
    settle = 발표 ~ 발표+after_h: 시장이 소화 중, 다음 장 종가로 확인
    after  = 발표가 지나고 소화도 끝남(3일 안): 계획대로 대응
    clear  = 가까운 큰 발표 없음"""
    cal = calendar if calendar is not None else EVENT_CALENDAR
    evs = sorted(((pd.Timestamp(w), n, note, ok) for w, n, note, ok in cal if is_big_event(n)), key=lambda x: x[0])
    nxt = next(((t, n) for t, n, _, _ in evs if t > now), None)
    for t, n, _, ok in evs:
        if t - pd.Timedelta(hours=before_h) <= now < t:
            return {"state": "wait", "event": n, "when": t, "until": t + pd.Timedelta(hours=after_h), "confirmed": ok, "next": nxt}
        if t <= now < t + pd.Timedelta(hours=after_h):
            return {"state": "settle", "event": n, "when": t, "until": t + pd.Timedelta(hours=after_h), "confirmed": ok, "next": nxt}
    past = [(t, n, ok) for t, n, _, ok in evs if t + pd.Timedelta(hours=after_h) <= now <= t + pd.Timedelta(days=3)]
    if past:
        t, n, ok = past[-1]
        return {"state": "after", "event": n, "when": t, "until": None, "confirmed": ok, "next": nxt}
    return {"state": "clear", "event": None, "when": None, "until": None, "confirmed": True, "next": nxt}


GATE_TEXT = {
    "wait": "큰 발표 전이에요. 새 매수·매도는 발표 뒤로 미뤄요. 이미 걸어 둔 익절 지정가는 그대로 두세요.",
    "settle": "발표 직후라 시장이 결과를 소화하는 중이에요. 다음 장 종가를 보고 움직여요.",
    "after": "발표가 지나갔어요. 이제 아래 시나리오 대응을 실행해도 돼요.",
    "clear": "가까운 큰 발표가 없어요. 시나리오 대응대로 하면 돼요.",
}


def scenario_checks(price: float, soxl_low: float, sox: float, sox_line: float, resistance: float,
                    week_close: float, v1_on: bool | None, rebound_outcome, tranche1: float,
                    res_low: float | None = None) -> list[dict]:
    """시나리오를 가르는 체크 항목(참/거짓)."""
    def row(name, ok, value, meaning):
        return {"항목": name, "충족": None if ok is None else bool(ok), "지금": value, "뜻": meaning}
    out = [
        row("SOXL 최근 저점 유지", None if pd.isna(soxl_low) else price >= soxl_low,
            f"${price:.2f} / 저점 ${soxl_low:.2f}" if pd.notna(soxl_low) else "—", "깨지면 A(추가 하락)"),
        row("SOX 반등 기준선 유지", None if (pd.isna(sox) or pd.isna(sox_line)) else sox >= sox_line,
            f"{sox:,.0f} / 기준 {sox_line:,.0f}" if pd.notna(sox) and pd.notna(sox_line) else "—", "깨지면 '일시 반등' 확정 → A"),
        row("매물대 띠 진입", None if res_low is None or pd.isna(res_low) else price >= res_low,
            f"${price:.2f} / 띠 아래쪽 ${res_low:.2f}" if res_low is not None and pd.notna(res_low) else "—", "들어가면 물량 구간 · 추격 매수 금지"),
        row("매물대 띠 위 (오늘 종가)", None if pd.isna(resistance) else price > resistance,
            f"${price:.2f} / 띠 위쪽 ${resistance:.2f}" if pd.notna(resistance) else "—", "넘으면 C 후보"),
        row("매물대 띠 위 (주간 종가 확인)", None if (pd.isna(resistance) or pd.isna(week_close)) else week_close > resistance,
            f"주간 ${week_close:.2f}" if pd.notna(week_close) else "—", "주간 종가로 넘어야 C 확정"),
        row("규칙 v1 매수 켜짐", v1_on, "켜짐" if v1_on else ("꺼짐" if v1_on is not None else "—"), "켜지면 C·D 신뢰도 ↑"),
        row(f"1차 탈출가 ${tranche1:.0f} 도달", price >= tranche1, f"${price:.2f}", "넘으면 D(강한 회복)"),
    ]
    if rebound_outcome is not None:
        out.append(row("반등 판별전 결과", bool(rebound_outcome), "추세 전환" if rebound_outcome else "일시 반등", "참고"))
    return out


def pick_scenario(price: float, soxl_low: float, sox: float, sox_line: float, resistance: float,
                  week_close: float, tranche1: float, res_low: float | None = None) -> tuple[str, str]:
    """resistance = 매물대 띠의 위쪽(돌파 기준), res_low = 띠의 아래쪽(물량이 나오기 시작하는 곳)."""
    rl = resistance if res_low is None or pd.isna(res_low) else res_low
    if pd.notna(soxl_low) and price < soxl_low:
        return "A", f"SOXL이 최근 저점 ${soxl_low:.2f} 아래로 내려갔어요."
    if pd.notna(sox) and pd.notna(sox_line) and sox < sox_line:
        return "A", f"SOX가 반등 기준선 {sox_line:,.0f} 아래예요 (일시 반등 확정)."
    if price >= tranche1:
        return "D", f"1차 탈출가 ${tranche1:.0f} 위예요."
    if pd.notna(resistance) and pd.notna(week_close) and week_close > resistance:
        return "C", f"주간 종가 ${week_close:.2f}가 매물대 띠 위쪽 ${resistance:.2f}를 넘어 안착했어요."
    if pd.notna(resistance) and price > resistance:
        return "B", f"오늘은 매물대 띠 위쪽 ${resistance:.2f}를 넘었지만 주간 종가 확인 전이라 아직 B예요 (C 후보)."
    if pd.notna(rl) and price >= rl:
        return "B", f"매물대 띠(${rl:.2f}~{resistance:.2f}) 안이에요. 물량이 나오는 구간이라 추격 매수 금지 (B 상단)."
    lo = f"${soxl_low:.2f}" if pd.notna(soxl_low) else "저점"
    hi = f"${rl:.2f}~{resistance:.2f}" if pd.notna(resistance) else "매물대"
    return "B", f"저점 {lo}과 매물대 띠 {hi} 사이 박스권이에요."


def scenario_accounts(cycles: pd.DataFrame, s: dict, price: float, fx: float, unit_krw: float) -> pd.DataFrame:
    """계좌별 남은 총알·다음 매수가·매도 지정가. 12월 다시 사기 전이면 '전부/절반' 두 경우를 나란히."""
    if cycles is None or cycles.empty or not price:
        return pd.DataFrame()
    cash = float(s["cash_per_account_krw"] or 0)
    ref = float(s["rebuy_price"] or price) if s.get("rebought") else price
    modes = [s["rebuy"]] if s.get("rebuy") in REBUY_MODES[1:] else ["전부", "절반", "비율 직접"]
    rows = []
    for j, (_, r) in enumerate(cycles.iterrows()):
        qty, avg = float(r.get("보유 수량") or 0), float(r.get("평단($)") or 0)
        for m in modes:
            if s.get("rebought"):
                keep = qty
            else:
                keep = rebuy_keep(qty, m, s, cash, ref, fx)
            c = cash if s.get("rebought") else cash + (np.floor(qty) - keep) * ref * fx
            bullets = int(c // unit_krw) if unit_krw else 0
            new_avg = ref
            dips = [round(ref * (1 - d), 2) for d in s["dip_steps"]]
            rows.append({"계좌": r.get("계좌"), "다시 사기": rebuy_label(m, s), "보유(주)": int(keep),
                         "현금화(주)": 0 if s.get("rebought") else int(np.floor(qty) - keep), "새 평단($)": round(new_avg, 2),
                         "예수금(원)": round(c), "남은 총알(발)": bullets,
                         "다음 매수가($)": ", ".join(f"{x:.2f}" for x in dips[:max(1, min(len(dips), bullets))]) if bullets else "총알 없음",
                         "익절 지정가($)": round(new_avg * (1 + float(s["take_profit"])), 2),
                         "지금 평가(원)": round(keep * price * fx),
                         "옛 평단($)": round(avg, 2)})
    return pd.DataFrame(rows)


def scenario_actions(code: str, gate: str, s: dict, price: float, resistance: float, unit_krw: float,
                     max_krw: float, fx: float) -> list[str]:
    """시나리오 × 이벤트 관문 → 오늘 할 일 문장. 원칙 금액을 넘는 제안은 없음."""
    q = buy_qty_for_budget(price, fx, unit_krw, max_krw)
    shot = f"1발 = {q['qty']}주(≈{q['krw']:,}원)"
    pre = [] if s.get("rebought") else ["12월 손실 실현 전이에요. 팔고 같은 날 다시 사는 계획은 시나리오와 상관없이 그대로 진행해요."]
    tp = float(s["take_profit"]) * 100
    acts = {
        "A": [f"매일 사지 않아요. 총알은 다시 산 가격에서 -{s['dip_steps'][0]*100:.0f}%, -{s['dip_steps'][-1]*100:.0f}%에만 써요 ({shot}).",
              "원칙 금액을 넘겨 '물타기'하지 않아요. 현금을 남기는 게 목표예요.",
              "더 낮은 가격에서 12월에 다시 사면 새 평단이 더 낮아져요."],
        "B": [f"새 사이클은 평단 +{tp:.0f}% 익절 지정가를 걸어 두고, 체결되면 그 현금으로 25만 원짜리 분할 사이클을 다시 돌려요.",
              f"총알은 지정한 하락 가격에서만 써요 ({shot}). 박스권에서 쌓는 익절이 회복의 주 엔진이에요.",
              f"매물대 띠(위쪽 ${resistance:.2f}) 안에서는 한 번 밀리기 쉬워요. 거기서 추격 매수하지 않아요." if pd.notna(resistance)
              else "매물대 근처에선 추격 매수하지 않아요."],
        "C": ["주간 종가로 매물대를 넘었어요. 새 사이클 물량은 익절 규칙대로 팔아요.",
              "판 돈 일부는 규칙 v1 계좌로 옮겨 추세에 태워요 (v1이 켜져 있을 때).",
              "다시 매물대 띠 위쪽 아래로 주간 마감하면 B로 돌아가요."],
        "D": [f"단계적 탈출: ${s['tranches'][0]:.0f}에서 1/3, ${s['tranches'][1]:.0f}에서 1/3, ${s['tranches'][2]:.0f}에서 나머지.",
              "규칙 v1이 켜져 있으면 마지막 1/3은 v1 매도 신호까지 들고 가요.",
              "한 번에 다 팔지도, 다 들고 있지도 않아요."],
    }[code]
    if gate in ("wait", "settle"):
        return pre + [GATE_TEXT[gate], "발표가 지나면 아래가 할 일이에요: " + acts[0]]
    return pre + acts


def grade_scenarios(calls: pd.Series, close: pd.Series, horizon: int = 20) -> pd.DataFrame:
    """지난 판정 채점: horizon 거래일 뒤 수익률로 맞았는지. A=하락, B=±20% 안, C·D=상승."""
    close = close.dropna()
    rows = []
    for day, code in calls.dropna().items():
        day = pd.Timestamp(day)
        after = close[close.index >= day]
        if len(after) <= horizon:
            rows.append({"날짜": day, "판정": code, f"{horizon}일 뒤(%)": np.nan, "맞음": None})
            continue
        r = float((after.iloc[horizon] / after.iloc[0] - 1) * 100)
        ok = r < 0 if code == "A" else (abs(r) <= 20 if code == "B" else r > 0)
        rows.append({"날짜": day, "판정": code, f"{horizon}일 뒤(%)": round(r, 1), "맞음": ok})
    return pd.DataFrame(rows)


def scenario_snapshot(soxl: pd.DataFrame, sox_close: float, sox_line: float, s: dict, v1_on, rebound_outcome,
                      now: pd.Timestamp) -> dict:
    """앱과 자동 점검이 함께 쓰는 판정 묶음."""
    d = soxl.dropna(subset=["Close"])
    price = float(d["Close"].iloc[-1])
    prev = d.iloc[:-1]                      # 오늘 장중 저점은 빼고 '직전까지의' 저점과 비교 (오늘 종가가 그 아래면 A)
    low = float(prev["Low"].tail(60).min()) if "Low" in prev else float(prev["Close"].tail(60).min())
    vr = volume_resistance(d, price)
    if s.get("resistance"):                      # 직접 입력 = 띠 아래쪽, 위쪽은 +3%
        r_lo = float(s["resistance"])
        r_hi = float(s.get("resistance_high") or r_lo * 1.03)
    else:
        r_lo, r_hi = vr["res_low"], vr["res_high"]
    res = r_hi
    wk = d["Close"].resample("W-FRI").last().dropna()
    last_fri = _friday(d.index[-1]) if d.index[-1].weekday() == 4 else _friday(d.index[-1]) - pd.Timedelta(weeks=1)
    wk = wk[wk.index <= last_fri]
    week_close = float(wk.iloc[-1]) if len(wk) else np.nan
    t1 = float(s["tranches"][0])
    code, why = pick_scenario(price, low, sox_close, sox_line, res, week_close, t1, r_lo)
    gate = event_gate(now, float(s["wait_before_h"]), float(s["settle_after_h"]))
    return {"price": price, "low": low, "resistance": res, "res_low": r_lo, "res_peak": vr["resistance"],
            "resistance_auto": vr["resistance"], "auto_band": (vr["res_low"], vr["res_high"]),
            "support": vr["support"], "sup_band": (vr["sup_low"], vr["sup_high"]),
            "week_close": week_close, "sox": sox_close, "sox_line": sox_line, "code": code, "why": why, "gate": gate,
            "checks": scenario_checks(price, low, sox_close, sox_line, res, week_close, v1_on, rebound_outcome, t1, r_lo),
            "exit_gap": (float(s["exit_target"]) / price - 1) * 100}


# ==========================================================================
# 22. 가격 확인 신호등 (기한 있는 점검표) · ETF 발행 주식 수 추적
# ==========================================================================
PRICE_CHECKS_KEY = "price_checks"
DEFAULT_PRICE_CHECKS = [
    {"name": "1차 확인 · 하락 종료 1차 증거", "kind": "above", "price": 36.0, "start": "2026-11-30", "end": "2026-12-02",
     "note": "종가 $36~38 위 마감 (미달이면 횡보로 시간 지연)"},
    {"name": "2차 확인 · 하락 추세 완결", "kind": "above", "price": 45.0, "start": "2026-11-27", "end": "2026-12-11",
     "note": "종가 $45 위 돌파 (4차 반등 고점)"},
    {"name": "무효화 · 바닥 시나리오 폐기", "kind": "never_below", "price": 25.0, "start": "2026-11-26", "end": "",
     "note": "종가 $25 아래면 바닥 시나리오 폐기 (기한 없음)"},
]
SHARES_TABLE = "valhalla_etf_shares"


def evaluate_price_checks(close: pd.Series, checks: list[dict], today: pd.Timestamp) -> pd.DataFrame:
    """기한 있는 가격 조건을 종가로 판정.
    above: 기간 안에 종가가 price 이상인 날이 있으면 ✅, 기한 지나도록 없으면 ❌, 진행 중이면 ⏳, 시작 전이면 📅.
    never_below: 시작일 뒤로 종가가 price 아래인 날이 한 번이라도 있으면 ❌, 아니면 ✅(유지 중)."""
    c = close.dropna()
    today = pd.Timestamp(today).normalize()
    last = float(c.iloc[-1]) if len(c) else np.nan
    rows = []
    for ck in checks:
        p = float(ck["price"])
        a = pd.Timestamp(ck["start"]) if ck.get("start") else c.index.min()
        b = pd.Timestamp(ck["end"]) if ck.get("end") else None
        win = c[(c.index >= a) & ((c.index <= b) if b is not None else True)]
        if ck["kind"] == "never_below":
            broke = win[win < p]
            status = f"❌ 깨짐 ({broke.index[0]:%m/%d} ${broke.iloc[0]:.2f})" if len(broke) else "✅ 유지 중"
            best = f"최저 종가 ${win.min():.2f}" if len(win) else "—"
        else:
            hit = win[win >= p]
            if len(hit):
                status = f"✅ 달성 ({hit.index[0]:%m/%d} ${hit.iloc[0]:.2f})"
            elif today < a:
                status = "📅 시작 전"
            elif b is not None and today > b:
                status = "❌ 기한 내 미달"
            else:
                status = "⏳ 진행 중"
            best = f"기간 최고 종가 ${win.max():.2f}" if len(win) else "—"
        left = (b - today).days if b is not None else None
        rows.append({"점검": ck["name"], "조건": ("종가 ≥ " if ck["kind"] == "above" else "종가가 계속 ≥ ") + f"${p:g}",
                     "기간": f"{a:%m/%d}~" + (f"{b:%m/%d}" if b is not None else "기한 없음"),
                     "남은 날": ("기한 지남" if left is not None and left < 0 else (f"D-{left}" if left is not None else "—")),
                     "상태": status, "지금": f"${last:.2f} ({(last / p - 1) * 100:+.0f}%)" if pd.notna(last) else "—",
                     "기록": best, "설명": ck.get("note", "")})
    return pd.DataFrame(rows)


def shares_trend(rows: pd.DataFrame) -> dict:
    """발행 주식 수 기록 → 최근 값, 전일·5일·기록 시작 대비 변화, 최근 고점 대비."""
    if rows is None or rows.empty:
        return {}
    s = rows.sort_values("day").set_index("day")["shares"].astype(float)
    s.index = pd.to_datetime(s.index)
    out = {"latest": float(s.iloc[-1]), "day": s.index[-1], "n": len(s), "series": s}
    for k, n in (("d1", 1), ("d5", 5)):
        out[k] = float(s.iloc[-1] / s.iloc[-1 - n] - 1) * 100 if len(s) > n else np.nan
    out["since"] = float(s.iloc[-1] / s.iloc[0] - 1) * 100 if len(s) > 1 else np.nan
    out["from_peak"] = float(s.iloc[-1] / s.max() - 1) * 100
    out["falling"] = bool(len(s) > 5 and s.iloc[-1] < s.iloc[-6] and s.iloc[-1] < s.max())
    return out


# ==========================================================================
# 23. 분산 점검 (핵심/위성) · 새 돈 배분 · 공제 안에서 세금 없이 덜어내기
#   핵심 = 장기로 모은 종목, 분산은 '새 돈'으로. 위성 = 3배 테마·SOXL v1 (계좌의 일부만).
# ==========================================================================
DIVERSIFY_KEY = "diversify"
DIVERSIFY_DEFAULT = {"single": 0.20, "sector": 0.30, "leverage": 0.15, "bigtech": 0.50, "satellite": 0.20,
                     "monthly_krw": 0}
# 티커 → (업종, S&P500 업종 칸) — 모르는 티커는 '기타'
SECTOR_OF = {
    "NVDA": ("반도체", "IT"), "AVGO": ("반도체", "IT"), "MRVL": ("반도체", "IT"), "AMD": ("반도체", "IT"),
    "MU": ("반도체", "IT"), "TSM": ("반도체", "IT"), "INTC": ("반도체", "IT"), "QCOM": ("반도체", "IT"),
    "SOXL": ("반도체", "IT"), "SOXX": ("반도체", "IT"), "SMH": ("반도체", "IT"), "USD": ("반도체", "IT"),
    "MSFT": ("소프트웨어", "IT"), "ORCL": ("소프트웨어", "IT"), "CRM": ("소프트웨어", "IT"), "PLTR": ("소프트웨어", "IT"),
    "AAPL": ("IT 하드웨어", "IT"), "SMCI": ("IT 하드웨어", "IT"), "DELL": ("IT 하드웨어", "IT"),
    "META": ("커뮤니케이션", "커뮤니케이션"), "GOOG": ("커뮤니케이션", "커뮤니케이션"), "GOOGL": ("커뮤니케이션", "커뮤니케이션"),
    "NFLX": ("커뮤니케이션", "커뮤니케이션"),
    "AMZN": ("경기소비재", "경기소비재"), "TSLA": ("경기소비재", "경기소비재"),
    "KO": ("필수소비재", "필수소비재"), "PEP": ("필수소비재", "필수소비재"), "PG": ("필수소비재", "필수소비재"),
    "COST": ("필수소비재", "필수소비재"), "XLP": ("필수소비재", "필수소비재"),
    "VST": ("유틸리티", "유틸리티"), "CEG": ("유틸리티", "유틸리티"), "XLU": ("유틸리티", "유틸리티"),
    "XLV": ("헬스케어", "헬스케어"), "CURE": ("헬스케어", "헬스케어"), "LLY": ("헬스케어", "헬스케어"), "UNH": ("헬스케어", "헬스케어"),
    "XLF": ("금융", "금융"), "FAS": ("금융", "금융"), "JPM": ("금융", "금융"), "BRK-B": ("금융", "금융"),
    "XLI": ("산업재", "산업재"), "XLE": ("에너지", "에너지"), "ERX": ("에너지", "에너지"),
    "XLRE": ("부동산", "부동산"), "DRN": ("부동산", "부동산"), "XLB": ("소재", "소재"),
    "QQQ": ("지수 ETF", "지수"), "VOO": ("지수 ETF", "지수"), "SPY": ("지수 ETF", "지수"), "VTI": ("지수 ETF", "지수"),
    "JEPQ": ("배당·인컴 ETF", "지수"), "SCHD": ("배당·인컴 ETF", "지수"), "JEPI": ("배당·인컴 ETF", "지수"),
    "TQQQ": ("지수 ETF", "지수"), "UPRO": ("지수 ETF", "지수"),
}
BIGTECH = {"AAPL", "MSFT", "NVDA", "AMZN", "GOOG", "GOOGL", "META", "TSLA"}
LEVERAGED = {"SOXL", "TQQQ", "UPRO", "USD", "FAS", "CURE", "DRN", "LABU", "ERX", "NUGT", "DFEN", "DUSL", "WANT",
             "UCYB", "CWEB", "BITX", "TECL", "FNGU", "BULZ", "NVDL", "TSLL"}
# S&P500 업종 비중(대략, 새 돈 배분의 기준점) · 칸별 1배 ETF
SP500_SECTOR = {"IT": 0.32, "금융": 0.13, "헬스케어": 0.10, "경기소비재": 0.10, "커뮤니케이션": 0.10, "산업재": 0.08,
                "필수소비재": 0.055, "에너지": 0.03, "유틸리티": 0.025, "부동산": 0.02, "소재": 0.02}
SECTOR_ETF = {"IT": "XLK", "금융": "XLF", "헬스케어": "XLV", "경기소비재": "XLY", "커뮤니케이션": "XLC", "산업재": "XLI",
              "필수소비재": "XLP", "에너지": "XLE", "유틸리티": "XLU", "부동산": "XLRE", "소재": "XLB"}


def div_sector(ticker: str) -> tuple[str, str]:
    t = str(ticker).upper()
    if t in SECTOR_OF:
        return SECTOR_OF[t]
    for theme, (base, levs) in THEME_ETFS.items():
        if t == base or t in [x for x, _ in levs]:
            return (theme, "기타")
    return ("기타", "기타")


def holdings_values(hold: pd.DataFrame, prices: dict[str, float]) -> pd.DataFrame:
    """[ticker, shares, avg_price] + 현재가 → 평가액·원가·업종 표 (달러)."""
    h = hold.copy()
    h["ticker"] = h["ticker"].astype(str).str.upper()
    h["price"] = h["ticker"].map(prices).astype(float)
    h["value"] = h["shares"].astype(float) * h["price"]
    h["cost"] = h["shares"].astype(float) * h["avg_price"].astype(float)
    h["sector"] = h["ticker"].map(lambda t: div_sector(t)[0])
    h["sp_sector"] = h["ticker"].map(lambda t: div_sector(t)[1])
    h["bigtech"] = h["ticker"].isin(BIGTECH)
    h["leveraged"] = h["ticker"].isin(LEVERAGED)
    return h.dropna(subset=["value"])


def diversification_check(hv: pd.DataFrame, cash_usd: float, limits: dict) -> pd.DataFrame:
    """한도 점검표: 한 종목 / 한 업종 / 레버리지 / 빅테크. 비중은 계좌 총액(현금 포함) 기준."""
    tot = float(hv["value"].sum()) + float(cash_usd or 0)
    if tot <= 0:
        return pd.DataFrame()
    w = hv.groupby("ticker")["value"].sum() / tot
    sw = hv[hv["sector"] != "지수 ETF"].groupby("sector")["value"].sum() / tot
    rows = []

    def add(name, lim, cur, who):
        rows.append({"점검": name, "한도(%)": round(lim * 100), "지금(%)": round(cur * 100, 1),
                     "상태": "⚠️ 넘음" if cur > lim + 1e-9 else "✅", "가장 큰 것": who})
    add("한 종목", limits["single"], float(w.max()), f"{w.idxmax()} {w.max() * 100:.0f}%")
    add("한 업종", limits["sector"], float(sw.max()) if len(sw) else 0.0,
        f"{sw.idxmax()} {sw.max() * 100:.0f}%" if len(sw) else "—")
    lev = float(hv.loc[hv["leveraged"], "value"].sum()) / tot
    add("레버리지 ETF", limits["leverage"], lev, ", ".join(hv.loc[hv["leveraged"], "ticker"]) or "없음")
    bt = float(hv.loc[hv["bigtech"], "value"].sum()) / tot
    add("빅테크 8개 합계", limits["bigtech"], bt, ", ".join(hv.loc[hv["bigtech"]].sort_values("value", ascending=False)["ticker"].head(4)))
    return pd.DataFrame(rows)


def new_money_plan(hv: pd.DataFrame, cash_usd: float, new_usd: float, limits: dict) -> pd.DataFrame:
    """새 돈 배분: S&P500 업종 비중보다 모자란 칸에 모자란 만큼 비례 배분. 한도를 넘은 업종(예: 반도체가 속한 IT)은 제외.
    지수 ETF·배당 ETF는 업종 분산으로 보지 않음(이미 분산된 돈)."""
    if new_usd <= 0:
        return pd.DataFrame()
    tot = float(hv["value"].sum()) + float(cash_usd or 0) + new_usd
    sp = hv[hv["sp_sector"].isin(SP500_SECTOR)].groupby("sp_sector")["value"].sum() / tot
    over = set()
    sw = hv.groupby("sector")["value"].sum() / tot
    for sec, v in sw.items():
        if v > limits["sector"] and sec not in ("지수 ETF", "배당·인컴 ETF"):
            over.add(hv.loc[hv["sector"] == sec, "sp_sector"].iloc[0])
    gaps = {k: max(SP500_SECTOR[k] - float(sp.get(k, 0.0)), 0.0) for k in SP500_SECTOR if k not in over}
    g = sum(gaps.values())
    rows = []
    for k, gap in sorted(gaps.items(), key=lambda x: -x[1]):
        if gap <= 0:
            continue
        amt = new_usd * gap / g
        if amt < new_usd * 0.03:
            continue
        rows.append({"업종": k, "S&P500 비중(%)": round(SP500_SECTOR[k] * 100, 1), "내 비중(%)": round(float(sp.get(k, 0)) * 100, 1),
                     "넣을 금액($)": round(amt, 2), "ETF 후보": SECTOR_ETF[k]})
    return pd.DataFrame(rows)


def tax_free_trim(hv: pd.DataFrame, room_krw: float, fx: float, focus: list[str]) -> pd.DataFrame:
    """남은 공제(room_krw) 안에서 이익 난 종목을 얼마나 팔면 세금 0원인지. 매도액 = 이익 ÷ 이익 비율."""
    rows = []
    for _, r in hv[hv["ticker"].isin(focus)].iterrows():
        gain = (r["value"] - r["cost"]) * fx
        if gain <= 0 or room_krw <= 0:
            continue
        ratio = gain / (r["value"] * fx)
        sell_krw = min(room_krw / ratio, r["value"] * fx)
        rows.append({"종목": r["ticker"], "이익 비율(%)": round(ratio * 100, 1), "팔 금액(원)": round(sell_krw),
                     "팔 주식 수": round(sell_krw / fx / r["price"], 4), "실현 이익(원)": round(sell_krw * ratio)})
    return pd.DataFrame(rows)


# ==========================================================================
# 24. 연도별·월별 성적표 · 사이클 기록 · 피드백 · 목표
#   매매 일지(계좌·종목별 이동평균 원가) + 일별 종가로 매일 평가 → 월말 기준 집계.
#   수익률 = 그 기간 손익 ÷ 그 기간 평균 투입 원가 (원금이 크게 변하는 무한매수에 맞춤)
# ==========================================================================
GOALS_KEY = "goals"


def trade_events(journal: pd.DataFrame, fx: pd.Series | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """매매 일지 → (매도 실현 기록, 사이클 기록). 사이클 = 계좌·종목 보유가 0에서 시작해 다시 0이 될 때까지."""
    fxs = fx.dropna().sort_index() if fx is not None and len(fx) else None

    def rate(d):
        if fxs is None:
            return np.nan
        i = fxs.index.searchsorted(pd.Timestamp(d), side="right") - 1
        return float(fxs.iloc[max(i, 0)])
    sells, cycles = [], []
    if journal is None or journal.empty:
        return pd.DataFrame(), pd.DataFrame()
    for (acc, tk), g in journal.groupby(["Account", "Ticker"]):
        qty = cost = cost_k = 0.0
        cyc = None
        for r in sort_trades(g).itertuples(index=False):
            q, pr = float(r.Qty), float(r.Price)
            if not (q > 0 and pr > 0):
                continue
            k = rate(r.Date)
            if r.Action == "Buy":
                if qty <= 1e-9:
                    cyc = {"계좌": acc, "종목": tk, "시작": str(r.Date)[:10], "매수 횟수": 0, "투입($)": 0.0, "실현($)": 0.0}
                qty += q
                cost += q * pr
                cost_k += q * pr * k
                if cyc is not None:
                    cyc["매수 횟수"] += 1
                    cyc["투입($)"] += q * pr
            elif r.Action == "Sell" and qty > 1e-12:
                sq = min(q, qty)
                avg, avg_k = cost / qty, cost_k / qty
                real = (pr - avg) * sq
                sells.append({"date": pd.Timestamp(r.Date), "account": acc, "ticker": tk, "qty": sq, "usd": real,
                              "krw": pr * sq * k - avg_k * sq})
                cost -= avg * sq
                cost_k -= avg_k * sq
                qty -= sq
                if cyc is not None:
                    cyc["실현($)"] += real
                if qty <= 1e-9:
                    qty = cost = cost_k = 0.0
                    if cyc is not None:
                        cyc["끝"] = str(r.Date)[:10]
                        cycles.append(cyc)
                    cyc = None
        if cyc is not None:
            cyc["끝"] = "진행 중"
            cycles.append(cyc)
    cy = pd.DataFrame(cycles)
    if not cy.empty:
        end = pd.to_datetime(cy["끝"].where(cy["끝"] != "진행 중"), errors="coerce")
        cy["기간(일)"] = (end.fillna(pd.Timestamp.today().normalize()) - pd.to_datetime(cy["시작"])).dt.days
        cy["수익률(%)"] = (cy["실현($)"] / cy["투입($)"] * 100).round(1)
        cy[["투입($)", "실현($)"]] = cy[["투입($)", "실현($)"]].round(2)
    return pd.DataFrame(sells), cy


def daily_book(journal: pd.DataFrame, closes: dict[str, pd.Series]) -> pd.DataFrame:
    """일별 보유 평가: [value(평가액$), cost(원가$), flow(그날 순투입$ = 매수 − 매도), realized($)]."""
    if journal is None or journal.empty:
        return pd.DataFrame()
    j = journal.copy()
    j["Date"] = pd.to_datetime(j["Date"])
    start = j["Date"].min()
    frames = []
    for (acc, tk), g in j.groupby(["Account", "Ticker"]):
        c = closes.get(str(tk).upper())
        if c is None or c.empty:
            continue
        c = c[c.index >= start - pd.Timedelta(days=3)]
        idx = c.index.union(pd.DatetimeIndex(g["Date"].unique())).sort_values()
        idx = idx[idx >= start]
        qty = cost = 0.0
        rec = {d: {"qty": 0.0, "cost": 0.0, "flow": 0.0, "realized": 0.0} for d in idx}
        by_day = {d: grp for d, grp in sort_trades(g).groupby("Date")}
        for d in idx:
            for r in (by_day[d].itertuples(index=False) if d in by_day else []):
                q, pr = float(r.Qty), float(r.Price)
                if not (q > 0 and pr > 0):
                    continue
                if r.Action == "Buy":
                    qty += q
                    cost += q * pr
                    rec[d]["flow"] += q * pr
                elif r.Action == "Sell" and qty > 1e-12:
                    sq = min(q, qty)
                    avg = cost / qty
                    rec[d]["realized"] += (pr - avg) * sq
                    rec[d]["flow"] -= pr * sq
                    cost -= avg * sq
                    qty -= sq
                    if qty <= 1e-9:
                        qty = cost = 0.0
            rec[d]["qty"], rec[d]["cost"] = qty, cost
        df = pd.DataFrame.from_dict(rec, orient="index")
        px = c.reindex(df.index.union(c.index)).sort_index().ffill().bfill().reindex(df.index)
        df["value"] = df["qty"] * px
        frames.append(df[["value", "cost", "flow", "realized"]])
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames).groupby(level=0).sum().sort_index()


def period_table(book: pd.DataFrame, freq: str = "ME", bench: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    """일별 장부 → 기간별(월 ME / 연 YE) 성적. 손익 = 평가액 변화 − 순투입 (실현·미실현 모두 포함)."""
    if book is None or book.empty:
        return pd.DataFrame()
    v = book["value"]
    agg = pd.DataFrame({"value_end": v.resample(freq).last(), "flow": book["flow"].resample(freq).sum(),
                        "realized": book["realized"].resample(freq).sum(), "cost_end": book["cost"].resample(freq).last()})
    agg["value_start"] = agg["value_end"].shift(1).fillna(0.0)
    agg["pnl"] = agg["value_end"] - agg["value_start"] - agg["flow"]
    # 수익률 = 손익 ÷ 그 기간 평균 투입 원가(돈이 실제로 들어가 있던 규모). 원금이 크게 바뀌는 무한매수에 맞는 방식
    capital = book["cost"].where(book["cost"] > 0).resample(freq).mean()
    agg["ret"] = np.where(capital > 0, agg["pnl"] / capital * 100, np.nan)
    uw = (book["value"] / book["cost"].where(book["cost"] > 0) - 1) * 100
    agg["worst_uw"] = uw.resample(freq).min()
    agg["capital"] = capital
    out = pd.DataFrame({"기간": agg.index.strftime("%Y-%m" if freq == "ME" else "%Y"),
                        "손익($)": agg["pnl"].round(2), "수익률(%)": agg["ret"].round(1),
                        "실현($)": agg["realized"].round(2), "순투입($)": agg["flow"].round(2),
                        "평균 투입 원가($)": agg["capital"].round(2), "기말 평가($)": agg["value_end"].round(2),
                        "최악 평가손실(%)": agg["worst_uw"].round(1)})
    for name, s in (bench or {}).items():
        r = s.resample(freq).last().pct_change() * 100
        out[f"{name}(%)"] = r.reindex(agg.index).round(1).values
    return out.reset_index(drop=True)


def feedback_notes(year_rows: pd.DataFrame, cycles: pd.DataFrame, principle: dict, year: int) -> list[str]:
    """숫자로 만든 피드백 문장."""
    notes = []
    y = year_rows[year_rows["기간"].str.startswith(str(year))] if not year_rows.empty else year_rows
    if not y.empty:
        good = y.sort_values("손익($)").iloc[-1]
        bad = y.sort_values("손익($)").iloc[0]
        notes.append(f"가장 좋았던 달 {good['기간']} ({'+' if good['손익($)'] >= 0 else '-'}${abs(good['손익($)']):,.0f}), "
                     f"가장 나빴던 달 {bad['기간']} ({'+' if bad['손익($)'] >= 0 else '-'}${abs(bad['손익($)']):,.0f}).")
        heavy = y.sort_values("순투입($)").iloc[-1]
        if heavy["순투입($)"] > 0:
            notes.append(f"가장 많이 사들인 달은 {heavy['기간']} (순투입 ${heavy['순투입($)']:,.0f}) · 그달 수익률 {heavy['수익률(%)']:+.1f}%.")
    if principle.get("days"):
        notes.append(f"하루 매수 원칙 준수율 {principle['share_ok']:.0f}% (매수일 {principle['days']}일 중 최대 금액 초과 "
                     f"{len(principle['over_hard'])}일).")
    if cycles is not None and not cycles.empty:
        c = cycles[cycles["시작"].str.startswith(str(year))]
        done = c[c["끝"] != "진행 중"]
        if len(c):
            notes.append(f"{year}년 시작한 사이클 {len(c)}개 중 완주 {len(done)}개"
                         + (f", 완주 사이클 평균 {done['기간(일)'].mean():.0f}일 · 평균 수익률 {done['수익률(%)'].mean():+.1f}%." if len(done) else "."))
            stuck = c[c["끝"] == "진행 중"]
            if len(stuck):
                notes.append(f"진행 중(미완주) 사이클 {len(stuck)}개, 평균 매수 {stuck['매수 횟수'].mean():.0f}회 — 분할 계획보다 많이 샀는지 확인하세요.")
    return notes


# ==========================================================================
# 25. 입출금 원금 (키움 거래내역 CSV의 '입출금' 줄) · 원금 대비 손익
#     외부 입금/출금만 원금으로 세고, 계좌끼리 옮긴 돈은 '계좌 간 이동'으로 따로 둡니다.
# ==========================================================================
CASHFLOW_KEY = "cashflows"
CASH_IN_MEMOS = ("이체입금(지급결제)", "이체오픈뱅킹입금")
CASH_OUT_MEMOS = ("이체출금", "이체오픈뱅킹출금", "대체TOSS출금")
CASH_MOVE_IN = ("대체입금", "대체외화입금")
CASH_MOVE_OUT = ("대체출금", "대체외화출금")
CASHFLOW_COLS = ["Account", "Date", "Time", "Currency", "Memo", "Amount", "Kind"]


def cashflow_kind(memo: str) -> str:
    memo = str(memo).strip()
    if memo in CASH_IN_MEMOS:
        return "입금"
    if memo in CASH_OUT_MEMOS:
        return "출금"
    if memo in CASH_MOVE_IN:
        return "이동입"
    if memo in CASH_MOVE_OUT:
        return "이동출"
    return "기타"            # 이자·세금·배당·환전정산·이벤트·소액인증


def cash_account_tag(filename: str, account_override: str | None = None) -> str:
    """'16820101.csv' 같은 키움 파일명 → '1682' (매매 일지 계좌 이름과 같은 앞 4자리)."""
    if account_override and str(account_override).strip():
        return str(account_override).strip()
    tag = extract_account_tag(filename)
    return tag[:4] if tag != "Default" and len(tag) >= 4 else tag


def parse_kiwoom_cashflows(file_bytes: bytes, filename: str, account_override: str | None = None):
    """키움 거래내역(3줄 형식) CSV → (입출금 DataFrame, 마지막 잔고 dict, 통계).

    잔고 = 파일의 마지막 기록 뒤 예수금(원) · 외화예수금($)."""
    stats = {"rows": 0, "format": None}
    raw = None
    for enc in ENCODINGS:
        try:
            raw = pd.read_csv(io.BytesIO(file_bytes), encoding=enc, header=None, names=range(40),
                              engine="python", dtype=str, keep_default_na=False)
            break
        except (UnicodeDecodeError, pd.errors.ParserError, ValueError):
            continue
    empty = pd.DataFrame(columns=CASHFLOW_COLS)
    if raw is None or raw.empty:
        return empty, {}, stats
    start = None
    for idx, first in enumerate(raw[0].astype(str).str.strip()):
        if first == "거래일자":
            start = idx + 3
            break
    if start is None:
        return empty, {}, stats
    stats["format"] = "3row"
    account = cash_account_tag(filename, account_override)
    rows = raw.iloc[start:].reset_index(drop=True)
    flows, last, last_usd = [], None, None
    for i in range(0, len(rows) - 2, 3):
        r1, r2, r3 = rows.iloc[i], rows.iloc[i + 1], rows.iloc[i + 2]
        date = normalize_date(r1[0])
        if date is None:
            continue
        tm = normalize_time(r2[10])
        try:          # 예수금(원)은 모든 줄에, 외화예수금($)은 달러 줄에만 제대로 찍혀요
            krw_bal = (date, tm, _num(r2[4] or 0))
            if last is None or krw_bal[:2] >= last[:2]:
                last = krw_bal
            if str(r1[2]).strip().upper() == "USD":
                usd_bal = (date, tm, _num(r2[5] or 0))
                if last_usd is None or usd_bal[:2] >= last_usd[:2]:
                    last_usd = usd_bal
        except ValueError:
            pass
        if str(r1[1]).strip() != "입출금":
            continue
        cur = str(r1[2]).strip().upper()
        try:
            amt = _num(r1[4] if cur == "KRW" else r3[4])
        except ValueError:
            continue
        memo = str(r2[1]).strip()
        flows.append({"Account": account, "Date": date, "Time": tm, "Currency": cur,
                      "Memo": memo, "Amount": amt, "Kind": cashflow_kind(memo)})
    stats["rows"] = len(flows)
    bal = {"date": last[0], "time": last[1], "krw": last[2], "usd": last_usd[2] if last_usd else 0.0} if last else {}
    return pd.DataFrame(flows, columns=CASHFLOW_COLS), bal, stats


def merge_cashflows(old_rows: list | None, new: pd.DataFrame) -> pd.DataFrame:
    """같은 파일을 여러 번 올려도 한 번만 세요 (모든 칸이 같은 줄은 하나로)."""
    old = pd.DataFrame(old_rows or [], columns=CASHFLOW_COLS)
    both = pd.concat([old, new[CASHFLOW_COLS] if not new.empty else old.iloc[0:0]], ignore_index=True)
    if both.empty:
        return both
    both["Amount"] = both["Amount"].astype(float).round(2)
    both["Account"] = both["Account"].astype(str)
    return both.drop_duplicates().sort_values(["Account", "Date", "Time"]).reset_index(drop=True)


def merge_balances(old: dict | None, new: dict) -> dict:
    """계좌별로 더 최근 잔고만 남겨요."""
    out = dict(old or {})
    for acc, b in (new or {}).items():
        cur = out.get(acc)
        if not b:
            continue
        if not cur or (b["date"], b["time"]) >= (cur.get("date", ""), cur.get("time", "")):
            out[acc] = b
    return out


def _fx_on(fx_hist, date: str, fx_now: float) -> float:
    if fx_hist is None or len(fx_hist) == 0:
        return fx_now
    s = fx_hist.copy()
    s.index = pd.to_datetime(s.index).tz_localize(None) if getattr(s.index, "tz", None) else pd.to_datetime(s.index)
    s = s[s.index <= pd.Timestamp(date)]
    return float(s.iloc[-1]) if len(s) else fx_now


def flows_krw(flows: pd.DataFrame, fx_hist=None, fx_now: float = 1350.0) -> pd.DataFrame:
    """달러 줄은 그날 환율로 원화 환산한 'KRW' 칸을 붙여요."""
    f = flows.copy()
    if f.empty:
        f["KRW"] = []
        return f
    f["Amount"] = f["Amount"].astype(float)
    f["KRW"] = [a if c == "KRW" else a * _fx_on(fx_hist, d, fx_now)
                for a, c, d in zip(f["Amount"], f["Currency"], f["Date"])]
    return f


def principal_table(flows: pd.DataFrame, balances: dict, stock_krw: dict, fx_now: float,
                    fx_hist=None) -> pd.DataFrame:
    """계좌별 원금 대비 손익.

    순원금 = 외부 입금 − 외부 출금 + 계좌 간 이동(들어옴 − 나감).
    평가 = 주식 평가(원) + 마지막 잔고의 예수금 + 외화예수금 × 지금 환율."""
    f = flows_krw(flows, fx_hist, fx_now)
    accs = sorted(set(f["Account"].astype(str)) | set(balances or {}) | set(stock_krw or {}))
    rows = []
    for acc in accs:
        g = f[f["Account"].astype(str) == acc]
        s = lambda k: float(g.loc[g["Kind"] == k, "KRW"].sum())
        dep, wd, mv = s("입금"), s("출금"), s("이동입") - s("이동출")
        b = (balances or {}).get(acc) or {}
        cash = float(b.get("krw", 0) or 0) + float(b.get("usd", 0) or 0) * fx_now
        stock = float((stock_krw or {}).get(acc, 0) or 0)
        net = dep - wd + mv
        val = stock + cash
        first_in = g.loc[g["Kind"] == "입금", "Date"].min() if (g["Kind"] == "입금").any() else None
        first_out = g.loc[g["Kind"] == "출금", "Date"].min() if (g["Kind"] == "출금").any() else None
        rows.append({"계좌": acc, "넣은 돈": dep, "뺀 돈": wd, "계좌 간 이동": mv, "순원금": net,
                     "주식 평가": stock, "현금": cash, "지금 평가": val, "손익": val - net,
                     "손익률(%)": (val - net) / net * 100 if net > 0 else np.nan,
                     "잔고 기준일": b.get("date", ""),
                     "_early_out": bool(first_out and (first_in is None or first_out < first_in))})
    return pd.DataFrame(rows)


def principal_by_year(flows: pd.DataFrame, fx_hist=None, fx_now: float = 1350.0) -> pd.DataFrame:
    f = flows_krw(flows, fx_hist, fx_now)
    if f.empty:
        return pd.DataFrame(columns=["연도", "넣은 돈", "뺀 돈", "순원금", "누적 순원금"])
    f["연도"] = f["Date"].astype(str).str[:4]
    out = []
    for y, g in f.groupby("연도"):
        dep = float(g.loc[g["Kind"] == "입금", "KRW"].sum())
        wd = float(g.loc[g["Kind"] == "출금", "KRW"].sum())
        out.append({"연도": y, "넣은 돈": dep, "뺀 돈": wd, "순원금": dep - wd})
    t = pd.DataFrame(out)
    t["누적 순원금"] = t["순원금"].cumsum()
    return t


# ==========================================================================
# 26. 12월 손실 실현을 '계좌 통째로' — 세금 기준(매수일 환율) 원가로 계산
# ==========================================================================
def tax_cost_by_account(journal: pd.DataFrame, fx: pd.Series | None, ticker: str = "SOXL") -> pd.DataFrame:
    """계좌별 남은 수량과 세금 기준 1주 원가(원, 이동평균 · 매수일 환율). [Account, Qty, AvgUSD, CostKRW]."""
    cols = ["Account", "Qty", "AvgUSD", "CostKRW"]
    if journal is None or journal.empty:
        return pd.DataFrame(columns=cols)
    fxs = fx.dropna().sort_index() if fx is not None and len(fx) else None

    def rate(d):
        if fxs is None:
            return np.nan
        i = fxs.index.searchsorted(pd.Timestamp(d), side="right") - 1
        return float(fxs.iloc[max(i, 0)])
    rows = []
    j = journal[journal["Ticker"].astype(str).str.upper() == ticker]
    for acc, g in j.groupby("Account"):
        qty = cost = cost_k = 0.0
        for r in sort_trades(g).itertuples(index=False):
            q, pr = float(r.Qty), float(r.Price)
            if not (q > 0 and pr > 0):
                continue
            if r.Action == "Buy":
                qty += q
                cost += q * pr
                cost_k += q * pr * rate(r.Date)
            elif r.Action == "Sell" and qty > 1e-12:
                sq = min(q, qty)
                cost -= cost / qty * sq
                cost_k -= cost_k / qty * sq
                qty -= sq
                if qty <= 1e-9:
                    qty = cost = cost_k = 0.0
        if qty > 1e-9:
            rows.append({"Account": str(acc), "Qty": qty, "AvgUSD": cost / qty, "CostKRW": cost_k / qty})
    return pd.DataFrame(rows, columns=cols)


def harvest_by_account(loss_krw: float, accounts: pd.DataFrame, price: float, fx: float,
                       prefer_partial=None) -> dict:
    """손절할 금액 → 손실이 큰 계좌부터 '통째로' 팔고, 모자라면 다음 계좌에서 필요한 만큼만.

    accounts = [Account, Qty, CostKRW(1주 세금 기준 원가, 원)] — 없으면 AvgUSD × 지금 환율.
    돌려주는 것: whole(통째로 팔 계좌), part(계좌, 주식 수), shares, loss, cash(들어오는 돈), short(모자란 손실),
    alt_whole(다음 계좌도 통째로 팔 때의 손실·초과)."""
    out = {"whole": [], "part": None, "shares": 0, "loss": 0.0, "cash": 0.0, "short": float(loss_krw or 0),
           "rows": pd.DataFrame(), "alt": None}
    if not loss_krw or accounts is None or accounts.empty or not price:
        return out
    a = accounts.copy()
    if "CostKRW" not in a or a["CostKRW"].isna().all():
        a["CostKRW"] = a["AvgUSD"].astype(float) * fx
    a["CostKRW"] = a["CostKRW"].fillna(a.get("AvgUSD", 0) * fx)
    a["per"] = a["CostKRW"].astype(float) - price * fx
    a["Qty"] = np.floor(a["Qty"].astype(float))
    order = [str(x) for x in (prefer_partial if isinstance(prefer_partial, (list, tuple)) else ([prefer_partial] if prefer_partial else []))]
    a["_tie"] = [order.index(str(x)) if str(x) in order else len(order) for x in a["Account"]]   # 손실이 같으면 정한 순서대로
    a["_per"] = a["per"].round(0)
    a = a[(a["per"] > 0) & (a["Qty"] > 0)].sort_values(["_per", "_tie"], ascending=[False, True]).reset_index(drop=True)
    need, rows = float(loss_krw), []
    for i, r in a.iterrows():
        if need <= 0:
            break
        full = r["per"] * r["Qty"]
        if full <= need:
            q = int(r["Qty"])
            out["whole"].append(str(r["Account"]))
            kind = "통째로"
        else:
            q = int(np.ceil(need / r["per"]))
            out["part"] = (str(r["Account"]), q)
            out["alt"] = {"account": str(r["Account"]), "qty": int(r["Qty"]), "loss": float(full),
                          "excess": float(full - need)}
            kind = "일부"
        rows.append({"계좌": str(r["Account"]), "방식": kind, "팔 주식": q, "1주 손실(원)": round(r["per"]),
                     "확정 손실(원)": round(q * r["per"]), "들어오는 돈(원)": round(q * price * fx)})
        need -= q * r["per"]
    df = pd.DataFrame(rows)
    out.update({"rows": df, "shares": int(df["팔 주식"].sum()) if len(df) else 0,
                "loss": float(df["확정 손실(원)"].sum()) if len(df) else 0.0,
                "cash": float(df["들어오는 돈(원)"].sum()) if len(df) else 0.0,
                "short": max(0.0, need)})
    return out


def rebuy_method(snap: dict, cash_krw: float, fx: float, unit_krw: float = 250_000, splits: int = 40,
                 invalid: float = 25.0, confirm: float = 45.0) -> dict:
    """12월에 판 돈을 '한 번에' 다시 살지 '무한매수'로 돌릴지 — 그날 가격·시나리오로 판정.

    C·D(매물대 돌파·강한 회복) → 절반 바로 + 절반 무한매수. 그 밖(박스권·추가 하락·띠 안) → 무한매수.
    $25 아래(바닥 시나리오 폐기) → 무한매수, 한 번에 금지."""
    price, code = float(snap["price"]), snap.get("code")
    per = price * fx
    budget = unit_krw * splits
    gate = (snap.get("gate") or {}).get("state") if isinstance(snap.get("gate"), dict) else snap.get("gate")
    if price < invalid:
        mode, why = "무한매수", f"종가가 무효화선 ${invalid:g} 아래예요. 바닥 시나리오가 깨졌으니 한 번에 사지 않아요."
    elif code in ("C", "D"):
        mode, why = "절반 바로 + 절반 무한매수", "매물대 띠를 뚫었어요(추세 전환). 분할로만 따라가면 상승을 놓치기 쉬워요."
    elif code == "A":
        mode, why = "무한매수", "직전 저점 아래로 밀렸어요(추가 하락). 서두를 이유가 없어요 — 하루 25만 원씩만."
    elif price >= float(snap.get("res_low") or 1e9):
        mode, why = "무한매수", "매물대 띠 안이에요. 본전 매도가 쏟아지는 자리라 한 번 밀리기 쉬워요."
    elif price >= confirm:
        mode, why = "무한매수", f"2차 확인 ${confirm:g}은 넘었지만 매물대 띠(${snap.get('res_low', 0):.2f}) 바로 아래예요. 띠를 뚫는 걸 보고 늘려요."
    else:
        mode, why = "무한매수", "박스권이에요. 오르내림이 반복되는 구간이라 나눠 사서 +10% 익절하는 사이클이 유리해요."
    if mode.startswith("절반"):
        now_krw = cash_krw / 2
        now_qty = int(now_krw // per) if per > 0 else 0
        rest = cash_krw - now_qty * per
        detail = (f"오늘 {now_qty}주(≈{now_qty * per:,.0f}원) 바로 사고, 나머지 ≈{rest:,.0f}원은 "
                  f"하루 {unit_krw:,.0f}원씩 {int(rest // unit_krw)}회로 나눠 사요.")
    else:
        q1 = max(1, int(unit_krw // per)) if per > 0 else 0
        short = max(0.0, budget - cash_krw)
        detail = (f"한 계좌({splits}분할 × {unit_krw:,.0f}원 = {budget:,.0f}원)에 모아 1회차 {q1}주(≈{q1 * per:,.0f}원)부터 시작해요."
                  + (f" 모자란 {short:,.0f}원은 예수금·강의비로 채워요." if short > 0 else ""))
    wait = gate in ("wait", "settle")
    return {"mode": mode, "why": why, "detail": detail, "wait": wait}


# 12월 손실 실현 일정: 1차 기간(발표 소화 뒤) · 데드라인(연내 결제 마감 하루 전 여유)
HARVEST_ORDER_DEFAULT = ["9801", "1682", "3261", "2939"]   # 손실이 같을 때 파는 순서 (앞 3개 통째로 · 2939 일부)
HARVEST_WINDOW_KEY = "harvest_window"
HARVEST_WINDOW_DEFAULT = {"start": "12-11", "end": "12-17", "deadline": "12-28"}


RECOVERY_GOAL_KEY = "recovery_goal"


def harvest_realized_loss(sells: pd.DataFrame, start: str, end: str) -> dict:
    """세금 장부 매도 중 손절 기간(start~end, 결제일 기준)에 확정된 손익 합계 · 계좌 · 주식 수."""
    if sells is None or sells.empty:
        return {"loss_krw": 0.0, "shares": 0.0, "accounts": [], "first": None, "last": None}
    s = sells[(sells["Date"].astype(str) >= str(start)[:10]) & (sells["Date"].astype(str) <= str(end)[:10])]
    if s.empty:
        return {"loss_krw": 0.0, "shares": 0.0, "accounts": [], "first": None, "last": None}
    return {"loss_krw": float(s["손익"].sum()), "shares": float(s["Qty"].sum()), "accounts": sorted(s["Account"].astype(str).unique().tolist()),
            "first": str(s["Date"].min())[:10], "last": str(s["Date"].max())[:10]}


def recovery_goal_progress(sells: pd.DataFrame, goal: dict) -> dict:
    """손절로 확정한 손실(목표) 대비, 그 뒤 익절로 실현한 손익(세금 기준, 원) 합계."""
    amt = abs(float(goal.get("amount_krw") or 0))
    after = str(goal.get("date") or "")[:10]
    got = 0.0
    if sells is not None and not sells.empty and after:
        got = float(sells[sells["Date"].astype(str) > after]["손익"].sum())
    left = max(0.0, amt - got)
    return {"goal": amt, "got": got, "left": left, "pct": (min(1.0, max(0.0, got / amt)) if amt else 0.0), "done": amt > 0 and got >= amt}


def harvest_window_task(now: pd.Timestamp, window: dict | None = None, done: bool = False) -> tuple[str, str] | None:
    """오늘 할 일 한 줄. 11/20부터 데드라인까지만, 실행(다시 사기 기록) 뒤엔 없음."""
    if done:
        return None
    w = {**HARVEST_WINDOW_DEFAULT, **(window or {})}
    y = pd.Timestamp(now).year
    day = lambda md: pd.Timestamp(f"{y}-{md}") if len(str(md)) <= 5 else pd.Timestamp(md)
    start, end, dl = day(w["start"]), day(w["end"]), day(w["deadline"])
    today = pd.Timestamp(now).normalize()
    if today < pd.Timestamp(f"{y}-11-20") or today > dl:
        return None
    span = f"1차 {start:%m/%d}~{end:%m/%d} · 데드라인 {dl:%m/%d}"
    if today < start:
        return ("warn", f"12월 손실 실현 대기 (1차 기간까지 D-{(start - today).days}) · {span}. 큰 발표가 지난 뒤 팔아요 — "
                        "브리핑 시나리오에서 팔 계좌·수량과 다시 사기 방식을 확인하세요.")
    if today <= end:
        return ("warn", f"🟢 12월 손실 실현 1차 기간이에요 (마감 {end:%m/%d}, D-{(end - today).days}) · {span}. "
                        "브리핑 시나리오의 계좌별 매도 표대로 팔고, 다시 사기 판정을 따르세요.")
    left = (dl - today).days
    return ("warn", f"🔴 12월 손실 실현 데드라인 D-{left} ({dl:%m/%d}) · 1차 기간이 지났어요. 정규장 지정가로, 늦어도 {dl:%m/%d}까지 실행하세요 "
                    "(키움 '연내 최종 매매일' 공지 확인).")


TAX_FEE_RATE = 0.0025047   # 키움 필요경비 실측: 양도소득 로트 237개의 필요경비 ÷ (매도금액+매수금액)


def realized_from_ledger(sells: pd.DataFrame, year: int) -> pd.DataFrame:
    """tax_ledger 매도 장부 → realized_by_year 와 같은 모양의 계좌·종목별 표."""
    cols = ["Account", "Ticker", "realized_usd", "realized_krw", "sells", "oversold", "first", "last"]
    if sells is None or sells.empty:
        return pd.DataFrame(columns=cols)
    s = sells[sells["Date"].str[:4] == str(year)]
    if s.empty:
        return pd.DataFrame(columns=cols)
    g = s.groupby(["Account", "Ticker"]).agg(realized_usd=("손익USD", "sum"), realized_krw=("손익", "sum"),
                                              sells=("Qty", "size"), oversold=("누락수량", "sum"),
                                              first=("Date", "min"), last=("Date", "max")).reset_index()
    g["realized_usd"] = g["realized_usd"].round(2)
    g["realized_krw"] = g["realized_krw"].round(0)
    return g[cols]


# ==========================================================================
# 27. 세금 검증: 서울외국환중개 기준환율 · 결제일 · 선입선출/이동평균
#     소득세법 시행령 제178조의5 — 취득·양도가액은 각각 결제일(양도일·취득일) 기준환율로 원화 환산.
#     키움 거래내역의 '거래일자'는 국내 결제일(미국 체결 다음 영업일, T+1)이에요.
# ==========================================================================
FX_STD_TABLE = "valhalla_fx_std"
VERDICT_TABLE = "valhalla_verdict_log"
SMBS_URL = "http://www.smbs.biz/ExRate/StdExRate_xml.jsp?arr_value=USD_{start}_{end}"


def parse_smbs_xml(text: str) -> pd.Series:
    """서울외국환중개 기준환율 XML(<set label='26.07.27' value='1,480.50'/>) → 날짜별 원/달러."""
    import re
    out = {}
    for lab, val in re.findall(r"label=['\"]([^'\"]+)['\"][^>]*value=['\"]([^'\"]+)['\"]", text or ""):
        lab = lab.strip()
        parts = re.split(r"[.\-/]", lab)
        if len(parts) != 3:
            continue
        y, m, d = parts
        y = int(y) + 2000 if len(y) == 2 else int(y)
        try:
            out[pd.Timestamp(year=y, month=int(m), day=int(d))] = float(val.replace(",", ""))
        except ValueError:
            continue
    return pd.Series(out, dtype=float).sort_index()


def fx_on(fx: pd.Series, day) -> float:
    """그날 기준환율. 고시가 없는 날(휴일)은 직전 고시."""
    if fx is None or len(fx) == 0:
        return np.nan
    i = fx.index.searchsorted(pd.Timestamp(day), side="right") - 1
    return float(fx.iloc[max(i, 0)])


def tax_ledger(journal: pd.DataFrame, fx: pd.Series, method: str = "fifo", fee_rate: float = 0.0):
    """세금 기준 장부. method = 'fifo'(선입선출) 또는 'avg'(이동평균).

    날짜 = 결제일(키움 거래내역 거래일자). 취득가액 = 수량×단가×취득 결제일 기준환율 (+수수료),
    양도가액 = 수량×단가×양도 결제일 기준환율 (−수수료). fee_rate = 거래대금 대비 수수료(필요경비).
    돌려주는 것: (sells DataFrame, lots DataFrame[Account, Ticker, Qty, CostUSD, CostKRW])."""
    sells, left = [], []
    if journal is None or journal.empty:
        return pd.DataFrame(), pd.DataFrame(columns=["Account", "Ticker", "Qty", "CostUSD", "CostKRW"])
    fxs = fx.dropna().sort_index() if fx is not None else pd.Series(dtype=float)
    for (acc, tk), g in journal.groupby(["Account", "Ticker"]):
        lots = []                                   # [qty, usd/주, krw/주]
        for r in sort_trades(g).itertuples(index=False):
            q, pr = float(r.Qty), float(r.Price)
            if not (q > 0 and pr > 0):
                continue
            k = fx_on(fxs, r.Date)
            if r.Action == "Buy":
                lots.append([q, pr, pr * k * (1 + fee_rate)])
                if method == "avg" and len(lots) > 1:
                    tq = sum(l[0] for l in lots)
                    lots = [[tq, sum(l[0] * l[1] for l in lots) / tq, sum(l[0] * l[2] for l in lots) / tq]]
                continue
            if r.Action != "Sell":
                continue
            need, cost_k, cost_u, used = q, 0.0, 0.0, 0.0
            while need > 1e-9 and lots:
                take = min(need, lots[0][0])
                cost_k += take * lots[0][2]
                cost_u += take * lots[0][1]
                lots[0][0] -= take
                need -= take
                used += take
                if lots[0][0] <= 1e-9:
                    lots.pop(0)
            proceeds = used * pr * k * (1 - fee_rate)
            sells.append({"Date": str(r.Date)[:10], "Account": str(acc), "Ticker": tk, "Qty": used, "Price": pr,
                          "FX": k, "양도가액": proceeds, "취득가액": cost_k, "손익": proceeds - cost_k,
                          "손익USD": used * pr - cost_u, "누락수량": round(need, 6)})
        for l in lots:
            if l[0] > 1e-9:
                left.append({"Account": str(acc), "Ticker": tk, "Qty": l[0], "CostUSD": l[1], "CostKRW": l[2]})
    return pd.DataFrame(sells), pd.DataFrame(left, columns=["Account", "Ticker", "Qty", "CostUSD", "CostKRW"])


def tax_year_summary(sells: pd.DataFrame, year: int) -> dict:
    if sells is None or sells.empty:
        return {"gain": 0.0, "by_account": pd.DataFrame(), "missing": 0.0}
    s = sells[sells["Date"].str[:4] == str(year)]
    by = s.groupby(["Account"], as_index=False)[["양도가액", "취득가액", "손익"]].sum()
    return {"gain": float(s["손익"].sum()), "by_account": by, "missing": float(s["누락수량"].sum())}


def harvest_fifo(loss_krw: float, lots: pd.DataFrame, price: float, fx_sell: float, ticker: str = "SOXL",
                 fee_rate: float = 0.0, prefer_partial=None) -> pd.DataFrame:
    """선입선출일 때 계좌별로 팔면 생기는 손실: 계좌의 '가장 오래된 묶음'부터 팔려요.
    손실이 큰 계좌부터 통째로, 모자라면 다음 계좌에서 일부. [계좌, 팔 주식, 확정 손실, 들어오는 돈]."""
    l = lots[(lots["Ticker"] == ticker)].copy()
    if l.empty or not loss_krw:
        return pd.DataFrame()
    per_sh = price * fx_sell * (1 - fee_rate)
    accs = []
    for acc, g in l.groupby("Account", sort=False):
        qty = int(np.floor(g["Qty"].sum() + 1e-9))
        full = float((g["CostKRW"] * g["Qty"]).sum()) - g["Qty"].sum() * per_sh
        accs.append((acc, qty, full, g))
    order = [str(x) for x in (prefer_partial if isinstance(prefer_partial, (list, tuple)) else ([prefer_partial] if prefer_partial else []))]
    accs.sort(key=lambda a: (-round(a[2] / max(a[1], 1)), order.index(str(a[0])) if str(a[0]) in order else len(order)))
    need, rows = float(loss_krw), []
    for acc, qty, full, g in accs:
        if need <= 0:
            break
        if full <= need:
            rows.append({"계좌": acc, "방식": "통째로", "팔 주식": qty, "확정 손실(원)": round(full),
                         "들어오는 돈(원)": round(qty * per_sh)})
            need -= full
            continue
        got, n = 0.0, 0                              # 오래된 묶음부터 한 주씩
        for lot in g.itertuples(index=False):
            for _ in range(int(np.floor(lot.Qty + 1e-9))):
                if got >= need:
                    break
                got += lot.CostKRW - per_sh
                n += 1
        rows.append({"계좌": acc, "방식": "일부", "팔 주식": n, "확정 손실(원)": round(got),
                     "들어오는 돈(원)": round(n * per_sh)})
        need -= got
    return pd.DataFrame(rows)


# ==========================================================================
# 28. 판정 장부 (수정 불가) · 20거래일 뒤 채점
# ==========================================================================
def grade_verdicts(log: pd.DataFrame, close: pd.Series, horizon: int = 20) -> pd.DataFrame:
    """판정 장부 채점. 기준 가격 = 기록 당시 가격(장중).
    scenario: A=20일 뒤 기록가보다 낮음, B=저점~띠 아래쪽 안, C=띠 아래쪽 위 유지, D=기록가보다 높음.
    rebuy: '무한매수'면 다음 20거래일 평균 종가 ≤ 기록가(나눠 산 게 더 쌈), '절반…'이면 평균 > 기록가."""
    cols = ["기록 시각(한국)", "미국 날짜", "종류", "판정", "기록가", "20일 뒤", "결과", "맞음"]
    if log is None or log.empty:
        return pd.DataFrame(columns=cols)
    close = close.dropna().sort_index()
    rows = []
    for r in log.sort_values(["day", "kind"]).itertuples(index=False):
        day = pd.Timestamp(r.day)
        price = float(r.price) if r.price is not None else np.nan
        pay = r.payload if isinstance(r.payload, dict) else {}
        after = close[close.index > day]
        res, ok, val = "", None, np.nan
        if len(after) >= horizon:
            val = float(after.iloc[horizon - 1])
            if r.kind == "scenario":
                lo, rl = float(pay.get("low") or 0), float(pay.get("res_low") or np.inf)
                ok = {"A": val < price, "B": lo <= val <= rl, "C": val >= rl, "D": val > price}.get(r.verdict)
                res = f"{(val / price - 1) * 100:+.1f}%"
            elif r.kind == "trend":
                ok = (val > price) if str(r.verdict) == "on" else (val <= price)
                res = f"{(val / price - 1) * 100:+.1f}%"
            elif r.kind == "rebuy":
                avg = float(after.iloc[:horizon].mean())
                ok = (avg <= price) if str(r.verdict) == "무한매수" else (avg > price)
                res = f"20일 평균 ${avg:.2f}"
        rec = pd.Timestamp(r.recorded_at)
        rec = rec.tz_convert("Asia/Seoul") if rec.tzinfo else rec
        rows.append({"기록 시각(한국)": rec.strftime("%m/%d %H:%M"), "미국 날짜": day.strftime("%Y-%m-%d"),
                     "종류": {"scenario": "시나리오", "rebuy": "다시 사기", "trend": "추세(H안)"}.get(r.kind, r.kind),
                     "판정": r.verdict, "기록가": price, "20일 뒤": val, "결과": res or "채점 전", "맞음": ok})
    return pd.DataFrame(rows, columns=cols)


# ==========================================================================
# 29. 원칙 감시 — 월별 준수율 · 계좌 수 증가
# ==========================================================================
def principle_monthly(amounts: pd.DataFrame, target: float, hard: float) -> pd.DataFrame:
    """월별: 매수일(계좌·일) · 준수율(최대 이하) · 목표 초과 · 최대 초과 · 활동 계좌 수(변화) · 계좌당 평균 · 하루 합계 평균."""
    cols = ["월", "매수일", "준수율(%)", f"{target / 10000:.0f}만 초과", f"{hard / 10000:.0f}만 초과", "활동 계좌", "계좌 변화",
            "계좌당 하루 평균(원)", "하루 합계 평균(원)", "경고"]
    if amounts is None or amounts.empty:
        return pd.DataFrame(columns=cols)
    a = amounts.copy()
    a["월"] = pd.to_datetime(a["Date"]).dt.strftime("%Y-%m")
    rows, prev = [], None
    for m, g in a.groupby("월"):
        n = len(g)
        acc = int(g["Account"].nunique())
        hh = g["hard"] if "hard" in g else hard
        tt = g["tgt"] if "tgt" in g else target
        kk = g["eval_krw"] if "eval_krw" in g else g["krw"]
        over_h = int((kk > hh).sum())
        over_t = int(((kk > tt) & (kk <= hh)).sum())
        comp = (n - over_h) / n * 100 if n else np.nan
        warn = []
        if prev is not None and acc > prev:
            warn.append(f"계좌 {prev}→{acc}")
        if over_h:
            warn.append(f"최대 초과 {over_h}일")
        rows.append({"월": m, "매수일": n, "준수율(%)": round(comp, 1), cols[3]: over_t, cols[4]: over_h, "활동 계좌": acc,
                     "계좌 변화": 0 if prev is None else acc - prev, "계좌당 하루 평균(원)": round(g["krw"].mean()),
                     "하루 합계 평균(원)": round(g.groupby("Date")["krw"].sum().mean()), "경고": " · ".join(warn)})
        prev = acc
    return pd.DataFrame(rows, columns=cols).sort_values("월", ascending=False).reset_index(drop=True)


# ==========================================================================
# 30. 원장 대조: 키움 '해외주식 양도소득' CSV ↔ 발할라 선입선출 로트·기준환율
# ==========================================================================
KIWOOM_TAX_COLS = ["국가명", "종목명", "종목코드", "매도수량", "매도일", "매도단가", "매도금액", "매수일", "매수단가", "매수금액",
                   "필요경비", "양도소득금액", "매도일환율", "매수일환율"]
ISIN_TICKER = {"US25459W4583": "SOXL", "US0636793855": "FNGU"}


def parse_kiwoom_tax_csv(file_bytes: bytes, account: str) -> pd.DataFrame:
    """키움 해외주식 양도소득 내역 CSV(cp949, 1줄 Version + 머리글) → 로트별 표."""
    raw = None
    for enc in ENCODINGS:
        try:
            raw = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if raw is None:
        return pd.DataFrame()
    import csv as _csv
    rows = list(_csv.reader(io.StringIO(raw)))
    start = next((i for i, r in enumerate(rows) if r and r[0].strip() == "국가명"), None)
    if start is None:
        return pd.DataFrame()
    out = []
    for r in rows[start + 1:]:
        if len(r) < 14 or not r[4].strip():
            continue
        try:
            n = lambda x: float(str(x).replace(",", "").strip() or 0)
            out.append({"Account": str(account), "Ticker": ISIN_TICKER.get(r[2].strip(), r[2].strip()), "Qty": n(r[3]),
                        "SellDate": normalize_date(r[4]), "SellPrice": n(r[5]), "SellKRW": n(r[6]),
                        "BuyDate": normalize_date(r[7]), "BuyPrice": n(r[8]), "BuyKRW": n(r[9]), "Fee": n(r[10]),
                        "Gain": n(r[11]), "SellFX": n(r[12]), "BuyFX": n(r[13])})
        except ValueError:
            continue
    return pd.DataFrame(out)


def fifo_matches(journal: pd.DataFrame) -> pd.DataFrame:
    """매매 일지로 만든 선입선출 로트 짝: [Account, Ticker, SellDate, SellPrice, BuyDate, BuyPrice, Qty]."""
    out = []
    if journal is None or journal.empty:
        return pd.DataFrame(columns=["Account", "Ticker", "SellDate", "SellPrice", "BuyDate", "BuyPrice", "Qty"])
    for (acc, tk), g in journal.groupby(["Account", "Ticker"]):
        lots = []
        for r in sort_trades(g).itertuples(index=False):
            q, p = float(r.Qty), float(r.Price)
            if r.Action == "Buy":
                lots.append([q, str(r.Date)[:10], p])
            elif r.Action == "Sell":
                need = q
                while need > 1e-9 and lots:
                    take = min(need, lots[0][0])
                    lots[0][0] -= take
                    need -= take
                    out.append({"Account": str(acc), "Ticker": tk, "SellDate": str(r.Date)[:10], "SellPrice": round(p, 3),
                                "BuyDate": lots[0][1], "BuyPrice": round(lots[0][2], 3), "Qty": take})
                    if lots[0][0] <= 1e-9:
                        lots.pop(0)
    return pd.DataFrame(out)


def reconcile_tax(kw: pd.DataFrame, journal: pd.DataFrame, fx: pd.Series, fee_rate: float = 0.0025) -> dict:
    """키움 로트 줄마다: 발할라 선입선출 로트에 있는지(날짜·단가·수량) · 기준환율이 같은지 · 손익 차이."""
    if kw is None or kw.empty:
        return {"rows": pd.DataFrame(), "lots": 0, "lot_ok": 0, "fx_ok": 0, "fx_n": 0, "gain_kw": 0.0, "gain_v": 0.0}
    k = kw.copy()
    k["SellPrice"] = k["SellPrice"].round(3)
    k["BuyPrice"] = k["BuyPrice"].round(3)
    keys = ["Account", "Ticker", "SellDate", "SellPrice", "BuyDate", "BuyPrice"]
    kg = k.groupby(keys, as_index=False).agg(Qty=("Qty", "sum"), Gain=("Gain", "sum"), SellFX=("SellFX", "first"),
                                             BuyFX=("BuyFX", "first"))
    mg = fifo_matches(journal).groupby(keys, as_index=False)["Qty"].sum().rename(columns={"Qty": "발할라 수량"})
    m = kg.merge(mg, on=keys, how="left")
    fxs = fx.dropna().sort_index() if fx is not None else pd.Series(dtype=float)
    m["기준환율(매도)"] = [fx_on(fxs, d) for d in m["SellDate"]]
    m["기준환율(매수)"] = [fx_on(fxs, d) for d in m["BuyDate"]]
    m["로트"] = np.where(m["발할라 수량"].isna(), "❌ 없음",
                       np.where((m["발할라 수량"] - m["Qty"]).abs() < 1e-6, "✅", "⚠️ 수량 다름"))
    m["환율"] = np.where((m["기준환율(매도)"] - m["SellFX"]).abs().lt(0.01) & (m["기준환율(매수)"] - m["BuyFX"]).abs().lt(0.01), "✅", "❌")
    s, b = m["Qty"] * m["SellPrice"] * m["기준환율(매도)"], m["Qty"] * m["BuyPrice"] * m["기준환율(매수)"]
    m["발할라 손익"] = (s - b - fee_rate * (s + b)).round(0)
    m["차이(원)"] = (m["발할라 손익"] - m["Gain"]).round(0)
    return {"rows": m, "lots": len(m), "lot_ok": int((m["로트"] == "✅").sum()), "fx_ok": int((m["환율"] == "✅").sum()),
            "fx_n": len(m), "gain_kw": float(m["Gain"].sum()), "gain_v": float(m["발할라 손익"].sum())}


# ==========================================================================
# 31. 2027 계좌 구조: 새 사이클 · 회복 · 빈 계좌 · 회복 계좌 단계 정리
# ==========================================================================
ROLE_KEY = "account_roles"
ROLES = ["무한매수", "새 사이클", "회복", "빈 계좌"]
ROLES_2027_DEFAULT = {"9801": "새 사이클", "1682": "빈 계좌", "3261": "빈 계좌", "2939": "회복",
                      "4077": "회복", "5450": "회복", "6802": "회복", "7473": "회복"}
RECOVERY_TRANCHES = [70.0, 85.0, 102.0]
ACCOUNT_UNIT_KRW = 10_000_000          # 40분할 × 25만 = 계좌 하나


def account_roles(plan: dict) -> tuple[dict, bool]:
    """(계좌→역할, 적용 중?) — 12월 손절 뒤 '다시 샀음'을 체크하면 2027 구조가 적용돼요."""
    saved = (plan or {}).get(ROLE_KEY) or {}
    roles = {**ROLES_2027_DEFAULT, **(saved.get("planned") or {})}
    active = bool(saved.get("active")) or bool(scenario_settings(plan).get("rebought"))
    return roles, active


SET2_SAVED_KEY = "set2_saved_krw"      # 두 번째 세트용으로 따로 모아 둔 돈 (원)


def second_set_gap(cum_krw: float, set_krw: float = 40_000_000, saved_krw: float = 0.0) -> dict:
    """회복 정리 누적 + 따로 모은 돈 → 두 번째 세트(set_krw)까지 남은 돈."""
    have = max(0.0, float(cum_krw or 0)) + max(0.0, float(saved_krw or 0))
    left = max(0.0, set_krw - have)
    pct = min(1.0, have / set_krw) if set_krw else 0.0
    text = (f"두 번째 세트({set_krw / 1e4:,.0f}만) 준비 완료" if left <= 0 else
            f"두 번째 세트({set_krw / 1e4:,.0f}만)까지 {left / 1e4:,.0f}만 남음 ({pct * 100:.0f}%)")
    return {"have": have, "left": left, "pct": pct, "text": text}


def recovery_plan(recovery_qty: float, price: float, fx: float, tranches=None, unit_krw: float = ACCOUNT_UNIT_KRW,
                  done: list | None = None, set_krw: float | None = None, saved_krw: float = 0.0,
                  weights: list | None = None, labels: list | None = None) -> pd.DataFrame:
    """회복 계좌 주식을 단계 가격에서 (기본 1/3씩, weights로 바꿀 수 있음) 정리할 때: 팔 주식 · 들어오는 돈 · 누적 · 새 계좌 여력 · 두 번째 세트까지."""
    tranches = list(tranches or RECOVERY_TRANCHES)
    n = len(tranches)
    q = int(np.floor(recovery_qty + 1e-9))
    w = list(weights) if weights and len(weights) == n else [1.0 / n] * n
    shares = [int(np.floor(q * x)) for x in w]
    for k in range(q - sum(shares)):            # 남는 주식은 앞 단계부터 1주씩
        shares[k % n] += 1
    labels = labels or ([f"{i + 1}단계" for i in range(n)] if n != 4 else ["1단계", "2단계", "3단계 (벽 아래)", "3단계 (벽 위)"])
    rows, cum = [], 0.0
    for i, t in enumerate(tranches):
        sh = shares[i]
        cash = sh * t * fx
        cum += cash
        status = "✅ 정리함" if done and i in done else ("🟢 도달" if price >= t else f"{(t / price - 1) * 100:+.0f}% 남음")
        row = {"단계": labels[i], "가격": t, "팔 주식": sh, "들어오는 돈(원)": round(cash),
               "누적(원)": round(cum), "새 계좌 여력": int(cum // unit_krw), "상태": status}
        if set_krw:
            row["두 번째 세트까지(원)"] = round(second_set_gap(cum, set_krw, saved_krw)["left"])
        rows.append(row)
    return pd.DataFrame(rows)


def supply_band(close: pd.Series, volume: pd.Series, current: float, bins: int = 24) -> dict:
    """현재가 위에서 거래량이 가장 많았던 가격 칸(가장 두꺼운 매물대 벽): low · high · mid."""
    prof = volume_profile(close, volume, bins)
    above = prof[prof["low"] > current] if not prof.empty else prof
    if above.empty:
        return {}
    r = above.loc[above["volume"].idxmax()]
    return {"low": float(r["low"]), "high": float(r["high"]), "mid": float(r["mid"]), "share": float(r["share"])}


def recovery_tranches_of(plan: dict) -> tuple[list, list | None]:
    """회복 정리 가격 · 비중 (3단계를 나눴으면 4칸: 1/3 · 1/3 · 1/6 · 1/6)."""
    t = list(plan.get("recovery_tranches", RECOVERY_TRANCHES))
    w = plan.get("recovery_weights")
    return t, (list(w) if w and len(w) == len(t) else None)


def recovery_price_for_value(recovery_qty: float, value_krw: float, fx: float) -> float:
    """회복 계좌 전체 가치가 value_krw 가 되는 SOXL 가격."""
    return value_krw / (recovery_qty * fx) if recovery_qty > 0 and fx > 0 else np.nan


# ==========================================================================
# 32. 12월 실행 체크리스트 (자동 상태)
# ==========================================================================
def harvest_checklist(journal: pd.DataFrame, kiwoom_rows: pd.DataFrame | None, plan: dict, year: int,
                      tax_after: float | None, window: dict | None = None) -> list[dict]:
    """매도 → 다시 사기 → 일지 동기화 → 키움 양도소득 대조 → 세금 0원 → '다시 샀음' 체크.
    tax_after = 실행 반영 뒤 과세표준(키움+토스−공제, 원). 0 이하면 세금 0원."""
    w = {**HARVEST_WINDOW_DEFAULT, **(window or {})}
    dl = str(w["deadline"]) if len(str(w["deadline"])) > 5 else f"{year}-{w['deadline']}"
    start = str(w["start"]) if len(str(w["start"])) > 5 else f"{year}-{w['start']}"
    j = journal if journal is not None else pd.DataFrame(columns=JOURNAL_COLUMNS)
    dec = j[(j["Date"].astype(str) >= f"{year}-12-01") & (j["Date"].astype(str) <= f"{year}-12-31")]
    sells = dec[dec["Action"] == "Sell"]
    first_sell = str(sells["Date"].min())[:10] if len(sells) else None
    rebuys = dec[(dec["Action"] == "Buy") & (dec["Date"].astype(str) >= (first_sell or "9999"))] if first_sell else dec.iloc[0:0]
    kdec = kiwoom_rows is not None and not kiwoom_rows.empty and \
        (kiwoom_rows["SellDate"].astype(str) >= f"{year}-12-01").any()
    rebought = bool(scenario_settings(plan).get("rebought"))
    steps = [
        {"단계": "1. 12월 매도 (1차 기간·데드라인 안)", "됨": bool(first_sell),
         "설명": f"{first_sell} 매도 {sells['Qty'].astype(float).sum():.0f}주 · 계좌 {', '.join(sorted(sells['Account'].astype(str).unique()))}"
         if first_sell else f"{start[5:]}~ 데드라인 {dl[5:]} · 브리핑 '계좌별 매도 표' 대로"},
        {"단계": "2. 같은 날 다시 사기 (판정대로)", "됨": bool(len(rebuys)),
         "설명": f"{len(rebuys)}건 · {rebuys['Qty'].astype(float).sum():.0f}주" if len(rebuys) else "브리핑 '다시 사기' 판정: 무한매수면 1회차부터"},
        {"단계": "3. 키움 거래내역 CSV 동기화", "됨": bool(first_sell),
         "설명": "일지에 12월 매도가 들어오면 완료" if not first_sell else f"일지 마지막 {str(j['Date'].max())[:10]}"},
        {"단계": "4. 키움 양도소득 내역 다시 대조", "됨": bool(kdec),
         "설명": "세금 검증 칸에 12월분 양도소득 CSV 올리기" if not kdec else "12월 매도 로트 대조됨"},
        {"단계": "5. 세금 0원 확인", "됨": (tax_after is not None and tax_after <= 0 and bool(first_sell)),
         "설명": "실행 뒤 계산" if tax_after is None or not first_sell else f"과세표준 {tax_after:,.0f}원"},
        {"단계": "6. 시나리오에서 '다시 샀음' 체크 → 2027 구조 적용", "됨": rebought,
         "설명": "체크하면 계좌 역할(새 사이클·회복·빈 계좌)이 켜져요" if not rebought else "적용 중"},
    ]
    return steps


# ==========================================================================
# 33. 스트레스 테스트: 합성 3배 ETF(2000~) · 무한매수 40분할 · 롤링/부트스트랩 · 비교 상대
# ==========================================================================
STRESS_KEY = "stress_test"


def synth_leveraged(close: pd.Series, lev: float = 3.0, expense: float = 0.0095, rate=0.02) -> pd.Series:
    """기초지수 일간 수익률 × lev − 운용보수 − (lev−1)×차입금리 (일할). rate = 연율 숫자 또는 날짜별 시리즈(소수)."""
    c = close.dropna().sort_index()
    r = c.pct_change().dropna()
    if isinstance(rate, pd.Series):
        rr = rate.reindex(r.index).ffill().bfill().fillna(0.02)
    else:
        rr = pd.Series(float(rate), index=r.index)
    lr = lev * r - expense / 252 - (lev - 1) * rr / 252
    lr = lr.clip(lower=-0.99)
    return (1 + lr).cumprod().rename("synth") * 100


def sim_infinite(price: pd.Series, splits: int = 40, target: float = 0.10, fee: float = 0.0025,
                 ruin: float = 0.2) -> dict:
    """무한매수 ①: 매일 종가에 (사이클 시작 자금/분할) 매수, 종가 ≥ 평단×(1+목표)면 전량 매도 → 다음 날 새 사이클.
    분할을 다 쓰면 목표가까지 보유만. 자금 1로 시작(복리). 돌려주는 것: 최종 배수·최대 낙폭·전멸 여부·사이클 수·최저점 뒤 회복 일수."""
    p = price.dropna().values.astype(float)
    if len(p) < 2:
        return {}
    cash, qty, cost, buys, unit = 1.0, 0.0, 0.0, 0, 1.0 / splits
    eq = np.empty(len(p))
    cycles = 0
    realized = 0.0
    for i, px in enumerate(p):
        if qty > 0 and px >= cost / qty * (1 + target):
            realized += qty * px * (1 - fee) - cost
            cash += qty * px * (1 - fee)
            qty = cost = 0.0
            buys = 0
            cycles += 1
            unit = cash / splits
        elif buys < splits and cash > 1e-12:
            spend = min(unit, cash)
            qty += spend * (1 - fee) / px
            cost += spend
            cash -= spend
            buys += 1
        eq[i] = cash + qty * px
    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1
    imin = int(np.argmin(eq))
    rec = np.where(eq[imin:] >= 1.0)[0]
    return {"final": float(eq[-1]), "mdd": float(dd.min()), "min": float(eq.min()), "ruin": bool(eq.min() <= ruin),
            "cycles": cycles, "realized": float(realized), "recover_days": int(rec[0]) if len(rec) else None, "equity": eq}


def sim_dca(price: pd.Series, months: int, fee: float = 0.0025) -> dict:
    """같은 자금 1을 months 달에 나눠 매달 첫 거래일에 사기 (보유만)."""
    p = price.dropna()
    if p.empty:
        return {}
    firsts = p.groupby([p.index.year, p.index.month]).head(1).index[:months]
    cash, qty, unit = 1.0, 0.0, 1.0 / max(len(firsts), 1)
    eq = []
    fs = set(firsts)
    for d, px in p.items():
        if d in fs and cash > 1e-12:
            spend = min(unit, cash)
            qty += spend * (1 - fee) / px
            cash -= spend
        eq.append(cash + qty * px)
    eq = np.array(eq)
    return {"final": float(eq[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "min": float(eq.min())}


def rolling_windows(price: pd.Series, window: int = 504, step: int = 21, fn=None, **kw) -> pd.DataFrame:
    p = price.dropna()
    rows = []
    for s in range(0, len(p) - window, step):
        seg = p.iloc[s:s + window]
        r = (fn or sim_infinite)(seg, **kw)
        if r:
            rows.append({"start": seg.index[0], **{k: v for k, v in r.items() if k != "equity"}})
    return pd.DataFrame(rows)


def block_bootstrap(returns: pd.Series, n_paths: int = 1000, length: int = 504, block: int = 20, seed: int = 7) -> np.ndarray:
    """일간 수익률을 block 일 묶음째로 뽑아 이어 붙인 가상 경로들 (n_paths × length) — 수익률 배열."""
    r = returns.dropna().values
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(length / block))
    starts = rng.integers(0, len(r) - block, size=(n_paths, nb))
    out = np.stack([np.concatenate([r[s:s + block] for s in row])[:length] for row in starts])
    return out


def summarize_runs(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return {}
    rec = df["recover_days"].dropna() if "recover_days" in df else pd.Series(dtype=float)
    out = {"n": int(len(df)), "loss_share": float((df["final"] < 1).mean()), "median_final": float(df["final"].median()),
           "p5_final": float(df["final"].quantile(0.05)), "p95_final": float(df["final"].quantile(0.95)),
           "median_mdd": float(df["mdd"].median()), "worst_mdd": float(df["mdd"].min())}
    if "ruin" in df:
        out["ruin_share"] = float(df["ruin"].mean())
    if "recover_days" in df:
        out["never_recover_share"] = float(df["recover_days"].isna().mean())
        out["median_recover_days"] = float(rec.median()) if len(rec) else None
    return out


def cashflow_benchmark(flows: pd.DataFrame, closes: dict, fx: pd.Series, fx_now: float, fee: float = 0.0025) -> dict:
    """실제 외부 입금·출금(원)을 그날 기준환율로 바꿔 각 종목에 넣고 뺐다면 지금 평가(원)는? {종목: 원}."""
    f = flows[flows["Kind"].isin(["입금", "출금"])].copy()
    f["Date"] = pd.to_datetime(f["Date"])
    f = f.sort_values("Date")
    out = {}
    for tk, c in closes.items():
        c = c.dropna().sort_index()
        qty = 0.0
        for r in f.itertuples(index=False):
            i = c.index.searchsorted(r.Date)
            if i >= len(c):
                continue
            px, k = float(c.iloc[i]), fx_on(fx, r.Date)
            usd = float(r.Amount) / k
            if r.Kind == "입금":
                qty += usd * (1 - fee) / px
            else:
                qty = max(0.0, qty - usd / (px * (1 - fee)))
        out[tk] = qty * float(c.iloc[-1]) * fx_now
    return out


# ==========================================================================
# 34. 2027 계획 시뮬레이션: ① 계좌 늘리기(추격) vs 고정 ② 분할 수 ③ 1배 상품 섞기
# ==========================================================================
STRESS_PLANS_KEY = "stress_plans"


def sim_sizing(price: pd.Series, mode: str = "fixed", splits: int = 40, target: float = 0.10, fee: float = 0.0025,
               add_after: int = 2, max_accounts: int = 8, keep_series: bool = False) -> dict:
    """계좌 운용 방식별 결과 (모두 '넣은 돈 대비'로 평가).
    fixed  = 계좌 1개, 사이클마다 처음 금액(1)만 다시 굴리고 이익은 빼 둠(안전 현금).
    compound = 계좌 1개, 이익까지 다시 굴림.
    chase  = 익절 사이클 add_after 번마다 새 돈 1을 넣어 계좌를 하나 더 엶(최대 max_accounts) — 2026년 방식."""
    p = price.dropna().values.astype(float)
    if len(p) < 2:
        return {}
    accounts = 1
    deposited, safe = 1.0, 0.0
    cash, qty, cost, buys = 1.0, 0.0, 0.0, 0
    unit = 1.0 / splits
    wins = 0
    eq, dep = np.empty(len(p)), np.empty(len(p))
    for i, px in enumerate(p):
        if qty > 0 and px >= cost / qty * (1 + target):
            cash += qty * px * (1 - fee)
            qty = cost = 0.0
            buys = 0
            wins += 1
            if mode == "fixed":
                extra = cash - accounts * 1.0
                if extra > 0:
                    safe += extra
                    cash -= extra
            elif mode == "chase" and wins % add_after == 0 and accounts < max_accounts:
                accounts += 1
                deposited += 1.0
                cash += 1.0
            unit = cash / splits
        elif buys < splits and cash > 1e-12:
            spend = min(unit, cash)
            qty += spend * (1 - fee) / px
            cost += spend
            cash -= spend
            buys += 1
        eq[i] = cash + qty * px + safe
        dep[i] = deposited
    ratio = eq / dep
    loss_krw_units = float(np.min(eq - dep))
    if keep_series:
        return {"equity": eq, "dep": dep}
    return {"final": float(ratio[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "min": float(ratio.min()),
            "ruin": bool(ratio.min() <= 0.2), "deposited": float(deposited), "worst_loss_units": loss_krw_units,
            "accounts": accounts}


def sim_mix(lev_price: pd.Series, base_price: pd.Series, w_lev: float, months: int = 24, splits: int = 40,
            target: float = 0.10, fee: float = 0.0025) -> dict:
    """새 돈 1을 무한매수(SOXL) w_lev, 1배 상품 매달 나눠 사기 1−w_lev 로 나눴을 때 합친 결과."""
    idx = lev_price.dropna().index.intersection(base_price.dropna().index)
    if len(idx) < 30:
        return {}
    a = sim_infinite(lev_price.reindex(idx), splits=splits, target=target, fee=fee)["equity"] if w_lev > 0 else np.zeros(len(idx))
    b = _dca_equity(base_price.reindex(idx), months, fee) if w_lev < 1 else np.zeros(len(idx))
    eq = w_lev * a + (1 - w_lev) * b
    return {"final": float(eq[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "min": float(eq.min()),
            "ruin": bool(eq.min() <= 0.2)}


def _dca_equity(price: pd.Series, months: int, fee: float) -> np.ndarray:
    p = price.dropna()
    firsts = set(p.groupby([p.index.year, p.index.month]).head(1).index[:months])
    cash, qty, unit = 1.0, 0.0, 1.0 / max(min(months, len(firsts)), 1)
    out = []
    for d, px in p.items():
        if d in firsts and cash > 1e-12:
            spend = min(unit, cash)
            qty += spend * (1 - fee) / px
            cash -= spend
        out.append(cash + qty * px)
    return np.array(out)


def rolling_pair(a: pd.Series, b: pd.Series, fn, window: int = 504, step: int = 21, **kw) -> pd.DataFrame:
    idx = a.dropna().index.intersection(b.dropna().index)
    a, b = a.reindex(idx), b.reindex(idx)
    rows = []
    for s in range(0, len(idx) - window, step):
        r = fn(a.iloc[s:s + window], b.iloc[s:s + window], **kw)
        if r:
            rows.append({"start": idx[s], **r})
    return pd.DataFrame(rows)


COMBO_KEY = "stress_combo"
COMBOS = {
    "A. 2026 방식 (40분할 · 익절 2번마다 계좌 추가)": {"mode": "chase", "splits": 40, "w": 1.0},
    "B. 40분할 · 계좌 1개 · 이익까지 굴림": {"mode": "compound", "splits": 40, "w": 1.0},
    "C. 60분할 · 계좌 1개 고정 · 이익 빼 둠": {"mode": "fixed", "splits": 60, "w": 1.0},
    "D. C + 새 돈 절반 QQQ 적립": {"mode": "fixed", "splits": 60, "w": 0.5},
    "E. C + 새 돈 30% QQQ 적립": {"mode": "fixed", "splits": 60, "w": 0.7},
    "F. QQQ 적립만 (참고)": {"mode": "fixed", "splits": 60, "w": 0.0},
}


def sim_combo(lev_price: pd.Series, base_price: pd.Series, mode: str = "fixed", splits: int = 60, w: float = 0.5,
              months: int = 24, fee: float = 0.0025) -> dict:
    """무한매수(방식·분할) w + 1배 상품 적립 (1−w). 넣은 돈 대비 결과·최악 손실액(계좌 1개=1)."""
    idx = lev_price.dropna().index.intersection(base_price.dropna().index)
    if len(idx) < 30:
        return {}
    if w > 0:
        r = sim_sizing(lev_price.reindex(idx), mode, splits=splits, fee=fee, keep_series=True)
        ea, da = r["equity"], r["dep"]
    else:
        ea, da = np.zeros(len(idx)), np.zeros(len(idx))
    eb = _dca_equity(base_price.reindex(idx), months, fee) if w < 1 else np.zeros(len(idx))
    eq = w * ea + (1 - w) * eb
    dep = w * da + (1 - w)
    ratio = eq / dep
    return {"final": float(ratio[-1]), "min": float(ratio.min()), "ruin": bool(ratio.min() <= 0.2),
            "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "worst_loss_units": float(np.min(eq - dep)),
            "deposited": float(dep[-1])}


# ==========================================================================
# 35. G안: 추세가 확인될 때만 계좌 키우기 (A·D와 같은 단위로 비교 · 계좌 1개 = 1,000만 = 1)
# ==========================================================================
TREND_KEY = "stress_trend"
SECOND_KEY = "stress_second"
SCOUT_KEY = "set_scout"
ROBUST_KEY = "robust_check"
# 세트 후보 발굴 목록: 이름 → (기초 야후 코드, 실제 ETF, 배수, 연 비용, 분류)
SCOUT_UNIVERSE = {
    "SOXL 반도체 3배": ("^SOX", "SOXL", 3, 0.0095, "반도체"),
    "TQQQ 나스닥100 3배": ("QQQ", "TQQQ", 3, 0.0086, "대형 기술"),
    "TECL 기술주 3배": ("XLK", "TECL", 3, 0.0095, "대형 기술"),
    "UPRO S&P500 3배": ("SPY", "UPRO", 3, 0.0091, "미국 전체"),
    "TNA 소형주 3배": ("IWM", "TNA", 3, 0.0108, "소형주"),
    "FAS 금융 3배": ("XLF", "FAS", 3, 0.0089, "금융"),
    "DPST 지방은행 3배": ("KRE", "DPST", 3, 0.0090, "금융"),
    "CURE 헬스케어 3배": ("XLV", "CURE", 3, 0.0093, "헬스케어"),
    "LABU 바이오 3배": ("XBI", "LABU", 3, 0.0095, "헬스케어"),
    "DRN 부동산 3배": ("IYR", "DRN", 3, 0.0099, "부동산"),
    "NAIL 주택건설 3배": ("ITB", "NAIL", 3, 0.0095, "부동산"),
    "UTSL 유틸리티 3배": ("XLU", "UTSL", 3, 0.0095, "유틸리티"),
    "DFEN 방산 3배": ("ITA", "DFEN", 3, 0.0095, "방산"),
    "NUGT 금광주 2배": ("GDX", "NUGT", 2, 0.0095, "금"),
    "UGL 금 2배": ("GLD", "UGL", 2, 0.0095, "금"),
    "GLD 금 1배 (PTP 아님)": ("GLD", "GLD", 1, 0.0, "금"),
    "AGQ 은 2배": ("SLV", "AGQ", 2, 0.0095, "원자재"),
    "ERX 에너지 2배": ("XLE", "ERX", 2, 0.0095, "에너지"),
    "UCO 원유 2배": ("USO", "UCO", 2, 0.0095, "원자재"),
    "TMF 미국 장기국채 3배": ("TLT", "TMF", 3, 0.0091, "채권"),
    "YINN 중국 3배": ("FXI", "YINN", 3, 0.0136, "해외"),
    "EDC 신흥국 3배": ("EEM", "EDC", 3, 0.0108, "해외"),
    "NVDL 엔비디아 2배": ("NVDA", "NVDL", 2, 0.0115, "단일종목"),
    "TSLL 테슬라 2배": ("TSLA", "TSLL", 2, 0.0095, "단일종목"),
}
# PTP(상장 파트너십): 비거주 외국인이 팔면 매도 금액의 10%를 미국에서 원천징수 (이익·손실과 무관, QN 면제 기간 제외)
PTP_TICKERS = {"UGL", "AGQ", "UCO", "GLL", "ZSL", "SCO", "BOIL", "KOLD", "UVXY", "SVXY", "VIXY", "USO", "UNG", "BNO", "DBC", "DBA", "UUP"}
PTP_SELL_TAX = 0.10
# 기준: SOXL과 상관 < 0.7 · 하루 거래대금 ≥ 2,000만 달러 · (두 번째 세트로) 나쁜 5% 손실이 SOXL보다 얕고 순이익 중간 ≥ SOXL의 70%
SCOUT_RULES = {"corr_max": 0.7, "dollar_vol_min": 20_000_000, "net_keep": 0.7}
# 두 번째 세트 후보: 표시 이름 → (기초지수/ETF 야후 코드, 실제 레버리지 ETF, 비용, 설명)
SECOND_SET_CANDIDATES = {
    "SOXL 한 세트 더 (같은 것 두 번)": ("^SOX", "SOXL", 0.0095, "반도체 3배"),
    "TQQQ (나스닥100 3배)": ("QQQ", "TQQQ", 0.0086, "나스닥100"),
    "TECL (기술주 3배)": ("XLK", "TECL", 0.0095, "기술주"),
    "UPRO (S&P500 3배)": ("SPY", "UPRO", 0.0091, "미국 대형주 전체"),
    "TNA (소형주 3배)": ("IWM", "TNA", 0.0108, "미국 소형주"),
    "FAS (금융 3배)": ("XLF", "FAS", 0.0089, "은행·보험"),
    "ERX (에너지, 합성 3배)": ("XLE", "ERX", 0.0095, "석유·가스 (실제 ERX는 2020년부터 2배)"),
    "CURE (헬스케어 3배)": ("XLV", "CURE", 0.0093, "제약·의료"),
    "DRN (부동산 3배)": ("IYR", "DRN", 0.0099, "리츠"),
    "금 (합성 3배)": ("GLD", "UGL", 0.0095, "금 (실제 UGL은 2배)"),
}


def trend_signal(underlying: pd.Series, fast: int = 50, slow: int = 200) -> pd.Series:
    """추세 켜짐: 종가 > 200일선 그리고 50일선 > 200일선. 꺼짐: 종가 < 200일선. 하루 늦게 적용(미리 보기 없음)."""
    c = underlying.dropna()
    ma_f, ma_s = c.rolling(fast).mean(), c.rolling(slow).mean()
    on = pd.Series(np.nan, index=c.index)
    on[(c > ma_s) & (ma_f > ma_s)] = 1.0
    on[c < ma_s] = 0.0
    return on.ffill().fillna(0.0).astype(bool).shift(1).fillna(False).astype(bool)


class _PlanAcct:
    __slots__ = ("cash", "qty", "cost", "buys", "unit", "base", "safe", "real")

    def __init__(self, cash: float, splits: int):
        self.cash, self.qty, self.cost, self.buys, self.unit, self.base, self.safe = cash, 0.0, 0.0, 0, cash / splits, cash, 0.0
        self.real = 0.0

    def step(self, px: float, splits: int, target: float, fee: float, fixed: bool, sell_tax: float = 0.0) -> None:
        if self.qty > 0 and px >= self.cost / self.qty * (1 + target):
            self.real += self.qty * px * (1 - fee - sell_tax) - self.cost
            self.cash += self.qty * px * (1 - fee - sell_tax)
            self.qty = self.cost = 0.0
            self.buys = 0
            if fixed and self.cash > self.base:
                self.safe += self.cash - self.base
                self.cash = self.base
            self.unit = self.cash / splits
        elif self.buys < splits and self.cash > 1e-12:
            spend = min(self.unit, self.cash)
            self.qty += spend * (1 - fee) / px
            self.cost += spend
            self.cash -= spend
            self.buys += 1

    def value(self, px: float) -> float:
        return self.cash + self.qty * px + self.safe

    def close(self, px: float, fee: float) -> float:
        v = self.cash + self.qty * px * (1 - fee) + self.safe
        self.cash = self.qty = self.cost = self.safe = 0.0
        return v


def sim_plan(lev: pd.Series, base: pd.Series, plan: str, on: pd.Series | None = None, splits: int = 60,
             target: float = 0.10, fee: float = 0.0025, extra_max: int = 2, months: int = 24, keep: bool = False,
             reserve_days: int = 1, reserve: pd.Series | None = None, alt: pd.Series | None = None,
             alt_on: pd.Series | None = None, deposit_at_start: bool = False,
             inf_sell_tax: float = 0.0, res_sell_tax: float = 0.0, cash_rate=None) -> dict:
    """cash_rate: H안 대기금 현금(기다리는 돈)에 붙는 연이율 (숫자 또는 날짜별 Series, 예: 3개월 국채). 기본 0.
    inf_sell_tax/res_sell_tax: 무한매수·대기금 종목을 팔 때 매도 금액에서 떼는 몫(PTP 10% 등).
    plan: 'A' = 40분할 1계좌 + 익절 2번마다 새 돈 1로 계좌 추가(최대 8)
             'D' = 60분할 SOXL 1계좌(고정) + QQQ 1 적립
             'G' = D + 추세 켜짐이면 SOXL 계좌를 새로 최대 extra_max개 더(1씩), 꺼지면 그 계좌를 정리해 대기금으로.
    단위: 계좌 1개 = 1. 돌려주는 것: 넣은 돈 대비 배수·순이익(단위)·최악 순손실·최대 계좌 수."""
    idx = lev.dropna().index.intersection(base.dropna().index)
    if len(idx) < 30:
        return {}
    lp, bp = lev.reindex(idx).values, base.reindex(idx)
    rp = reserve.reindex(idx).ffill().bfill().values if reserve is not None else lp   # 대기금 종목 (기본 = 무한매수와 같은 종목)
    ap = alt.reindex(idx).ffill().bfill().values if alt is not None else None          # 꺼짐일 때 대기금 피난처 (예: 금 2배)
    if alt is not None:
        aon = (alt_on.reindex(idx).fillna(False).values if alt_on is not None else np.ones(len(idx), bool))
    hold_a, n_sw = 0.0, 0
    hq_cost, ha_cost, res_real = 0.0, 0.0, 0.0
    onv = on.reindex(idx).fillna(False).values if on is not None else np.zeros(len(idx), bool)
    if cash_rate is None:
        crv = np.zeros(len(idx))
    elif isinstance(cash_rate, pd.Series):
        crv = cash_rate.reindex(idx.union(cash_rate.index)).ffill().reindex(idx).fillna(0.0).values / 252
    else:
        crv = np.full(len(idx), float(cash_rate) / 252)
    sp = 40 if plan == "A" else splits
    accts = [_PlanAcct(1.0, sp)]
    deposited, pool, wins, peak_n, new_in, hold_q = 1.0, 0.0, 0, 1, 0, 0.0
    acc_cash, acc_q = (3.0, 0.0) if plan == "I" else ((1.0, 0.0) if plan in ("J", "K") else (0.0, 0.0))
    h_cash, i_share = (1.0, 0.0) if plan in ("J", "K") else (0.0, 0.0)
    if plan == "I":
        deposited += 3.0
    if plan in ("J", "K"):
        deposited += 2.0
    q_eq = np.zeros(len(idx))
    if plan in ("D", "G", "H", "J", "K"):
        q_eq = _dca_equity(bp, months, fee)
        deposited += 1.0
    extra: list = []
    tranche = 0.0
    eq, dep, rz = np.empty(len(idx)), np.empty(len(idx)), np.empty(len(idx))
    for i, px in enumerate(lp):
        q0 = accts[0].qty
        accts[0].step(px, sp, target, fee, fixed=(plan != "A"), sell_tax=inf_sell_tax)
        if plan == "A" and q0 > 0 and accts[0].qty == 0:
            wins += 1
        for a in extra:
            a.step(px, sp, target, fee, fixed=True, sell_tax=inf_sell_tax)
        if plan == "A":
            if q0 > 0 and accts[0].qty == 0 and wins % 2 == 0 and len(extra) < 7:
                extra.append(_PlanAcct(1.0, sp))
                deposited += 1.0
        elif plan in ("J", "K"):                      # 혼합: 대기금 2 → H 몫 1 + I 몫 1
            if onv[i] and hold_q == 0 and h_cash > 1e-9:          # H 몫: 켜지면 한 번에
                hold_q, h_cash = h_cash * (1 - fee) / px, 0.0
            if onv[i] and plan == "J" and acc_q > 0:               # J: 켜지면 I 몫 주식을 H 쪽으로 합침
                hold_q += acc_q
                i_share += acc_q
                acc_q = 0.0
            if not onv[i] and hold_q > 0:                          # 꺼지면 H 쪽 전부 매도 → 몫대로 나눠 현금
                proceeds = hold_q * px * (1 - fee)
                frac_i = i_share / hold_q if hold_q > 0 else 0.0
                acc_cash += proceeds * frac_i
                h_cash += proceeds * (1 - frac_i)
                hold_q, i_share = 0.0, 0.0
            if not onv[i] and acc_cash > 1e-9:                     # I 몫: 꺼짐일 때 하루 1/50씩 사 모으기
                spend = min(acc_cash, 1.0 / 50)
                acc_q += spend * (1 - fee) / px
                acc_cash -= spend
        elif plan == "I":                             # 꺼짐일 때만 매일 조금씩 SOXL 사 모으기(팔지 않음), 예산 3
            if not onv[i] and acc_cash > 1e-9:
                spend = min(acc_cash, 3.0 / 150)
                acc_q += spend * (1 - fee) / px
                acc_cash -= spend
        elif plan == "H":                             # 추세 켜지면 대기금(최대 2)을 SOXL에 (한 번에 또는 reserve_days일에 나눠) → 꺼지면 전부 팔기
            # alt가 있으면: 반도체 꺼짐 + alt 켜짐 → 대기금을 alt로, 둘 다 꺼짐 → 현금
            want = "main" if onv[i] else ("alt" if (ap is not None and aon[i]) else None)
            if deposit_at_start and new_in == 0:
                new_in, deposited, pool = extra_max, deposited + extra_max, float(extra_max)
            pool *= 1 + crv[i]
            if want and pool <= 1e-9 and hold_q == 0 and hold_a == 0 and new_in == 0:
                new_in, deposited, pool = extra_max, deposited + extra_max, float(extra_max)
            if hold_q > 0 and want != "main":
                pool += hold_q * rp[i] * (1 - fee - res_sell_tax)
                res_real += hold_q * rp[i] * (1 - fee - res_sell_tax) - hq_cost
                hold_q, tranche, hq_cost = 0.0, 0.0, 0.0
                n_sw += 1
            if hold_a > 0 and want != "alt":
                pool += hold_a * ap[i] * (1 - fee)
                res_real += hold_a * ap[i] * (1 - fee) - ha_cost
                hold_a, tranche, ha_cost = 0.0, 0.0, 0.0
                n_sw += 1
            if want and pool > 1e-9:
                if tranche <= 0:
                    tranche = pool / max(1, reserve_days)
                spend = min(pool, tranche)
                if want == "main":
                    hold_q += spend * (1 - fee) / rp[i]
                    hq_cost += spend
                else:
                    hold_a += spend * (1 - fee) / ap[i]
                    ha_cost += spend
                pool -= spend
            if not want:
                tranche = 0.0
        elif plan == "G":
            if onv[i] and len(extra) < extra_max:
                if pool > 1e-9:                       # 정리했던 돈으로 다시 (모자라도 더 넣지 않음)
                    amt = min(pool, 1.0)
                    pool -= amt
                    extra.append(_PlanAcct(amt, sp))
                elif new_in < extra_max:              # 새 돈은 처음 한 번씩만 (최대 extra_max)
                    new_in += 1
                    deposited += 1.0
                    extra.append(_PlanAcct(1.0, sp))
            elif not onv[i] and extra:
                for a in extra:
                    pool += a.close(px, fee)
                extra = []
        peak_n = max(peak_n, 1 + len(extra) + (extra_max if hold_q > 0 else 0))
        eq[i] = (sum(a.value(px) for a in accts + extra) + pool + q_eq[i] + hold_q * (rp[i] if plan == "H" else px) + acc_cash + acc_q * px
                 + h_cash + (hold_a * ap[i] if ap is not None else 0.0))
        dep[i] = deposited
        rz[i] = sum(a.real for a in accts + extra) + res_real
    net = eq - dep
    ratio = eq / dep
    out = {"final": float(ratio[-1]), "net": float(net[-1]), "worst_net": float(net.min()), "min": float(ratio.min()),
           "ruin": bool(ratio.min() <= 0.2), "deposited": float(deposited), "max_accounts": int(peak_n),
           "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()), "switches": int(n_sw)}
    if keep:
        out["eq"], out["dep"], out["idx"], out["realized"] = eq, dep, idx, rz
    return out


def stagger_start(lev: pd.Series, splits: int = 60, at: int = 30, target: float = 0.10, fee: float = 0.0025) -> int | None:
    """첫 세트 무한매수 계좌가 (지금 사이클에서) at회째 산 날의 위치. 그 전에 익절하면 다음 사이클에서 다시 셈."""
    a = _PlanAcct(1.0, splits)
    for i, px in enumerate(lev.dropna().values):
        a.step(px, splits, target, fee, fixed=True)
        if a.buys >= at:
            return i + 1          # 그다음 거래일에 두 번째 세트 시작
    return None


def sim_multi_sets(base: pd.Series, sets: list, plan: str = "H", at: int = 30, keep: bool = False) -> dict:
    """여러 세트를 나란히. sets = [{"lev": 시세, "on": 추세, "reserve_days": 1|20, "stagger": bool}, ...]
    stagger=True면 바로 앞 세트가 (자기 시작 이후) 무한매수 at회째 산 다음 날 시작. 세트 1개 = 4."""
    idx = base.dropna().index
    for x in sets:
        idx = idx.intersection(x["lev"].dropna().index)
        if x.get("reserve") is not None:
            idx = idx.intersection(x["reserve"].dropna().index)
    if len(idx) < 60:
        return {}
    starts, eq, dep, nets = [], np.zeros(len(idx)), np.zeros(len(idx)), []
    rz = np.zeros(len(idx))
    for j, x in enumerate(sets):
        k = 0
        if j and x.get("stagger"):
            prev_k = starts[-1]
            off = stagger_start(sets[j - 1]["lev"].reindex(idx[prev_k:]), at=at)
            if off is None:
                return {}
            k = prev_k + off
        if len(idx) - k < 30:
            return {}
        starts.append(k)
        rv = x.get("reserve")
        r = sim_plan(x["lev"].reindex(idx[k:]), base.reindex(idx[k:]), plan, x["on"], keep=True, reserve_days=x.get("reserve_days", 1),
                     reserve=rv.reindex(idx[k:]) if rv is not None else None,
                     inf_sell_tax=x.get("inf_sell_tax", 0.0), res_sell_tax=x.get("res_sell_tax", 0.0))
        if not r:
            return {}
        eq[k:] += r["eq"]
        dep[k:] += r["dep"]
        rz[k:] += r["realized"]
        nets.append(r["net"])
    net, ratio = eq - dep, eq / dep
    return {"final": float(ratio[-1]), "net": float(net[-1]), "worst_net": float(net.min()), "min": float(ratio.min()),
            "ruin": bool(ratio.min() <= 0.2), "deposited": float(dep[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()),
            "nets": nets, "starts": starts, **({"eq": eq, "dep": dep, "realized": rz, "idx": idx} if keep else {})}


def scout_rank(cands: dict, rules: dict | None = None) -> dict:
    """세트 후보 추천 순위 · 비고.
    통과(상관·거래대금·손실 기준)한 후보만 순위: 나쁜 5% 손실이 a(전부 SOXL)보다 얼마나 얕아졌는지(비율) + 순이익 유지(a 대비)의 절반.
    구조는 b·c 중 점수가 높은 쪽. 탈락은 이유를 적음."""
    r = rules or SCOUT_RULES
    scored, out = [], {}
    for k, x in cands.items():
        S = {sk: (v.get("summary") or {}) for sk, v in (x.get("structs") or {}).items()}
        a = S.get("a") or {}
        if x.get("underlying") == "^SOX" or not S.get("b") and not S.get("c"):
            out[k] = {"rank": None, "struct": None, "score": None, "note": "기준 (첫 세트와 같은 종목)"}
            continue
        why = []
        if not x.get("low_corr"):
            why.append(f"SOXL과 너무 비슷 (상관 {x.get('corr', 0):.2f})")
        if not x.get("liquid"):
            why.append("거래량 부족")
        best, best_sc = None, None
        for sk in ("c", "b"):
            m = S.get(sk) or {}
            if not m or not a or not a.get("p5_worst_net"):
                continue
            imp = (m["p5_worst_net"] - a["p5_worst_net"]) / abs(a["p5_worst_net"])
            keep = m["median_net"] / a["median_net"] if a.get("median_net") else 0.0
            ok = imp > 0 and keep >= r["net_keep"]
            sc = imp + 0.5 * (keep - 1)
            if ok and (best_sc is None or sc > best_sc):
                best, best_sc = sk, sc
        if best is None:
            why.append("손실 방어가 SOXL보다 못함")
        if x.get("category") == "단일종목":
            why.append("단일종목 (회사 하나에 집중 · 결과를 알고 고른 효과)")
        if x.get("ptp"):
            why.append("PTP: 팔 때마다 매도 금액 10% 원천징수 (사고팔기 반복하는 세트에 부적합)")
        if why or best is None:
            out[k] = {"rank": None, "struct": None, "score": None, "note": "탈락: " + " · ".join(why)}
        else:
            scored.append((best_sc, k, best))
    scored.sort(reverse=True)
    names = {"b": "무한매수 SOXL + 대기금만 이 종목", "c": "무한매수·대기금 전부 이 종목"}
    for i, (sc, k, sk) in enumerate(scored, 1):
        x = cands[k]
        extra = []
        if x.get("lev", 3) < 3:
            extra.append(f"{x.get('lev')}배 상품")
        extra.append("지금 추세 켜짐" if x.get("trend_on_now") else "지금 추세 꺼짐 (켜질 때 시작)")
        out[k] = {"rank": i, "struct": sk, "score": float(sc), "note": f"추천 {i}위 · {names[sk]} · " + " · ".join(extra)}
    return out


def after_tax_krw(eq: np.ndarray, dep: np.ndarray, realized: np.ndarray, idx: pd.DatetimeIndex, fx: pd.Series | None = None,
                  unit_krw: float = 10_000_000, rate: float = 0.22, deduction_krw: float = 2_500_000, fx_cost: float = 0.002) -> dict:
    """달러 단위 시뮬레이션 → 원화 · 세금 · 환전 비용.
    · 단위 1 = 시작일 환율로 1,000만 원어치 달러. 원화 가치 = 단위 × 그날 환율/시작 환율.
    · 넣은 돈(원) = 들어간 날 환율로 환산 + 환전 비용(fx_cost). 끝에 원화로 바꿀 때도 환전 비용.
    · 양도세: 해마다 실현 이익(그날 환율로 원화) 합계에서 250만 공제 뒤 22% → 다음 해 5월에 평가금에서 빠짐(재투자 못 함).
    돌려주는 것: 원화 기준 최종 순이익·최악 순손실(단위 = 1,000만 원)·낸 세금·세전 순이익."""
    n = len(idx)
    f = (fx.reindex(idx).ffill().bfill().values if fx is not None and len(fx) else np.ones(n))
    f0 = f[0]
    r = f / f0
    d_dep = np.diff(np.concatenate([[0.0], dep]))
    dep_krw = np.cumsum(d_dep * r * (1 + fx_cost))
    d_real = np.diff(np.concatenate([[0.0], realized])) * r
    years = idx.year
    tax_paid = np.zeros(n)
    ded = deduction_krw / unit_krw
    for y in np.unique(years):
        g = d_real[years == y].sum()
        t = rate * max(0.0, g - ded)
        if t <= 0:
            continue
        pay_day = pd.Timestamp(f"{y + 1}-05-31")
        pos = idx.searchsorted(pay_day)
        if pos < n:
            tax_paid[pos] += t
        else:
            tax_paid[-1] += t                         # 기간이 끝나면 낼 세금으로 빼기
    cum_tax = np.cumsum(tax_paid)
    val_krw = eq * r - cum_tax
    net = val_krw - dep_krw
    net_exit = val_krw[-1] * (1 - fx_cost) - dep_krw[-1]
    pre = eq * r - dep_krw
    return {"net": float(net_exit), "worst_net": float(net.min()), "tax": float(cum_tax[-1]), "pre_tax_net": float(pre[-1]),
            "final": float((val_krw[-1] * (1 - fx_cost)) / dep_krw[-1]) if dep_krw[-1] else float("nan"),
            "min": float((val_krw / np.where(dep_krw > 0, dep_krw, np.nan))[dep_krw > 0].min()) if (dep_krw > 0).any() else float("nan"),
            "fx_change": float(r[-1] - 1)}


def sim_two_sets(lev1: pd.Series, base1: pd.Series, on1: pd.Series, lev2: pd.Series, base2: pd.Series, on2: pd.Series,
                 plan: str = "H", start2_at: int | None = None, reserve_days2: int = 1) -> dict:
    """두 세트를 같은 기간에 나란히: 세트마다 H안(무한매수 1 + QQQ 1 + 대기금 2, 추세는 각자 기초지수).
    합친 평가금·넣은 돈으로 배수·순이익·최악 순손실·낙폭을 계산 (단위: 세트 1개 = 4)."""
    idx = lev1.dropna().index.intersection(lev2.dropna().index).intersection(base1.dropna().index).intersection(base2.dropna().index)
    if len(idx) < 60:
        return {}
    a = sim_plan(lev1.reindex(idx), base1.reindex(idx), plan, on1, keep=True)
    k = 0
    if start2_at:
        k = stagger_start(lev1.reindex(idx), at=start2_at)
        if k is None or len(idx) - k < 30:
            return {}
    b = sim_plan(lev2.reindex(idx[k:]), base2.reindex(idx[k:]), plan, on2, keep=True, reserve_days=reserve_days2)
    if not a or not b:
        return {}
    pad = np.zeros(k)
    beq, bdep = np.concatenate([pad, b["eq"]]), np.concatenate([pad, b["dep"]])
    b = {**b, "eq": beq, "dep": bdep}
    eq, dep = a["eq"] + b["eq"], a["dep"] + b["dep"]
    net, ratio = eq - dep, eq / dep
    worst_i = int(np.argmin(net))
    return {"final": float(ratio[-1]), "net": float(net[-1]), "worst_net": float(net.min()), "min": float(ratio.min()),
            "ruin": bool(ratio.min() <= 0.2), "deposited": float(dep[-1]), "mdd": float((eq / np.maximum.accumulate(eq) - 1).min()),
            "net1": a["net"], "net2": b["net"], "start2_day": k,
            "both_down": bool(a["eq"][worst_i] < a["dep"][worst_i] and b["eq"][worst_i] < b["dep"][worst_i])}


# ==========================================================================
# 36. H안 운영: 추세 신호(반도체 지수 200일선) · 대기금 SOXL 한 번에 · 4,000만 목표
# ==========================================================================
H_KEY = "plan_h"
H_DEFAULT = {"soxl_target_krw": 10_000_000, "qqq_target_krw": 10_000_000, "reserve_target_krw": 20_000_000,
             "reserve_cash_krw": 0, "hold_shares": 0, "qqq_krw": 0, "soxl_acct_krw": 0, "hold_entry": None}


def trend_state(sox_close: pd.Series, fast: int = 50, slow: int = 200) -> dict:
    """마지막 종가 기준 추세 상태 (G·H안 시뮬레이션과 같은 규칙 · 행동은 다음 거래일).
    켜짐: 종가 > 200일선 그리고 50일선 > 200일선 / 꺼짐: 종가 < 200일선 / 그 사이: 직전 상태 유지."""
    c = sox_close.dropna()
    if len(c) < slow + 5:
        return {}
    ma_f, ma_s = c.rolling(fast).mean(), c.rolling(slow).mean()
    raw = pd.Series(np.nan, index=c.index)
    raw[(c > ma_s) & (ma_f > ma_s)] = 1.0
    raw[c < ma_s] = 0.0
    st = raw.ffill().fillna(0.0).astype(bool)
    on = bool(st.iloc[-1])
    changed = len(st) > 1 and bool(st.iloc[-1] != st.iloc[-2])
    flips = st[st != st.shift(1)].index
    since = flips[-1] if len(flips) else c.index[0]
    last, m_s, m_f = float(c.iloc[-1]), float(ma_s.iloc[-1]), float(ma_f.iloc[-1])
    if on:
        need = f"반도체 지수가 200일선 {m_s:,.0f} 아래로 마감하면 꺼져요 ({(m_s / last - 1) * 100:+.1f}%)."
    else:
        cond = [f"종가 > 200일선 {m_s:,.0f} ({(m_s / last - 1) * 100:+.1f}%)"]
        if m_f <= m_s:
            cond.append(f"50일선({m_f:,.0f}) > 200일선 (지금 {(m_f / m_s - 1) * 100:+.1f}%)")
        need = "켜지려면 " + " 그리고 ".join(cond) + "."
    return {"on": on, "changed": changed, "since": str(pd.Timestamp(since).date()), "date": str(c.index[-1].date()),
            "close": last, "ma200": m_s, "ma50": m_f, "gap200": (last / m_s - 1) * 100, "need": need,
            "on_share_1y": float(st.iloc[-252:].mean())}


# ==========================================================================
# 37. 규칙 버전 · 모의 세트 (규칙대로만 굴리는 4,000만) · 실제와 비교
# ==========================================================================
RULESETS = [
    {"version": "v2027.1", "effective": "2026-12-01",
     "rules": [
         "세트 1개 = 4,000만: SOXL 무한매수 1,000만 + QQQ 1,000만 + 대기금 2,000만",
         "무한매수: 60분할 · 하루 목표 17만 원 · 하루 최대 20만 원 · 적립 방식(매일 17만 원씩 쌓아 살 수 있는 만큼, 5일치까지)",
         "1주가 10만~20만 원이라 하루 최대로 목표에 못 미치면, 적립금으로 1주 더(2주) 허용 · 그날은 최근 5거래일 평균 20만 원 이하로 판정",
         "무한매수 익절: 평단 +10%에 전량 매도 → 다음 거래일 새 사이클 · 이익은 QQQ로",
         "QQQ: 1,000만을 24개월에 나눠 매달 첫 거래일에 사고 계속 보유",
         "대기금: 반도체 지수 종가 > 200일선 그리고 50일선 > 200일선이면 켜짐 → 다음 거래일 SOXL 한 번에 매수 · 종가 < 200일선이면 꺼짐 → 전부 매도",
         "세트 늘리기: 다음 세트는 앞 세트 무한매수 30회차쯤 시작 · 늘릴 때 금(UGL 2배·금 신호)을 섞음 · 섞는 모양은 시작할 때 발굴 결과로 정함",
     ],
     "change_when": [
         "계산 오류나 데이터 오류가 발견됐을 때",
         "상품에 문제가 생겼을 때 (상장폐지 · 배수 변경 · 거래 정지)",
         "규칙을 정한 뒤 쌓인 실제 기록(모의 세트)이 과거 시뮬레이션 범위를 확실히 벗어났을 때 — 1년 실적이 과거 나쁜 5% 구간보다 나쁠 때 따져 봄",
         "정기 점검은 1년에 한 번, 12월 손실 확정이 끝난 뒤에만",
     ],
     "not_reasons": ["요즘 장이 이상해서", "이번엔 다를 것 같아서", "최근 몇 달 손실이 나서", "다른 사람이 더 벌어서"],
     "params": {"set_krw": 40_000_000, "inf_krw": 10_000_000, "qqq_krw": 10_000_000, "reserve_krw": 20_000_000,
                "splits": 60, "target_krw": 170_000, "max_krw": 200_000, "take": 0.10, "carry_days": 5,
                "qqq_months": 24, "trend_fast": 50, "trend_slow": 200}},
]
RULESETS.append({
    "version": "v2027.2", "effective": "2026-12-02",
    "why": "고정 당시 미결정이던 '1세트 대기금 사는 방법'을 첫 사용 전에 확정 — 추세 기준 6가지 모두에서 20일 분할의 손실이 더 얕았고 수익은 비김. "
           "대기금은 아직 한 번도 쓰이지 않음(반도체 추세 꺼짐).",
    "rules": [r if not r.startswith("대기금:") else
              "대기금: 반도체 지수 종가 > 200일선 그리고 50일선 > 200일선이면 켜짐 → 다음 거래일부터 20거래일에 나눠(하루 1/20) SOXL 매수 · "
              "종가 < 200일선이면 꺼짐 → 산 것 전부 매도하고 남은 분할 중단 (모든 세트 같음)"
              for r in RULESETS[0]["rules"]],
    "change_when": RULESETS[0]["change_when"], "not_reasons": RULESETS[0]["not_reasons"],
    "params": {**RULESETS[0]["params"], "reserve_days": 20},
})
RULESET_CURRENT = RULESETS[-1]
PAPER_KEY = "paper_set"
PAPER_START = "2026-12-01"


def ruleset_fingerprint(R: dict | None = None) -> str:
    """규칙 내용 지문 — 판정 장부(kind='ruleset')에 남긴 값과 같으면 코드 규칙이 고정 그대로라는 뜻."""
    import hashlib
    import json as _json
    R = R or RULESET_CURRENT
    s = _json.dumps({"rules": R["rules"], "change_when": R["change_when"], "not_reasons": R["not_reasons"], "params": R["params"]},
                    ensure_ascii=False)
    return hashlib.sha256((s + "\n").encode()).hexdigest()[:16]     # 장부 기록 때와 같은 방식(끝 줄바꿈 포함)


FUNDING_RULES = {
    "version": "자금 v1.2", "effective": "2026-12-20",
    "note": "매매 규칙(언제 사고팔지)과 따로 · 돈을 어디에 둘지만 정해요. v2027.2의 '이익은 QQQ로'·'QQQ 1,000만 24개월 분할'은 이 규칙으로 대신해요 "
            "(지금 굴릴 원금 1,000만이 없어서 QQQ는 이익금으로 채움).",
    "rules": [
        "무한매수 이익금 → QQQ 50% : 대기금 50%",
        "강사비 등 바깥 돈 → 전부 대기금",
        "대기금으로 번 이익(추세 꺼져 팔았을 때) → QQQ · 원금은 대기금에 남김",
        "대기금 손실 → 줄어든 채로 감 · QQQ를 팔아 메우지 않음",
        "대기금은 추세 꺼진 동안 달러 RP 수시형에 둠 · 켜지면 매일 1/20씩 꺼내 SOXL",
        "QQQ: 지금 토스 QQQ + 토스 달러 $957로 한 번 사고, 그다음은 1번·3번으로 채워 1,000만까지 · 사기만 하고 팔지 않음",
        "세금: 12월 손실 확정 때 그해 세금을 정확히 계산 → 원화로 바꿔 원화 파킹(CMA·파킹통장 등) → 5월 납부",
        "5월 납부 뒤 남은 세금 준비금 → 대기금",
        "안전장치: 올해 예상 세금이 대기금 현금보다 커지면 알림 → 그 차이만큼 미리 떼어 원화 파킹",
        "한쪽이 차면 다른 쪽으로(QQQ 1,000만 차면 그 몫도 대기금) · 둘 다 차면 '2세트 모으는 돈' → 2세트 무한매수 1,000만부터. "
        "모으는 돈도 대기금과 같은 신호로 굴림(켜지면 20분할 SOXL, 꺼지면 팔고 달러 RP) · 1,000만 차고 현금 상태이고 1세트 30회차쯤이면 2세트 시작",
        "이익만큼 옛 SOXL 줄이기: 매달 말, 그 달 무한매수 이익만큼 손실이 나는 옛 SOXL(평단 높은 계좌)을 팔고 다시 사지 않음 → 세금 0에 가깝게 "
        "옛 비중을 줄임. 판 돈은 바깥 돈처럼 다룸(1세트 대기금 → 다 차면 2세트 무한매수). 12월 손실 확정은 올해 손익이 0(공제 250만 감안)이 되는 만큼만",
        "공격 칸 (세트 밖, 새 돈): 매달 10~20만 원 적립 · TQQQ · 규칙 v2 주봉 신호. 꺼짐이면 달러 RP에 모음, 켜지면 모은 돈 전부 한 번에 TQQQ, "
        "켜진 동안은 넣는 대로 바로 매수, 꺼지면 전부 팔고 현금(신호 다음 거래일 종가·LOC). 세트 돈을 옮기지 않고 손실도 세트로 메우지 않음",
    ],
}


ATTACK_SLOT = {"ticker": "TQQQ", "partner": "QQQ", "rule_version": 2, "monthly_krw": (100_000, 200_000),
               "since": "2026-12-20"}


def attack_slot_action(state: str, prev_state: str, cash_usd: float, shares: float) -> str:
    """공격 칸 이번 주 할 일. state = 주봉 v2 상태('매수'/'매도'/''), prev_state = 지난주 상태."""
    on = state == "매수"
    if on and prev_state != "매수":
        return "매수 신호 · 다음 거래일 종가(LOC)로 모은 현금 전부 TQQQ" if cash_usd > 0 else "매수 신호 · 이제부터 넣는 돈은 바로 TQQQ"
    if on:
        return "켜짐 유지 · 이번 달 넣는 돈은 바로 TQQQ"
    if prev_state == "매수" and shares > 0:
        return "매도 신호 · 다음 거래일 종가(LOC)로 TQQQ 전부 팔고 달러 RP"
    if shares > 0:
        return "꺼짐인데 TQQQ가 남아 있어요 · 다음 거래일에 전부 팔고 달러 RP"
    return "꺼짐 · 넣는 돈은 달러 RP에 모으기"


def funding_split(amount_krw: float, qqq_krw: float, reserve_krw: float, h: dict | None = None,
                  kind: str = "infinite") -> dict:
    """자금 v1로 들어온 돈 나누기. kind: infinite(무한매수 이익 50:50) · outside(바깥 돈 → 대기금) · reserve_gain(대기금 이익 → QQQ).
    한쪽이 목표를 넘으면 넘친 만큼 다른 쪽 → 둘 다 차면 2세트 모으는 돈."""
    w = {**H_DEFAULT, **(h or {})}
    room_q = max(0.0, float(w["qqq_target_krw"]) - float(qqq_krw or 0))
    room_r = max(0.0, float(w["reserve_target_krw"]) - float(reserve_krw or 0))
    a = max(0.0, float(amount_krw or 0))
    want_q = {"infinite": a / 2, "outside": 0.0, "reserve_gain": a}.get(kind, a / 2)
    q = min(want_q, room_q)
    r = min(a - q, room_r)
    left = a - q - r
    q2 = min(left, room_q - q)          # 대기금이 차서 넘친 몫은 QQQ로
    q += q2
    left -= q2
    return {"QQQ": round(q), "대기금": round(r), "2세트 모으는 돈": round(left)}


def trim_old_shares(profit_krw: float, price_usd: float, avg_cost_usd: float, fx: float, held: int | None = None) -> dict:
    """자금 규칙 11: 이번 달 무한매수 이익만큼 손실이 나는 옛 SOXL 주수(올림 없이 내림 — 손실이 이익을 넘지 않게)."""
    loss_per = (float(avg_cost_usd) - float(price_usd)) * float(fx)
    if profit_krw <= 0 or loss_per <= 0:
        return {"shares": 0, "loss_per_share": round(loss_per), "loss": 0, "proceeds": 0}
    n = int(float(profit_krw) // loss_per)
    if held is not None:
        n = min(n, int(held))
    return {"shares": n, "loss_per_share": round(loss_per), "loss": round(n * loss_per),
            "proceeds": round(n * float(price_usd) * float(fx))}


def tax_cover_alert(est_tax_krw: float, reserve_cash_krw: float) -> dict | None:
    """안전장치: 올해 예상 세금 > 대기금 현금이면 알림 (미리 떼어 둘 금액 = 차이)."""
    t, c = float(est_tax_krw or 0), float(reserve_cash_krw or 0)
    return {"tax": round(t), "cash": round(c), "gap": round(t - c)} if t > 0 and t > c else None


LONG_MIXES = {
    "방어": {"QQQ": 1.0},
    "기본": {"QQQ": 0.5, "QLD": 0.25, "GLD": 0.25},
    "공격": {"QQQ": 0.0, "QLD": 0.5, "GLD": 0.5},
}
# 금은 1배(GLD): 금2배(UGL)는 PTP라 팔 때 매도 금액 10% 원천징수 · 국내 증권사 매수 제한도 있어 매달 사 모으기 어려움
LONG_MIX_LABEL = {"방어": "QQQ 100", "기본": "QQQ 50 · QLD 25 · 금1배(GLD) 25", "공격": "QLD 50 · 금1배(GLD) 50"}


def long_slot_regime(check: dict) -> tuple[str, str]:
    """장기 칸 검증 결과로 지금 목표 조합 고르기.
    경고(1년 상관 > 0.5 · 6달 중 4달 이상 둘 다 하락 · 모의가 과거 나쁜 5% 아래) → 방어
    1년 상관이 과거 평균 근처(0.15 이하)이고 경고 없음 → 공격 · 그 밖(주의 포함) → 기본"""
    c = (check or {}).get("corr") or {}
    c1 = c.get("1y")
    warns = [w for w in (check or {}).get("warn") or [] if not str(w).startswith("주의")]
    if c1 is None:
        return "기본", "검증 결과가 아직 없어서 기본 조합이에요."
    if warns:
        return "방어", "경고가 떠 있어요: " + warns[0]
    if c1 <= 0.15:
        return "공격", f"나스닥·금 1년 상관 {c1:.2f} — 둘이 따로 움직이고 있어 금 조합의 효과가 커요."
    p95 = c.get("hist_p95_1y", 0.3)
    tail = f" (과거 95% 선 {p95:.2f}보다 높아 주의)" if c1 > p95 else ""
    return "기본", f"나스닥·금 1년 상관 {c1:.2f}{tail} — 금이 받쳐 주는 효과가 평소만큼 확실하지 않아 반만 섞어요."


def long_slot_recommend(check: dict, held_krw: dict | None = None, slot_krw: float = 10_000_000) -> dict:
    """새 세트 장기 칸 추천: 지금 목표 조합 + 이때까지 쌓인 장기 칸(held_krw: QQQ·QLD·UGL 원) 보정.
    전체가 목표 비율에 가까워지도록 새 칸을 나눔(팔지 않으니 모자란 쪽부터)."""
    regime, why = long_slot_regime(check)
    tgt = LONG_MIXES[regime]
    held = {k: float((held_krw or {}).get(k) or 0) for k in ("QQQ", "QLD", "GLD")}
    total = sum(held.values()) + slot_krw
    need = {k: max(0.0, tgt.get(k, 0.0) * total - held[k]) for k in held}
    sn = sum(need.values())
    w = {k: (need[k] / sn if sn > 0 else tgt.get(k, 0.0)) for k in held}
    w = {k: round(v, 2) for k, v in w.items() if v >= 0.005}
    after = {k: (held[k] + w.get(k, 0) * slot_krw) / total for k in held}
    return {"regime": regime, "label": LONG_MIX_LABEL[regime], "why": why, "target": tgt, "new_slot": w,
            "after": {k: round(v, 3) for k, v in after.items()}, "held": held}


def ruleset_matches(payload: dict, R: dict | None = None) -> bool:
    """장부에 고정한 규칙 내용과 코드 규칙이 글자까지 같은지."""
    R = R or RULESET_CURRENT
    return bool(payload) and all(payload.get(k) == R[k] for k in ("rules", "change_when", "not_reasons")) and \
        {k: float(v) for k, v in (payload.get("params") or {}).items()} == {k: float(v) for k, v in R["params"].items()}


def paper_set(soxl: pd.Series, qqq: pd.Series, sox: pd.Series, fx, start: str | None = None, rules: dict | None = None,
              fee: float = 0.0025, fx_cost: float = 0.002) -> dict:
    """모의 세트: 규칙(v2027.1)대로만, 실제 종가로 start부터 매일 굴림 (원화 · 정수 주식).
    4,000만을 시작일에 넣은 것으로 계산(안 쓴 돈은 현금). 행동은 그날 종가에 체결(추세 신호는 전날 종가 기준)."""
    R = (rules or RULESET_CURRENT)
    P = R["params"]
    start = pd.Timestamp(start or PAPER_START)
    on_all = trend_signal(sox, P["trend_fast"], P["trend_slow"])
    idx = soxl.dropna().index.intersection(qqq.dropna().index)
    idx = idx[idx >= start]
    if len(idx) == 0:
        return {"rows": pd.DataFrame(), "actions": pd.DataFrame(), "start": str(start.date())}
    fxs = fx.reindex(idx, method="ffill").bfill() if isinstance(fx, pd.Series) else pd.Series(float(fx), index=idx)
    tgt, hard, budget = P["target_krw"], P["max_krw"], P["inf_krw"]
    inf_cash, inf_q, inf_cost_usd, inf_cost_krw, bal, spent = float(budget), 0, 0.0, 0.0, 0.0, 0.0
    recent: list = []                                   # 최근 매수 원화 (5거래일)
    qqq_cash, qqq_q, months_done, last_month = float(P["qqq_krw"]), 0.0, 0, None
    res_cash, res_q, res_cost = float(P["reserve_krw"]), 0, 0.0
    res_tranche, res_carry = 0.0, 0.0
    cycles, profit_to_qqq, realized = 0, 0.0, 0.0
    rows, acts = [], []
    for d in idx:
        px, qx, f = float(soxl[d]), float(qqq[d]), float(fxs[d])
        buy_px = px * f * (1 + fx_cost)
        a = {"day": str(d.date()), "inf_buy": 0, "inf_sell": 0, "res_buy": 0, "res_sell": 0, "qqq_buy_krw": 0.0}
        # 1) 무한매수 익절
        if inf_q > 0 and px >= inf_cost_usd / inf_q * (1 + P["take"]):
            proceeds = inf_q * px * (1 - fee) * f * (1 - fx_cost)
            gain = proceeds - inf_cost_krw
            a["inf_sell"] = inf_q
            realized += gain
            inf_cash += proceeds - max(gain, 0.0)
            if gain > 0:
                qqq_cash += gain
                profit_to_qqq += gain
            inf_q, inf_cost_usd, inf_cost_krw, bal, spent, cycles = 0, 0.0, 0.0, 0.0, 0.0, cycles + 1
            recent = []
        # 2) 무한매수 매수 (적립 방식)
        elif spent < budget - 1:
            bal = min(bal + tgt, P["carry_days"] * tgt)
            q = int(bal // buy_px)
            daily_q = int(hard // buy_px) if buy_px <= hard else 1
            if q > daily_q:
                if daily_q * buy_px < tgt:
                    q5 = int(max(0.0, 5 * hard - sum(recent[-4:])) // buy_px)
                    q = max(daily_q, min(q, daily_q + 1, q5))
                else:
                    q = daily_q
            q = min(q, int(max(0.0, min(inf_cash, budget - spent)) // (buy_px * (1 + fee))))
            krw = q * buy_px * (1 + fee)
            if q > 0:
                inf_q += q
                inf_cost_usd += q * px * (1 + fee)
                inf_cost_krw += krw
                inf_cash -= krw
                spent += krw
                bal -= q * buy_px
                a["inf_buy"] = q
            recent.append(krw)
        # 3) QQQ: 매달 첫 거래일 1/24 + 무한매수 이익
        m = (d.year, d.month)
        if m != last_month and months_done < P["qqq_months"]:
            last_month = m
            months_done += 1
            spend = min(qqq_cash, P["qqq_krw"] / P["qqq_months"] + profit_to_qqq)
            profit_to_qqq = 0.0
        elif profit_to_qqq > 0:
            spend, profit_to_qqq = min(qqq_cash, profit_to_qqq), 0.0
        else:
            spend = 0.0
        if spend > 0:
            qqq_q += spend * (1 - fee) / (qx * f * (1 + fx_cost))
            qqq_cash -= spend
            a["qqq_buy_krw"] = round(spend)
        # 4) 대기금 (추세)
        on = bool(on_all.get(d, False)) if hasattr(on_all, "get") else False
        rdays = int(P.get("reserve_days", 1))
        if on and res_cash > buy_px * (1 + fee) and (res_q == 0 or rdays > 1):
            if res_tranche <= 0:
                res_tranche = res_cash / max(1, rdays)
            q = int(min(res_cash, res_tranche + res_carry) // (buy_px * (1 + fee)))
            if q > 0:
                cost = q * buy_px * (1 + fee)
                res_carry = max(0.0, res_tranche + res_carry - cost)
                res_q += q
                res_cost += cost
                res_cash -= cost
                a["res_buy"] = q
            else:
                res_carry += res_tranche
        elif not on:
            res_tranche, res_carry = 0.0, 0.0
            if res_q > 0:
                proceeds = res_q * px * (1 - fee) * f * (1 - fx_cost)
                realized += proceeds - res_cost
                res_cash += proceeds
                a["res_sell"] = res_q
                res_q, res_cost = 0, 0.0
        inf_v = inf_cash + inf_q * px * f
        qqq_v = qqq_cash + qqq_q * qx * f
        res_v = res_cash + res_q * px * f
        tot = inf_v + qqq_v + res_v
        rows.append({"day": d, "무한매수(원)": round(inf_v), "QQQ(원)": round(qqq_v), "대기금(원)": round(res_v), "합계(원)": round(tot),
                     "수익률(%)": (tot / P["set_krw"] - 1) * 100, "추세": "켜짐" if on else "꺼짐",
                     "무한매수 보유(주)": inf_q, "대기금 보유(주)": res_q, "사이클": cycles})
        acts.append(a)
    df = pd.DataFrame(rows).set_index("day")
    return {"rows": df, "actions": pd.DataFrame(acts), "start": str(start.date()), "cycles": cycles, "realized_krw": realized,
            "value_krw": float(df["합계(원)"].iloc[-1]), "return": float(df["수익률(%)"].iloc[-1] / 100),
            "mdd": float((df["합계(원)"] / df["합계(원)"].cummax() - 1).min())}


def compare_paper_actual(paper: dict, journal: pd.DataFrame, accounts: list, start: str | None = None) -> dict:
    """모의 세트의 하루 무한매수 수량 vs 실제(새 사이클 계좌) 매수 수량. 매수일 기준(일지 날짜)."""
    acts = paper.get("actions")
    if acts is None or acts.empty:
        return {}
    j = journal if journal is not None else pd.DataFrame(columns=JOURNAL_COLUMNS)
    st_ = start or paper.get("start")
    jj = j[(j["Account"].astype(str).isin([str(a) for a in accounts])) & (j["Ticker"] == "SOXL") & (j["Date"].astype(str) >= st_)]
    buy = jj[jj["Action"] == "Buy"].groupby(jj["Date"].astype(str).str[:10])["Qty"].sum()
    sell = jj[jj["Action"] == "Sell"].groupby(jj["Date"].astype(str).str[:10])["Qty"].sum()
    t = acts[["day", "inf_buy", "inf_sell"]].copy()
    t["실제 매수"] = t["day"].map(buy).fillna(0).astype(float)
    t["실제 매도"] = t["day"].map(sell).fillna(0).astype(float)
    t["같음"] = (t["inf_buy"] == t["실제 매수"]) & ((t["inf_sell"] > 0) == (t["실제 매도"] > 0))
    t = t.rename(columns={"day": "날짜", "inf_buy": "규칙 매수", "inf_sell": "규칙 매도"})
    return {"rows": t, "match": float(t["같음"].mean()) if len(t) else None, "days": int(len(t)),
            "actual_buy": float(t["실제 매수"].sum()), "paper_buy": float(t["규칙 매수"].sum())}


JOURNAL_SYNC_KEY = "journal_synced"


def signals_job_overdue(last_ran: pd.Timestamp, now: pd.Timestamp, hour: int = 6, minute: int = 43, grace_h: float = 8.0) -> bool:
    """신호 자동 점검(한국 시간 화~토 06:43 예정, GitHub 지연 몇 시간)이 예정 회차를 놓쳤는지.
    가장 최근 예정 시각 + 여유(grace_h)가 지났는데 그 예정 시각(지연 감안 −1시간) 뒤 기록이 없으면 True."""
    now, last_ran = pd.Timestamp(now), pd.Timestamp(last_ran)
    d = now.normalize()
    for _ in range(8):
        sched = d + pd.Timedelta(hours=hour, minutes=minute)
        if d.dayofweek in (1, 2, 3, 4, 5) and sched + pd.Timedelta(hours=grace_h) <= now:
            return last_ran < sched - pd.Timedelta(hours=1)
        d -= pd.Timedelta(days=1)
    return False


H_SETS_KEY = "h_sets"         # 2세트부터: [{name, inf, reserve, signal, reserve_days, 금액들...}]
H_SIGNALS = {"sox": "반도체 지수", "gold": "금(GLD)"}
H_RESERVE_TICKERS = {"SOXL": "sox", "GLD": "gold", "UGL": "gold"}   # 대기금 종목 → 기본 신호


def h_set_default(n: int, reserve: str = "SOXL") -> dict:
    return {**H_DEFAULT, "name": f"{n}세트", "inf": "SOXL", "reserve": reserve, "signal": H_RESERVE_TICKERS.get(reserve, "sox"),
            "reserve_days": 20}


def h_action_set(state: dict, h: dict, res_price: float, fx: float, ticker: str = "SOXL", signal: str = "sox",
                 reserve_days: int = 1, fee: float = 0.0025) -> dict:
    """세트별 대기금 행동. reserve_days>1이면 켜짐 동안 하루 (대기금 목표/분할)씩."""
    sig = H_SIGNALS.get(signal, signal)
    if not state:
        return {"level": "info", "text": f"{sig} 추세 데이터를 불러오지 못했어요."}
    cash, hold = float(h.get("reserve_cash_krw") or 0), float(h.get("hold_shares") or 0)
    px_krw = (res_price or 0) * fx
    if state["on"] and cash > 0 and px_krw > 0:
        if reserve_days > 1:
            daily = min(cash, float(h.get("reserve_target_krw") or cash) / reserve_days)
            q = int(daily * (1 - fee) // px_krw)
            return {"level": "stop", "text": f"🟢 {sig} 추세 켜짐 ({state['since']}부터) → 오늘 대기금 1/{reserve_days} ≈{daily:,.0f}원으로 "
                                             f"{ticker} **{q}주** (≈${res_price:.2f}). 남은 대기금 {cash:,.0f}원이 다 들어갈 때까지 매일.", "buy": q}
        if hold == 0:
            q = int(cash * (1 - fee) // px_krw)
            return {"level": "stop", "text": f"🟢 {sig} 추세 켜짐 ({state['since']}부터) → 대기금 {cash:,.0f}원으로 {ticker} **{q}주** 한 번에 매수 "
                                             f"(≈${res_price:.2f}).", "buy": q}
    if not state["on"] and hold > 0:
        return {"level": "stop", "text": f"🔴 {sig} 추세 꺼짐 ({state['since']}부터) → 대기금으로 산 {ticker} **{hold:.0f}주 전부 매도** "
                                         f"(≈{hold * (res_price or 0) * fx:,.0f}원) 후 예금·파킹통장으로.", "sell": hold}
    if state["on"]:
        return {"level": "info", "text": f"🟢 {sig} 추세 켜짐 ({state['since']}부터) · 대기금은 {ticker}에 들어가 있어요. 꺼질 때까지 그대로. {state['need']}"}
    return {"level": "info", "text": f"⚪ {sig} 추세 꺼짐 ({state['since']}부터) · 대기금은 예금에서 기다려요. {state['need']}"}


def h_action(state: dict, h: dict, price: float, fx: float, fee: float = 0.0025) -> dict:
    """H안 오늘 할 일: 켜짐 + 대기금 현금 → 한 번에 매수 / 꺼짐 + 보유 → 전부 매도 / 그 밖엔 기다리기."""
    if not state:
        return {"level": "info", "text": "추세 데이터를 불러오지 못했어요."}
    cash, hold = float(h.get("reserve_cash_krw") or 0), float(h.get("hold_shares") or 0)
    if state["on"] and cash > 0 and hold == 0 and price > 0:
        q = int(cash * (1 - fee) // (price * fx))
        return {"level": "stop", "text": f"🟢 추세 켜짐 ({state['since']}부터) → 대기금 {cash:,.0f}원으로 SOXL **{q}주** 한 번에 매수 "
                                         f"(≈${price:.2f}, 1주 {price * fx:,.0f}원). 그 뒤엔 꺼질 때까지 아무것도 안 해요.", "buy": q}
    if not state["on"] and hold > 0:
        return {"level": "stop", "text": f"🔴 추세 꺼짐 ({state['since']}부터) → 대기금으로 산 SOXL **{hold:.0f}주 전부 매도** "
                                         f"(≈{hold * price * fx:,.0f}원) 후 예금·파킹통장으로.", "sell": hold}
    if state["on"] and hold > 0:
        return {"level": "info", "text": f"🟢 추세 켜짐 · 대기금 SOXL {hold:.0f}주 보유 중 (≈{hold * price * fx:,.0f}원). {state['need']}"}
    return {"level": "info", "text": f"⚪ 추세 꺼짐 ({state['since']}부터) · 대기금은 예금에서 기다려요. {state['need']}"}


def h_progress(h: dict, price: float, fx: float, soxl_acct_krw: float | None = None, inf_name: str = "SOXL",
               res_name: str | None = None, res_price: float | None = None) -> pd.DataFrame:
    """4,000만 목표 진행률 (무한매수 1,000 · QQQ 1,000 · 대기금 2,000). 대기금 종목이 다르면 res_name·res_price."""
    w = {**H_DEFAULT, **(h or {})}
    rn = res_name or inf_name
    rp = res_price if res_price is not None else price
    soxl_v = float(soxl_acct_krw if soxl_acct_krw is not None else w["soxl_acct_krw"] or 0)
    res_v = float(w["reserve_cash_krw"] or 0) + float(w["hold_shares"] or 0) * (rp if pd.notna(rp) else 0.0) * fx
    rows = [(f"{inf_name} 무한매수 계좌", soxl_v, w["soxl_target_krw"]), ("QQQ", float(w["qqq_krw"] or 0), w["qqq_target_krw"]),
            (f"대기금 (현금 + 추세 보유 {rn})", res_v, w["reserve_target_krw"])]
    df = pd.DataFrame([{"칸": n, "지금(원)": round(v), "목표(원)": t, "진행률(%)": min(999.0, v / t * 100) if t else np.nan}
                       for n, v, t in rows])
    tot, tgt = df["지금(원)"].sum(), df["목표(원)"].sum()
    return pd.concat([df, pd.DataFrame([{"칸": "합계", "지금(원)": tot, "목표(원)": tgt, "진행률(%)": tot / tgt * 100}])],
                     ignore_index=True)


def regime_returns(price: pd.Series, on: pd.Series, horizon: int = 20) -> dict:
    """추세 켜짐/꺼짐일 때 그다음 horizon 거래일 수익률 (켜짐이면 오르고 꺼짐이면 내렸어야 '맞음')."""
    p = price.dropna()
    o = on.reindex(p.index).fillna(False).astype(bool)
    fwd = p.shift(-horizon) / p - 1
    d = pd.DataFrame({"on": o, "fwd": fwd}).dropna()
    if d.empty:
        return {}
    a, b = d[d["on"]], d[~d["on"]]
    return {"days_on": int(len(a)), "days_off": int(len(b)), "avg_on": float(a["fwd"].mean()) if len(a) else None,
            "avg_off": float(b["fwd"].mean()) if len(b) else None, "up_on": float((a["fwd"] > 0).mean()) if len(a) else None,
            "up_off": float((b["fwd"] > 0).mean()) if len(b) else None,
            "hit": float(((d["on"] & (d["fwd"] > 0)) | (~d["on"] & (d["fwd"] <= 0))).mean()),
            "worst_on": float(a["fwd"].min()) if len(a) else None, "worst_off": float(b["fwd"].min()) if len(b) else None}


def grade_trend_log(log: pd.DataFrame, close: pd.Series, start_krw: float = 20_000_000, fee: float = 0.0025,
                    horizon: int = 20, kind: str = "trend") -> dict:
    """앞으로 검증: 판정 장부의 'trend' 줄(장 마감 전 기록)로 모의 대기금을 굴려 봐요.
    켜짐 기록 + 미보유 → 기록가에 전액 매수 / 꺼짐 기록 + 보유 → 기록가에 전부 매도. 비교: 첫 기록가에 사서 보유 · 현금."""
    t = log[log["kind"] == kind].sort_values("day") if log is not None and not log.empty else pd.DataFrame()
    if t.empty:
        return {}
    close = close.dropna().sort_index()
    cash, sh, trades = 1.0, 0.0, []
    rows = []
    for r in t.itertuples(index=False):
        px = float(r.price)
        on = str(r.verdict) == "on"
        if on and sh == 0:
            sh, cash = cash * (1 - fee) / px, 0.0
            trades.append((str(r.day), "매수", px))
        elif not on and sh > 0:
            cash, sh = sh * px * (1 - fee), 0.0
            trades.append((str(r.day), "매도", px))
        after = close[close.index > pd.Timestamp(r.day)]
        fwd = float(after.iloc[horizon - 1] / px - 1) if len(after) >= horizon else None
        ok = None if fwd is None else ((fwd > 0) if on else (fwd <= 0))
        rows.append({"미국 날짜": str(r.day)[:10], "추세": "🟢 켜짐" if on else "⚪ 꺼짐", "기록가": px,
                     f"{horizon}일 뒤": None if fwd is None else fwd * 100, "맞음": ok})
    last = float(close.iloc[-1])
    eq = cash + sh * last
    first = float(t["price"].iloc[0])
    df = pd.DataFrame(rows)
    graded = df.dropna(subset=["맞음"])
    return {"rows": df, "trades": trades, "paper_krw": eq * start_krw, "hold_krw": last / first * (1 - fee) * start_krw,
            "cash_krw": start_krw, "start": str(t["day"].iloc[0])[:10], "hit": float(graded["맞음"].mean()) if len(graded) else None,
            "graded": int(len(graded)), "holding": sh > 0}


def carry_buy(price_usd: float, fx: float, target: float, journal: pd.DataFrame, account: str, today,
              ticker: str = "SOXL", cap_days: int = 5, hard: float | None = None, always: bool = False,
              budget: float | None = None) -> dict | None:
    """적립 방식: 사이클 시작(마지막 전량 매도 다음 거래일)부터 하루 target 씩 적립 − 이미 산 돈 = 적립금.
    적립금으로 살 수 있는 만큼 사되 하루 최대 hard 원(1주가 hard 보다 비싸면 1주). 적립금은 최대 cap_days일치·남은 예산까지.
    always=False 면 1주 가격 > target 일 때만 적용 (그 밖엔 None → 평소대로)."""
    px_krw = price_usd * fx if price_usd else 0.0
    if not price_usd or (not always and px_krw <= target):
        return None
    j = journal[(journal["Account"].astype(str) == str(account)) & (journal["Ticker"] == ticker)] if journal is not None and not journal.empty else pd.DataFrame()
    sells = j[j["Action"] == "Sell"] if len(j) else j
    start = (pd.Timestamp(sells["Date"].max()) + pd.offsets.BDay(1)) if len(sells) else (pd.Timestamp(j["Date"].min()) if len(j) else pd.Timestamp(today))
    t = pd.Timestamp(today)
    days = max(1, len(pd.bdate_range(start, t)))
    buys = j[(j["Action"] == "Buy") & (pd.to_datetime(j["Date"]) >= start)] if len(j) else j
    spent = float((buys["Qty"].astype(float) * buys["Price"].astype(float)).sum()) * fx if len(buys) else 0.0
    bal = max(0.0, min(days * target - spent, cap_days * target))
    if budget:
        bal = min(bal, max(0.0, budget - spent))
    q = int(bal // px_krw)
    five = False
    if hard:
        lo = t - pd.offsets.BDay(4)
        recent = buys[(pd.to_datetime(buys["Date"]) >= lo) & (pd.to_datetime(buys["Date"]) < t)] if len(buys) else buys
        recent_krw = float((recent["Qty"].astype(float) * recent["Price"].astype(float)).sum()) * fx if len(recent) else 0.0
        daily_q = int(hard // px_krw) if px_krw <= hard else 1
        if q > daily_q:
            if daily_q * px_krw < target:
                # 하루 최대로는 목표에 못 미치는 가격(예: 1주 10.5만 → 하루 1주뿐): 적립금이 있으면 1주 더,
                # 단 최근 5거래일 평균은 최대 이하
                q5 = int(max(0.0, 5 * hard - recent_krw) // px_krw)
                q_new = max(daily_q, min(q, daily_q + 1, q5))
            else:
                q_new = daily_q
            five = q_new > daily_q
            q = q_new
    nxt = 0 if q else int(np.ceil((px_krw - bal) / target)) if target else 0
    return {"qty": q, "balance": bal, "px_krw": px_krw, "next_in": nxt, "krw": round(q * px_krw), "five_day": five,
            "text": (f"적립 {bal:,.0f}원 → 오늘 {q}주 (≈{q * px_krw:,.0f}원)" + (" · 5일 평균 판정" if five else "") if q else
                     f"적립 {bal:,.0f}원 < 1주 {px_krw:,.0f}원 → 오늘은 쉬기 (약 {nxt}일 뒤)")}