"""Project Valhalla — 무한매수 전술 관제소 V4.0

실행:  streamlit run app.py
계산 로직은 valhalla_core.py 에 있습니다 (같은 폴더에 두어야 합니다).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import os
import re
import tempfile
import time
import warnings
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots

import importlib

import valhalla_core as core

# Streamlit Cloud는 코드가 바뀌어도 이미 불러온 모듈을 메모리에 남겨 둘 수 있습니다.
# 새 함수가 없으면(= 예전 버전) 계산 모듈을 다시 불러옵니다.
REQUIRED_CORE_VERSION = "2026.12.06-1"
if getattr(core, "CORE_VERSION", None) != REQUIRED_CORE_VERSION:
    core = importlib.reload(core)

try:
    from supabase import create_client
except ImportError:  # Supabase 미사용 환경에서도 실행 가능
    create_client = None
try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None

logging.basicConfig(level=logging.INFO)
LOGGER = logging.getLogger("valhalla")
warnings.filterwarnings("ignore", category=FutureWarning, module="yfinance")  # yfinance 내부 경고만 숨김

# ==========================================================================
# 설정
# ==========================================================================
APP_VERSION = "V4.0"
KST = ZoneInfo("Asia/Seoul")
BASE_DIR = Path(os.environ.get("VALHALLA_DATA_DIR") or Path(__file__).resolve().parent)  # 로컬 CSV 저장 위치
LOCAL_FILES = {"trade_journal": BASE_DIR / "trade_journal.csv", "ai_ledger": BASE_DIR / "ai_ledger.csv"}
MODELS_FILE = BASE_DIR / "ai_models.json"
MODELS_TABLE = "valhalla_ai_models"
SB_PAGE = 1000
FALLBACK_FX = 1400.0

UP, DOWN, NEUTRAL = "#F04452", "#3182F6", "#8B95A1"      # 한국식: 상승 빨강 / 하락 파랑
ACCENT, GOLD, MAGENTA = "#3B82F6", "#F5B841", "#C084FC"
SERIES = ["#3B82F6", "#F5B841", "#22C55E", "#C084FC", "#F97316"]

SOXL_HOLDINGS = {"NVDA": 11.5, "AVGO": 8.5, "AMD": 7.5, "QCOM": 6.0, "TSM": 5.0, "AMAT": 4.5,
                 "MU": 4.5, "INTC": 4.0, "TXN": 4.0, "ASML": 4.0}
MACRO_TICKERS = {"SPY": "S&P 500", "QQQ": "나스닥 100", "TLT": "미국 장기채 (금리)", "USO": "원유 (유가)"}

CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css');
html, body, .stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp h1, .stApp h2,
.stApp h3, .stApp h4, .stApp table, .stApp [data-testid="stMarkdownContainer"],
.stApp [data-testid="stMetricValue"], .stApp [data-testid="stMetricLabel"] {
  font-family: 'Pretendard Variable', Pretendard, -apple-system, 'Segoe UI', sans-serif !important;
}
.stApp [data-testid="stIconMaterial"] { font-family: 'Material Symbols Rounded' !important; }
.block-container { padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1560px; }
h1, h2, h3 { letter-spacing: -0.02em; }
.vh-header { display:flex; justify-content:space-between; align-items:flex-end; gap:1rem; flex-wrap:wrap;
  padding-bottom: .9rem; margin-bottom: 1.1rem; border-bottom: 1px solid rgba(148,163,184,.16); }
.vh-eyebrow { font-size:.72rem; font-weight:700; letter-spacing:.14em; color:#60A5FA; text-transform:uppercase; }
.vh-title { font-size:1.65rem; font-weight:700; margin:.15rem 0 .1rem; }
.vh-sub { color:#94A3B8; font-size:.9rem; }
.vh-badges { display:flex; gap:.4rem; flex-wrap:wrap; }
.vh-badge { display:inline-flex; align-items:center; gap:.35rem; padding:.22rem .65rem; border-radius:999px;
  font-size:.75rem; font-weight:600; border:1px solid rgba(148,163,184,.25); color:#CBD5E1; background:rgba(148,163,184,.08); }
.vh-dot { width:7px; height:7px; border-radius:50%; display:inline-block; }
.vh-section { display:flex; align-items:center; gap:.5rem; margin:1.6rem 0 .6rem; font-size:1.02rem; font-weight:700; }
.vh-section::before { content:""; width:4px; height:1.05rem; border-radius:2px; background:#3B82F6; }
.vh-caption { color:#94A3B8; font-size:.82rem; margin:-.35rem 0 .7rem; }
[data-testid="stMetric"] { background:rgba(148,163,184,.05); border-radius:10px; padding:.7rem .9rem; }
[data-testid="stMetricValue"] { font-size:1.35rem; font-weight:700; font-variant-numeric: tabular-nums; }
[data-testid="stMetricLabel"] p { color:#94A3B8; font-size:.8rem; font-weight:600; }
.vh-kv { display:flex; justify-content:space-between; padding:.32rem 0; border-bottom:1px dashed rgba(148,163,184,.15);
  font-size:.88rem; }
.vh-kv span:first-child { color:#94A3B8; }
.vh-kv span:last-child { font-weight:600; font-variant-numeric: tabular-nums; }
.vh-pill { display:inline-block; padding:.12rem .55rem; border-radius:6px; font-size:.75rem; font-weight:700; }
.vh-pill.ok { background:rgba(34,197,94,.14); color:#4ADE80; }
.vh-pill.warn { background:rgba(245,184,65,.14); color:#F5B841; }
.vh-pill.stop { background:rgba(240,68,82,.14); color:#F87171; }
.vh-pill.info { background:rgba(59,130,246,.14); color:#60A5FA; }
.kw-pos { background:rgba(240,68,82,.16); color:#F87171; padding:0 3px; border-radius:3px; font-weight:700; }
.kw-neg { background:rgba(49,130,246,.18); color:#60A5FA; padding:0 3px; border-radius:3px; font-weight:700; }
.vh-brand { font-weight:800; font-size:1.15rem; letter-spacing:-.02em; }
.vh-brand small { display:block; font-weight:500; font-size:.75rem; color:#94A3B8; letter-spacing:0; }
.vh-foot { color:#64748B; font-size:.75rem; margin-top:2rem; }
</style>
"""


# ==========================================================================
# 공용 헬퍼
# ==========================================================================
def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def today_kst() -> dt.date:
    return now_kst().date()


def fmt_usd(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.{digits}f}"


def md_usd(x, digits: int = 2) -> str:
    """마크다운 안에서 $가 수식(LaTeX)으로 해석되지 않도록 이스케이프."""
    return fmt_usd(x, digits).replace("$", "\\$")


def fmt_krw(x) -> str:
    return "—" if x is None else f"₩{x:,.0f}"


def fmt_qty(x: float) -> str:
    return f"{x:,.0f}주" if abs(x - round(x)) < 1e-6 else f"{x:,.4f}주"


def pct_text(x) -> str:
    return "—" if x is None or not np.isfinite(float(x)) else f"{float(x):+.1f}%"


def kr_delta(value) -> str:
    if value is None or not np.isfinite(value) or abs(value) < 1e-12:
        return "off"
    return "red" if value > 0 else "blue"


def fx_rate() -> float:
    return float(st.session_state.get("fx_rate", FALLBACK_FX))


def flash(message: str, icon: str = ":material/check_circle:") -> None:
    st.session_state.setdefault("_flash", []).append((message, icon))


def show_flash() -> None:
    for message, icon in st.session_state.pop("_flash", []):
        st.toast(message, icon=icon)


def page_header(eyebrow: str, title: str, subtitle: str, badges: list[tuple[str, str]] | None = None) -> None:
    badge_html = "".join(f'<span class="vh-badge"><span class="vh-dot" style="background:{c}"></span>{t}</span>'
                         for t, c in (badges or []))
    st.markdown(f"""<div class="vh-header"><div><div class="vh-eyebrow">{eyebrow}</div>
        <div class="vh-title">{title}</div><div class="vh-sub">{subtitle}</div></div>
        <div class="vh-badges">{badge_html}</div></div>""", unsafe_allow_html=True)


def section(title: str, caption: str | None = None) -> None:
    st.markdown(f'<div class="vh-section">{title}</div>', unsafe_allow_html=True)
    if caption:
        st.markdown(f'<div class="vh-caption">{caption}</div>', unsafe_allow_html=True)


def kv_rows(pairs: list[tuple[str, str]]) -> None:
    def _clean(v: str) -> str:   # HTML 블록 안에서는 $를 엔티티로 (수식 해석·역슬래시 노출 방지)
        return str(v).replace("\\$", "&#36;").replace("$", "&#36;")
    st.markdown("".join(f'<div class="vh-kv"><span>{k}</span><span>{_clean(v)}</span></div>' for k, v in pairs),
                unsafe_allow_html=True)


def pill(text: str, kind: str = "info") -> str:
    return f'<span class="vh-pill {kind}">{text}</span>'


def base_layout(fig: go.Figure, height: int = 420, legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_dark", height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Pretendard Variable, Pretendard, sans-serif", size=12, color="#CBD5E1"),
        margin=dict(l=8, r=8, t=36, b=8), hovermode="x unified", showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0, bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor="#131A26", bordercolor="#232C3B"),
    )
    fig.update_xaxes(gridcolor="rgba(148,163,184,.08)", zeroline=False, showspikes=True, spikethickness=1,
                     spikecolor="rgba(148,163,184,.4)", spikedash="dot")
    fig.update_yaxes(gridcolor="rgba(148,163,184,.08)", zeroline=False)
    return fig


def show_chart(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(fig, theme=None, key=key, config={"displaylogo": False, "modeBarButtonsToRemove":
                                                         ["lasso2d", "select2d", "autoScale2d"]})


# ==========================================================================
# 저장소 (Supabase 우선, 없으면 로컬 CSV)
# ==========================================================================
@st.cache_resource(show_spinner=False)
def get_supabase():
    if create_client is None:
        return None
    try:
        url, key = st.secrets.get("SUPABASE_URL"), st.secrets.get("SUPABASE_KEY")
    except Exception:  # secrets.toml 자체가 없는 경우
        return None
    if not url or not key:
        return None
    try:
        return create_client(url, key)
    except Exception:
        LOGGER.exception("Supabase 연결 실패 → 로컬 저장소 사용")
        return None


def backend() -> str:
    return "supabase" if get_supabase() is not None else "local"


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def init_local_storage() -> None:
    if backend() != "local":
        return
    for table, path in LOCAL_FILES.items():
        if not path.exists():
            _atomic_write(path, core.empty_table(table).to_csv(index=False))
    if not MODELS_FILE.exists():  # 최초 1회만 기본 요원 생성 (삭제 후에는 빈 목록 유지)
        defaults = {
            "Agent_Alpha (기본)": {"genes": [15.0, 2.0, -3.0, 1.0, 8.0, 2.0, 1.5, 40.0], "rank": 1},
            "Agent_Beta (기본)": {"genes": [5.0, 0.5, -1.0, 0.5, 2.0, 1.0, 0.5, 30.0], "rank": 2},
            "Agent_Gamma (기본)": {"genes": [10.0, 1.0, -2.0, 1.5, 5.0, 3.0, 2.0, 20.0], "rank": 3},
        }
        _atomic_write(MODELS_FILE, json.dumps(defaults, ensure_ascii=False, indent=2))


def _records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", force_ascii=False)) if not df.empty else []


def _sb_fetch_all(table: str, order_col: str | None = "id") -> list[dict]:
    """Supabase는 한 번에 최대 1,000행만 돌려주므로 끝까지 페이지를 넘겨 읽습니다."""
    sb, rows, start = get_supabase(), [], 0
    while True:
        query = sb.table(table).select("*")
        if order_col:
            query = query.order(order_col)
        batch = query.range(start, start + SB_PAGE - 1).execute().data or []
        rows.extend(batch)
        if len(batch) < SB_PAGE:
            return rows
        start += SB_PAGE


def _sb_insert(table: str, records: list[dict]) -> None:
    for i in range(0, len(records), 500):
        get_supabase().table(table).insert(records[i:i + 500]).execute()


def _sb_replace(table: str, records: list[dict], key_col: str = "id", sentinel=-1,
                order_col: str | None = "id") -> None:
    """전체 교체. 삽입이 실패하면 백업본을 되돌려 넣어 '빈 테이블' 사고를 막습니다."""
    backup = _sb_fetch_all(table, order_col)
    get_supabase().table(table).delete().neq(key_col, sentinel).execute()
    try:
        _sb_insert(table, records)
    except Exception:
        LOGGER.exception("%s 저장 실패 → 백업 복원 시도", table)
        try:
            _sb_insert(table, [{k: v for k, v in r.items() if k != "id"} for r in backup])
        except Exception:
            LOGGER.exception("%s 백업 복원 실패", table)
        raise


@st.cache_data(ttl=30, show_spinner=False)
def _load_table(table: str, backend_name: str) -> pd.DataFrame:
    if backend_name == "supabase":
        frame = pd.DataFrame(_sb_fetch_all(table))
    else:
        path = LOCAL_FILES[table]
        if not path.exists():
            return core.empty_table(table)
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)  # 계좌번호 앞자리 0 보존
    return core.coerce_table(table, frame)


def load_table(table: str, strict: bool = False) -> tuple[pd.DataFrame, bool]:
    try:
        return _load_table(table, backend()).copy(), True
    except Exception as exc:
        LOGGER.exception("%s 읽기 실패", table)
        if strict:
            raise
        st.error(f"데이터를 불러오지 못했습니다 ({table}): {exc}", icon=":material/error:")
        return core.empty_table(table), False


def save_table(table: str, frame: pd.DataFrame) -> int:
    clean = core.validate_table(table, frame) if not frame.dropna(how="all").empty else core.empty_table(table)
    if backend() == "supabase":
        _sb_replace(table, _records(clean))
    else:
        _atomic_write(LOCAL_FILES[table], clean.to_csv(index=False))
    _load_table.clear()
    return len(clean)


def append_rows(table: str, frame: pd.DataFrame) -> int:
    clean = core.validate_table(table, frame)
    if backend() == "supabase":
        _sb_insert(table, _records(clean))
    else:
        existing, _ = load_table(table, strict=True)
        _atomic_write(LOCAL_FILES[table], pd.concat([existing, clean], ignore_index=True).to_csv(index=False))
    _load_table.clear()
    return len(clean)


@st.cache_data(ttl=30, show_spinner=False)
def _load_models_raw(backend_name: str) -> dict:
    if backend_name == "supabase":
        return {row["agent_name"]: row["genes"] for row in _sb_fetch_all(MODELS_TABLE, order_col=None)}
    if not MODELS_FILE.exists():
        return {}
    return json.loads(MODELS_FILE.read_text(encoding="utf-8") or "{}")


def load_models() -> list[dict]:
    try:
        raw = _load_models_raw(backend())
    except Exception as exc:
        LOGGER.exception("AI 모델 로드 실패")
        st.error(f"AI 요원 정보를 불러오지 못했습니다: {exc}", icon=":material/error:")
        return []
    models = []
    for order, (name, value) in enumerate(raw.items()):
        try:
            for _ in range(2):  # text 컬럼(문자열) / jsonb 컬럼(이미 파싱됨) 모두 지원
                if isinstance(value, str):
                    value = json.loads(value)
            meta = value if isinstance(value, dict) else {"genes": value}
            match = re.search(r"Rank_(\d+)", name)
            models.append({**meta, "name": name, "genes": core.pad_genes(meta.get("genes", [])),
                           "rank": int(meta.get("rank") or (match.group(1) if match else order + 1))})
        except (TypeError, ValueError, json.JSONDecodeError):
            LOGGER.warning("손상된 요원 데이터 건너뜀: %s", name)
    return sorted(models, key=lambda m: (m["rank"], m["name"]))


def save_models(models: list[dict]) -> None:
    payload = {m["name"]: {k: v for k, v in m.items() if k != "name"} for m in models}
    if backend() == "supabase":
        records = [{"agent_name": n, "genes": json.dumps(meta, ensure_ascii=False)} for n, meta in payload.items()]
        _sb_replace(MODELS_TABLE, records, key_col="agent_name", sentinel="__none__", order_col=None)
    else:
        _atomic_write(MODELS_FILE, json.dumps(payload, ensure_ascii=False, indent=2))
    _load_models_raw.clear()


# ==========================================================================
# 시세 데이터 (yfinance)
# ==========================================================================
def _clean_ohlcv(raw: pd.DataFrame | None) -> pd.DataFrame | None:
    return core.clean_ohlcv(raw)


def _expected_session() -> pd.Timestamp:
    return core.expected_session(dt.datetime.now(ET))


def _download(ticker: str, period: str, adjusted: bool) -> pd.DataFrame | None:
    try:
        raw = yf.download(ticker, period=period, interval="1d", auto_adjust=adjusted,
                          progress=False, threads=False)
    except Exception:
        LOGGER.exception("시세 다운로드 실패: %s", ticker)
        return None
    df = _clean_ohlcv(raw)
    # 야후는 장 마감 뒤 몇 시간 동안 그날 일봉 종가를 비워 보내기도 함 → 30분봉으로 빠진 날을 채움
    if df is not None and df.index[-1] < _expected_session():
        try:
            intr = _clean_ohlcv(yf.download(ticker, period="5d", interval="30m", prepost=False,
                                            auto_adjust=False, progress=False, threads=False))
            df = core.fill_missing_days(df, core.intraday_to_daily(intr))
        except Exception:
            LOGGER.exception("분봉 보정 실패: %s", ticker)
    return df


@st.cache_data(ttl=60, show_spinner=False)
def load_recent(ticker: str) -> pd.DataFrame | None:
    return _download(ticker, "2y", False)


@st.cache_data(ttl=3600, show_spinner=False)
def load_long(ticker: str, period: str = "5y", adjusted: bool = False) -> pd.DataFrame | None:
    return _download(ticker, period, adjusted)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _fred_cached(series_id: str) -> pd.Series:
    """성공한 결과만 캐시 (실패는 예외로 넘겨서 캐시에 안 남김)."""
    last = None
    for _ in range(3):
        try:
            df = pd.read_csv(core.FRED_CSV.format(sid=series_id), na_values=".")
            df.iloc[:, 0] = pd.to_datetime(df.iloc[:, 0])
            s = pd.to_numeric(df.set_index(df.columns[0]).iloc[:, 0], errors="coerce").dropna()
            if len(s):
                return s
        except Exception as exc:
            last = exc
        time.sleep(1.5)
    raise RuntimeError(f"FRED {series_id} 실패: {last}")


def load_fred(series_id: str) -> pd.Series | None:
    """미국 연준(FRED) 공개 CSV. 실패하면 None (다음 화면에서 다시 시도)."""
    try:
        return _fred_cached(series_id)
    except Exception:
        LOGGER.exception("FRED %s 불러오기 실패", series_id)
        return None


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def load_check_inputs(v: str = "3") -> dict:
    """반등 체크리스트 입력: 10년물·VIX(야후), 신용 스프레드·하이일드·근원 PCE(FRED)."""
    def close(t):
        d = load_long(t, "max", False)
        return d["Close"].dropna() if d is not None and not d.empty else pd.Series(dtype=float)
    return {"tnx": close("^TNX"), "vix": close("^VIX"),
            "credit": load_fred(core.FRED_SERIES["baa"]), "hy": load_fred(core.FRED_SERIES["hy"]),
            "core_pce": load_fred(core.FRED_SERIES["core_pce"]), "us2y": load_fred(core.FRED_SERIES["us2y"])}


def render_two_year() -> None:
    """미국 2년물 금리 고점 꺾임 (참고 지표)."""
    section("미국 2년물 국채 금리 · 고점 꺾임", "연준 정책을 가장 먼저 반영하는 금리예요. 1995년에는 마지막 금리 인상보다 40일 먼저 꺾였어요.")
    s = (load_check_inputs().get("us2y") if load_check_inputs().get("us2y") is not None else load_fred(core.FRED_SERIES["us2y"]))
    t = core.two_year_peak(s) if s is not None else None
    if t is None:
        st.caption("2년물 금리(FRED DGS2)를 불러오지 못했어요.")
        return
    m = st.columns([1, 1, 1, 1.4])
    m[0].metric("현재", f"{t['current']:.2f}%", f"{t['ch20']:+.2f}%p (20거래일)", delta_color=kr_delta(-t["ch20"]), border=True)
    m[1].metric("6개월 고점", f"{t['peak']:.2f}%", f"{t['peak_date']:%Y-%m-%d} · {t['days_since_peak']}거래일 전",
                delta_color="off", delta_arrow="off", border=True)
    m[2].metric("고점보다", f"-{t['drop']:.2f}%p", "20일 평균 내려가는 중" if t["ma_down"] else "20일 평균 아직 안 내려감",
                delta_color="off", delta_arrow="off", border=True)
    with m[3].container(border=True):
        st.markdown(f"**2년물 고점 판단**<br>{pill(t['state'], t['kind'])}", unsafe_allow_html=True)
        st.caption("꺾임 확인: 고점이 20거래일 넘게 지났고, 0.25%p 이상 내려왔고, 20일 평균이 내려가는 중")
    fig = go.Figure(go.Scatter(x=t["series"].index, y=t["series"], line=dict(color=ACCENT, width=2), name="2Y"))
    fig.add_hline(y=t["peak"], line=dict(color=GOLD, dash="dot", width=1), annotation_text="6개월 고점", annotation_font_color=GOLD)
    base_layout(fig, 200, legend=False)
    fig.update_yaxes(ticksuffix="%")
    show_chart(fig, key="us2y")
    st.caption("참고 지표예요. H안 신호나 반등 점수에는 넣지 않았어요. 함께 볼 것: 기업 이익 전망이 꺾이지 않는지(꺾이면서 금리가 내리면 침체 신호). 자료: FRED DGS2(하루 늦게 갱신).")


def render_rebound_checklist() -> None:
    section("반등 체크리스트", "반도체 반등이 '진짜'인지 볼 때 함께 확인할 거시 지표입니다. 기준선은 고정해 두고 매일 자동으로 갱신돼요. "
                        "이 체크리스트는 선수 경기장의 반등 판별전에 '거시 체크리스트' 선수로도 참가해 실력을 검증받습니다.")
    data = load_check_inputs()
    if data["tnx"].empty or data["vix"].empty:
        st.caption("지표 데이터를 불러오지 못했습니다.")
        return
    credit = data["credit"] if data["credit"] is not None else pd.Series(dtype=float)
    if isinstance(credit, pd.DataFrame):
        credit = credit.iloc[:, 0]
    rows = core.checklist_snapshot(data["tnx"], data["vix"], credit, data["hy"], data["core_pce"])
    label = {"ok": "🟢 좋음", "warn": "🟡 주의", "stop": "🔴 부담"}
    st.dataframe(pd.DataFrame([{**r, "상태": label[r["상태"]]} for r in rows])[["지표", "상태", "현재", "기준", "변화", "설명"]],
                 hide_index=True, width="stretch")
    if not credit.empty:
        ck = core.check_conditions(data["tnx"], data["vix"], credit).dropna(subset=["prob"])
        if not ck.empty:
            last = ck.iloc[-1]
            st.caption(f"거시 체크리스트 선수의 지금 판단: 4개 조건 중 {int(last['met'])}개 충족 → 추세 전환 확률 "
                       f"{last['prob'] * 100:.0f}% (조건: 10년물 4.5% 아래 · 10년물 한 달 전보다 낮음 · VIX 30 아래 · "
                       "신용 스프레드 3개월 전보다 좁음). 하이일드 스프레드와 PCE는 참고 표시만 하고 선수 계산에는 넣지 않아요.")
    ev = core.upcoming_events(pd.Timestamp(now_kst().replace(tzinfo=None)))
    if not ev.empty:
        st.markdown("**다가오는 일정 (한국 시간)**")
        st.dataframe(pd.DataFrame({"날짜": ev["when"].dt.strftime("%m/%d(%a) %H:%M").str.replace("Mon", "월").str.replace(
            "Tue", "화").str.replace("Wed", "수").str.replace("Thu", "목").str.replace("Fri", "금").str.replace(
            "Sat", "토").str.replace("Sun", "일"),
            "일정": ev["일정"], "확정": ev["확정"].map({True: "확정", False: "미확정"}), "메모": ev["메모"]}),
            hide_index=True, width="stretch")
        st.caption("미확정 일정은 요청·예정 단계라 바뀔 수 있어요. 바뀌면 Claude에게 알려주시면 고쳐 둘게요.")


@st.cache_data(ttl=300, show_spinner=False)
def fetch_usdkrw() -> float | None:
    df = _download("USDKRW=X", "5d", False)   # 주말에도 직전 영업일 값 확보
    return float(df["Close"].iloc[-1]) if df is not None else None


@st.cache_data(ttl=900, show_spinner=False)
def load_snapshot(tickers: tuple[str, ...]) -> dict[str, tuple[float, float]]:
    out = {}
    try:
        raw = yf.download(list(tickers), period="5d", auto_adjust=False, progress=False, group_by="column")
    except Exception:
        LOGGER.exception("스냅샷 다운로드 실패")
        return out
    if raw is None or raw.empty:
        return out
    closes = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw[["Close"]].set_axis([tickers[0]], axis=1)
    for t in tickers:
        if t in closes:
            s = closes[t].dropna()
            if len(s) >= 2:
                out[t] = (float(s.iloc[-1]), float((s.iloc[-1] / s.iloc[-2] - 1) * 100))
    return out


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_headlines(ticker: str, limit: int = 3) -> list[dict]:
    try:
        news = yf.Ticker(ticker).news or []
    except Exception:
        LOGGER.exception("뉴스 조회 실패: %s", ticker)
        return []
    out = []
    for item in news:
        if not isinstance(item, dict):
            continue
        content = item.get("content") if isinstance(item.get("content"), dict) else {}
        title = item.get("title") or content.get("title")
        link = (item.get("link") or (content.get("canonicalUrl") or {}).get("url")
                or (content.get("clickThroughUrl") or {}).get("url") or "")
        publisher = item.get("publisher") or (content.get("provider") or {}).get("displayName") or ""
        if title:
            out.append({"title": title, "link": link, "publisher": publisher})
        if len(out) >= limit:
            break
    return out


@st.cache_data(ttl=86_400, show_spinner=False)
def translate_ko(text: str) -> str | None:
    if GoogleTranslator is None:
        return None
    try:
        return GoogleTranslator(source="en", target="ko").translate(text)
    except Exception:
        LOGGER.warning("번역 실패")
        return None


@st.cache_data(ttl=1800, show_spinner=False)
def load_treasury() -> dict | None:
    df = _download("^TNX", "6mo", False)
    if df is None or len(df) < 6:
        return None
    c = df["Close"]
    current, peak = float(c.iloc[-1]), float(c.max())
    return {"series": c, "current": current, "peak": peak, "peak_date": c.idxmax(),
            "drop_pct": (peak - current) / peak * 100, "trend5": current - float(c.iloc[-6])}


@st.cache_data(ttl=1800, show_spinner=False)
def cached_walk_forward(ticker: str, horizon: int, fee_bps: int) -> dict | None:
    df = load_long(ticker, "5y", True)
    return None if df is None else core.walk_forward(df["Close"], horizon, 60, fee_bps)


@st.cache_data(ttl=600, show_spinner=False)
def run_league(ticker: str, start: str, capital: float, fee_bps: float,
               genes: tuple[tuple[float, ...], ...], names: tuple[str, ...]) -> dict | None:
    df = load_long(ticker, core.league_period(start), False)
    if df is None:
        return None
    return core.league_run(df, start, capital, fee_bps, list(genes), list(names), ticker)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_rolling(ticker: str, period: str, window: int, fee_bps: float,
                   genes: tuple[tuple[float, ...], ...], names: tuple[str, ...]):
    df = load_long(ticker, period, False)
    if df is None:
        return None, None
    return core.rolling_validation(df, list(genes), list(names), window, 10_000.0, fee_bps)


@st.cache_data(ttl=60, show_spinner=False)
def load_job_runs(backend_name: str) -> pd.DataFrame:
    if backend_name != "supabase":
        return pd.DataFrame()
    try:
        rows = get_supabase().table("valhalla_job_runs").select("*").order("id", desc=True).limit(10).execute().data
        return pd.DataFrame(rows or [])
    except Exception:
        LOGGER.warning("자동 실행 기록 조회 실패 (테이블 없음?)")
        return pd.DataFrame()


def render_rolling(table: pd.DataFrame, summary: pd.DataFrame, key: str) -> None:
    """기간별 안정성 검증 결과 표시."""
    if table is None or table.empty:
        st.info("검증할 기간이 부족합니다.")
        return
    pct = st.column_config.NumberColumn(format="%+.1f")
    st.dataframe(summary, hide_index=True, column_config={
        "수익 구간(%)": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
        "보유 대비 우세(%)": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
        "평균 수익(%)": pct, "최악 구간(%)": pct, "평균 MDD(%)": st.column_config.NumberColumn(format="%.1f")})
    names = [c for c in table.columns if c not in ("구간", "보유(%)")]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=table["구간"], y=table["보유(%)"], name="Buy & Hold", marker_color=NEUTRAL, opacity=0.6))
    for i, n in enumerate(names):
        fig.add_trace(go.Bar(x=table["구간"], y=table[n], name=n, marker_color=SERIES[i % len(SERIES)]))
    base_layout(fig, 300)
    fig.update_layout(barmode="group")
    st.caption("구간별 수익률(%) — 각 구간을 새 자본으로 따로 매매")
    show_chart(fig, key=key)
    with st.expander("구간별 상세", icon=":material/table:"):
        st.dataframe(table, hide_index=True)


# ==========================================================================
# 차트
# ==========================================================================
def plot_dates(frame: pd.DataFrame, correct: bool) -> pd.Series:
    """한국 새벽(09시 이전) 체결은 미국 현지 전일 거래이므로 -1일 보정."""
    dates = pd.to_datetime(frame["Date"])
    if not correct:
        return dates
    dawn = pd.to_datetime(frame["Time"], format="%H:%M:%S", errors="coerce").dt.hour < 9
    return dates - pd.to_timedelta(dawn.fillna(False).astype(int), unit="D")


def price_chart(df: pd.DataFrame, ticker: str, trades: pd.DataFrame, pos: core.Position,
                target_price: float | None, resistance: float | None, support: float | None,
                window: str, correct_time: bool) -> go.Figure:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.78, 0.22], vertical_spacing=0.025)
    fig.add_trace(go.Candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
                                 name=ticker, increasing=dict(line=dict(color=UP), fillcolor=UP),
                                 decreasing=dict(line=dict(color=DOWN), fillcolor=DOWN)), row=1, col=1)
    for n, color in ((20, GOLD), (60, MAGENTA)):
        fig.add_trace(go.Scatter(x=df.index, y=df["Close"].rolling(n).mean(), name=f"MA{n}",
                                 line=dict(color=color, width=1.2), opacity=0.85), row=1, col=1)
    vol_colors = np.where(df["Close"] >= df["Open"], UP, DOWN)
    fig.add_trace(go.Bar(x=df.index, y=df["Volume"], marker_color=vol_colors, opacity=0.55, name="거래량",
                         showlegend=False), row=2, col=1)
    lines = []
    if pos.qty > 0:
        lines.append((pos.avg, f"평단 {fmt_usd(pos.avg, 4)}", GOLD, "dot"))
        if target_price:
            lines.append((target_price, f"목표 {fmt_usd(target_price)}", MAGENTA, "solid"))
    if resistance:
        lines.append((resistance, f"매물 저항 {fmt_usd(resistance)}", "#F97316", "dash"))
    if support:
        lines.append((support, f"매물 지지 {fmt_usd(support)}", "#22C55E", "dash"))
    for y, label, color, dash in lines:
        fig.add_hline(y=y, line=dict(color=color, width=1.2, dash=dash), row=1, col=1,
                      annotation=dict(text=label, font=dict(color=color, size=11), bgcolor="rgba(11,15,23,.7)"),
                      annotation_position="right")
    for action, symbol, color, label in (("Buy", "triangle-up", "#22C55E", "매수"),
                                         ("Sell", "triangle-down", "#F87171", "매도")):
        part = trades[trades["Action"] == action]
        if part.empty:
            continue
        fig.add_trace(go.Scatter(
            x=plot_dates(part, correct_time), y=part["Price"], mode="markers", name=f"나의 {label}",
            marker=dict(symbol=symbol, size=11, color=color, line=dict(width=1, color="#0B0F17")),
            customdata=np.c_[part["Qty"], part["Account"], part["Time"]],
            hovertemplate=f"{label} %{{customdata[0]}}주 @ $%{{y:.2f}}<br>계좌 %{{customdata[1]}} · %{{customdata[2]}} KST<extra></extra>",
        ), row=1, col=1)
    months = {"3M": 3, "6M": 6, "1Y": 12, "2Y": 24}[window]
    end = df.index[-1] + pd.Timedelta(days=4)
    begin = max(df.index[0], df.index[-1] - pd.DateOffset(months=months))
    visible = df.loc[begin:]
    ys = [visible["Low"].min(), visible["High"].max()] + [y for y, *_ in lines]
    pad = (max(ys) - min(ys)) * 0.06
    base_layout(fig, height=600)
    fig.update_layout(xaxis_rangeslider_visible=False, margin=dict(l=8, r=110, t=36, b=8))
    fig.update_xaxes(range=[begin, end], rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_yaxes(range=[min(ys) - pad, max(ys) + pad], row=1, col=1, title_text="USD", side="left")
    fig.update_yaxes(range=[0, visible["Volume"].max() * 1.15], row=2, col=1, showticklabels=False)
    return fig


# ==========================================================================
# 사이드바
# ==========================================================================
def render_sidebar() -> None:
    sb = st.sidebar
    sb.markdown(f'<div class="vh-brand">VALHALLA<small>무한매수 전술 관제소 · {APP_VERSION}</small></div>',
                unsafe_allow_html=True)
    sb.write("")
    is_cloud = backend() == "supabase"
    sb.markdown(f'<span class="vh-badge"><span class="vh-dot" style="background:{"#22C55E" if is_cloud else GOLD}">'
                f'</span>{"클라우드 DB 연결" if is_cloud else "로컬 CSV 저장소"}</span>', unsafe_allow_html=True)

    fetched = fetch_usdkrw()
    with sb.expander("환율", icon=":material/currency_exchange:", expanded=fetched is None):
        manual = st.toggle("수동 입력", value=fetched is None, key="fx_manual",
                           help="실시간 환율 조회가 실패했거나 다른 환율을 쓰고 싶을 때 사용합니다.")
        if manual or fetched is None:
            rate = st.number_input("USD/KRW", min_value=500.0, max_value=3000.0,
                                   value=float(fetched or FALLBACK_FX), step=1.0, key="fx_manual_value")
        else:
            rate = float(fetched)
        if fetched is None:
            st.caption("실시간 환율을 불러오지 못해 수동 값을 사용합니다.")
    st.session_state["fx_rate"] = rate
    sb.metric("USD/KRW", f"{rate:,.2f}", help="Yahoo Finance USDKRW=X, 5분 캐시")

    with sb.expander("키움 CSV 동기화", icon=":material/upload_file:"):
        files = st.file_uploader("거래/주문 내역 CSV", type=["csv"], accept_multiple_files=True,
                                 key="kiwoom_files")
        account = st.text_input("계좌명 (선택)", key="kiwoom_account", placeholder="비우면 파일명에서 추출",
                                help="파일명에 계좌번호가 없으면 직접 입력하세요. 날짜 숫자는 자동 제외됩니다.")
        if st.button("파싱 후 일지에 병합", type="primary", disabled=not files, icon=":material/sync:",
                     width="stretch"):
            sync_kiwoom(files, account)
    sb.markdown(f'<div class="vh-foot">{now_kst():%Y-%m-%d %H:%M} KST · 투자 판단의 책임은 본인에게 있습니다.</div>',
                unsafe_allow_html=True)


def sync_kiwoom(files, account: str) -> None:
    parsed, notes = [], []
    for f in files:
        df, stats = core.parse_kiwoom_csv(f.getvalue(), f.name, account)
        if stats["format"] is None:
            notes.append(f"{f.name}: 키움 형식을 인식하지 못했습니다")
        else:
            notes.append(f"{f.name}: {stats['parsed']}건 인식 · {stats['skipped']}건 제외 ({stats['format']})")
        if not df.empty:
            parsed.append(df)
    for note in notes:
        st.caption(note)
    if backend() == "supabase" and any(not d.empty for d in parsed):
        try:
            last_trade = max(str(d["Date"].max())[:10] for d in parsed if not d.empty)
            save_settings(core.JOURNAL_SYNC_KEY, {"at": now_kst().strftime("%Y-%m-%d %H:%M"), "last_trade": last_trade})
        except Exception as exc:
            LOGGER.warning("동기화 시각 저장 실패: %s", exc)
    if backend() == "supabase":
        try:
            n = save_cashflow_files(files, account, quiet=True)
            if n:
                st.caption(f"입출금 {n:,}줄도 원금 장부에 넣었어요 (세금 · 사이클 → 연도별 성적).")
        except Exception as exc:
            LOGGER.warning("입출금 저장 실패: %s", exc)
    if not parsed:
        st.warning("병합할 체결 내역이 없습니다.")
        return
    try:
        existing, _ = load_table("trade_journal", strict=True)   # 읽기 실패 시 덮어쓰기 금지
        merged = core.merge_journal(existing, pd.concat(parsed, ignore_index=True))
        save_table("trade_journal", merged)
    except Exception as exc:
        LOGGER.exception("동기화 실패")
        st.error(f"동기화 실패 — 기존 데이터는 변경되지 않았습니다: {exc}")
        return
    flash(f"동기화 완료: {len(existing):,}건 → {len(merged):,}건 ({len(merged) - len(existing):+,}건)")
    st.rerun()


# ==========================================================================
# 페이지 1: 전술 관제
# ==========================================================================
def agent_plan(model: dict, last_feats, ref_close: float, pos: core.Position, budget_usd: float) -> dict:
    p = core.agent_params(model["genes"], last_feats)
    split = int(p["split"])
    base = pos.avg if pos.qty > 0 else ref_close
    unit = budget_usd / split
    remaining = max(0.0, budget_usd - pos.cost)
    if pos.buy_count >= split:
        amount, status = 0.0, ("분할 횟수 소진 · 매수 중지", "stop")
    elif remaining < 1:
        amount, status = 0.0, ("잔여 예산 소진 · 매수 중지", "stop")
    else:
        amount = min(unit * p["buy_mult"], remaining)
        status = ("정상 투입", "ok") if amount >= 1 else ("과열 구간 · 금일 매수 없음", "info")
    target = base * (1 + p["target_r"] / 100)
    if pos.qty > 0 and ref_close >= target:
        status = ("현재가 ≥ 목표가 · 매도 조건 충족", "warn")
    return {**p, "split": split, "target": base * (1 + p["target_r"] / 100), "unit": unit,
            "amount": amount, "remaining": remaining, "status": status,
            "limit": ref_close * (1 - p["discount"] / 100)}


def page_dashboard() -> None:
    header_slot = st.container()          # 헤더는 위에 표시하되, 티커 입력 뒤에 채웁니다.
    journal, journal_ok = load_table("trade_journal")
    st.session_state.setdefault("dash_ticker", "SOXL")
    top = st.columns([1.1, 2.2, 1.3, 1.4], vertical_alignment="bottom")
    ticker = top[0].text_input("티커", key="dash_ticker").upper().strip() or "SOXL"
    t_trades = journal[journal["Ticker"] == ticker]
    accounts = sorted(t_trades["Account"].unique().tolist())
    selected = top[1].multiselect("추적 계좌", accounts, default=accounts, key=f"acc_{ticker}",
                                  placeholder="매매 기록이 없습니다")
    valid_dates = t_trades.loc[t_trades["Date"] != "", "Date"]
    first_date = dt.date.fromisoformat(valid_dates.min()) if not valid_dates.empty else today_kst()
    since = top[2].date_input("집계 시작일", value=first_date, key=f"since_{ticker}",
                              help="이 날짜 이후 체결로 평단을 계산합니다. 전량 매도하면 사이클은 자동으로 새로 시작됩니다.")
    _plan = load_settings(core.SETTINGS_KEY_PLAN, backend())
    _saved = int((_plan.get("agent_budget") or {}).get(ticker, 10_000_000))

    def _save_budget():
        if backend() == "supabase":
            cur = load_settings(core.SETTINGS_KEY_PLAN, backend())
            save_settings(core.SETTINGS_KEY_PLAN, {**cur, "agent_budget": {**(cur.get("agent_budget") or {}),
                                                                           ticker: int(st.session_state[f"budget_krw_{ticker}"])}})

    budget_krw = top[3].number_input("총 작전 예산 (₩)", min_value=100_000, value=_saved, step=100_000, format="%d",
                                     key=f"budget_krw_{ticker}", on_change=_save_budget,
                                     help="고른 계좌들에 이번 사이클에 쓸 돈 전체(이미 산 금액 + 남은 현금). 바꾸면 저장돼요. "
                                          "그 안에서 언제·얼마를 살지는 AI 요원이 정해요.")
    budget_usd = budget_krw / fx_rate()

    data = load_recent(ticker)
    with header_slot:
        page_header("COMMAND CENTER", f"{ticker} 전술 관제",
                    "보유 포지션 · 차트 · AI 요원 매매 계획",
                    [(f"데이터 {data.index[-1]:%Y-%m-%d}" if data is not None else "시세 없음",
                      "#22C55E" if data is not None else UP), (f"₩{fx_rate():,.1f}/$", ACCENT)])
    if data is None:
        st.error(f"'{ticker}' 시세를 불러오지 못했습니다. 티커를 확인하거나 잠시 후 다시 시도하세요.",
                 icon=":material/cloud_off:")
        return

    trades = t_trades[t_trades["Account"].isin(selected) & (t_trades["Date"] >= since.isoformat())]
    pos = core.compute_position(trades)
    price = float(data["Close"].iloc[-1])
    change = (price / float(data["Close"].iloc[-2]) - 1) * 100 if len(data) > 1 else 0.0
    unreal = pos.unrealized(price)
    unreal_pct = (price / pos.avg - 1) * 100 if pos.qty > 0 else None
    models = load_models()
    split_ref = agent_plan(models[0], core.compute_features(data["Close"], data["Volume"])[-1], price, pos,
                           budget_usd)["split"] if models else None

    k = st.columns(6)
    k[0].metric("현재가", fmt_usd(price), f"{change:+.2f}%", delta_color=kr_delta(change), border=True)
    k[1].metric("보유 수량", fmt_qty(pos.qty) if pos.qty else "—", border=True)
    k[2].metric("평균 단가", fmt_usd(pos.avg) if pos.qty else "—", border=True,
                help=f"정확한 평단 {fmt_usd(pos.avg, 4)}" if pos.qty else None)
    k[3].metric("평가 손익", fmt_usd(unreal) if pos.qty else "—",
                f"{unreal_pct:+.2f}%" if unreal_pct is not None else None,
                delta_color=kr_delta(unreal_pct), border=True)
    k[4].metric("진행 회차", f"{pos.buy_count}회" + (f" / {split_ref}" if split_ref else ""),
                help="현재 사이클에서 매수한 날짜 수 (같은 날 분할 체결은 1회)", border=True)
    k[5].metric("실현 손익", fmt_usd(pos.realized), f"{fmt_krw(pos.realized * fx_rate())}",
                delta_color=kr_delta(pos.realized), delta_arrow="off", border=True)
    if pos.unmatched_sell_qty > 0:
        st.warning(f"보유량보다 많은 매도 {pos.unmatched_sell_qty:,.4g}주가 있습니다. "
                   "집계 시작일 이전 매수가 빠졌거나 계좌 선택이 누락됐을 수 있습니다.", icon=":material/warning:")
    if not journal_ok:
        st.info("매매 일지를 읽지 못해 포지션 없이 표시합니다.")

    profile = core.volume_profile(data["Close"].tail(126), data["Volume"].tail(126))
    resistance, support = core.key_levels(profile, price)

    left, right = st.columns([7, 3], gap="medium")
    with right:
        with st.container(border=True):
            st.markdown("**목표가 설정**")
            target_pct = st.slider("목표 수익률 (%)", 1.0, 50.0, 13.0, 0.5, key="target_pct")
            target_price = pos.avg * (1 + target_pct / 100) if pos.qty > 0 else None
            if pos.qty > 0:
                profit = (target_price - pos.avg) * pos.qty
                kv_rows([("목표가", md_usd(target_price)), ("현재가 대비", f"{(target_price / price - 1) * 100:+.2f}%"),
                         ("예상 수익", f"{md_usd(profit)} · {fmt_krw(profit * fx_rate())}")])
                st.write("")
                st.markdown("**수익금 역산**")
                cur = st.segmented_control("통화", ["USD", "KRW"], default="KRW", key="rev_cur",
                                           label_visibility="collapsed") or "KRW"
                if cur == "KRW":
                    want = st.number_input("원하는 수익금 (₩)", min_value=1_000, value=1_000_000, step=100_000)
                    want_usd = want / fx_rate()
                else:
                    want_usd = st.number_input("원하는 수익금 ($)", min_value=1.0, value=500.0, step=50.0)
                need_price = pos.avg + want_usd / pos.qty
                kv_rows([("필요 매도가", md_usd(need_price)),
                         ("평단 대비", f"{(need_price / pos.avg - 1) * 100:+.2f}%"),
                         ("현재가 대비", f"{(need_price / price - 1) * 100:+.2f}%")])
            else:
                st.caption("진행 중인 매수 사이클이 없습니다. 매매 일지에 체결을 추가하면 목표가가 계산됩니다.")
        with st.container(border=True):
            st.markdown("**매물대 (최근 6개월)**")
            kv_rows([("최대 저항", md_usd(resistance) if resistance else "현재가 위 매물 없음"),
                     ("최대 지지", md_usd(support) if support else "현재가 아래 매물 없음"),
                     ("저항까지", f"{(resistance / price - 1) * 100:+.2f}%" if resistance else "—")])
    with left:
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        window = c1.segmented_control("기간", ["3M", "6M", "1Y", "2Y"], default="6M", key="chart_window",
                                      label_visibility="collapsed") or "6M"
        correct_time = c2.toggle("미국 현지일 보정", value=True, key="time_fix",
                                 help="한국 시각 09시 이전(새벽) 체결은 미국 현지 전일 거래로 표시합니다.")
        show_chart(price_chart(data, ticker, trades, pos, target_price, resistance, support, window, correct_time),
                   key="main_chart")

    # ---- AI 요원 매매 계획 ----
    section("AI 요원 매매 계획", "직전 종가 기준 지표로 계산합니다. 도달 확률은 최근 5년 실제 차트에서 "
                              "같은 상승폭을 20거래일 안에 고가로 터치한 비율(경험적 확률)입니다.")
    if not models:
        st.info("배치된 AI 요원이 없습니다. 훈련소에서 요원을 훈련·배치하세요.", icon=":material/smart_toy:")
    else:
        feats = core.compute_features(data["Close"], data["Volume"])
        last = feats[-1]
        long = load_long(ticker, "5y", False)
        hist = long if long is not None else data
        cols = st.columns(min(len(models), 3))
        prin = {**core.DEFAULT_PRINCIPLES, **load_settings(core.SETTINGS_KEY_PLAN, backend())}
        cap_usd = float(prin["buy_max_krw"]) / fx_rate()
        far = pos.qty > 0 and pos.avg > price * 2
        if far:
            st.warning(f"지금 매도 목표는 평단 ${pos.avg:,.2f} 기준이라 현재가 ${price:,.2f}에서 +{(pos.avg / price - 1) * 100:.0f}% 넘게 "
                       "떨어져 있어요. 사이클을 새로 시작(12월 손실 실현 뒤 다시 사기)하기 전까지는 참고용이에요.",
                       icon=":material/info:")
        for i, model in enumerate(models[:3]):
            plan = agent_plan(model, last, price, pos, budget_usd)
            over_rule = plan["amount"] > cap_usd
            prob, n_obs = core.touch_probability(hist["High"], hist["Close"],
                                                 (plan["target"] / price - 1) * 100, 20)
            with cols[i].container(border=True):
                rank_badge = pill("RANK " + str(model["rank"]), "info")
                st.markdown(f"{rank_badge} &nbsp;**{html.escape(model['name'])}**", unsafe_allow_html=True)
                m1, m2 = st.columns(2)
                m1.metric(f"매도 목표 (+{plan['target_r']:.1f}%)", fmt_usd(plan["target"]))
                m2.metric("20일 도달률", f"{prob:.0f}%" if np.isfinite(prob) else "—",
                          help=f"과거 {n_obs:,}개 시점 기준")
                kv_rows([("매수 지정가", f"{md_usd(plan['limit'])} (−{plan['discount']:.1f}%)"),
                         ("금일 투입", f"{md_usd(plan['amount'])} (≈{plan['amount'] * fx_rate():,.0f}원) · 1회분 ×{plan['buy_mult']:.2f}"),
                         ("분할 / 진행", f"{plan['split']}분할 / {pos.buy_count}회"),
                         ("잔여 예산", md_usd(plan["remaining"]))])
                st.markdown(pill(plan["status"][0], plan["status"][1]), unsafe_allow_html=True)
                if over_rule:
                    st.caption(f"요원 판단(1회분 ×{plan['buy_mult']:.2f})으로 오늘은 하루 원칙 {int(prin['buy_max_krw']):,}원보다 많이 사요. "
                               "총예산 안에서 요원이 배분한 금액이에요.")
                with st.popover("유전자 보기", icon=":material/genetics:", width="stretch"):
                    st.dataframe(pd.DataFrame({"항목": core.GENE_NAMES, "값": model["genes"]}),
                                 hide_index=True, column_config={"값": st.column_config.NumberColumn(format="%.3f")})
                    if model.get("trained_at"):
                        st.caption(f"{model.get('ticker', '')} · {model['trained_at']} 훈련")
        render_what_if(hist, price, pos, models[0], last, budget_usd, resistance)
    render_breakeven(ticker, pos.avg if pos.qty else None)
    st.markdown('<div class="vh-foot">모든 수치는 과거 데이터 기반 참고 지표이며 미래 수익을 보장하지 않습니다.</div>',
                unsafe_allow_html=True)


def render_what_if(hist: pd.DataFrame, price: float, pos: core.Position, model: dict, last_feats,
                   budget_usd: float, resistance: float | None) -> None:
    section("커스텀 타점 시뮬레이터", "원하는 매도가가 과거 차트에서 얼마나 자주 도달했는지 역산합니다.")
    plan = agent_plan(model, last_feats, price, pos, budget_usd)
    with st.container(border=True):
        c1, c2 = st.columns([2, 1])
        default = round(max(price * 1.01, plan["target"]), 2)
        custom = c1.number_input("매도 목표가 (USD)", min_value=round(price * 0.5, 2), value=default, step=0.01,
                                 key=f"whatif_{round(default, 2)}")
        horizon = c2.selectbox("기간", [5, 10, 20, 60], index=2, format_func=lambda d: f"{d}거래일", key="whatif_h")
        rise = (custom / price - 1) * 100
        prob, n_obs = core.touch_probability(hist["High"], hist["Close"], rise, horizon)
        agent_prob, _ = core.touch_probability(hist["High"], hist["Close"], (plan["target"] / price - 1) * 100,
                                               horizon)
        m = st.columns(4)
        m[0].metric("평단 대비 수익률", f"{(custom / pos.avg - 1) * 100:+.2f}%" if pos.qty else "—")
        m[1].metric("필요 상승률", f"{rise:+.2f}%")
        m[2].metric(f"{horizon}일 내 도달 확률", f"{prob:.1f}%" if np.isfinite(prob) else "—",
                    f"{prob - agent_prob:+.1f}%p vs 1위 요원" if np.isfinite(prob) and np.isfinite(agent_prob) else None,
                    delta_color=kr_delta(prob - agent_prob) if np.isfinite(prob) and np.isfinite(agent_prob) else "off", help=f"과거 {n_obs:,}개 시점 중 도달 비율")
        m[3].metric("예상 수익", fmt_usd((custom - pos.avg) * pos.qty) if pos.qty else "—")
        if resistance is None:
            st.info("현재가 위쪽에 큰 매물대가 없습니다 (최근 6개월 신고가 영역).", icon=":material/trending_up:")
        elif custom > resistance * 1.03:
            st.error(f"최대 매물대 {md_usd(resistance)}를 돌파해야 하는 공격적인 타점입니다.", icon=":material/report:")
        elif custom >= resistance * 0.97:
            st.warning(f"최대 매물대 {md_usd(resistance)} 부근입니다. 매물 소화 과정에서 되밀릴 수 있습니다.",
                       icon=":material/warning:")
        else:
            st.success(f"최대 매물대 {md_usd(resistance)} 도달 전에 빠져나오는 보수적인 타점입니다.",
                       icon=":material/verified:")


BREAKEVEN_INDEX = {"SOXL": "^SOX", "USD": "^SOX", "SOXS": "^SOX"}


def _secret_float(name: str) -> float | None:
    try:
        v = st.secrets.get(name)
        return float(v) if v not in (None, "") else None
    except Exception:
        return None


def render_breakeven(ticker: str, journal_avg: float | None) -> None:
    """본전 거리: 평단 회복에 필요한 기초 지수 수준 (즉시 가정 + 시간이 걸릴 때)."""
    cat = core.category_of(ticker)
    lev = {"3배 ETF": 3, "2배 ETF": 2}.get(cat)
    if lev is None:
        return
    idx_sym = BREAKEVEN_INDEX.get(ticker, core.partner_of(ticker))
    section("본전 거리", f"{ticker} 평단을 회복하려면 기초 지수({idx_sym})가 어디까지 올라야 하는지 계산합니다. "
                       "'지금 즉시'는 지수가 출렁임 없이 바로 오를 때(가장 낙관적)이고, 시간이 걸릴수록 레버리지의 "
                       "변동성 손실과 비용 때문에 지수가 더 올라야 합니다. 매수·매도 신호가 아니라 장기 보유 부담을 보는 지표예요.")
    default_avg = _secret_float(f"TOTAL_AVG_{ticker}") or journal_avg or 0.0
    c = st.columns([1, 1.6, 1], vertical_alignment="bottom")
    avg = c[0].number_input("기준 평단 (USD)", min_value=0.0, value=float(round(default_avg, 2)), step=0.01,
                            key=f"be_avg_{ticker}",
                            help="여러 계좌를 합친 통합 평단을 넣으세요. Streamlit Secrets에 "
                                 f"TOTAL_AVG_{ticker}를 넣어두면 기본값으로 쓰입니다.")
    extra_default = st.secrets.get(f"TARGETS_{ticker}", "") if hasattr(st, "secrets") else ""
    extra = c[1].text_input("추가 목표가 (쉼표로 구분)", value=str(extra_default or ""), key=f"be_tg_{ticker}",
                            placeholder="예: 107, 163.41, 178.19 (1차, 2차, 3차 순서)")
    if avg <= 0:
        st.caption("기준 평단을 넣으면 계산합니다.")
        return
    idx_df, px_df = load_long(idx_sym, "5y", False), load_long(ticker, "5y", False)
    if idx_df is None or px_df is None or idx_df.empty or px_df.empty:
        st.caption("지수 또는 가격 데이터를 불러오지 못했습니다.")
        return
    ic, pc = idx_df["Close"].dropna(), px_df["Close"].dropna()
    vol = core.realized_vol(ic)
    vol = vol if np.isfinite(vol) else 0.35
    c[2].metric("지수 1년 변동성", f"{vol * 100:.0f}%", help="최근 252거래일 실제 변동성. 시간 가정 계산에 씁니다.")
    extras = []
    for part in str(extra).replace("$", "").split(","):
        try:
            v = float(part.strip())
            if v > 0:
                extras.append(v)
        except ValueError:
            continue
    targets = {} if any(abs(v - avg) < 0.005 for v in extras) else {"기준 평단": avg}
    for n, v in enumerate(extras, 1):
        targets[f"{n}차 목표" + (" (평단)" if abs(v - avg) < 0.005 else "")] = v
    i_now, p_now = float(ic.iloc[-1]), float(pc.iloc[-1])
    table = core.breakeven_table(i_now, p_now, targets, lev, vol)
    hist = core.needed_gain_history(ic, pc, avg, lev)
    m = st.columns(4)
    m[0].metric(f"지금 {idx_sym}", f"{i_now:,.0f}", help=f"{ticker} ${p_now:,.2f} 기준")
    m[1].metric("즉시 기준 필요 상승", f"{hist.iloc[-1]:+.0f}%")
    for j, (d, lab) in enumerate([(5, "5거래일 전보다"), (20, "20거래일 전보다")]):
        if len(hist) > d:
            chg = hist.iloc[-1] - hist.iloc[-1 - d]
            m[2 + j].metric(f"필요 상승 · {lab}", f"{chg:+.1f}%p", "본전에서 멀어짐" if chg > 0 else "본전에 가까워짐",
                            delta_color="inverse" if chg > 0 else "normal")
    show = table.drop(columns=[c for c in table.columns if c.endswith("(%)")])
    for col in [c for c in show.columns if c not in ("목표", "목표가")]:
        show[col] = [f"{v:,.0f} ({p:+.0f}%)" for v, p in zip(table[col], table[f"{col} 상승률(%)"])]
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"목표가": st.column_config.NumberColumn(format="$%.2f")})
    st.caption(f"시간 가정: 매년 변동성 손실({lev * (lev - 1) // 2}×변동성²)과 비용(약 {core.LEV_COST * 100:.1f}%)만큼 "
               "더 깎인다고 보고 계산한 대략치입니다. 실제는 지수가 얼마나 출렁이며 오르느냐에 따라 달라져요.")
    tail = hist.tail(250)
    fig = go.Figure(go.Scatter(x=tail.index, y=tail.values, name="필요 상승률", line=dict(color=GOLD, width=2)))
    base_layout(fig, 260)
    fig.update_yaxes(title_text="본전까지 필요한 지수 상승률(%) · 즉시 기준")
    show_chart(fig, key=f"be_chart_{ticker}")


# ==========================================================================
# 공용: 설정 저장소 (valhalla_portfolio_settings, key별 JSON)
# ==========================================================================
@st.cache_data(ttl=60, show_spinner=False)
def load_settings(key: str, backend_name: str) -> dict:
    if backend_name != "supabase":
        return {}
    try:
        rows = core.sb_fetch_all(get_supabase(), core.PORTFOLIO_SETTINGS, {"key": key})
        return rows[0]["value"] if rows else {}
    except Exception as exc:
        LOGGER.warning("설정 조회 실패(%s): %s", key, exc)
        return {}


def save_settings(key: str, value: dict) -> None:
    get_supabase().table(core.PORTFOLIO_SETTINGS).upsert({"key": key, "value": value}, on_conflict="key").execute()
    load_settings.clear()
    load_portfolio.clear()


@st.cache_data(ttl=300, show_spinner=False)
def load_insight(backend_name: str) -> dict:
    if backend_name != "supabase":
        return {}
    try:
        rows = core._rows(get_supabase().table(core.INSIGHT_TABLE).select("*").order("day", desc=True).limit(1).execute())
        return {**rows[0]["payload"], "_day": rows[0]["day"]} if rows else {}
    except Exception as exc:
        LOGGER.warning("인사이트 조회 실패: %s", exc)
        return {}


@st.cache_data(ttl=300, show_spinner=False)
def load_last_run(backend_name: str) -> dict:
    if backend_name != "supabase":
        return {}
    try:
        rows = core._rows(get_supabase().table("valhalla_job_runs").select("*").eq("source", "signals")
                          .order("id", desc=True).limit(1).execute())
        return rows[0] if rows else {}
    except Exception:
        return {}


def harvest_now(plan: dict, journal: pd.DataFrame, cyc_: pd.DataFrame, price: float, fx: float):
    """12월 손절 계좌별 매도안 (기준환율·수수료 포함 이동평균 원가, 같은 손실이면 정한 순서). (결과, 기준환율)."""
    s = core.scenario_settings(plan)
    base = cyc_.rename(columns={"계좌": "Account", "보유 수량": "Qty", "평단($)": "AvgUSD"})[["Account", "Qty", "AvgUSD"]].copy()
    base["Account"] = base["Account"].astype(str)
    try:
        tb = tax_basis(journal)
        if tb is not None:
            lots = tb[1][tb[1]["Ticker"] == "SOXL"]
            tc = lots.assign(w=lots["CostKRW"] * lots["Qty"]).groupby("Account", as_index=False)[["w", "Qty"]].sum()
            tc["CostKRW"] = tc["w"] / tc["Qty"]
        else:
            tc = core.tax_cost_by_account(journal, load_fx_history())
        base = base.merge(tc[["Account", "CostKRW"]], on="Account", how="left")
    except Exception as exc:
        LOGGER.warning("세금 기준 원가 실패: %s", exc)
        base["CostKRW"] = np.nan
    std = load_fx_std(backend())
    fx_tax = float(std.iloc[-1]) if len(std) else fx
    hv = core.harvest_by_account(float(s.get("loss_krw") or 0), base, price * (1 - core.TAX_FEE_RATE), fx_tax,
                                 prefer_partial=plan.get("harvest_order", core.HARVEST_ORDER_DEFAULT))
    return hv, fx_tax


def recovery_shares(plan: dict, journal: pd.DataFrame, price: float, fx: float) -> float:
    """회복 역할 계좌의 SOXL 주식 수 (12월 손절 전이면 손절 뒤 예상)."""
    roles, active = core.account_roles(plan)
    pos = core.positions_by_account(journal) if journal is not None and not journal.empty else pd.DataFrame()
    if pos.empty:
        return 0.0
    p = pos[(pos["Ticker"] == "SOXL") & (pos["Qty"] > 1e-9)]
    qty = {str(a): float(q) for a, q in zip(p["Account"], p["Qty"])}
    sold = {}
    if not active and pd.notna(price):
        cyc_ = kiwoom_cycles(plan, journal)
        if not cyc_.empty:
            hv, _ = harvest_now(plan, journal, cyc_, price, fx)
            if not hv["rows"].empty:
                sold = {str(r["계좌"]): int(r["팔 주식"]) for _, r in hv["rows"].iterrows()}
    return float(sum(max(0.0, q - (0 if active else sold.get(a, 0))) for a, q in qty.items() if roles.get(a, "회복") == "회복"))


def set_size(plan: dict) -> float:
    return float(plan.get("set_size_krw") or 40_000_000)


def render_roles(plan: dict, journal: pd.DataFrame, price: float, fx: float) -> None:
    """2027 계좌 구조: 역할 · 회복 계좌 단계 정리 · 새 계좌 여력."""
    roles, active = core.account_roles(plan)
    st.markdown("#### 2027 계좌 구조 · 새 사이클 · 회복 · 빈 계좌")
    pos = core.positions_by_account(journal) if journal is not None and not journal.empty else pd.DataFrame()
    qty = {}
    if not pos.empty:
        p = pos[(pos["Ticker"] == "SOXL") & (pos["Qty"] > 1e-9)]
        qty = {str(a): float(q) for a, q in zip(p["Account"], p["Qty"])}
    sold = {}
    if not active:
        cyc_ = kiwoom_cycles(plan, journal)
        if not cyc_.empty and pd.notna(price):
            hv, _ = harvest_now(plan, journal, cyc_, price, fx)
            if not hv["rows"].empty:
                sold = {str(r["계좌"]): int(r["팔 주식"]) for _, r in hv["rows"].iterrows()}
    rows = []
    for acc in sorted(set(roles) | set(qty)):
        now_q = qty.get(acc, 0.0)
        after = now_q if active else max(0.0, now_q - sold.get(acc, 0))
        rows.append({"계좌": acc, "2027 역할": roles.get(acc, "회복"), "지금 보유": now_q,
                     "12월 손절 뒤 보유": after, "12월 매도(예정)": sold.get(acc, 0) if not active else 0})
    tbl = pd.DataFrame(rows)
    edited = st.data_editor(tbl, hide_index=True, width="stretch", key="roles_editor", disabled=["계좌", "지금 보유", "12월 손절 뒤 보유", "12월 매도(예정)"],
                            column_config={"2027 역할": st.column_config.SelectboxColumn(options=core.ROLES[1:], required=True),
                                           "지금 보유": st.column_config.NumberColumn(format="%.0f"),
                                           "12월 손절 뒤 보유": st.column_config.NumberColumn(format="%.0f")})
    c = st.columns([1, 1, 2])
    if c[0].button("역할 저장", key="roles_save") and backend() == "supabase":
        cur = plan.get(core.ROLE_KEY) or {}
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.ROLE_KEY: {**cur, "planned": dict(zip(edited["계좌"], edited["2027 역할"]))}})
        flash("2027 계좌 역할을 저장했어요.")
        st.rerun()
    c[1].markdown("**🟢 적용 중**" if active else "**⏳ 12월 손절 뒤 적용**")
    c[2].caption("시나리오에서 '다시 샀음'을 체크하면 이 구조가 켜져요. 회복 계좌는 사지 않고 단계 가격에서만 정리해요.")
    rec_q = float(edited.loc[edited["2027 역할"] == "회복", "12월 손절 뒤 보유"].sum())
    if rec_q > 0 and pd.notna(price):
        done = (plan.get(core.ROLE_KEY) or {}).get("recovery_done") or []
        saved = float(plan.get(core.SET2_SAVED_KEY) or 0)
        tr_all, w_all = core.recovery_tranches_of(plan)
        rp = core.recovery_plan(rec_q, price, fx, tr_all, weights=w_all, done=done,
                                set_krw=set_size(plan), saved_krw=saved)
        st.markdown(f"**회복 계좌 {rec_q:.0f}주 · 단계 정리 (1/3씩)** — 지금 가치 ≈{rec_q * price * fx:,.0f}원")
        st.dataframe(rp, hide_index=True, width="stretch",
                     column_config={"가격": st.column_config.NumberColumn(format="$%.0f"),
                                    "들어오는 돈(원)": st.column_config.NumberColumn(format="localized"),
                                    "누적(원)": st.column_config.NumberColumn(format="localized"),
                                    "두 번째 세트까지(원)": st.column_config.NumberColumn(format="localized")})
        sc_ = st.columns([1, 2])
        new_saved = sc_[0].number_input("두 번째 세트용으로 따로 모은 돈(원)", min_value=0, step=1_000_000, value=int(saved),
                                        key="set2_saved", help="강의비·적금 등 두 번째 세트에 쓸 돈. 회복 정리 누적에 더해서 계산해요.")
        if int(new_saved) != int(saved) and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.SET2_SAVED_KEY: int(new_saved)})
            st.rerun()
        sc_[1].caption(f"'두 번째 세트까지' = 세트 {set_size(plan) / 1e4:,.0f}만 − (그 단계까지 회복 정리 누적 + 따로 모은 돈). "
                       "회복 계좌는 12월 손절 뒤 '회복' 역할로 남는 계좌만 세요.")
        p1, p2 = core.recovery_price_for_value(rec_q, core.ACCOUNT_UNIT_KRW, fx), core.recovery_price_for_value(rec_q, 2 * core.ACCOUNT_UNIT_KRW, fx)
        st.caption(f"새 사이클 계좌 1개(1,000만)로 시작. 회복 계좌 전체 가치가 1,000만이 되는 가격 ≈ \\${p1:.0f}, 2,000만 ≈ \\${p2:.0f}. "
                   "정리한 돈이 1,000만 원 모일 때마다 빈 계좌를 새 사이클로 바꿔요. $56(매물대 띠 위) 아래에서는 팔지 않아요. "
                   "들어오는 돈은 지금 환율 기준이에요.")
        render_tranche3_review(plan, price)
        if active:
            for i, t in enumerate(tr_all):
                if i not in done and price >= t and st.button(f"{i + 1}단계 정리했어요", key=f"rec_done_{i}") and backend() == "supabase":
                    cur = plan.get(core.ROLE_KEY) or {}
                    save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.ROLE_KEY: {**cur, "recovery_done": sorted(set(done) | {i})}})
                    st.rerun()
    st.divider()


def render_tranche3_review(plan: dict, price: float) -> None:
    """회복 3단계 가격 다시 정하기 (2단계 정리 뒤 · 그때 매물대 기준)."""
    roles = plan.get(core.ROLE_KEY) or {}
    done = roles.get("recovery_done") or []
    tr, w = core.recovery_tranches_of(plan)
    open_ = 1 in done and 2 not in done and not roles.get("tranche3_reviewed")
    with st.expander("🔔 3단계 가격 다시 정하기" + (" · 지금 정할 때예요" if open_ else " · 2단계 정리 뒤에 알림이 떠요"), expanded=open_):
        hb = load_long("SOXL", "1y", False)
        band = core.supply_band(hb["Close"].tail(126), hb["Volume"].tail(126), price) if hb is not None and not hb.empty and pd.notna(price) else {}
        if band:
            st.caption(f"최근 6개월 위쪽에서 가장 두꺼운 매물대: ${band['low']:.2f}~${band['high']:.2f} (가운데 ${band['mid']:.2f}, 거래의 {band['share']:.0f}%). "
                       "가격이 올라오면 띠 아래쪽부터 매도 물량을 만나요.")
        lo = round(band.get("low", tr[2] * 0.96), 2)
        hi = round(band.get("high", tr[2] * 1.05), 2)
        cur3 = f"${tr[2]:.0f}" + (f" + ${tr[3]:.0f} (나눠 팔기)" if len(tr) == 4 else "")
        pick = st.radio("3단계 방법", ["A. 그대로", "B. 벽 아래로", "C. 나눠 팔기"], horizontal=True, key="t3_pick", index=2,
                        captions=[f"${core.RECOVERY_TRANCHES[2]:.0f}에 1/3", f"${lo:.0f}에 1/3", f"${lo:.0f}에 1/6 · ${hi:.0f}에 1/6"])
        st.caption(f"지금 설정: {cur3}")
        if st.button("이렇게 정하기", key="t3_save") and backend() == "supabase":
            base = tr[:2]
            if pick.startswith("A"):
                new_t, new_w = base + [core.RECOVERY_TRANCHES[2]], None
            elif pick.startswith("B"):
                new_t, new_w = base + [lo], None
            else:
                new_t, new_w = base + [lo, hi], [1 / 3, 1 / 3, 1 / 6, 1 / 6]
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, "recovery_tranches": new_t, "recovery_weights": new_w,
                                                   core.ROLE_KEY: {**roles, "tranche3_reviewed": f"{now_kst():%Y-%m-%d}"}})
            flash("3단계 정리 가격을 정했어요.")
            st.rerun()


def render_checklist(plan: dict, journal: pd.DataFrame, year: int) -> None:
    """12월 실행 체크리스트 (자동 상태)."""
    tax_after = None
    try:
        tb = tax_basis(journal, "fifo")
        if tb is not None:
            gain = core.tax_year_summary(tb[0], year)["gain"]
            tax_after = gain + float(plan.get("realized_toss_krw", 0) or 0) - core.TAX["deduction_krw"]
    except Exception as exc:
        LOGGER.warning("체크리스트 세금 계산 실패: %s", exc)
    krows = pd.DataFrame(load_settings("kiwoom_tax_rows", backend()).get("rows") or [])
    steps = core.harvest_checklist(journal, krows, plan, year, tax_after, plan.get(core.HARVEST_WINDOW_KEY))
    done = sum(1 for x in steps if x["됨"])
    with st.expander(f"12월 실행 체크리스트 · {done}/{len(steps)}", expanded=0 < done < len(steps), icon=":material/checklist:"):
        for x in steps:
            st.markdown(f"{'✅' if x['됨'] else '⬜'} **{x['단계']}** — {x['설명']}")
        st.caption("상태는 매매 일지·키움 양도소득 대조·시나리오 설정으로 자동 판정해요. 매도한 날 키움 거래내역 CSV를 사이드바에서 동기화하세요.")


def kiwoom_cycles(plan: dict, journal: pd.DataFrame) -> pd.DataFrame:
    """키움 무한매수 계좌 표: 저장된 표가 있으면 그것, 없으면 매매 일지로 계산한 값."""
    cols = ["계좌", "기법", "보유 수량", "평단($)", "회차", "예산(원)", "1회 매수(원)"]
    saved = plan.get("cycles")
    if saved:
        return pd.DataFrame(saved)[cols]
    rows = []
    if journal is not None and not journal.empty:
        for acc, g in journal[journal["Ticker"] == "SOXL"].groupby("Account"):
            pos = core.compute_position(g)
            if pos.qty > 0:
                sells = g[g["Action"] == "Sell"]["Date"]
                start = str(sells.max()) if len(sells) else str(g["Date"].min())
                pr = core.principle_on(start, plan.get("principle_history"))      # 사이클을 시작한 때의 원칙
                rows.append({"계좌": str(acc), "기법": "⑥" if pr.get("splits") == 60 else "①", "보유 수량": round(pos.qty, 4),
                             "평단($)": round(pos.avg, 2), "회차": pos.buy_count, "예산(원)": 10_000_000,
                             "1회 매수(원)": pr["target"]})
    return pd.DataFrame(rows, columns=cols)


@st.cache_data(ttl=600, show_spinner=False)
def load_insight_history(backend_name: str) -> pd.DataFrame:
    if backend_name != "supabase":
        return pd.DataFrame()
    try:
        rows = core.sb_fetch_all(get_supabase(), core.INSIGHT_TABLE)
    except Exception:
        try:
            rows = core._rows(get_supabase().table(core.INSIGHT_TABLE).select("*").order("day").execute())
        except Exception as exc:
            LOGGER.warning("인사이트 기록 조회 실패: %s", exc)
            return pd.DataFrame()
    return pd.DataFrame([{"day": r["day"], "code": (r.get("payload") or {}).get("scenario", {}).get("code")} for r in rows])


@st.cache_data(ttl=600, show_spinner=False)
def load_shares(backend_name: str, ticker: str = "SOXL") -> pd.DataFrame:
    if backend_name != "supabase":
        return pd.DataFrame()
    try:
        return pd.DataFrame(core.sb_fetch_all(get_supabase(), core.SHARES_TABLE, {"ticker": ticker}))
    except Exception as exc:
        LOGGER.warning("발행 주식 수 조회 실패: %s", exc)
        return pd.DataFrame()


def render_price_checks(plan: dict, soxl: pd.DataFrame, now: pd.Timestamp) -> None:
    """가격 확인 신호등(기한·남은 날짜) + SOXL 발행 주식 수 추적."""
    checks = plan.get(core.PRICE_CHECKS_KEY) or core.DEFAULT_PRICE_CHECKS
    st.markdown("**🚦 가격 확인 신호등 (종가 기준 · 매일 자동)**")
    tbl = core.evaluate_price_checks(soxl["Close"], checks, now)
    st.dataframe(tbl, hide_index=True, width="stretch")
    st.caption("✅ 달성·유지 · ⏳ 기한 안 진행 중 · 📅 시작 전 · ❌ 미달·깨짐. 날짜는 미국 거래일(종가) 기준. "
               "기준은 SOXL 기술적·수급 브리핑(11/27)에서 가져왔어요. 엘리엇 파동 해석은 주관적이라, 가격이 실제로 기준을 지키는지로만 판정해요.")
    with st.expander("신호등 기준 고치기", expanded=False):
        ed = st.data_editor(pd.DataFrame(checks), num_rows="dynamic", hide_index=True, width="stretch", key="pc_edit",
                            column_config={"name": "점검", "kind": st.column_config.SelectboxColumn(
                                "종류", options=["above", "never_below"], help="above = 기간 안에 이 가격 이상 마감, never_below = 이 가격 아래로 마감하면 안 됨"),
                                "price": st.column_config.NumberColumn("가격($)", format="%.2f"),
                                "start": "시작일(YYYY-MM-DD)", "end": "마감일(비우면 기한 없음)", "note": "설명"})
        c = st.columns(2)
        if c[0].button("신호등 저장", type="primary", key="pc_save") and backend() == "supabase":
            rows = [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in ed.to_dict("records") if r.get("price")]
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.PRICE_CHECKS_KEY: rows})
            flash("가격 신호등 기준을 저장했어요.")
            st.rerun()
        if c[1].button("브리핑 기본값으로", key="pc_reset") and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.PRICE_CHECKS_KEY: core.DEFAULT_PRICE_CHECKS})
            st.rerun()

    st.markdown("**📉 SOXL 발행 주식 수 (진짜 바닥 신호 ②)**")
    tr = core.shares_trend(load_shares(backend()))
    if not tr:
        st.caption("아직 기록이 없어요. 매일 아침 자동 점검이 운용사 자료로 기록해요.")
        return
    c = st.columns(4)
    c[0].metric("발행 주식 수", f"{tr['latest'] / 1e6:,.1f}백만 주", f"{tr['day']:%m/%d}", delta_color="off",
                delta_arrow="off", border=True)
    c[1].metric("전일 대비", f"{tr['d1']:+.2f}%" if pd.notna(tr["d1"]) else "—", border=True)
    c[2].metric("5거래일 대비", f"{tr['d5']:+.2f}%" if pd.notna(tr["d5"]) else "—", border=True)
    c[3].metric("기록 중 최고 대비", f"{tr['from_peak']:+.2f}%", f"기록 {tr['n']}일", delta_color="off",
                delta_arrow="off", border=True)
    if tr["n"] > 1:
        st.line_chart(tr["series"] / 1e6, height=160, y_label="백만 주")
    st.caption(("🟢 최근 5거래일 동안 줄고 있어요. 개인 매물이 운용사 환매로 빠져나가는 신호일 수 있어요. "
                if tr["falling"] else "⚪ 아직 줄어드는 흐름이 아니에요. ")
               + "발행 주식 수가 줄면 개인이 레버리지 ETF에서 손을 떼고 있다는 뜻(브리핑의 진짜 바닥 신호). "
                 "다만 반등 때 차익 실현으로도 줄 수 있어 레버리지 ETF 자금 흐름과 같이 봐야 해요.")


def render_scenario(plan: dict, ins: dict, now: pd.Timestamp, fx: float) -> None:
    """내 상황 시나리오 관제: 이벤트 관문 → 시나리오 판정 → 체크리스트 → 오늘 할 일 → 계좌별 총알."""
    s = core.scenario_settings(plan)
    section("내 상황 시나리오", "시장 흐름을 매일 체크해서 A·B·C·D 중 지금 어디인지 판정하고, 큰 발표 전에는 기다렸다가 지나간 뒤 대응을 제안해요. "
            "미래를 맞히는 도구가 아니라 미리 정한 대응을 지키게 하는 도구예요.")
    soxl = load_long("SOXL", "2y", False)
    if soxl is None or soxl.empty:
        st.info("SOXL 시세를 불러오지 못했어요. 잠시 뒤 새로고침하세요.")
        return
    sox = (load_snapshot(("^SOX",)).get("^SOX") or (np.nan,))[0]
    reb = (ins.get("rebound") or {}).get("latest") or {}
    sox_line = float(reb["prior_low"]) if reb.get("prior_low") else np.nan
    v1_on = None
    pos, _ = load_arena(backend())
    if not pos.empty:
        v1 = pos[(pos["ticker"] == "SOXL") & (pos["player"] == "rule_v1")].sort_values("week")
        if not v1.empty:
            v1_on = float(v1["position"].iloc[-1]) >= 0.5
    snap = core.scenario_snapshot(soxl, sox, sox_line, s, v1_on, reb.get("outcome"), now)
    g = snap["gate"]
    code = snap["code"]

    gate_kind = {"wait": st.warning, "settle": st.warning, "after": st.success, "clear": st.info}[g["state"]]
    head = {"wait": "⏸ 발표 대기", "settle": "⏳ 발표 소화 중", "after": "▶ 발표 지남 · 대응 가능", "clear": "▶ 대응 가능"}[g["state"]]
    ev_txt = f" — {g['event']} ({g['when']:%m/%d %H:%M}{'' if g['confirmed'] else ', 미확정'})" if g["event"] else ""
    nxt = g.get("next")
    nxt_txt = f" · 다음 큰 발표: {nxt[0]:%m/%d %H:%M} {nxt[1]}" if nxt and g["state"] in ("after", "clear") else ""
    gate_kind(f"**{head}**{ev_txt}. {core.GATE_TEXT[g['state']]}{nxt_txt}", icon=":material/event:")

    c = st.columns(4)
    c[0].metric("지금 시나리오", core.SCENARIO_NAMES[code], border=True)
    c[1].metric("SOXL", f"${snap['price']:.2f}", f"최근 저점 ${snap['low']:.2f}", delta_color="off", delta_arrow="off", border=True)
    c[2].metric("매물대 띠 (저항)", f"${snap['res_low']:.2f}~{snap['resistance']:.2f}" if pd.notna(snap["resistance"]) else "—",
                f"아래쪽까지 +{(snap['res_low'] / snap['price'] - 1) * 100:.0f}%" if pd.notna(snap["res_low"]) else None,
                delta_color="off", delta_arrow="off", border=True)
    c[3].metric("탈출 목표", f"${float(s['exit_target']):.0f}", f"+{snap['exit_gap']:.0f}% 필요", delta_color="off",
                delta_arrow="off", border=True)
    st.markdown(f"**판정 이유:** {snap['why']}")
    sb_ = snap["sup_band"]
    st.caption(f"매물대 띠 = 최근 1년 가격대별 거래량이 가장 두꺼운 구간 (중심 ${snap['res_peak']:.2f}). 띠 아래쪽부터 물량이 나오고, "
               f"주간 종가가 띠 위쪽을 넘어야 C로 판정해요."
               + (f" 아래 지지 띠는 ${sb_[0]:.2f}~{sb_[1]:.2f}." if pd.notna(sb_[0]) else "")
               if pd.notna(snap["res_peak"]) else "매물대를 계산하지 못했어요.")

    left, right = st.columns([1.1, 1])
    with left:
        st.markdown("**오늘 할 일**")
        for a in core.scenario_actions(code, g["state"], s, snap["price"], snap["resistance"],
                                       float(plan["buy_target_krw"]), float(plan["buy_max_krw"]), fx):
            st.markdown(f"- {a}")
    with right:
        st.markdown("**체크리스트 (자동)**")
        ck = pd.DataFrame(snap["checks"])
        ck["충족"] = ck["충족"].map({True: "✅", False: "❌", None: "—"})
        st.dataframe(ck, hide_index=True, width="stretch")

    try:
        render_h_plan(plan, load_table("trade_journal")[0], snap["price"], fx)
    except Exception as exc:
        LOGGER.exception("H안 실패")
        st.warning(f"H안 신호를 그리지 못했어요: {exc}")
    try:
        render_price_checks(plan, soxl, now)
    except Exception as exc:
        LOGGER.exception("가격 신호등 실패")
        st.warning(f"가격 신호등을 그리지 못했어요: {exc}")

    journal, _ = load_table("trade_journal")
    acc = core.scenario_accounts(kiwoom_cycles(plan, journal), s, snap["price"], fx, float(plan["buy_target_krw"]))
    cyc_ = kiwoom_cycles(plan, journal)
    if float(s.get("loss_krw") or 0) > 0 and not cyc_.empty and not s.get("rebought"):
        hv, fx_tax = harvest_now(plan, journal, cyc_, snap["price"], fx)
        if hv["shares"]:
            plan_txt = (f"계좌 **{', '.join(hv['whole'])}** 통째로" if hv["whole"] else "") + \
                       (f"{' + ' if hv['whole'] else ''}**{hv['part'][0]}에서 {hv['part'][1]}주**" if hv["part"] else "")
            st.info(f"**{float(s['loss_krw']):,.0f}원 손절 → {plan_txt} = SOXL {hv['shares']}주 · 들어오는 돈 ≈{hv['cash']:,.0f}원** "
                    f"(확정 손실 ≈{hv['loss']:,.0f}원, ${snap['price']:.2f}·기준환율 {fx_tax:,.0f}원, 원가는 결제일 기준환율·수수료 포함 이동평균). "
                    "손실이 큰 계좌부터 통째로 팔아요. 세금은 모든 계좌를 합쳐 계산하니 결과는 같고 정리만 깔끔해져요.",
                    icon=":material/calculate:")
            if hv["alt"]:
                st.caption(f"{hv['alt']['account']}까지 통째로({hv['alt']['qty']}주) 팔면 손실이 {hv['alt']['excess']:,.0f}원 더 커져요 — "
                           "남는 손실은 내년으로 넘어가지 않아요. 대신 그 계좌도 현금이 돼요.")
            with st.expander("계좌별 매도 표", expanded=False):
                st.dataframe(hv["rows"], hide_index=True, width="stretch",
                             column_config={c: st.column_config.NumberColumn(format="localized") for c in
                                            ["1주 손실(원)", "확정 손실(원)", "들어오는 돈(원)"]})
            if hv["short"] > float(s["loss_krw"]) * 0.01:
                st.warning("지금 계좌 표의 손실만으로는 그 금액을 다 채우지 못해요.", icon=":material/warning:")
            pr_ = core.principle_on(now.strftime("%Y-%m-%d"), plan.get("principle_history"))
            rb = core.rebuy_method(snap, hv["cash"], fx, float(pr_["target"]), int(pr_["splits"]))
            st.success(f"**판 돈 ≈{hv['cash']:,.0f}원 다시 사기 → {rb['mode']}** · {rb['why']} {rb['detail']}"
                       + (" ⏳ 큰 발표 전후라 발표가 지나고 정하세요." if rb["wait"] else ""),
                       icon=":material/shopping_cart:")
    if now.month == 12 or (now.month == 11 and now.day >= 20) or (now.month == 1 and now.day <= 31):
        try:
            render_checklist(plan, journal, now.year if now.month >= 11 else now.year - 1)
        except Exception as exc:
            LOGGER.warning("체크리스트 실패: %s", exc)
    with st.expander("계좌별 남은 총알 · 다음 매수가 · 익절 지정가", expanded=False):
        if acc.empty:
            st.caption("세금·사이클 페이지의 계좌 표가 비어 있어요.")
        else:
            st.dataframe(acc, hide_index=True, width="stretch",
                         column_config={"예수금(원)": st.column_config.NumberColumn(format="%d"),
                                        "지금 평가(원)": st.column_config.NumberColumn(format="%d")})
            st.caption(("12월 다시 사기 방식이 미정이라 전부·절반·비율을 나란히 보여 줘요. 덜 다시 산 만큼 판 돈이 예수금에 더해져요. "
                        if s.get("rebuy") not in core.REBUY_MODES[1:] else
                        ("" if s.get("rebought") else f"다시 사기 방식: {core.rebuy_label(s['rebuy'], s)}. ")) +
                       f"새 평단은 {'다시 산 가격' if s.get('rebought') else '지금 가격(다시 산다고 가정)'} 기준, "
                       f"총알 1발 = {int(plan['buy_target_krw']):,}원(원칙).")

    with st.expander("시나리오 설정 (탈출 목표 · 예수금 · 12월 다시 사기 · 이벤트 대기 시간)", expanded=False):
        f = st.columns(3)
        ex = f[0].number_input("탈출 목표가 ($)", 1.0, 1000.0, float(s["exit_target"]), 1.0, key="sc_ex")
        tr = f[1].text_input("단계적 탈출 가격 (쉼표)", ", ".join(f"{x:g}" for x in s["tranches"]), key="sc_tr")
        ab = snap["auto_band"]
        rs = f[2].number_input("매물대 띠 아래쪽 직접 입력 ($, 0 = 자동)", 0.0, 1000.0, float(s["resistance"] or 0.0), 0.25, key="sc_rs",
                               help=(f"자동 계산 띠 ${ab[0]:.2f}~{ab[1]:.2f} (최근 1년, 가격의 0.5% 단위, 하루 거래량을 저가~고가에 나눠 담음). "
                                     "직접 넣으면 그 값이 띠 아래쪽, +3%가 위쪽이 돼요.") if pd.notna(ab[0]) else None)
        f = st.columns(3)
        cash = f[0].number_input("키움 계좌당 예수금 (원)", 0, 100_000_000, int(s["cash_per_account_krw"]), 50_000, key="sc_cash")
        modes = core.REBUY_MODES
        rb = f[1].selectbox("12월 다시 사기 방식", modes, modes.index(s["rebuy"]) if s["rebuy"] in modes else 0, key="sc_rb",
                            help="미정이면 세 가지를 나란히 비교해요. 손실 실현(세금 상쇄)은 다시 사는 양과 상관없이 판 순간 확정돼요.")
        tp = f[2].number_input("새 사이클 익절 (%)", 1.0, 100.0, float(s["take_profit"]) * 100, 1.0, key="sc_tp")
        f = st.columns(3)
        rpct = f[0].number_input("비율 직접: 다시 살 비율 (%)", 0.0, 100.0, float(s["rebuy_pct"]), 5.0, key="sc_rpct")
        loss = f[1].number_input("12월 손절할 금액 (원)", 0, 1_000_000_000, int(s["loss_krw"]), 100_000, key="sc_loss",
                                 help="예: 올해 이익만큼 손절하려면 그 금액. 세금만 0원으로 만들려면 올해 이익 − 250만 원.")
        f[2].caption("손절 금액을 넣으면 몇 주를 팔아야 하는지 계좌별로 계산해요. '비율 직접'은 판 뒤 보유 주식 중 그 비율만 다시 사는 방식이에요.")
        f = st.columns(3)
        done = f[0].checkbox("12월 다시 사기 완료", bool(s.get("rebought")), key="sc_done")
        rp = f[1].number_input("다시 산 가격 ($)", 0.0, 1000.0, float(s["rebuy_price"] or 0.0), 0.01, key="sc_rp")
        dips = f[2].text_input("총알 쓰는 하락폭 (%, 쉼표)", ", ".join(f"{x * 100:g}" for x in s["dip_steps"]), key="sc_dip")
        f = st.columns(3)
        wb = f[0].number_input("큰 발표 몇 시간 전부터 대기", 0, 96, int(s["wait_before_h"]), 1, key="sc_wb")
        sa = f[1].number_input("발표 뒤 소화 시간 (시간)", 0, 72, int(s["settle_after_h"]), 1, key="sc_sa")
        if f[2].button("시나리오 설정 저장", type="primary", key="sc_save") and backend() == "supabase":
            try:
                new = {**s, "exit_target": ex, "tranches": sorted(float(x) for x in tr.split(",") if x.strip()),
                       "resistance": rs or None, "cash_per_account_krw": cash, "rebuy": rb, "rebuy_pct": rpct, "loss_krw": loss, "take_profit": tp / 100,
                       "rebought": done, "rebuy_price": rp or None,
                       "dip_steps": sorted(float(x) / 100 for x in dips.split(",") if x.strip()),
                       "wait_before_h": wb, "settle_after_h": sa}
                if len(new["tranches"]) < 3 or not new["dip_steps"]:
                    raise ValueError("탈출 가격은 3개, 하락폭은 1개 이상 적어 주세요.")
                save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.SCENARIO_KEY: new})
                flash("시나리오 설정을 저장했어요.")
                st.rerun()
            except ValueError as exc:
                st.error(f"저장하지 못했어요: {exc}")
        st.caption("큰 발표 = 이름에 FOMC·PCE·CPI·고용·실적·청문회·GDP가 들어간 일정 (시장 레이더 일정표).")

    hist = load_insight_history(backend())
    if not hist.empty and hist["code"].notna().any():
        with st.expander("지난 판정 채점 (20거래일 뒤)", expanded=False):
            calls = hist.dropna(subset=["code"]).set_index(pd.to_datetime(hist.dropna(subset=["code"])["day"]))["code"]
            gr = core.grade_scenarios(calls, soxl["Close"])
            done_ = gr.dropna(subset=["맞음"])
            if len(done_):
                st.metric("맞힌 비율", f"{done_['맞음'].mean() * 100:.0f}%", f"{len(done_)}건 채점", delta_color="off", delta_arrow="off")
            gr["날짜"] = gr["날짜"].dt.strftime("%Y-%m-%d")
            gr["맞음"] = gr["맞음"].map({True: "✅", False: "❌", None: "대기"})
            st.dataframe(gr.iloc[::-1], hide_index=True, width="stretch")
            st.caption("A=20거래일 뒤 하락, B=±20% 안, C·D=상승이면 맞음. 매일 아침 자동 점검이 판정을 기록해요.")
        with st.expander("판정 장부 · 장 마감 전 기록 (수정 불가)", expanded=False, icon=":material/lock:"):
            try:
                log = pd.DataFrame(core._rows(get_supabase().table(core.VERDICT_TABLE).select("*").order("day").limit(2000).execute())) \
                    if backend() == "supabase" else pd.DataFrame()
            except Exception as exc:
                log = pd.DataFrame()
                st.caption(f"판정 장부를 불러오지 못했어요: {exc}")
            if log.empty:
                st.caption("아직 기록이 없어요. 평일 미국 장 마감 1~2시간 전(한국 새벽 4시 전후)에 자동으로 한 줄씩 쌓여요.")
            else:
                vg = core.grade_verdicts(log, soxl["Close"])
                m = st.columns(3)
                for i, (k, lab) in enumerate((("시나리오", "시나리오 적중률"), ("다시 사기", "다시 사기 적중률"))):
                    d = vg[(vg["종류"] == k) & vg["맞음"].notna()]
                    m[i].metric(lab, f"{d['맞음'].astype(bool).mean() * 100:.0f}%" if len(d) else "채점 전",
                                f"{len(d)}건 채점" if len(d) else f"{int((vg['종류'] == k).sum())}건 기록", delta_color="off", delta_arrow="off")
                m[2].metric("기록 수", f"{len(vg)}줄", f"첫 기록 {vg['미국 날짜'].min()}", delta_color="off", delta_arrow="off")
                vg["맞음"] = vg["맞음"].map({True: "✅", False: "❌"}).fillna("대기")
                st.dataframe(vg.iloc[::-1], hide_index=True, width="stretch",
                             column_config={"기록가": st.column_config.NumberColumn(format="$%.2f"),
                                            "20일 뒤": st.column_config.NumberColumn(format="$%.2f")})
            st.caption("DB 트리거로 수정·삭제가 막혀 있고 기록 시각은 서버가 찍어요. 채점: A=20거래일 뒤 기록가보다 낮음, "
                       "B=저점~매물대 띠 아래쪽 안, C=띠 아래쪽 위, D=기록가보다 높음. 다시 사기: '무한매수'면 다음 20거래일 평균가가 "
                       "기록가 이하일 때 맞음(나눠 사는 게 더 쌌음). ✅ 외부 확인: GitHub Actions '판정 장부' 실행 기록 시각과 Supabase 행.")


# ==========================================================================
# 페이지: 발할라 브리핑 (오늘 할 일 · 지금 상태 · 일정 · 데이터가 알려준 교훈)
# ==========================================================================
@st.cache_data(ttl=3600, show_spinner=False)
def load_trend_state() -> dict:
    df = load_long("^SOX", "2y", False)
    return core.trend_state(df["Close"]) if df is not None and not df.empty else {}


def load_gold_state() -> dict:
    """금(GLD) 추세 — 반도체와 같은 규칙 (종가 > 200일선 그리고 50일선 > 200일선)."""
    df = load_long("GLD", "2y", True)
    if df is None or df.empty:
        return {}
    stt = core.trend_state(df["Close"])
    if stt:
        ug = load_snapshot(("UGL",)).get("UGL")
        stt["ugl"] = float(ug[0]) if ug and pd.notna(ug[0]) else None
        stt["need"] = stt["need"].replace("반도체 지수가", "금(GLD)이")
    return stt


def render_rotation_results() -> None:
    sd = load_settings(core.SECOND_KEY, backend()) or {}
    rot, meta = sd.get("rotation") or {}, sd.get("rotation_meta") or {}
    if not rot:
        st.caption("아직 결과가 없어요. GitHub Actions '두 번째 세트 비교'를 돌리면 채워져요.")
        return
    won = lambda u: "—" if u is None else f"{u * 1000:,.0f}만"
    sh = lambda x: "—" if x is None else f"{x * 100:.0f}%"
    rows = [{"방식": k, "손실로 끝난 비율": sh(x.get("loss_share")), "순이익 중간": won(x.get("median_net")),
             "순이익 좋은 5%": won(x.get("p95_net")), "보통 최대 손실": won(x.get("median_worst_net")),
             "나쁜 5% 최대 손실": won(x.get("p5_worst_net")), "최악 손실": won(x.get("worst_net")),
             "1년 갈아타기": f"{x.get('switches_per_year') or 0:.1f}번",
             **{f"위기 {c}": won(v.get("net")) for c, v in (x.get("crises") or {}).items()},
             **{f"실제 {p}": won(v.get("net")) for p, v in (x.get("real") or {}).items()}} for k, x in rot.items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"한 세트 4,000만(무한매수 1,000 + QQQ 1,000 + 대기금 2,000) · {meta.get('from', '')}부터 2년 롤링 · 대기금은 처음부터 넣은 돈으로 계산. "
               f"그 기간 금 추세 켜진 날 {sh(meta.get('gold_on_share'))} · 반도체 꺼짐 중 금 켜짐 {sh(meta.get('sox_off_gold_on_share'))} · "
               f"둘 다 꺼짐 {sh(meta.get('both_off_share'))}. 위기 칸 = 그때 시작해 2년 뒤 순이익. 계산 {sd.get('run_at', '')}.")


def h_soxl_account_value(plan: dict, journal: pd.DataFrame, price: float, fx: float) -> float | None:
    """2027 구조가 켜져 있으면 '새 사이클' 계좌의 보유 + 예수금(원)."""
    roles, active = core.account_roles(plan)
    if not active or journal is None or journal.empty:
        return None
    accs = [a for a, r in roles.items() if r == "새 사이클"]
    pos = core.positions_by_account(journal)
    pos = pos[(pos["Account"].astype(str).isin(accs)) & (pos["Ticker"] == "SOXL")]
    stock = float(pos["Qty"].sum()) * price * fx
    bal = (load_settings(core.CASHFLOW_KEY, backend()).get("balances") or {})
    cash = sum(float((bal.get(a) or {}).get("krw", 0)) + float((bal.get(a) or {}).get("usd", 0)) * fx for a in accs)
    return stock + cash


def render_h_extra_set(plan: dict, extra: list, j: int, sox_state: dict, gold_state: dict, fx: float) -> None:
    """2세트부터: 대기금 종목·신호별 행동 · 진행률 · 금액 고치기."""
    x = {**core.h_set_default(j + 2), **extra[j]}
    sig, tk, inf = x.get("signal", "sox"), x.get("reserve", "SOXL"), x.get("inf", "SOXL")
    state = gold_state if sig == "gold" else sox_state
    px = (load_snapshot((tk,)).get(tk) or (np.nan,))[0]
    inf_px = (load_snapshot((inf,)).get(inf) or (np.nan,))[0]
    if x.get("long_mix"):
        nm_ = {"QQQ": "QQQ", "QLD": "QLD", "GLD": "금1배", "UGL": "금2배"}
        st.caption(f"장기 칸: " + " · ".join(f"{nm_.get(k, k)} {v * 100:.0f}%" for k, v in x["long_mix"].items())
                   + f" — {x.get('long_at', '')} 추천({x.get('long_regime', '')}): {x.get('long_why', '')}")
    act = core.h_action_set(state, x, px, fx, tk, sig, int(x.get("reserve_days") or 1))
    (st.warning if act["level"] == "stop" else st.info)(act["text"], icon=":material/trending_up:")
    prog = core.h_progress(x, inf_px, fx, inf_name=inf, res_name=tk, res_price=px)
    st.dataframe(prog, hide_index=True, width="stretch",
                 column_config={"지금(원)": st.column_config.NumberColumn(format="localized"),
                                "목표(원)": st.column_config.NumberColumn(format="localized"),
                                "진행률(%)": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%")})
    st.caption(f"대기금 신호 = {core.H_SIGNALS.get(sig, sig)} 200일선 · 대기금 {'한 번에' if int(x.get('reserve_days') or 1) <= 1 else str(x.get('reserve_days')) + '거래일에 나눠'} 사기 · "
               "2세트부터는 앞 세트 무한매수 30회차쯤 시작이 검증된 규칙이에요(연구실 ⑦).")
    with st.expander(f"{x['name']} 금액 고치기 · 설정", expanded=False):
        c = st.columns(4)
        sx = c[0].number_input(f"{inf} 무한매수 계좌(원)", 0, 1_000_000_000, int(x.get("soxl_acct_krw") or 0), 100_000, key=f"hs_sx_{j}")
        qq = c[1].number_input("QQQ 평가(원)", 0, 1_000_000_000, int(x.get("qqq_krw") or 0), 100_000, key=f"hs_qq_{j}")
        rc = c[2].number_input("대기금 현금(원)", 0, 1_000_000_000, int(x.get("reserve_cash_krw") or 0), 100_000, key=f"hs_rc_{j}")
        hd = c[3].number_input(f"대기금 보유 {tk}(주)", 0, 1_000_000, int(x.get("hold_shares") or 0), 1, key=f"hs_hd_{j}")
        c2 = st.columns(3)
        nm = c2[0].text_input("이름", x["name"], key=f"hs_nm_{j}")
        rd = c2[1].selectbox("대기금 사는 방법", [20, 1], index=0 if int(x.get("reserve_days") or 1) > 1 else 1, key=f"hs_rd_{j}",
                             format_func=lambda v: "20거래일에 나눠 (검증 추천)" if v > 1 else "한 번에")
        b = st.columns([1, 1, 3])
        if b[0].button("저장", key=f"hs_save_{j}") and backend() == "supabase":
            extra[j] = {**x, "name": nm, "soxl_acct_krw": sx, "qqq_krw": qq, "reserve_cash_krw": rc, "hold_shares": hd, "reserve_days": int(rd)}
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.H_SETS_KEY: extra})
            flash(f"{nm} 저장했어요.")
            st.rerun()
        if b[1].button("세트 지우기", key=f"hs_del_{j}") and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.H_SETS_KEY: [e for k, e in enumerate(extra) if k != j]})
            st.rerun()
        c2[2].caption("금액은 직접 적어 주세요. 대기금으로 사거나 팔면 현금 ↔ 보유 주식을 바꿔 주세요.")


def long_held_krw(fx: float) -> dict:
    """지금 들고 있는 장기 칸 종목(QQQ·QLD·GLD) 원화 평가 — 포트폴리오(토스 등) 기준."""
    out = {"QQQ": 0.0, "QLD": 0.0, "GLD": 0.0}
    try:
        hold_df, _ = load_portfolio(backend())
        if hold_df is None or hold_df.empty:
            return out
        snap = load_snapshot(tuple(out))
        for t in out:
            sh = float(hold_df.loc[hold_df["ticker"] == t, "shares"].astype(float).sum()) if (hold_df["ticker"] == t).any() else 0.0
            px_ = (snap.get(t) or (np.nan,))[0]
            if sh and pd.notna(px_):
                out[t] = sh * float(px_) * fx
    except Exception as exc:
        LOGGER.warning("장기 칸 보유 계산 실패: %s", exc)
    return out


def render_long_recommend(fx: float, slot_krw: float, key: str) -> dict:
    """장기 칸 추천 카드: 지금 목표 조합 · 이유 · 새 칸 나누기 · 넣은 뒤 전체 비율."""
    chk = load_settings("long_slot_check", backend()) or {}
    held = long_held_krw(fx)
    rec = core.long_slot_recommend(chk, held, slot_krw)
    nm = {"QQQ": "QQQ", "QLD": "QLD", "GLD": "금1배(GLD)"}
    st.markdown(f"**추천: {rec['regime']} · {rec['label']}** — {rec['why']}")
    st.markdown("이번 칸 나누기: " + " · ".join(f"{nm[k]} {v * 100:.0f}% ({v * slot_krw:,.0f}원)" for k, v in rec["new_slot"].items())
                + "  \n넣은 뒤 전체 장기 칸: " + " · ".join(f"{nm[k]} {v * 100:.0f}%" for k, v in rec["after"].items() if v > 0))
    st.caption("이미 들고 있는 장기 칸(지금 " + " · ".join(f"{nm[k]} {v:,.0f}원" for k, v in held.items()) + ")까지 합쳐서, "
               "전체가 목표 비율에 가까워지도록 모자란 쪽부터 채우게 나눴어요(팔지 않음). 추천은 매주 장기 칸 검증 결과로 바뀌어요.")
    return rec


def render_h_add_set(plan: dict, extra: list) -> None:
    n = len(extra) + 2
    st.markdown(f"**{n}세트 만들기** · 무한매수 1,000만 + QQQ 1,000만 + 대기금 2,000만")
    sc = (load_settings(core.SCOUT_KEY, backend()) or {}).get("candidates") or {}
    rk = core.scout_rank(sc) if sc else {}
    top = [k for k, v in sorted(rk.items(), key=lambda kv: kv[1].get("rank") or 999) if v.get("rank")][:3]
    if top:
        st.caption("지금 발굴 순위: " + " · ".join(f"{rk[k]['rank']}위 {k}" for k in top))
    c = st.columns(3)
    res = c[0].selectbox("대기금 종목", list(core.H_RESERVE_TICKERS), key="hs_new_res",
                         format_func=lambda t: {"SOXL": "SOXL (반도체 신호)", "UGL": "UGL 금 2배 (금 신호) · PTP: 팔 때 10% 원천징수", "GLD": "GLD 금 1배 (금 신호)"}.get(t, t))
    rd = c[1].selectbox("대기금 사는 방법", [20, 1], key="hs_new_rd", format_func=lambda v: "20거래일에 나눠 (검증 추천)" if v > 1 else "한 번에")
    nm = c[2].text_input("이름", f"{n}세트", key="hs_new_nm")
    st.caption("무한매수는 SOXL로 시작해요. 대기금 신호는 종목에 맞춰 자동(SOXL → 반도체 지수, UGL → 금). "
               "다른 후보는 발굴에서 계속 1위를 지키면 추가할게요.")
    st.markdown("**장기 칸 (1,000만) 추천**")
    rec = render_long_recommend(fetch_usdkrw() or 1350.0, 10_000_000, "new")
    if st.button(f"{nm} 추가", key="hs_new_add", type="primary") and backend() == "supabase":
        new = {**core.h_set_default(n, res), "name": nm, "reserve_days": int(rd),
               "long_mix": rec["new_slot"], "long_regime": rec["regime"], "long_why": rec["why"], "long_at": f"{now_kst():%Y-%m-%d}"}
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.H_SETS_KEY: extra + [new]})
        flash(f"{nm}을 만들었어요.")
        st.rerun()


def render_long_slot_check() -> None:
    """장기 칸 후보(QQQ 50 · QLD 25 · 금1배 25)를 실제 ETF로 모의 · 전제(나스닥·금 상관) 점검."""
    d = load_settings("long_slot_check", backend()) or {}
    if not d:
        st.caption("첫 점검 결과가 아직 없어요. 매주 토요일 아침 자동으로 돌아요.")
        return
    p, c, hist = d.get("paper") or {}, d.get("corr") or {}, d.get("hist") or {}
    m = st.columns(4)
    if p:
        m[0].metric("모의 QQQ 100", f"{p['QQQ']:.3f}배", f"{p['from']}부터 {p['days']}거래일", delta_color="off", delta_arrow="off", border=True)
        m[1].metric("모의 기본 조합", f"{p['MIX']:.3f}배", f"{(p['MIX'] - p['QQQ']) * 100:+.1f}%p vs QQQ", delta_color="off", delta_arrow="off", border=True)
    m[2].metric("나스닥·금 상관 (1년)", f"{c.get('1y', float('nan')):.2f}", f"3개월 {c.get('3m', float('nan')):.2f} · 과거 평균 {c.get('all', float('nan')):.2f}",
                delta_color="off", delta_arrow="off", border=True)
    m[3].metric("최근 6달 중 둘 다 내린 달", f"{d.get('both_down_6m', 0)}번", "4번 이상이면 경고", delta_color="off", delta_arrow="off", border=True)
    if p.get("series"):
        st.line_chart(pd.DataFrame(p["series"]).set_index("d").rename(columns={"MIX": "기본 조합"}), height=200)
    if hist:
        st.dataframe(pd.DataFrame([{"기간": k, "기본 조합 중앙": v["MIX_med"], "기본 조합 나쁜 5%": v["MIX_p5"],
                                    "QQQ 중앙": v["QQQ_med"], "QQQ 나쁜 5%": v["QQQ_p5"]} for k, v in hist.items()]),
                     hide_index=True, width="stretch")
    for w in d.get("warn") or []:
        st.warning(w, icon=":material/warning:")
    if not d.get("warn"):
        st.success("전제(나스닥과 금이 따로 움직임)가 아직 유지되고 있어요.", icon=":material/check_circle:")
    st.caption("1,000만을 24개월 나눠 사서 보유한 모의 결과예요(실제 QQQ·QLD·UGL 가격). 경고: 1년 상관 0.5 초과 · 6달 중 4달 이상 둘 다 하락 · "
               "1년 이상 지났는데 과거 나쁜 5%보다 나쁨. 장기 칸 종목 결정·재검토는 12월 정기 점검에서만 해요. "
               f"마지막 점검 {str(d.get('ran', ''))[:16]}")


def render_h_plan(plan: dict, journal: pd.DataFrame, price: float, fx: float) -> None:
    """H안: 추세 신호 · 오늘 할 일 · 4,000만 목표 진행률."""
    section("H안 · 추세 신호 · 세트별 관리", "세트마다 무한매수 1,000만 + QQQ 1,000만은 늘 굴리고, 대기금 2,000만은 그 세트 신호(반도체 또는 금)가 켜지면 20거래일에 나눠 사고 꺼지면 전부 팔아요. "
            "아래 탭에서 세트별로 따로 관리해요.")
    h = {**core.H_DEFAULT, **(plan.get(core.H_KEY) or {})}
    stt = load_trend_state()
    act = core.h_action_set(stt, h, price, fx, "SOXL", "sox", int(core.RULESET_CURRENT["params"].get("reserve_days", 1)))
    if stt:
        m = st.columns(4)
        m[0].metric("추세", "🟢 켜짐" if stt["on"] else "⚪ 꺼짐", f"{stt['since']}부터", delta_color="off", delta_arrow="off", border=True)
        m[1].metric("반도체 지수 vs 200일선", f"{stt['gap200']:+.1f}%", f"지수 {stt['close']:,.0f} · 200일선 {stt['ma200']:,.0f}",
                    delta_color="off", delta_arrow="off", border=True)
        m[2].metric("50일선 vs 200일선", f"{(stt['ma50'] / stt['ma200'] - 1) * 100:+.1f}%", f"50일선 {stt['ma50']:,.0f}",
                    delta_color="off", delta_arrow="off", border=True)
        m[3].metric("최근 1년 켜진 날", f"{stt['on_share_1y'] * 100:.0f}%", f"기준일 {stt['date']}", delta_color="off", delta_arrow="off", border=True)
    gst = load_gold_state()
    if gst:
        g = st.columns(4)
        g[0].metric("금 추세 (GLD)", "🟡 켜짐" if gst["on"] else "⚪ 꺼짐", f"{gst['since']}부터", delta_color="off", delta_arrow="off", border=True)
        g[1].metric("금 vs 200일선", f"{gst['gap200']:+.1f}%", f"GLD {gst['close']:,.2f} · 200일선 {gst['ma200']:,.2f}",
                    delta_color="off", delta_arrow="off", border=True)
        g[2].metric("금 50일선 vs 200일선", f"{(gst['ma50'] / gst['ma200'] - 1) * 100:+.1f}%", f"50일선 {gst['ma50']:,.2f}",
                    delta_color="off", delta_arrow="off", border=True)
        g[3].metric("금 2배 UGL", f"${gst['ugl']:.2f}" if gst.get("ugl") else "—", f"최근 1년 켜진 날 {gst['on_share_1y'] * 100:.0f}%",
                    delta_color="off", delta_arrow="off", border=True)
        if stt:
            if stt["on"]:
                where = "반도체 켜짐 → 대기금은 SOXL 자리"
            elif gst["on"]:
                where = "반도체 꺼짐 · 금 켜짐 → 대기금을 금 2배(UGL)에 둘 수 있는 구간 (검증 결과 확인 뒤 규칙에 넣기)"
            else:
                where = "반도체·금 둘 다 꺼짐 → 대기금은 현금이 맞아요"
            st.caption(f"{where}. 금: {gst['need']}")
    extra = list(plan.get(core.H_SETS_KEY) or [])
    labels = ["1세트 · SOXL / 대기금 SOXL"] + [f"{x.get('name')} · {x.get('inf', 'SOXL')} / 대기금 {x.get('reserve', 'SOXL')}" for x in extra] + ["＋ 세트 추가"]
    tabs = st.tabs(labels)
    with tabs[0]:
        (st.warning if act["level"] == "stop" else st.info)(act["text"], icon=":material/trending_up:")
        auto_soxl = h_soxl_account_value(plan, journal, price, fx)
        hold_df, _ = load_portfolio(backend())
        qqq_auto = None
        if hold_df is not None and not hold_df.empty and (hold_df["ticker"] == "QQQ").any():
            qsh = float(hold_df.loc[hold_df["ticker"] == "QQQ", "shares"].astype(float).sum())
            qpx = (load_snapshot(("QQQ",)).get("QQQ") or (np.nan,))[0]
            if pd.notna(qpx):
                qqq_auto = qsh * float(qpx) * fx
        prog = core.h_progress({**h, **({"qqq_krw": qqq_auto} if qqq_auto is not None else {})}, price, fx, auto_soxl)
        st.dataframe(prog, hide_index=True, width="stretch",
                     column_config={"지금(원)": st.column_config.NumberColumn(format="localized"),
                                    "목표(원)": st.column_config.NumberColumn(format="localized"),
                                    "진행률(%)": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%")})
        with st.expander(f"모의 세트 vs 내 1세트 · 규칙 {core.RULESET_CURRENT['version']}대로만 굴린 4,000만", expanded=False,
                         icon=":material/compare_arrows:"):
            render_paper_vs_actual(plan, journal, fx, float(prog["지금(원)"].iloc[-1]))
        with st.expander("장기 칸 추천 · 앞으로 검증 (QQQ · QLD · 금1배)", expanded=False, icon=":material/monitoring:"):
            held_ = long_held_krw(fx)
            render_long_recommend(fx, max(0.0, 10_000_000 - sum(held_.values())), "s1")
            st.divider()
            render_long_slot_check()
        with st.expander("공격 칸 · TQQQ · 규칙 v2 (세트 밖, 매달 적립)", expanded=False, icon=":material/rocket_launch:"):
            render_attack_slot(fx)
        with st.expander(f"들어온 돈 나누기 · 자금 규칙 {core.FUNDING_RULES['version']}", expanded=False, icon=":material/call_split:"):
            q_now, r_now = float(prog["지금(원)"].iloc[1]), float(prog["지금(원)"].iloc[2])
            c = st.columns([2, 3])
            kind = c[0].radio("어떤 돈?", ["무한매수 이익금", "바깥 돈 (강사비 등)", "대기금으로 번 이익"], key="fund_kind")
            amt = c[1].number_input("금액(원)", 0, 1_000_000_000, 0, 10_000, key="fund_amt")
            if amt:
                k = {"무한매수 이익금": "infinite", "바깥 돈 (강사비 등)": "outside", "대기금으로 번 이익": "reserve_gain"}[kind]
                sp = core.funding_split(amt, q_now, r_now, h, k)
                m = st.columns(3)
                for i_, (n_, v_) in enumerate(sp.items()):
                    m[i_].metric(n_, f"{v_:,.0f}원", border=True)
                st.caption(f"지금 QQQ {q_now:,.0f}원 / 1,000만 · 대기금 {r_now:,.0f}원 / 2,000만 기준. 한쪽이 차면 넘친 만큼 다른 쪽, "
                           "둘 다 차면 2세트 모으는 돈이에요. 넣은 뒤에는 아래 'H안 금액 고치기'에서 숫자를 바꿔 주세요.")
            st.divider()
            st.markdown("**이익만큼 옛 SOXL 줄이기 (규칙 11 · 매달 말)**")
            c2 = st.columns(4)
            prof = c2[0].number_input("이번 달 무한매수 이익(원)", 0, 1_000_000_000, 0, 10_000, key="trim_prof")
            px_now = (load_snapshot(("SOXL",)).get("SOXL") or (np.nan,))[0]
            pxv = c2[1].number_input("SOXL 가격($)", 0.0, 1000.0, float(px_now) if pd.notna(px_now) else 30.0, 0.1, key="trim_px")
            avg = c2[2].number_input("옛 계좌 평단($)", 0.0, 1000.0, 164.2326, 0.01, key="trim_avg")
            fxv = c2[3].number_input("환율", 800.0, 2500.0, float(fx), 1.0, key="trim_fx")
            if prof:
                tr = core.trim_old_shares(prof, pxv, avg, fxv)
                sp2 = core.funding_split(tr["proceeds"], q_now, r_now, h, "outside")
                st.markdown(f"옛 SOXL **{tr['shares']}주** 매도 (다시 사지 않음) → 확정 손실 {tr['loss']:,.0f}원 "
                            f"(주당 {tr['loss_per_share']:,.0f}원) · 판 돈 {tr['proceeds']:,.0f}원 → "
                            + " · ".join(f"{k} {v:,.0f}원" for k, v in sp2.items() if v))
                st.caption("손실이 이익을 넘지 않게 주수를 내림했어요. 실제 세금은 살 때·팔 때 환율로 계산되니, 정확한 손실은 손실 확정 계산(매매 일지 기준)으로 확인하세요.")
        with st.expander("H안 금액 고치기 (대기금 · 추세 보유 주식 · QQQ)", expanded=False):
            c = st.columns(4)
            res = c[0].number_input("대기금 현금(원)", 0, 1_000_000_000, int(h["reserve_cash_krw"] or 0), 100_000, key="h_res")
            hold = c[1].number_input("추세 보유 SOXL(주)", 0, 100_000, int(h["hold_shares"] or 0), 1, key="h_hold")
            qqq = c[2].number_input("QQQ 평가(원)", 0, 1_000_000_000, int(qqq_auto if qqq_auto is not None else h["qqq_krw"] or 0), 100_000,
                                    key="h_qqq", disabled=qqq_auto is not None, help="내 포트폴리오(토스)에 QQQ가 있으면 자동 계산돼요.")
            sx = c[3].number_input("SOXL 무한매수 계좌(원)", 0, 1_000_000_000, int(auto_soxl if auto_soxl is not None else h["soxl_acct_krw"] or 0),
                                   100_000, key="h_sx", disabled=auto_soxl is not None,
                                   help="2027 구조가 켜지면 '새 사이클' 계좌 평가로 자동 계산돼요.")
            if st.button("H안 저장", key="h_save") and backend() == "supabase":
                save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.H_KEY: {**h, "reserve_cash_krw": res, "hold_shares": hold, "qqq_krw": qqq,
                                                                             "soxl_acct_krw": sx}})
                flash("H안 금액을 저장했어요.")
                st.rerun()
            st.caption("대기금으로 SOXL을 사거나 팔면 여기 숫자를 바꿔 주세요(현금 ↔ 주식). 신호는 반도체 지수 종가 기준이라 "
                       "켜짐/꺼짐이 바뀐 다음 거래일에 행동해요. 시뮬레이션과 같은 규칙이에요(연구실 ⑥).")

    for j, x in enumerate(extra):
        with tabs[j + 1]:
            render_h_extra_set(plan, extra, j, stt, gst, fx)
    with tabs[-1]:
        render_h_add_set(plan, extra)
    with st.expander("추세 신호 검증 · 과거 + 오늘부터 모의 대기금 2,000만", expanded=False, icon=":material/fact_check:"):
        rg = (load_settings(core.TREND_KEY, backend()) or {}).get("regime") or {}
        if rg:
            pc = lambda x: "—" if x is None else f"{x * 100:+.1f}%"
            sh_ = lambda x: "—" if x is None else f"{x * 100:.0f}%"
            st.markdown("**과거: 추세가 켜졌을 때와 꺼졌을 때, 그다음 20거래일 SOXL 수익률**")
            st.dataframe(pd.DataFrame([{"기간": k, "켜짐 평균": pc(v.get("avg_on")), "꺼짐 평균": pc(v.get("avg_off")),
                                        "켜짐 때 오른 비율": sh_(v.get("up_on")), "꺼짐 때 오른 비율": sh_(v.get("up_off")),
                                        "신호 맞은 비율": sh_(v.get("hit")), "켜짐 최악": pc(v.get("worst_on")),
                                        "켜짐 일수": v.get("days_on"), "꺼짐 일수": v.get("days_off")} for k, v in rg.items()]),
                         hide_index=True, width="stretch")
        try:
            vlog = pd.DataFrame(core._rows(get_supabase().table(core.VERDICT_TABLE).select("*").eq("kind", "trend").order("day")
                                           .limit(2000).execute())) if backend() == "supabase" else pd.DataFrame()
        except Exception:
            vlog = pd.DataFrame()
        soxl_c = load_long("SOXL", "2y", False)
        gt = core.grade_trend_log(vlog, soxl_c["Close"]) if (not vlog.empty and soxl_c is not None) else {}
        st.markdown("**앞으로: 판정 장부에 매일 장 마감 전 기록한 추세로 모의 대기금 굴리기**")
        if not gt:
            st.caption("첫 기록은 미국 장중(한국 새벽 4시 전후) 자동으로 생겨요. 기록이 쌓이면 여기서 '신호대로 했으면' 결과가 나와요.")
        else:
            m = st.columns(4)
            m[0].metric("모의 대기금 (신호대로)", f"{gt['paper_krw']:,.0f}원", f"{(gt['paper_krw'] / gt['cash_krw'] - 1) * 100:+.1f}%", border=True)
            m[1].metric("그냥 SOXL 보유", f"{gt['hold_krw']:,.0f}원", f"{(gt['hold_krw'] / gt['cash_krw'] - 1) * 100:+.1f}%", border=True)
            m[2].metric("예금에 그대로", f"{gt['cash_krw']:,.0f}원", f"{gt['start']}부터", delta_color="off", delta_arrow="off", border=True)
            m[3].metric("20일 뒤 맞은 비율", "채점 전" if gt["hit"] is None else f"{gt['hit'] * 100:.0f}%", f"{gt['graded']}건 채점",
                        delta_color="off", delta_arrow="off", border=True)
            r_ = gt["rows"].copy()
            r_["맞음"] = r_["맞음"].map({True: "✅", False: "❌"}).fillna("대기")
            st.dataframe(r_.iloc[::-1], hide_index=True, width="stretch",
                         column_config={"기록가": st.column_config.NumberColumn(format="$%.2f"),
                                        "20일 뒤": st.column_config.NumberColumn(format="%+.1f%%")})
            if gt["trades"]:
                st.caption("모의 거래: " + " · ".join(f"{d} {k} ${p:.2f}" for d, k, p in gt["trades"]))
        st.caption("기록은 수정할 수 없는 판정 장부(DB 트리거)에 남아요. 돈이 모였을 때 '신호대로 하면 정말 맞았는지'를 이 표로 먼저 확인하세요.")
    with st.expander("금 신호 앞으로 검증 · 세 번째 세트 대기금(금 2배) 모의 2,000만", expanded=False, icon=":material/fact_check:"):
        try:
            glog = pd.DataFrame(core._rows(get_supabase().table(core.VERDICT_TABLE).select("*").eq("kind", "trend_gold").order("day")
                                           .limit(2000).execute())) if backend() == "supabase" else pd.DataFrame()
        except Exception:
            glog = pd.DataFrame()
        ugl_c = load_long("UGL", "2y", False)
        gg = core.grade_trend_log(glog, ugl_c["Close"], kind="trend_gold") if (not glog.empty and ugl_c is not None) else {}
        if gg:
            k = st.columns(3)
            k[0].metric("신호대로 (모의)", f"{gg['paper_krw']:,.0f}원", f"{gg['start']}부터", delta_color="off", delta_arrow="off", border=True)
            k[1].metric("그냥 보유했다면", f"{gg['hold_krw']:,.0f}원", delta_color="off", delta_arrow="off", border=True)
            k[2].metric("20일 뒤 맞은 비율", "—" if gg.get("hit") is None else f"{gg['hit'] * 100:.0f}%", delta_color="off", delta_arrow="off", border=True)
            st.dataframe(gg["rows"], hide_index=True, width="stretch",
                         column_config={"기록가": st.column_config.NumberColumn(format="$%.2f"),
                                        "20일 뒤": st.column_config.NumberColumn(format="%+.1f%%")})
        else:
            st.caption("매일 장 마감 전(한국 새벽)에 금 신호와 UGL 가격이 판정 장부에 기록돼요. 첫 기록이 쌓이면 여기서 채점돼요.")
        st.caption("기록은 지울 수도 고칠 수도 없는 판정 장부에 남아요. 반도체 신호와 같은 방식으로 '신호대로 했으면 얼마'를 앞으로 계속 쌓아요.")
    with st.expander("대기금 돌리기 검증 · 반도체 꺼지면 현금 vs 금 2배", expanded=False, icon=":material/swap_horiz:"):
        render_rotation_results()

def render_recovery_goal(plan: dict, journal: pd.DataFrame, now: pd.Timestamp) -> None:
    """12월 손절로 확정한 손실 = 되찾을 목표. 키움 CSV를 올리면 손절 기간 매도에서 자동으로 잡아 저장해요."""
    goal = plan.get(core.RECOVERY_GOAL_KEY) or {}
    tb = tax_basis(journal) if journal is not None and not journal.empty else None
    sells = tb[0] if tb is not None else pd.DataFrame()
    w = {**core.HARVEST_WINDOW_DEFAULT, **(plan.get(core.HARVEST_WINDOW_KEY) or {})}
    y = now.year if now.month == 12 else now.year - 1
    full = lambda md: str(md) if len(str(md)) > 5 else f"{y}-{md}"
    hv = core.harvest_realized_loss(sells, full(w["start"]), full(w["deadline"]))
    # 자동 저장: 손절 기간 매도가 장부에 처음 잡히면 (직접 적은 목표는 덮지 않아요)
    if hv["loss_krw"] < -1_000_000 and goal.get("source") != "manual" and backend() == "supabase" and \
            abs(float(goal.get("amount_krw") or 0) - abs(hv["loss_krw"])) > 1:
        goal = {"amount_krw": round(abs(hv["loss_krw"])), "date": hv["last"], "source": "auto", "accounts": hv["accounts"],
                "shares": hv["shares"], "saved": now.strftime("%Y-%m-%d %H:%M")}
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.RECOVERY_GOAL_KEY: goal})
    if not goal.get("amount_krw"):
        if now.month == 12:
            st.caption(f"12월 손절({full(w['start'])}~{full(w['deadline'])})을 하고 키움 CSV를 올리면, 확정한 손실이 여기 '되찾을 목표'로 저장돼요.")
        with st.expander("되찾을 목표 직접 적기", expanded=False, icon=":material/flag:"):
            _recovery_goal_form(plan, goal, now)
        return
    pr = core.recovery_goal_progress(sells, goal)
    section("되찾을 목표", f"{goal.get('date')} 손절로 확정한 손실이에요. 그 뒤 익절로 실현한 이익(세금 기준)으로 채워 가요.")
    c = st.columns(4)
    c[0].metric("되찾을 목표", f"{pr['goal']:,.0f}원", f"{goal.get('date')} 손절 · {'자동' if goal.get('source') == 'auto' else '직접 적음'}",
                delta_color="off", delta_arrow="off", border=True)
    c[1].metric("되찾은 금액", f"{pr['got']:,.0f}원", f"{pr['pct'] * 100:.0f}%", border=True)
    c[2].metric("남은 금액", f"{pr['left']:,.0f}원", "🎉 달성!" if pr["done"] else "익절할 때마다 줄어요", delta_color="off", delta_arrow="off", border=True)
    c[3].metric("손절 계좌", " · ".join(goal.get("accounts") or []) or "—", f"{goal.get('shares') or 0:,.0f}주", delta_color="off", delta_arrow="off", border=True)
    st.progress(pr["pct"], text=f"{pr['pct'] * 100:.1f}% 되찾음")
    with st.expander("목표 고치기", expanded=False, icon=":material/edit:"):
        _recovery_goal_form(plan, goal, now)


def _recovery_goal_form(plan: dict, goal: dict, now: pd.Timestamp) -> None:
    c = st.columns([2, 2, 1])
    amt = c[0].number_input("손절로 확정한 손실 (원, 양수로)", min_value=0, step=100_000, value=int(goal.get("amount_krw") or 0), key="rg_amt",
                            help="키움 양도소득 화면의 12월 매도 손실 합계를 적어도 돼요.")
    day = c[1].date_input("손절 마친 날", value=pd.Timestamp(goal.get("date") or now).date(), key="rg_day")
    if c[2].button("저장", key="rg_save") and backend() == "supabase":
        new = {} if int(amt) == 0 else {**goal, "amount_krw": int(amt), "date": str(day), "source": "manual",
                                         "saved": now.strftime("%Y-%m-%d %H:%M")}
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.RECOVERY_GOAL_KEY: new})
        flash("되찾을 목표를 저장했어요.")
        st.rerun()
    st.caption("직접 적은 목표는 자동 계산이 덮어쓰지 않아요. 자동으로 되돌리려면 0원으로 저장하세요.")


def page_briefing() -> None:
    page_header("BRIEFING", "발할라 브리핑", "오늘 할 일 · 지금 상태 · 이번 주 일정 · 지금까지 데이터가 알려준 것",
                [("매일 아침 자동 갱신", ACCENT)])
    ins = load_insight(backend())
    plan = {**core.DEFAULT_PRINCIPLES, **load_settings(core.SETTINGS_KEY_PLAN, backend())}
    holdings, pset = load_portfolio(backend())
    fx = fetch_usdkrw() or 1350.0
    now = pd.Timestamp(now_kst().replace(tzinfo=None))
    snap = load_snapshot(("SOXL", "SOXX", "^SOX"))
    soxl = snap.get("SOXL")
    tasks: list[tuple[str, str]] = []

    # 12월 손실 실현 (1차 기간 · 데드라인)
    ht = core.harvest_window_task(now, plan.get(core.HARVEST_WINDOW_KEY),
                                  bool(core.scenario_settings(plan).get("rebought")))
    if ht:
        tasks.append(ht)
    # H안: 추세 신호 행동
    try:
        if soxl and pd.notna(soxl[0]):
            act = core.h_action_set(load_trend_state(), {**core.H_DEFAULT, **(plan.get(core.H_KEY) or {})}, soxl[0], fx, "SOXL", "sox",
                                    int(core.RULESET_CURRENT["params"].get("reserve_days", 1)))
            if act["level"] == "stop":
                tasks.append(("stop", "H안 · " + act["text"].replace("**", "")))
    except Exception as exc:
        LOGGER.warning("H안 점검 실패: %s", exc)
    # 2세트부터: 세트별 대기금 행동
    try:
        sets_ = plan.get(core.H_SETS_KEY) or []
        if sets_:
            sst_, gst2_ = load_trend_state(), load_gold_state()
            for j_, x_ in enumerate(sets_):
                x_ = {**core.h_set_default(j_ + 2), **x_}
                tk_ = x_.get("reserve", "SOXL")
                px_ = (load_snapshot((tk_,)).get(tk_) or (np.nan,))[0]
                a_ = core.h_action_set(gst2_ if x_.get("signal") == "gold" else sst_, x_, px_, fx, tk_, x_.get("signal", "sox"),
                                       int(x_.get("reserve_days") or 1))
                if a_["level"] == "stop":
                    tasks.append(("stop", f"{x_['name']} · " + a_["text"].replace("**", "")))
    except Exception as exc:
        LOGGER.warning("세트별 대기금 점검 실패: %s", exc)
    # 금 신호 (세 번째 세트 대기금용): 바뀐 날 알림
    try:
        gst_ = load_gold_state()
        if gst_ and gst_.get("changed"):
            tasks.append(("info", ("🟡 금 추세 켜짐" if gst_["on"] else "⚪ 금 추세 꺼짐") + f" ({gst_['date']} 종가 기준) — "
                                  + ("금 대기금 세트가 있으면 UGL 매수 신호예요." if gst_["on"] else "금 대기금 세트가 있으면 UGL 전부 매도 신호예요.")
                                  + f" {gst_['need']}"))
    except Exception as exc:
        LOGGER.warning("금 신호 점검 실패: %s", exc)
    # 2027 구조: 회복 계좌 단계 정리 가격 도달 · 두 번째 세트까지 남은 돈
    try:
        roles_, on_ = core.account_roles(plan)
        if soxl and pd.notna(soxl[0]):
            jr_, _ = load_table("trade_journal")
            rq_ = recovery_shares(plan, jr_, soxl[0], fx)
            done_ = (plan.get(core.ROLE_KEY) or {}).get("recovery_done") or []
            tr_, w_ = core.recovery_tranches_of(plan)
            if 1 in done_ and 2 not in done_ and not (plan.get(core.ROLE_KEY) or {}).get("tranche3_reviewed"):
                hb_ = load_long("SOXL", "1y", False)
                band_ = core.supply_band(hb_["Close"].tail(126), hb_["Volume"].tail(126), soxl[0]) if hb_ is not None and not hb_.empty else {}
                tasks.append(("stop", "회복 2단계 정리 완료 → 🔔 3단계 가격 다시 정하기. "
                              + (f"지금 위쪽에서 가장 두꺼운 매물대는 ${band_['low']:.0f}~${band_['high']:.0f}(가운데 ${band_['mid']:.0f})예요. "
                                 f"그대로 ${tr_[2]:.0f} · 벽 아래 ${band_['low']:.0f} · 나눠 팔기(${band_['low']:.0f}에 반, ${band_['high']:.0f}에 반) 중 고르세요. "
                                 if band_ else "")
                              + "세금·사이클 → 2027 계좌 구조에서 정해요."))
            if rq_ > 0:
                rp_ = core.recovery_plan(rq_, soxl[0], fx, tr_, weights=w_, done=done_, set_krw=set_size(plan),
                                         saved_krw=float(plan.get(core.SET2_SAVED_KEY) or 0))
                saved_ = float(plan.get(core.SET2_SAVED_KEY) or 0)
                for i, t in enumerate(tr_):
                    if i in done_:
                        continue
                    g_ = core.second_set_gap(float(rp_.iloc[i]["누적(원)"]), set_size(plan), saved_)
                    if soxl[0] >= t and on_:
                        tasks.append(("stop", f"회복 계좌 {i + 1}단계 정리 가격(${t:.0f}) 도달 — SOXL ${soxl[0]:.2f}. "
                                              f"정리하면 누적 ≈{rp_.iloc[i]['누적(원)'] / 1e4:,.0f}만 → {g_['text']}. "
                                              "팔 주식 수는 2027 계좌 구조에서 확인하세요."))
                    else:
                        tasks.append(("info", f"회복 다음 단계 ${t:.0f} ({(t / soxl[0] - 1) * 100:+.0f}% 남음) · 회복 계좌 {rq_:.0f}주 · "
                                              f"여기까지 정리하면 누적 ≈{rp_.iloc[i]['누적(원)'] / 1e4:,.0f}만"
                                              + (f" + 따로 모은 돈 {saved_ / 1e4:,.0f}만" if saved_ else "") + f" → {g_['text']}"))
                    break
    except Exception as exc:
        LOGGER.warning("회복 계좌 점검 실패: %s", exc)
    # 반등 판별 감시선
    reb = (ins.get("rebound") or {}).get("latest") or {}
    if reb and reb.get("outcome") is None:
        tasks.append(("info", f"반도체 반등({str(reb.get('date'))[:10]} {reb.get('trigger')}) 판정 대기 · SOX {reb['prior_low']:,.0f} 아래로 "
                              "내려가면 '일시 반등' 확정이에요. 그 전까지는 추세 전환 가능성 열어두기."))
    # 토스 리밸런싱
    port = ins.get("portfolio") or {}
    if port and not holdings.empty:
        champ = pset.get("champion", core.PORTFOLIO_CHAMPION)
        tgt = {k: float(v) for k, v in (port.get("base") or {}).items()}
        tick = tuple(sorted({str(t).upper() for t in holdings["ticker"]} | {k for k in tgt if k != "CASH"}))
        prices = {t: v[0] for t, v in load_snapshot(tick).items()}
        if champ == "pf_harvest":
            orders = core.harvest_orders(holdings.assign(ticker=holdings["ticker"].str.upper()), prices,
                                         core.with_cash_buffer(tgt, float(pset.get("cash_buffer", core.HARVEST["cash"]))),
                                         cash=float(pset.get("cash_krw", 0) or 0) / fx, band=float(pset.get("band", core.HARVEST["band"])))
        else:
            orders = core.rebalance_orders(holdings.assign(ticker=holdings["ticker"].str.upper()), prices, tgt)
        act = orders[orders["주문"].isin(["매수", "매도"])]
        if not act.empty:
            txt = ", ".join(f"{r['종목']} {r['주문']} ${r['금액($)']:,.0f}" for _, r in act.head(4).iterrows())
            tasks.append(("info", f"토스 계좌 리밸런싱 제안 ({core.PORTFOLIO_PLAYERS[champ].split(' (')[0]}): {txt} · 내 포트폴리오 페이지"))
    # 일봉 리그 오늘 신호 (SOXL)
    led = load_daily_ledger(backend())
    if not led.empty:
        s_ = led[led["ticker"] == "SOXL"].copy()
        if not s_.empty:
            s_["day"] = pd.to_datetime(s_["day"])
            piv = s_.pivot_table(index="day", columns="player", values="position", aggfunc="last").sort_index()
            today = core.daily_today(piv)
            fired = today[today["오늘 신호"] != ""]
            if not fired.empty:
                tasks.append(("stop", f"일봉 리그 SOXL {piv.index[-1]:%m/%d} 신호: " + ", ".join(
                    f"{core.player_label(r['id'])} {r['오늘 신호']}" for _, r in fired.iterrows())))
    # 원칙 점검 (최근 2주 매수)
    journal, _ = load_table("trade_journal")
    std_fx = load_fx_std(backend())
    amt = core.apply_principles(core.daily_buy_amounts(journal, std_fx if len(std_fx) else fx), plan.get("principle_history"))
    recent = amt[pd.to_datetime(amt["Date"]) >= now - pd.Timedelta(days=14)] if not amt.empty else amt
    pm = core.principle_monthly(amt, plan["buy_target_krw"], plan["buy_max_krw"])
    if len(pm) and pm.iloc[0]["월"] == now.strftime("%Y-%m") and pm.iloc[0]["계좌 변화"] > 0:
        tasks.append(("stop", f"이번 달 매수한 계좌가 {pm.iloc[0]['활동 계좌'] - pm.iloc[0]['계좌 변화']}개 → {pm.iloc[0]['활동 계좌']}개로 늘었어요. "
                              "계좌를 늘리는 건 원금이 1,000만 원 단위로 모였을 때만이에요."))
    if not recent.empty:
        chk = core.check_buy_principle(recent, plan["buy_target_krw"], plan["buy_max_krw"])
        if len(chk["over_hard"]):
            tasks.append(("stop", f"투자 원칙 위반 {len(chk['over_hard'])}건: 최근 2주 하루 매수가 {plan['buy_max_krw']:,}원을 넘은 날이 있어요."))
    if not journal.empty and pd.to_datetime(journal["Date"]).max() < now - pd.Timedelta(days=14):
        sync_ = load_settings(core.JOURNAL_SYNC_KEY, backend()) or {}
        synced = pd.Timestamp(sync_["at"]) if sync_.get("at") else None
        if synced is None or synced < now - pd.Timedelta(days=14):
            tasks.append(("warn", f"마지막 매매가 {pd.to_datetime(journal['Date']).max():%m/%d}이에요. 그 뒤 매매가 없었다면 괜찮아요. "
                                  "새로 사고판 게 있으면 키움 CSV를 올려 주세요 (올리면 2주 동안 이 알림이 꺼져요)."))
    # 가까운 일정
    ev = core.upcoming_events(now, days=3)
    for _, e in ev.iterrows():
        tasks.append(("info", f"{e['when']:%m/%d %H:%M} {e['일정']}{'' if e['확정'] else ' (미확정)'} · {e['메모']}"))
    # 데이터 상태
    run = load_last_run(backend())
    if run:
        ran = pd.Timestamp(run["ran_at"])
        if core.signals_job_overdue(ran, now):
            tasks.append(("warn", f"자동 점검이 {ran:%m/%d %H:%M} 이후 예정 회차를 놓쳤어요 (한국 시간 화~토 아침). 숫자가 오래됐을 수 있어요."))

    section("오늘 할 일", f"{now:%m월 %d일 %H:%M} 기준. 행동이 필요한 것만 모았어요.")
    if not tasks:
        st.success("오늘은 따로 할 일이 없어요. 차트를 덜 보는 것도 전략이에요.", icon=":material/self_improvement:")
    for kind, text in tasks:
        icon = {"stop": ":material/priority_high:", "warn": ":material/schedule:", "info": ":material/info:"}[kind]
        (st.error if kind == "stop" else st.warning if kind == "warn" else st.info)(text, icon=icon)

    try:
        render_scenario(plan, ins, now, fx)
    except Exception as exc:
        LOGGER.exception("시나리오 관제 실패")
        st.warning(f"시나리오 관제를 그리지 못했어요: {exc}")

    try:
        s2_ = (load_check_inputs().get("us2y") if load_check_inputs().get("us2y") is not None else load_fred(core.FRED_SERIES["us2y"]))
        t2_ = core.two_year_peak(s2_) if s2_ is not None else None
        if t2_:
            st.caption(f"미국 2년물 금리 {t2_['current']:.2f}% · 6개월 고점 {t2_['peak']:.2f}%({t2_['peak_date']:%m/%d})보다 "
                       f"{t2_['drop']:.2f}%p 아래 → **{t2_['state']}** (참고 지표 · 시장 레이더에 자세히)")
    except Exception as exc:
        LOGGER.warning("2년물 금리 표시 실패: %s", exc)
    try:
        chk_ = load_settings("long_slot_check", backend()) or {}
        if chk_:
            rg_, why_ = core.long_slot_regime(chk_)
            st.info(f"장기 칸 추천: 지금은 **{core.LONG_MIX_LABEL[rg_]}** ({rg_}) — {why_} 새 세트를 만들 때 이 추천으로 나눠요.",
                    icon=":material/pie_chart:")
        for w_ in [x for x in chk_.get("warn") or [] if not str(x).startswith("주의")]:
            st.warning(f"장기 칸 검증: {w_}", icon=":material/monitoring:")
    except Exception as exc:
        LOGGER.warning("장기 칸 검증 읽기 실패: %s", exc)

    try:
        if now.year >= 2027:            # 자금 v1 안전장치는 2027년 이익부터 (2026년 세금은 12월 손실 확정으로 정리)
            tb = tax_basis(journal, "fifo")
            if tb is not None:
                g_ = core.tax_year_summary(tb[0], now.year)["gain"] + float(plan.get("realized_toss_krw", 0) or 0)
                est = max(0.0, g_ - core.TAX["deduction_krw"]) * core.TAX["rate"]
                hh = {**core.H_DEFAULT, **(plan.get(core.H_KEY) or {})}
                al = core.tax_cover_alert(est, hh["reserve_cash_krw"])
                if al:
                    st.warning(f"올해 예상 세금 {al['tax']:,.0f}원이 대기금 현금 {al['cash']:,.0f}원보다 많아요. "
                               f"차이 {al['gap']:,.0f}원을 미리 떼어 원화 파킹에 두세요 (자금 규칙 9번).", icon=":material/savings:")
    except Exception as exc:
        LOGGER.warning("세금 안전장치 계산 실패: %s", exc)

    try:
        render_recovery_goal(plan, journal, now)
    except Exception as exc:
        LOGGER.exception("되찾을 목표 실패")
        st.warning(f"되찾을 목표를 그리지 못했어요: {exc}")

    section("지금 상태")
    c = st.columns(4)
    if soxl:
        c[0].metric("SOXL", f"${soxl[0]:.2f}", f"{soxl[1]:+.1f}%", border=True)
    pos, _ = load_arena(backend())
    if not pos.empty:
        v1 = pos[(pos["ticker"] == "SOXL") & (pos["player"] == "rule_v1")].sort_values("week")
        if not v1.empty:
            c[1].metric("규칙 v1 (SOXL)", "보유" if float(v1["position"].iloc[-1]) >= 0.5 else "쉬는 중",
                        f"{str(v1['week'].iloc[-1])[:10]} 주", delta_color="off", delta_arrow="off", border=True)
    champ_p = load_champion_state(backend())["champion"]["player"]
    c[2].metric("경기장 챔피언", core.player_label(champ_p), border=True)
    if port:
        c[3].metric("토스 테마", f"{port.get('lead') or '—'} · {port.get('rising') or '—'}",
                    "주도 · 떠오르는", delta_color="off", delta_arrow="off", border=True)

    section("이번 주 일정 (한국 시간)")
    ev = core.upcoming_events(now, days=10)
    if ev.empty:
        st.caption("가까운 일정이 없어요.")
    else:
        st.dataframe(pd.DataFrame({"날짜": ev["when"].dt.strftime("%m/%d %H:%M"), "일정": ev["일정"],
                                   "확정": ev["확정"].map({True: "확정", False: "미확정"})}), hide_index=True, width="stretch")

    section("지금까지 데이터가 알려준 것", "실제 기록과 백테스트에서 나온 교훈이에요. 매일 아침 숫자가 갱신돼요.")
    lessons = []
    if ins.get("beat_share") is not None:
        lessons.append(f"**신호만 믿고 사면 안 돼요.** 매수 신호가 '평소'보다 나았던 종목은 최근 2년 검증 구간에서 {ins['beat_share']:.0f}%뿐이에요. (연구실)")
    rb = ins.get("rebound") or {}
    if rb.get("reversal_share") is not None:
        lessons.append(f"**큰 반등에 흥분하지 마세요.** 1994년 이후 반도체 큰 반등 {rb['events']}건 중 추세 전환은 {rb['reversal_share']:.0f}%, "
                       f"하루 +5% 급반등만 보면 {rb.get('day5_share') or 0:.0f}%예요. (선수 경기장 → 반등 판별전)")
    if rb.get("macro"):
        m = rb["macro"]
        lessons.append(f"**흔한 거시 조건으로는 바닥을 못 맞혀요.** 금리·VIX·신용 스프레드 체크리스트는 {m['n']}건에서 '과거 확률'과 거의 같은 "
                       f"정확도였어요(차이 {m['vs_base']:+.3f}). (시장 레이더)")
    if port.get("table"):
        t = pd.DataFrame(port["table"]).set_index("id")
        if {"pf_harvest", "bm_soxl"} <= set(t.index):
            lessons.append(f"**현금 완충이 낙폭을 줄여요.** 2018년 이후 SOXL만 들고 있으면 최대 낙폭 {t.loc['bm_soxl', '최대 낙폭(%)']:.0f}%, "
                           f"SOXL 핵심 + 테마 + 현금 20% 수익 실현형은 {t.loc['pf_harvest', '최대 낙폭(%)']:.0f}%였어요. (내 포트폴리오)")
    lessons.append(f"**한 번에 많이 사지 않기.** 무한매수는 하루 {plan['buy_target_krw']:,}원, 최대 {plan['buy_max_krw']:,}원까지. "
                   "올해 손실의 핵심은 종목보다 '3배 레버리지 한 종목에 자산 대부분'이었다는 점이에요. (원칙·위험)")
    for l_ in lessons:
        st.markdown(f"- {l_}")
    if ins:
        st.caption(f"교훈 숫자 기준일 {str(ins.get('_day'))[:10]} (매일 아침 자동 점검).")
    else:
        st.caption("아직 자동 점검의 인사이트 기록이 없어요. 다음 자동 점검 뒤부터 숫자가 채워져요.")


# ==========================================================================
# 페이지: 원칙 · 위험 관리
# ==========================================================================
def render_attack_slot(fx: float) -> None:
    """자금 규칙 12번 공격 칸: TQQQ 주봉 v2 신호 · 이번 주 할 일 · 모은 돈 기록."""
    A = core.ATTACK_SLOT
    state = load_rule_state(backend())
    rules = {int(state["version"]): state["rules"], **{int(v): r for v, r in state.get("challengers", [])}}
    rule = rules.get(A["rule_version"])
    if rule is None:
        st.caption(f"규칙 v{A['rule_version']}을 찾지 못했어요.")
        return
    raw = load_signal_history(A["ticker"], A["partner"])
    if raw is None:
        st.caption(f"{A['ticker']} 데이터를 불러오지 못했어요. 잠시 뒤 다시 열어 주세요.")
        return
    sig = core.action_signals(core.complete_weeks(raw, us_asof()), rule)
    if len(sig) < 2:
        st.caption("신호를 계산할 데이터가 부족해요.")
        return
    last, prev = sig.iloc[-1], sig.iloc[-2]
    rec = load_settings("attack_slot", backend())
    cash, shares, dep = float(rec.get("cash_usd", 0) or 0), float(rec.get("shares", 0) or 0), float(rec.get("deposited_krw", 0) or 0)
    px = float(last["close"])
    todo = core.attack_slot_action(last["state"], prev["state"], cash, shares)
    acts = sig[sig["action"] != ""].tail(1)
    c = st.columns(3)
    c[0].metric(f"{A['ticker']} 주봉 v2", "켜짐" if last["state"] == "매수" else "꺼짐",
                f"{sig.index[-1]:%m/%d} 마감 기준", delta_color="off", delta_arrow="off", border=True)
    c[1].metric("마지막 신호", f"{acts.iloc[0]['action']} {acts.index[0]:%Y-%m-%d}" if not acts.empty else "—",
                border=True)
    val = (cash + shares * px) * fx
    c[2].metric("공격 칸 평가액", f"{val:,.0f}원", (f"넣은 돈 {dep:,.0f}원 · {(val / dep - 1) * 100:+.1f}%" if dep else "기록 없음"),
                delta_color="off", delta_arrow="off", border=True)
    (st.success if "매수 신호" in todo else st.warning if ("매도" in todo or "남아" in todo) else st.info)(f"이번 주 할 일: {todo}")
    with st.form("attack_slot_form"):
        f = st.columns(3)
        n_dep = f[0].number_input("지금까지 넣은 돈(원)", 0, 1_000_000_000, int(dep), 10_000)
        n_cash = f[1].number_input("모아 둔 현금(달러)", 0.0, 10_000_000.0, cash, 10.0)
        n_sh = f[2].number_input(f"{A['ticker']} 보유 주수", 0.0, 1_000_000.0, shares, 1.0)
        if st.form_submit_button("기록 저장") and backend() == "supabase":
            save_settings("attack_slot", {"cash_usd": n_cash, "shares": n_sh, "deposited_krw": n_dep,
                                          "updated": f"{pd.Timestamp.now(tz='Asia/Seoul'):%Y-%m-%d %H:%M}"})
            st.rerun()
    lo, hi = A["monthly_krw"]
    st.caption(f"자금 규칙 12번 · {A['since']}부터. 매달 {lo // 10_000}~{hi // 10_000}만 원, 세트 돈은 옮기지 않고 손실도 세트로 메우지 않아요. "
               f"신호는 금요일 미국장 마감 주봉 기준, 주문은 다음 거래일 종가(LOC). 지금 {A['ticker']} {fmt_usd(px)}. "
               "근거: 판정 장부 dca_compare (2010~ 5년 적립 중간 2.78배·손실 확률 0.7%, v2는 2010년 이후만 검증).")


def render_funding_rules() -> None:
    """자금 규칙 v1: 돈을 어디에 둘지 (매매 규칙과 따로)."""
    F = core.FUNDING_RULES
    section(f"자금 규칙 {F['version']} · {F['effective']}부터", "언제 사고팔지가 아니라, 들어온 돈을 어디에 둘지 정한 규칙이에요.")
    for i, x in enumerate(F["rules"], 1):
        st.markdown(f"{i}. {x}")
    st.caption(F["note"])


def render_ruleset() -> None:
    """고정 규칙(v2027.1) · 바꿔도 되는 조건 · 장부 기록과 지문 대조."""
    R = core.RULESET_CURRENT
    section(f"고정 규칙 {R['version']} · {R['effective']}부터", "결과를 보고 규칙을 고치지 않기 위해 버전을 붙여 고정했어요. "
            "아래 조건이 아니면 바꾸지 않아요.")
    rec = {}
    if backend() == "supabase":
        try:
            rr = core._rows(get_supabase().table(core.VERDICT_TABLE).select("*").eq("kind", "ruleset").order("day").execute())
            rec = next((x for x in rr if x.get("verdict") == R["version"]), {})
        except Exception as exc:
            LOGGER.warning("규칙 장부 읽기 실패: %s", exc)
    fp = core.ruleset_fingerprint(R)
    same = core.ruleset_matches(rec.get("payload") or {}, R) if rec else None
    c = st.columns(3)
    c[0].metric("버전", R["version"], f"{R['effective']}부터", delta_color="off", delta_arrow="off", border=True)
    c[1].metric("판정 장부 기록", "✅ 있음" if rec else "—", (str(rec.get("recorded_at", ""))[:16] + " 기록") if rec else "기록 없음",
                delta_color="off", delta_arrow="off", border=True)
    c[2].metric("코드 규칙 = 장부 규칙", "✅ 같음" if same else ("⚠️ 다름" if same is False else "—"), f"지문 {fp}",
                delta_color="off", delta_arrow="off", border=True)
    if same is False:
        st.warning("코드의 규칙이 장부에 고정한 규칙과 달라요. 바꿨다면 새 버전(v2027.2)으로 기록하고 이유를 남겨야 해요.", icon=":material/warning:")
    l, r = st.columns([3, 2])
    with l:
        st.markdown("**규칙**")
        for i, x in enumerate(R["rules"], 1):
            st.markdown(f"{i}. {x}")
    with r:
        st.markdown("**바꿔도 되는 조건 (이것뿐)**")
        for x in R["change_when"]:
            st.markdown(f"- {x}")
        st.markdown("**바꾸면 안 되는 이유**")
        st.markdown(" · ".join(f"~~{x}~~" for x in R["not_reasons"]))
    if R.get("why"):
        st.info(f"{R['version']}로 바꾼 이유: {R['why']}", icon=":material/history:")
    if len(core.RULESETS) > 1:
        with st.expander("이전 버전 · 무엇이 바뀌었나"):
            for i, old in enumerate(core.RULESETS[:-1]):
                nxt = core.RULESETS[i + 1]
                diff = [(a, b) for a, b in zip(old["rules"], nxt["rules"]) if a != b]
                st.markdown(f"**{old['version']}** ({old['effective']}부터) → **{nxt['version']}** ({nxt['effective']}부터)")
                for a, b in diff:
                    st.markdown(f"- 전: {a}\n- 후: {b}")
    st.caption("판정 장부는 지우거나 고칠 수 없어요(DB 트리거). 규칙을 바꾸면 새 버전 줄이 추가되고, 이전 기록은 그대로 남아요.")


def render_paper_vs_actual(plan: dict, journal: pd.DataFrame, fx: float, actual_total: float | None) -> None:
    """모의 세트(규칙대로만) vs 내 1세트."""
    R = core.RULESET_CURRENT
    soxl_c, qqq_c, sox_c = load_long("SOXL", "2y", False), load_long("QQQ", "2y", False), load_long("^SOX", "2y", False)
    if soxl_c is None or qqq_c is None or sox_c is None:
        st.caption("시세를 불러오지 못했어요.")
        return
    std = load_fx_std(backend())
    start = plan.get("paper_start") or core.PAPER_START
    p = core.paper_set(soxl_c["Close"], qqq_c["Close"], sox_c["Close"], std if len(std) else fx, start=start)
    if p["rows"].empty:
        st.info(f"모의 세트는 {start} 미국 장 마감 뒤 첫 거래부터 시작해요. 그때부터 규칙({R['version']})대로만 굴린 4,000만이 매일 자동으로 계산돼요.",
                icon=":material/science:")
        return
    rows, acts = p["rows"], p["actions"]
    last = acts.iloc[-1]
    m = st.columns(4)
    m[0].metric("모의 세트 (규칙대로)", f"{p['value_krw']:,.0f}원", f"{p['return'] * 100:+.1f}%", border=True)
    m[1].metric("내 1세트 (지금)", "—" if actual_total is None else f"{actual_total:,.0f}원", "넣은 돈이 다 차면 수익률 비교",
                delta_color="off", delta_arrow="off", border=True)
    m[2].metric("모의 최대 낙폭", f"{p['mdd'] * 100:.1f}%", f"익절 {p['cycles']}번", delta_color="off", delta_arrow="off", border=True)
    m[3].metric("시작", p["start"], f"{len(rows)}거래일", delta_color="off", delta_arrow="off", border=True)
    todo = []
    if last["inf_buy"]:
        todo.append(f"무한매수 SOXL {int(last['inf_buy'])}주")
    if last["inf_sell"]:
        todo.append(f"무한매수 SOXL {int(last['inf_sell'])}주 전량 익절")
    if last["res_buy"]:
        todo.append(f"대기금 SOXL {int(last['res_buy'])}주 매수")
    if last["res_sell"]:
        todo.append(f"대기금 SOXL {int(last['res_sell'])}주 전부 매도")
    if last["qqq_buy_krw"]:
        todo.append(f"QQQ {last['qqq_buy_krw']:,.0f}원")
    st.caption(f"모의 세트 마지막 거래일({last['day']}) 규칙 행동: " + (" · ".join(todo) if todo else "없음"))
    st.line_chart(rows[["합계(원)"]], height=200)
    roles, active = core.account_roles(plan)
    accs = [a for a, r_ in roles.items() if r_ == "새 사이클"]
    cmp_ = core.compare_paper_actual(p, journal, accs) if accs else {}
    if cmp_:
        st.markdown(f"**규칙대로 샀나요?** 무한매수 계좌({', '.join(accs)}) · 같은 날 {cmp_['match'] * 100:.0f}% · "
                    f"규칙 {cmp_['paper_buy']:.0f}주 / 실제 {cmp_['actual_buy']:.0f}주")
        t = cmp_["rows"].copy()
        t["같음"] = t["같음"].map({True: "✅", False: "❌"})
        st.dataframe(t.iloc[::-1], hide_index=True, width="stretch")
        st.caption("실제는 키움 매매 일지 기준이에요. CSV를 올려야 최신 매매가 반영돼요. 날짜는 일지의 매매일 기준이라 하루 차이가 날 수 있어요.")
    else:
        st.caption("12월 손절 뒤 '다시 샀음'을 체크하면 '새 사이클' 계좌의 실제 매수와 하루씩 비교해요.")


def page_principles() -> None:
    page_header("PRINCIPLES & RISK", "원칙 · 위험 관리", "나의 투자 원칙과 지키고 있는지 점검 · 키움+토스 전체 위험",
                [("재기를 위한 안전장치", GOLD)])
    plan = {**core.DEFAULT_PRINCIPLES, **load_settings(core.SETTINGS_KEY_PLAN, backend())}
    fx = fetch_usdkrw() or 1350.0
    render_ruleset()
    render_funding_rules()
    section("나의 투자 원칙")
    c = st.columns([1, 1, 2])
    tgt = c[0].number_input("무한매수 하루 매수 목표 (원)", 50_000, 2_000_000, int(plan["buy_target_krw"]), 10_000, key="pp_t")
    mx = c[1].number_input("하루 매수 최대 (원)", 50_000, 2_000_000, int(plan["buy_max_krw"]), 10_000, key="pp_m")
    extra = c[2].text_area("추가 원칙 (한 줄에 하나)", "\n".join(plan.get("extra") or []), height=110, key="pp_x",
                           placeholder="예) 3배 레버리지는 전체 자산의 50%까지\n예) 현금은 항상 20% 이상")
    if st.button("원칙 저장", type="primary", key="pp_save") and backend() == "supabase":
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, "buy_target_krw": tgt, "buy_max_krw": mx,
                                               "extra": [x.strip() for x in extra.splitlines() if x.strip()]})
        flash("투자 원칙을 저장했어요.")
        st.rerun()
    st.markdown(f"1. **무한매수는 한 계좌에서 하루 {tgt:,}원씩, 아무리 많아도 {mx:,}원을 넘기지 않는다.**")
    for i, x in enumerate(plan.get("extra") or [], start=2):
        st.markdown(f"{i}. {x}")
    snap = load_snapshot(("SOXL",))
    if "SOXL" in snap:
        q = core.buy_qty_for_budget(snap["SOXL"][0], fx, tgt, mx)
        st.info(f"오늘 SOXL ${snap['SOXL'][0]:.2f} · 환율 {fx:,.0f}원 → 원칙 안에서 하루 **{q['qty']}주** "
                f"(약 {q['krw']:,}원, 1주 {q.get('per_share_krw', 0):,}원)", icon=":material/shopping_cart:")

    section("원칙을 지키고 있나요?", "키움 매매 일지로 계좌·날짜별 하루 매수 금액을 점검해요 (그날 기준환율로 원화 환산).")
    journal, _ = load_table("trade_journal")
    std_fx = load_fx_std(backend())
    amt = core.apply_principles(core.daily_buy_amounts(journal, std_fx if len(std_fx) else fx), plan.get("principle_history"))
    if amt.empty:
        st.caption("매매 일지가 비어 있어요.")
    else:
        chk = core.check_buy_principle(amt, tgt, mx)
        m = st.columns(3)
        m[0].metric("점검한 매수일", f"{chk['days']}일", border=True)
        m[1].metric(f"{mx:,}원 넘은 날", f"{len(chk['over_hard'])}일", border=True)
        m[2].metric("원칙 지킨 비율", f"{chk['share_ok']:.0f}%", border=True)
        if len(chk["over_hard"]):
            st.dataframe(chk["over_hard"].rename(columns={"Account": "계좌", "Date": "날짜", "Ticker": "종목", "usd": "매수($)", "krw": "매수(원)"})
                         .sort_values("날짜", ascending=False).head(30), hide_index=True, width="stretch")
        st.caption(f"매매 일지 마지막 날짜: {pd.to_datetime(journal['Date']).max():%Y-%m-%d}. 12월 새 사이클부터는 이 표가 0건이어야 해요.")

    section("전체 위험 (키움 + 토스)", "레버리지 ETF가 하루에 크게 빠지면 내 전체 자산이 얼마나 줄어드는지 미리 봐요.")
    cycles = kiwoom_cycles(plan, journal)
    holdings, pset = load_portfolio(backend())
    tick = tuple(sorted({"SOXL"} | {str(t).upper() for t in holdings["ticker"]}))
    prices = {t: v[0] for t, v in load_snapshot(tick).items()}
    rows = [{"account": f"키움 {r['계좌']}", "ticker": "SOXL", "qty": float(r["보유 수량"]), "price": prices.get("SOXL", np.nan)}
            for _, r in cycles.iterrows()]
    rows += [{"account": "토스", "ticker": str(r["ticker"]).upper(), "qty": float(r["shares"]),
              "price": prices.get(str(r["ticker"]).upper(), np.nan)} for _, r in holdings.iterrows()]
    cash_usd = (float(plan.get("kiwoom_cash_krw", 0) or 0) + float(pset.get("cash_krw", 0) or 0)) / fx
    exp = core.exposure_table([r for r in rows if pd.notna(r["price"])])
    if exp.empty:
        st.caption("보유 내역이 없어요.")
        return
    total = float(exp["value"].sum()) + cash_usd
    lev_share = float(exp.loc[exp["lev"] >= 2, "value"].sum() / total * 100)
    semi_share = float(exp.loc[exp["semi"], "value"].sum() / total * 100)
    top = exp.groupby("ticker")["value"].sum().sort_values(ascending=False)
    m = st.columns(4)
    m[0].metric("전체 자산", fmt_usd(total), fmt_krw(total * fx), delta_color="off", delta_arrow="off", border=True)
    m[1].metric("레버리지(2·3배) 비중", f"{lev_share:.0f}%", border=True)
    m[2].metric("반도체 비중", f"{semi_share:.0f}%", border=True)
    m[3].metric("가장 큰 종목", f"{top.index[0]} {top.iloc[0] / total * 100:.0f}%", border=True)
    st.dataframe(core.stress_test(exp, cash=cash_usd), hide_index=True, width="stretch",
                 column_config={"예상 손실($)": st.column_config.NumberColumn(format="$%.0f"),
                                "전체 자산 대비(%)": st.column_config.NumberColumn(format="%.1f%%")})
    st.caption("하루에 기초 지수가 그만큼 빠질 때 3배 ETF는 약 3배, 2배는 2배로 빠진다고 본 대략치예요. 현금은 그대로 둬요. "
               "키움 보유는 '세금·사이클' 페이지의 계좌 표를, 현금은 아래 입력값을 써요.")
    kc = st.number_input("키움 계좌들 현금 합계 (원)", 0, 1_000_000_000, int(plan.get("kiwoom_cash_krw", 0) or 0), 100_000, key="pp_kc")
    if st.button("현금 저장", key="pp_kc_save") and backend() == "supabase":
        save_settings(core.SETTINGS_KEY_PLAN, {**plan, "kiwoom_cash_krw": kc})
        st.rerun()


# ==========================================================================
# 페이지: 세금 장부 · 무한매수 사이클
# ==========================================================================
@st.cache_data(ttl=6 * 3600, show_spinner=False)
def load_fx_history() -> pd.Series:
    df = _download("USDKRW=X", "2y", False)
    return df["Close"].dropna() if df is not None and not df.empty else pd.Series(dtype=float)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def load_fx_std(backend_name: str = "supabase") -> pd.Series:
    """서울외국환중개 기준환율(세금 기준). 없으면 빈 시리즈."""
    if backend_name != "supabase":
        return pd.Series(dtype=float)
    try:
        rows = core._rows(get_supabase().table(core.FX_STD_TABLE).select("day,usdkrw").order("day").limit(5000).execute())
        return pd.Series([float(r["usdkrw"]) for r in rows], index=pd.to_datetime([r["day"] for r in rows])).sort_index()
    except Exception as exc:
        LOGGER.warning("기준환율 불러오기 실패: %s", exc)
        return pd.Series(dtype=float)


def tax_basis(journal: pd.DataFrame, method: str = "avg"):
    """세금 기준 장부 (기준환율·결제일·수수료). 기준환율이 없으면 None."""
    fx = load_fx_std(backend())
    if fx.empty or journal is None or journal.empty:
        return None
    return core.tax_ledger(journal, fx, method, core.TAX_FEE_RATE)


def render_tax_check(plan: dict, journal: pd.DataFrame, year: int) -> None:
    """세금 검증: 계산 방식별 실현손익과 12월 필요 손절액·계좌별 매도 수량을 나란히."""
    std = load_fx_std(backend())
    with st.expander("세금 검증 · 기준환율 · 결제일 · 선입선출 vs 이동평균", expanded=False, icon=":material/fact_check:"):
        if std.empty or journal is None or journal.empty:
            st.caption("기준환율(서울외국환중개)이 아직 없어요. GitHub '세금 기준환율 수집' 작업이 평일 낮에 채워요.")
            return
        toss = float(plan.get("realized_toss_krw", 0) or 0)
        ded, rate = core.TAX["deduction_krw"], core.TAX["rate"]
        old = core.realized_by_year(journal, year, load_fx_history())
        old_k = float(old["realized_krw"].sum()) if not old.empty else 0.0
        variants = [("이전 방식 · 야후 종가 · 수수료 없음", None, None),
                    ("이동평균 · 기준환율 · 수수료 (발할라 기본)", "avg", core.TAX_FEE_RATE),
                    ("선입선출 · 기준환율 · 수수료 (키움 방식)", "fifo", core.TAX_FEE_RATE),
                    ("이동평균 · 기준환율 · 수수료 없음 (참고)", "avg", 0.0)]
        snap = load_snapshot(("SOXL",)).get("SOXL") or (np.nan,)
        price = float(snap[0])
        fx_sell = float(std.iloc[-1])
        rows, plans = [], {}
        for name, method, fee in variants:
            if method is None:
                gain = old_k
            else:
                sells, lots = core.tax_ledger(journal, std, method, fee)
                gain = core.tax_year_summary(sells, year)["gain"]
                if fee:
                    plans[method] = lots
            base = gain + toss
            need = max(0.0, base - ded)
            rows.append({"계산 방식": name, "키움 실현(원)": round(gain), "+토스(원)": round(base),
                         "세금(손절 안 하면)": round(need * rate), "필요 손절액(원)": round(need)})
        tbl = pd.DataFrame(rows)
        st.dataframe(tbl, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="localized") for c in tbl.columns if c != "계산 방식"})
        need_avg = float(tbl.loc[1, "필요 손절액(원)"])
        need_fifo = float(tbl.loc[2, "필요 손절액(원)"])
        cur = float(core.scenario_settings(plan).get("loss_krw") or 0)
        st.caption(f"기준환율 {len(std)}일 · 최근 {std.index[-1]:%Y-%m-%d} {fx_sell:,.2f}원 · 토스 {year} 실현 {toss:,.0f}원 · "
                   f"수수료 {core.TAX_FEE_RATE * 100:.4f}% (키움 양도소득 로트 실측). 손절은 공제 250만 원까지 남기고 계산했어요.")
        if pd.notna(price):
            st.markdown(f"**지금 가격 \\${price:.2f}에서 필요한 손절액만큼 팔 때 — 두 방식 나란히**")
            c = st.columns(2)
            pref = plan.get("harvest_order", core.HARVEST_ORDER_DEFAULT)
            for col, method, need, title in ((c[0], "avg", need_avg, "이동평균"), (c[1], "fifo", need_fifo, "선입선출 (키움)")):
                lots = plans.get(method)
                if lots is None:
                    continue
                if method == "avg":
                    soxl = lots[lots["Ticker"] == "SOXL"]
                    acc = soxl.assign(w=soxl["CostKRW"] * soxl["Qty"]).groupby("Account", as_index=False)[["w", "Qty"]].sum()
                    acc["CostKRW"] = acc["w"] / acc["Qty"]
                    acc["AvgUSD"] = np.nan
                    hv = core.harvest_by_account(need, acc[["Account", "Qty", "CostKRW", "AvgUSD"]], price * (1 - core.TAX_FEE_RATE),
                                                 fx_sell, prefer_partial=pref)
                    h = hv["rows"].drop(columns=["1주 손실(원)"], errors="ignore")
                else:
                    h = core.harvest_fifo(need, lots, price, fx_sell, "SOXL", core.TAX_FEE_RATE, prefer_partial=pref)
                with col:
                    st.markdown(f"**{title}** · 손절 {need:,.0f}원")
                    if not h.empty:
                        st.dataframe(h, hide_index=True, width="stretch",
                                     column_config={k: st.column_config.NumberColumn(format="localized")
                                                    for k in ("확정 손실(원)", "들어오는 돈(원)")})
                        st.caption(f"합계 {int(h['팔 주식'].sum())}주 · 손실 {h['확정 손실(원)'].sum():,.0f}원 · 현금 {h['들어오는 돈(원)'].sum():,.0f}원")
        if abs(cur - need_fifo) > 100_000:
            st.info(f"시나리오에 저장된 손절액은 {cur:,.0f}원이에요. 검증값(키움 방식 {need_fifo:,.0f}원 · 이동평균 {need_avg:,.0f}원)과 달라요. "
                    "더 큰 값으로 잡으면 어느 방식이든 세금 0원이에요.", icon=":material/info:")
            if st.button(f"손절액을 {max(need_avg, need_fifo):,.0f}원으로 바꾸기", key="tax_need_save") and backend() == "supabase":
                sc = {**(plan.get(core.SCENARIO_KEY) or {}), "loss_krw": round(max(need_avg, need_fifo))}
                save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.SCENARIO_KEY: sc})
                flash("12월 손절액을 검증값으로 바꿨어요.")
                st.rerun()
        st.markdown("**원장 대조 · 키움 '해외주식 양도소득' 파일과 줄 단위 비교**")
        kstore = load_settings("kiwoom_tax_rows", backend())
        up = st.file_uploader("키움 양도소득 내역 CSV (계좌별, 파일명에 계좌 4자리)", type=["csv"], accept_multiple_files=True,
                              key="ktax_files")
        if up and st.button("대조하기·저장", key="ktax_save") and backend() == "supabase":
            import re as _re
            frames = []
            for f in up:
                mm = _re.findall(r"(\d{4})", f.name)
                frames.append(core.parse_kiwoom_tax_csv(f.getvalue(), mm[-1] if mm else "?"))
            new = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
            old = pd.DataFrame(kstore.get("rows") or [])
            allk = pd.concat([old, new], ignore_index=True).drop_duplicates() if not old.empty else new
            save_settings("kiwoom_tax_rows", {"rows": allk.to_dict("records")})
            flash(f"키움 양도소득 {len(new)}줄을 저장했어요.")
            st.rerun()
        krows = pd.DataFrame(kstore.get("rows") or [])
        if krows.empty:
            st.caption("키움 앱 → 해외주식 → 양도소득세(양도소득 내역) 화면을 계좌별 CSV로 내려받아 올리면, 로트·환율·손익을 줄마다 맞춰 봐요.")
        else:
            rc = core.reconcile_tax(krows, journal, std, core.TAX_FEE_RATE)
            c = st.columns(3)
            c[0].metric("로트 일치", f"{rc['lot_ok']}/{rc['lots']}", border=True)
            c[1].metric("기준환율 일치", f"{rc['fx_ok']}/{rc['fx_n']}", border=True)
            c[2].metric("손익 차이 (대조한 줄 합)", f"{rc['gain_v'] - rc['gain_kw']:+,.0f}원",
                        f"키움 {rc['gain_kw']:,.0f} · 발할라 {rc['gain_v']:,.0f}", delta_color="off", delta_arrow="off", border=True)
            bad = rc["rows"][(rc["rows"]["로트"] != "✅") | (rc["rows"]["환율"] != "✅")]
            if len(bad):
                st.dataframe(bad, hide_index=True, width="stretch")
                st.caption("⚠️ 수량 다름이 파일 마지막 줄뿐이면 키움 내보내기가 30줄에서 잘린 거예요(나머지는 다음 쪽).")
            st.caption(f"대조한 키움 줄 {len(krows)}개 · 손익 차이는 수수료를 0.25%로 가정해서 생긴 몇백 원 수준이면 정상이에요.")
        st.caption("✅ 외부 확인: ① 키움 앱 '해외주식 양도소득세 조회'(2026)의 실현손익이 '선입선출' 줄과 맞는지, "
                   "② 서울외국환중개 기준환율 화면의 결제일 환율, ③ 2027년 5월 홈택스 신고 결과. "
                   "⚠️ 추정: 일지 날짜를 결제일로 봤어요(키움 거래내역 '거래일자' = 국내 결제일). 키움 화면의 결제일로 확인하세요.")


def journal_realized(journal: pd.DataFrame, year: int) -> tuple[pd.DataFrame, float]:
    """매매 일지로 키움 그해 실현 손익(원). 서울외국환중개 기준환율·결제일·수수료(필요경비) 기준, 없으면 야후 환율."""
    tb = tax_basis(journal)
    if tb is not None:
        real = core.realized_from_ledger(tb[0], year)
        return real, float(real["realized_krw"].sum()) if not real.empty else 0.0
    real = core.realized_by_year(journal, year, load_fx_history())
    if real.empty:
        return real, 0.0
    tot = real["realized_krw"].sum()           # 해외주식 양도세는 종목 전체 합산 (SOXL + FNGU 등)
    if pd.isna(tot):
        tot = real["realized_usd"].sum() * (fetch_usdkrw() or 1350.0)
    return real, float(tot)


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def load_closes(tickers: tuple[str, ...]) -> dict[str, pd.Series]:
    out = {}
    for t in tickers:
        df = _download(t, "10y", False)
        if df is not None and not df.empty:
            out[t] = df["Close"].dropna()
    return out


def save_cashflow_files(files, account: str = "", quiet: bool = False) -> int:
    """키움 거래내역 CSV의 입출금 줄 → 설정 'cashflows'에 저장(중복 제거). 새로 더한 줄 수를 돌려줘요."""
    store = load_settings(core.CASHFLOW_KEY, backend())
    old_rows = store.get("rows") or []
    flows, bals = [], {}
    for f in files:
        df, bal, stats = core.parse_kiwoom_cashflows(f.getvalue(), f.name, account)
        if stats["format"] is None:
            continue
        acc = core.cash_account_tag(f.name, account)
        bals = core.merge_balances(bals, {acc: bal})
        if not df.empty:
            flows.append(df)
        if not quiet:
            st.caption(f"{f.name} → 계좌 {acc}: 입출금 {stats['rows']}줄 · 잔고 {bal.get('date', '—')}")
    if not flows and not bals:
        return 0
    new = pd.concat(flows, ignore_index=True) if flows else pd.DataFrame(columns=core.CASHFLOW_COLS)
    merged = core.merge_cashflows(old_rows, new)
    save_settings(core.CASHFLOW_KEY, {"rows": merged.to_dict("records"),
                                      "balances": core.merge_balances(store.get("balances"), bals)})
    return len(merged) - len(old_rows)


def render_principal(journal: pd.DataFrame) -> None:
    """원금 대비 손익: 키움 거래내역의 실제 입금·출금으로 계좌별 순원금을 세고 지금 평가액과 비교."""
    st.markdown("#### 원금 대비 손익 (실제 넣고 뺀 돈 기준)")
    store = load_settings(core.CASHFLOW_KEY, backend())
    with st.expander("거래내역 CSV 올리기 (입출금 포함)", expanded=not store.get("rows"), icon=":material/upload_file:"):
        files = st.file_uploader("키움 '거래내역' CSV (여러 계좌·여러 해 한꺼번에 가능)", type=["csv"],
                                 accept_multiple_files=True, key="cash_files")
        acc = st.text_input("계좌 (선택)", key="cash_acc", placeholder="비우면 파일명 앞 4자리 (16820101.csv → 1682)")
        st.caption("같은 파일을 다시 올려도 두 번 세지 않아요. 매매 줄도 함께 일지에 넣으려면 사이드바 '키움 CSV 동기화'에 같은 파일을 올리세요.")
        if st.button("입출금 계산·저장", type="primary", disabled=not files, key="cash_save") and backend() == "supabase":
            n = save_cashflow_files(files, acc)
            flash(f"입출금 {n:+,}줄을 저장했어요.")
            st.rerun()
    rows = store.get("rows") or []
    if not rows:
        st.caption("아직 입출금 기록이 없어요. 위에 거래내역 CSV를 올리면 계좌별 원금이 자동으로 계산돼요.")
        return
    flows = pd.DataFrame(rows, columns=core.CASHFLOW_COLS)
    balances = store.get("balances") or {}
    fx_now = fetch_usdkrw() or 1350.0
    fx_hist = load_fx_history()
    pos = core.positions_by_account(journal) if journal is not None and not journal.empty else pd.DataFrame()
    stock = {}
    if not pos.empty:
        pos = pos[pos["Qty"] > 1e-9]
        snap = load_snapshot(tuple(sorted(set(pos["Ticker"])))) if len(pos) else {}
        for _, r in pos.iterrows():
            px = (snap.get(r["Ticker"]) or (np.nan,))[0]
            if pd.notna(px):
                stock[str(r["Account"])] = stock.get(str(r["Account"]), 0.0) + float(r["Qty"]) * float(px) * fx_now
    tbl = core.principal_table(flows, balances, stock, fx_now, fx_hist)
    for c in ["넣은 돈", "뺀 돈", "계좌 간 이동", "순원금", "주식 평가", "현금", "지금 평가", "손익"]:
        tbl[c] = tbl[c].round(0)
    tot = tbl[["넣은 돈", "뺀 돈", "순원금", "주식 평가", "현금", "지금 평가", "손익"]].sum()
    pct = tot["손익"] / tot["순원금"] * 100 if tot["순원금"] > 0 else np.nan
    m = st.columns(4)
    m[0].metric("순원금 (넣은 돈 − 뺀 돈)", fmt_krw(tot["순원금"]),
                f"입금 {fmt_krw(tot['넣은 돈'])} · 출금 {fmt_krw(tot['뺀 돈'])}", delta_color="off", delta_arrow="off", border=True)
    m[1].metric("지금 평가", fmt_krw(tot["지금 평가"]), f"주식 {fmt_krw(tot['주식 평가'])} · 현금 {fmt_krw(tot['현금'])}",
                delta_color="off", delta_arrow="off", border=True)
    m[2].metric("원금 대비 손익", fmt_krw(tot["손익"]), f"{pct:+.1f}%" if pd.notna(pct) else None, border=True)
    m[3].metric("돈 넣은 계좌", f"{int((tbl['순원금'] > 0).sum())}개", f"환율 {fx_now:,.0f}원", delta_color="off",
                delta_arrow="off", border=True)
    money = {c: st.column_config.NumberColumn(format="localized") for c in
             ["넣은 돈", "뺀 돈", "계좌 간 이동", "순원금", "주식 평가", "현금", "지금 평가", "손익"]}
    st.dataframe(tbl.drop(columns=["_early_out"]), hide_index=True, width="stretch",
                 column_config={**money, "손익률(%)": st.column_config.NumberColumn(format="%+.1f%%")})
    yt = core.principal_by_year(flows, fx_hist, fx_now).round(0)
    with st.expander("연도별 입금·출금", expanded=False):
        st.dataframe(yt, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="localized") for c in yt.columns if c != "연도"})
        st.dataframe(flows[flows["Kind"] != "기타"].sort_values(["Date", "Time"]), hide_index=True, width="stretch")
    early = tbl.loc[tbl["_early_out"], "계좌"].tolist()
    last = max((b.get("date", "") for b in balances.values()), default="")
    notes = [f"현금은 파일 마지막 잔고({last}) 기준이에요. 그 뒤에 넣거나 뺀 돈은 최신 거래내역을 올려야 원금·현금에 반영돼요.",
             "외부 입금(지급결제·오픈뱅킹)과 출금(이체·오픈뱅킹·토스)만 원금으로 세요. 계좌끼리 옮긴 돈은 '계좌 간 이동'(달러는 그날 환율), "
             "이자·배당·세금·환전정산은 원금이 아니라 손익이에요.",
             "주식 평가는 매매 일지 보유 수량 × 지금 가격 × 지금 환율이에요."]
    if early:
        notes.append(f"{', '.join(early)} 계좌는 파일 첫 입금보다 출금이 먼저예요 — 파일 시작 전부터 있던 돈이 있어서 실제 원금은 조금 더 많아요. "
                     "더 이전 해 거래내역을 올리면 정확해져요.")
    st.caption(" ".join(notes))
    st.divider()


def render_principle_watch(plan: dict, journal: pd.DataFrame) -> None:
    """성적표 맨 위: 월별 원칙 준수율 · 계좌 수 증가 경고."""
    tgt, mx = float(plan["buy_target_krw"]), float(plan["buy_max_krw"])
    std = load_fx_std(backend())
    amt = core.apply_principles(core.daily_buy_amounts(journal, std if len(std) else (fetch_usdkrw() or 1350.0)), plan.get("principle_history"))
    pm = core.principle_monthly(amt, tgt, mx)
    st.markdown("#### 원칙 감시 · 월별 준수율")
    if pm.empty:
        st.caption("매수 기록이 없어요.")
        return
    last = pm.iloc[0]
    allc = (pm["매수일"] * pm["준수율(%)"]).sum() / pm["매수일"].sum()
    worst = pm.loc[pm["준수율(%)"].idxmin()]
    m = st.columns(4)
    m[0].metric(f"최근 매수 달 ({last['월']})", f"{last['준수율(%)']:.0f}%", f"매수일 {last['매수일']} · 계좌 {last['활동 계좌']}개",
                delta_color="off", delta_arrow="off", border=True)
    m[1].metric("전체 준수율", f"{allc:.0f}%", f"{int(pm['매수일'].sum())}매수일", delta_color="off", delta_arrow="off", border=True)
    m[2].metric("가장 나빴던 달", f"{worst['월']}", f"{worst['준수율(%)']:.0f}% · 계좌 {worst['활동 계좌']}개", delta_color="off",
                delta_arrow="off", border=True)
    m[3].metric("계좌가 늘어난 달", f"{int((pm['계좌 변화'] > 0).sum())}번", "늘린 달은 경고 칸에 표시", delta_color="off",
                delta_arrow="off", border=True)
    def _hl(row):
        bad = row["준수율(%)"] < 80 or row["계좌 변화"] > 0
        return ["background-color: rgba(220,60,60,.18)" if bad else ""] * len(row)
    st.dataframe(pm.style.apply(_hl, axis=1).format({"준수율(%)": "{:.1f}", "계좌당 하루 평균(원)": "{:,.0f}", "하루 합계 평균(원)": "{:,.0f}"}),
                 hide_index=True, width="stretch")
    st.caption(f"준수 = 계좌별 하루 매수가 그날 원칙의 최대 이하 (2026-11까지 30만 · 2026-12부터 H안 20만, 지금 원칙 목표 {tgt:,.0f} · 최대 {mx:,.0f}원). "
               "1주가 하루 목표보다 비싸 건너뛰며 산 날, 그리고 적립 방식 기간(2026-12~)에 적립금으로 하루 최대를 넘겨 산 날은 그 계좌의 최근 5거래일 평균으로 채점해요. "
               "금액은 그날 서울외국환중개 기준환율로 환산했어요. "
               "빨간 줄 = 준수율 80% 미만이거나 계좌 수가 늘어난 달. ✅ 외부 확인: 키움 '해외주식 체결내역'의 일별 매수 금액.")
    st.divider()


def render_performance(plan: dict, journal: pd.DataFrame) -> None:
    """연도별·월별 성적표 + 피드백 + 연도 목표 (키움 매매 일지 기준)."""
    if journal is None or journal.empty:
        st.info("매매 일지가 없어요. '매매 일지' 페이지에서 키움 체결 내역을 올려 주세요.")
        return
    j = journal.copy()
    j["Ticker"] = j["Ticker"].astype(str).str.upper()
    render_principle_watch(plan, j)
    tick = tuple(sorted(set(j["Ticker"]) | {"SOXX", "QQQ"}))
    closes = load_closes(tick)
    book = core.daily_book(j, closes)
    if book.empty:
        st.info("시세를 불러오지 못했어요. 잠시 뒤 새로고침하세요.")
        return
    fx_hist = load_fx_history()
    fx_now = fetch_usdkrw() or 1350.0
    bench = {k: closes[k] for k in ("SOXX", "QQQ") if k in closes}
    months = core.period_table(book, "ME", bench)
    years_tbl = core.period_table(book, "YE", bench)
    sells, cycles = core.trade_events(j, fx_hist)
    years = sorted({int(x[:4]) for x in months["기간"]}, reverse=True)
    year = st.selectbox("연도", years, key="pf_year")
    ym = months[months["기간"].str.startswith(str(year))]
    yr = years_tbl[years_tbl["기간"] == str(year)]
    chain = float(yr["수익률(%)"].iloc[0]) if len(yr) and pd.notna(yr["수익률(%)"].iloc[0]) else np.nan
    real_krw = float(sells.loc[sells["date"].dt.year == year, "krw"].sum()) if not sells.empty else 0.0
    jy = j[j["Date"].astype(str).str.startswith(str(year))]
    std_fx = load_fx_std(backend())
    prin = core.check_buy_principle(core.apply_principles(core.daily_buy_amounts(jy, std_fx if len(std_fx) else fx_now),
                                                          plan.get("principle_history")),
                                    float(plan["buy_target_krw"]), float(plan["buy_max_krw"]))
    cy = cycles[cycles["시작"].str.startswith(str(year))] if not cycles.empty else cycles
    done = cy[cy["끝"] != "진행 중"] if not cy.empty else cy

    pnl = float(yr["손익($)"].iloc[0]) if len(yr) else np.nan
    m = st.columns(4)
    m[0].metric(f"{year}년 손익 (실현+평가)", fmt_usd(pnl) if pd.notna(pnl) else "—", fmt_krw(pnl * fx_now) if pd.notna(pnl) else None,
                delta_color="off", delta_arrow="off", border=True)
    m[1].metric("연 수익률 (평균 투입 원가 대비)", f"{chain:+.1f}%" if pd.notna(chain) else "—",
                (f"SOXX {yr['SOXX(%)'].iloc[0]:+.1f}% · QQQ {yr['QQQ(%)'].iloc[0]:+.1f}%" if len(yr) and "SOXX(%)" in yr and pd.notna(yr["SOXX(%)"].iloc[0]) else None),
                delta_color="off", delta_arrow="off", border=True)
    m[2].metric("실현 이익 (세금 기준)", f"{real_krw:,.0f}원", border=True)
    m[3].metric("최악 평가손실", f"{ym['최악 평가손실(%)'].min():.1f}%" if len(ym) else "—", border=True)
    m = st.columns(4)
    m[0].metric("하루 매수 원칙 준수율", f"{prin['share_ok']:.0f}%" if prin["days"] else "—",
                f"매수일 {prin['days']}일" if prin["days"] else None, delta_color="off", delta_arrow="off", border=True)
    m[1].metric("시작한 사이클", f"{len(cy)}개", border=True)
    m[2].metric("완주한 사이클", f"{len(done)}개", f"평균 {done['기간(일)'].mean():.0f}일" if len(done) else None,
                delta_color="off", delta_arrow="off", border=True)
    m[3].metric("완주 평균 수익률", f"{done['수익률(%)'].mean():+.1f}%" if len(done) else "—", border=True)

    st.markdown("**피드백**")
    for n in core.feedback_notes(months, cycles, prin, year):
        st.markdown("- " + n.replace("$", "\\$"))

    st.markdown("**월별 성적**")
    if len(ym):
        chart = ym.set_index("기간")[["손익($)"]]
        st.bar_chart(chart, height=220)
        st.dataframe(ym, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%+.1f%%") for c in ym.columns if c.endswith("(%)")})
    st.markdown("**연도별 성적**")
    st.dataframe(years_tbl, hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="%+.1f%%") for c in years_tbl.columns if c.endswith("(%)")})
    with st.expander(f"{year}년 사이클 기록 ({len(cy)}개)", expanded=False):
        if len(cy):
            st.dataframe(cy, hide_index=True, width="stretch")

    st.markdown("**연도 목표**")
    goals = (plan.get(core.GOALS_KEY) or {})
    gy = goals.get(str(year)) or {}
    if gy:
        rows = []
        if gy.get("ret_pct") is not None:
            rows.append({"목표": "수익률", "목표값": f"{gy['ret_pct']:+.0f}%", "지금": f"{chain:+.1f}%" if pd.notna(chain) else "—",
                         "상태": "✅" if pd.notna(chain) and chain >= gy["ret_pct"] else "⏳"})
        if gy.get("amount_krw"):
            cur = pnl * fx_now if pd.notna(pnl) else np.nan
            rows.append({"목표": "수익 금액", "목표값": f"{gy['amount_krw']:,.0f}원", "지금": f"{cur:,.0f}원" if pd.notna(cur) else "—",
                         "상태": "✅" if pd.notna(cur) and cur >= gy["amount_krw"] else "⏳"})
        if gy.get("compliance"):
            rows.append({"목표": "원칙 준수율", "목표값": f"{gy['compliance']:.0f}% 이상",
                         "지금": f"{prin['share_ok']:.0f}%" if prin["days"] else "—",
                         "상태": "✅" if prin["days"] and prin["share_ok"] >= gy["compliance"] else "⚠️"})
        if gy.get("mdd"):
            w = ym["최악 평가손실(%)"].min() if len(ym) else np.nan
            rows.append({"목표": "최악 평가손실 한도", "목표값": f"{-abs(gy['mdd']):.0f}% 이내", "지금": f"{w:.1f}%" if pd.notna(w) else "—",
                         "상태": "✅" if pd.notna(w) and w >= -abs(gy["mdd"]) else "⚠️"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    else:
        st.caption(f"{year}년 목표가 아직 없어요. 아래에서 정하면 매달 진행률을 보여 줘요.")
    with st.expander("목표 정하기 · 고치기", expanded=False):
        gyear = st.number_input("목표 연도", 2024, 2035, max(years[0], now_kst().year), 1, key="gl_year")
        cur = goals.get(str(gyear)) or {}
        f = st.columns(4)
        g_ret = f[0].number_input("수익률 목표(%)", -100.0, 1000.0, float(cur.get("ret_pct", 20.0)), 5.0, key="gl_ret")
        g_amt = f[1].number_input("수익 금액 목표(원)", 0, 10_000_000_000, int(cur.get("amount_krw", 0)), 1_000_000, key="gl_amt")
        g_cmp = f[2].number_input("원칙 준수율 목표(%)", 0, 100, int(cur.get("compliance", 90)), 5, key="gl_cmp")
        g_mdd = f[3].number_input("최악 평가손실 한도(%)", 0, 100, int(cur.get("mdd", 40)), 5, key="gl_mdd")
        st.caption("결과 목표(수익률·금액)는 시장에 좌우돼요. 과정 목표(원칙 준수율·손실 한도)는 내가 통제할 수 있어서 함께 두는 게 좋아요.")
        if st.button("목표 저장", type="primary", key="gl_save") and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, core.GOALS_KEY: {**goals, str(int(gyear)): {
                "ret_pct": g_ret, "amount_krw": g_amt, "compliance": g_cmp, "mdd": g_mdd}}})
            flash(f"{int(gyear)}년 목표를 저장했어요.")
            st.rerun()
    st.caption("키움 매매 일지 기준(토스는 아직 일지에 없음). 손익 = 평가액 변화 − 순투입이라 팔지 않은 손실도 포함돼요. "
               "수익률은 그 기간 손익 ÷ 평균 투입 원가(돈이 실제로 들어가 있던 규모)예요. "
               "일지 시작 전에 산 주식은 원가를 몰라서 빠져요 — 작년 내역을 올리면 정확해져요. 환율은 실현 이익(세금 기준)에만 날짜별로 써요.")


def page_ledger() -> None:
    page_header("TAX & CYCLES", "세금 · 사이클", "무한매수 계좌별 사이클 관리 · 올해 해외주식 양도세와 12월 손실 실현 계산",
                [("세금은 참고용 · 최종 확인은 증권사", GOLD)])
    plan = {**core.DEFAULT_PRINCIPLES, **load_settings(core.SETTINGS_KEY_PLAN, backend())}
    fx = fetch_usdkrw() or 1350.0
    journal, _ = load_table("trade_journal")
    price = (load_snapshot(("SOXL",)).get("SOXL") or (np.nan,))[0]
    t1, t2, t3 = st.tabs(["무한매수 사이클", "세금 장부 · 12월 손실 실현", "연도별 성적 · 목표"])
    with t3:
        try:
            render_principal(journal)
        except Exception as exc:
            LOGGER.exception("원금 계산 실패")
            st.warning(f"원금 대비 손익을 그리지 못했어요: {exc}")
        try:
            render_performance(plan, journal)
        except Exception as exc:
            LOGGER.exception("성적표 실패")
            st.warning(f"성적표를 그리지 못했어요: {exc}")
    with t1:
        st.caption("계좌마다 기법·보유 수량·평단·회차·예산을 적어 두면 목표가와 남은 회차를 계산해요. 처음에는 매매 일지로 채웠어요 "
                   "(일지가 멈춘 뒤 거래는 직접 고쳐 주세요). 기법: ①=40분할 +10% 전량 익절, ②=V2 별지점, ④=V2+쿼터 손절+200일선.")
        cyc = kiwoom_cycles(plan, journal)
        edited = st.data_editor(cyc, num_rows="dynamic", width="stretch", key="cyc_editor",
                                column_config={"기법": st.column_config.SelectboxColumn(options=list(core.CYCLE_METHODS)),
                                               "평단($)": st.column_config.NumberColumn(format="%.2f"),
                                               "예산(원)": st.column_config.NumberColumn(format="%d"),
                                               "1회 매수(원)": st.column_config.NumberColumn(format="%d")})
        if st.button("계좌 표 저장", type="primary", key="cyc_save") and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, "cycles": edited.dropna(subset=["계좌"]).to_dict("records")})
            flash("무한매수 계좌 표를 저장했어요.")
            st.rerun()
        roles_, roles_on = core.account_roles(plan)
        if pd.notna(price) and not edited.empty:
            rows = []
            for _, r in edited.dropna(subset=["계좌"]).iterrows():
                unit = float(r.get("1회 매수(원)") or plan["buy_target_krw"])
                stt = core.cycle_status(float(r["보유 수량"] or 0), float(r["평단($)"] or 0), float(r["회차"] or 0), price,
                                        str(r.get("기법") or "①"), float(r.get("예산(원)") or 0), unit, fx)
                pr_ = next((h for h in (plan.get("principle_history") or core.PRINCIPLE_HISTORY_DEFAULT)
                            if float(h["target"]) == unit), {"max": plan["buy_max_krw"]})   # 그 사이클이 시작된 때의 원칙
                mx_ = float(pr_["max"])
                q = core.buy_qty_for_budget(price, fx, min(unit, mx_), mx_)
                over = " ⚠️원칙 초과" if unit > mx_ else ""
                role = roles_.get(str(r["계좌"]), "무한매수") if roles_on else "무한매수"
                cb = core.carry_buy(price, fx, unit, journal, str(r["계좌"]), now_kst().date(), hard=mx_,
                                    always=bool(pr_.get("carry")), budget=float(r.get("예산(원)") or 0) or None)
                todo = ((cb["text"] if cb else f"{q['qty']}주 (≈{q['krw']:,}원){over}") if role in ("무한매수", "새 사이클")
                        else ("회복 · 사지 않음 (단계 정리만)" if role == "회복" else "빈 계좌 · 대기"))
                rows.append({"계좌": r["계좌"], "역할": role, "기법": r.get("기법"), **stt, "오늘 살 수량": todo})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                         column_config={"투입(원)": st.column_config.NumberColumn(format="%d"),
                                        "남은 예산(원)": st.column_config.NumberColumn(format="%d")})
            st.caption(f"SOXL ${price:.2f} · 환율 {fx:,.0f}원. 목표가는 ①이면 평단 +10%, V2형은 별지점(평단 × (1.10 − 회차/200))도 함께 봐요. "
                       f"오늘 살 수량은 그 사이클을 시작한 때의 원칙 안에서 계산해요 (지금 계좌들 25만·최대 30만, 12월 새 사이클부터 "
                       f"{plan['buy_target_krw']:,}원 적립·최대 {plan['buy_max_krw']:,}원).")
        try:
            render_roles(plan, journal, price, fx)
        except Exception as exc:
            LOGGER.exception("계좌 구조 실패")
            st.warning(f"2027 계좌 구조를 그리지 못했어요: {exc}")
    with t2:
        year = now_kst().year
        try:
            render_checklist(plan, journal, year)
        except Exception as exc:
            LOGGER.warning("체크리스트 실패: %s", exc)
        real, kiwoom_krw_j = journal_realized(journal, year)
        kiwoom_usd = float(real["realized_usd"].sum()) if not real.empty else 0.0
        soxl_r = real
        last_day = str(journal["Date"].max())[:10] if not journal.empty else "—"
        st.markdown(f"**매매 일지로 계산한 키움 {year}년 실현 손익 (전 종목): {kiwoom_krw_j:,.0f}원** (\\${kiwoom_usd:,.0f}) "
                    "· 서울외국환중개 기준환율(결제일)로 원가·매도액을 원화로 바꾸고 수수료를 필요경비로 뺐어요 (이동평균).")
        try:
            render_tax_check(plan, journal, year)
        except Exception as exc:
            LOGGER.exception("세금 검증 실패")
            st.warning(f"세금 검증을 그리지 못했어요: {exc}")
        if not soxl_r.empty:
            show = soxl_r.rename(columns={"Account": "계좌", "realized_usd": "실현($)", "realized_krw": "실현(원)", "sells": "매도 횟수",
                                          "oversold": "일지에 없는 매도(주)", "first": "일지 시작", "last": "일지 끝", "Ticker": "종목"})
            st.dataframe(show, hide_index=True, width="stretch",
                         column_config={"실현(원)": st.column_config.NumberColumn(format="%d"),
                                        "실현($)": st.column_config.NumberColumn(format="%.2f")})
        warn = []
        if last_day < f"{year}-11-01":
            warn.append(f"일지가 {last_day}에서 끝나요. 그 뒤에 판 게 있으면 빠져 있어요 (마지막 매도 이후 매수만 했다면 괜찮아요).")
        if not soxl_r.empty and float(soxl_r["oversold"].sum()) > 0:
            warn.append(f"일지에 없는 주식을 판 기록이 {soxl_r['oversold'].sum():,.0f}주 있어요. 일지 시작일 이전(작년)에 산 주식을 올해 판 경우라 "
                        "그만큼 원가가 빠져 실현 이익이 실제와 달라요. 작년 매매 내역도 올리면 정확해져요.")
        for w in warn:
            st.warning(w, icon=":material/warning:")
        st.caption("저장한 값이 없으면 이 계산값을 기본으로 써요. 증권사 '양도소득 예상' 숫자가 있으면 그게 가장 정확해요.")
        c = st.columns(3)
        k_in = c[0].number_input("키움 올해 실현 이익 (원)", -1_000_000_000, 1_000_000_000,
                                 int(plan.get("realized_kiwoom_krw", round(kiwoom_krw_j))), 100_000, key="tx_k")
        t_in = c[1].number_input("토스 올해 실현 이익 (원)", -1_000_000_000, 1_000_000_000,
                                 int(plan.get("realized_toss_krw", 0) or 0), 100_000, key="tx_t")
        if c[2].button("저장", key="tx_save") and backend() == "supabase":
            save_settings(core.SETTINGS_KEY_PLAN, {**plan, "realized_kiwoom_krw": k_in, "realized_toss_krw": t_in})
            st.rerun()
        cyc = kiwoom_cycles(plan, journal).rename(columns={"계좌": "Account", "보유 수량": "Qty", "평단($)": "Avg"})
        hp = core.harvest_plan(k_in + t_in, cyc[["Account", "Qty", "Avg"]], price, fx)
        m = st.columns(4)
        m[0].metric("올해 실현 이익 합계", f"{hp['realized_krw']:,.0f}원", border=True)
        m[1].metric("공제 뒤 과세 대상", f"{hp['taxable_krw']:,.0f}원", f"공제 {core.TAX['deduction_krw']:,}원", delta_color="off",
                    delta_arrow="off", border=True)
        m[2].metric("예상 세금 (22%)", f"{hp['tax_krw']:,.0f}원", border=True)
        m[3].metric("상쇄에 필요한 SOXL 매도", f"{hp['shares']}주", f"실현 손실 {hp['covered_krw']:,.0f}원", delta_color="off",
                    delta_arrow="off", border=True)
        if not hp["rows"].empty:
            st.dataframe(hp["rows"], hide_index=True, width="stretch")
            if hp["covered_krw"] < hp["taxable_krw"]:
                st.warning("지금 계좌 표의 손실만으로는 과세 대상을 다 상쇄하지 못해요.", icon=":material/warning:")
        st.caption(f"SOXL ${price:.2f}, 환율 {fx:,.0f}원 기준. 손실이 큰 계좌부터 필요한 만큼만 팔고 같은 날 다시 사는 계획이에요. "
                   "세금은 살 때·팔 때 환율로 계산돼서 실제와 다를 수 있어요. 손실은 다음 해로 넘어가지 않으니 필요한 만큼만, "
                   "미국 주식은 다음 영업일 결제라 연말 마감 전에 여유 있게 하세요. 최종 판단은 증권사·세무 상담으로 확인하세요.")


# ==========================================================================
# 페이지: 내 포트폴리오 (토스 장기 계좌) · 포트폴리오 선수 · 리밸런싱 선수
# ==========================================================================
@st.cache_data(ttl=3 * 3600, show_spinner=False)
def cached_portfolio_lab(rule_key: str, target_key: str, core_version: str = "") -> dict:
    """테마 순위 재현 → 주별 목표 비중 → 리밸런싱 방식별 시뮬레이션. 그날까지의 데이터만 사용."""
    rule = core.normalize_rules(json.loads(rule_key))
    daily = {}
    for t in core.PORTFOLIO_TICKERS:
        d = load_long(t, "max", True)
        if d is not None and not d.empty:
            daily[t] = d["Close"].dropna()
    if "SOXL" not in daily:
        return {}
    asof = us_asof()
    hist = load_signal_history("SOXL", "SOXX")
    core_state = core.rule_positions(core.action_signals(core.complete_weeks(hist, asof), rule)) if hist is not None \
        else pd.Series(dtype=float)
    return core.portfolio_lab(daily, core_state, asof, json.loads(target_key))


@st.cache_data(ttl=60, show_spinner=False)
def load_portfolio(backend_name: str) -> tuple[pd.DataFrame, dict]:
    if backend_name != "supabase":
        return pd.DataFrame(columns=["ticker", "shares", "avg_price"]), {}
    try:
        sb = get_supabase()
        h = pd.DataFrame(core.sb_fetch_all(sb, core.PORTFOLIO_TABLE, {"account": "toss"}))
        st_rows = core.sb_fetch_all(sb, core.PORTFOLIO_SETTINGS, {"key": "toss"})
        return (h[["ticker", "shares", "avg_price"]] if not h.empty else pd.DataFrame(columns=["ticker", "shares", "avg_price"]),
                (st_rows[0]["value"] if st_rows else {}))
    except Exception as exc:
        LOGGER.warning("포트폴리오 조회 실패: %s", exc)
        return pd.DataFrame(columns=["ticker", "shares", "avg_price"]), {}


def save_portfolio(edited: pd.DataFrame) -> None:
    sb = get_supabase()
    sb.table(core.PORTFOLIO_TABLE).delete().eq("account", "toss").execute()
    rows = [{"account": "toss", "ticker": str(r["ticker"]).strip().upper(), "shares": float(r["shares"]),
             "avg_price": float(r["avg_price"]) if pd.notna(r["avg_price"]) else None}
            for _, r in edited.iterrows() if str(r.get("ticker") or "").strip() and pd.notna(r.get("shares"))]
    if rows:
        sb.table(core.PORTFOLIO_TABLE).insert(rows).execute()
    load_portfolio.clear()


def save_portfolio_settings(value: dict) -> None:
    get_supabase().table(core.PORTFOLIO_SETTINGS).upsert({"key": "toss", "value": value}, on_conflict="key").execute()
    load_portfolio.clear()


def render_diversify(edited: pd.DataFrame, prices: dict, fx: float, settings: dict, lab: dict) -> None:
    """분산 점검: 한도표 · 핵심/위성 · 새 돈 배분(업종 ETF) · 위성 후보(테마 ETF + 주도주) · 공제 안 세금 0원 덜어내기."""
    section("분산 점검 · 핵심과 위성",
            "핵심 = 장기로 모은 우량주·배당 ETF(그대로 보유, 분산은 새 돈으로). 위성 = 3배 테마·SOXL v1 전략(계좌의 일부만). "
            "한도는 아래에서 바꿀 수 있어요.")
    lim = {**core.DIVERSIFY_DEFAULT, **(settings.get(core.DIVERSIFY_KEY) or {})}
    hold = edited.dropna(subset=["ticker"]).copy()
    if hold.empty:
        st.caption("보유 내역이 없어요.")
        return
    hv = core.holdings_values(hold, prices)
    cash_usd = float(settings.get("cash_krw", 0) or 0) / fx
    tot = float(hv["value"].sum()) + cash_usd
    chk = core.diversification_check(hv, cash_usd, lim)
    st.dataframe(chk, hide_index=True, width="stretch")

    sat_tickers = set(core.LEVERAGED)
    sat = float(hv.loc[hv["ticker"].isin(sat_tickers), "value"].sum()) / tot if tot else 0.0
    c = st.columns(3)
    c[0].metric("위성 (레버리지·테마 전략)", f"{sat * 100:.1f}%", f"한도 {lim['satellite'] * 100:.0f}%", delta_color="off",
                delta_arrow="off", border=True)
    c[1].metric("핵심 (장기 보유)", f"{(1 - sat - cash_usd / tot) * 100:.1f}%" if tot else "—", border=True)
    c[2].metric("현금", f"{cash_usd / tot * 100:.1f}%" if tot else "—", fmt_krw(cash_usd * fx), delta_color="off",
                delta_arrow="off", border=True)
    sec = hv.groupby("sector")["value"].sum().sort_values(ascending=False) / tot * 100
    st.bar_chart(sec.round(1), horizontal=True, height=min(60 + 26 * len(sec), 420), x_label="비중(%)")

    st.markdown("**① 새 돈은 어디에? (세금 없음 · S&P500 업종 비중보다 모자란 곳부터)**")
    new_krw = st.number_input("이번에 모을 돈 (원)", 0, 100_000_000, int(lim.get("monthly_krw") or 0), 50_000, key="dv_new")
    plan_df = core.new_money_plan(hv, cash_usd, new_krw / fx, lim)
    if plan_df.empty:
        st.caption("금액을 넣으면 업종별 배분을 계산해요.")
    else:
        plan_df["넣을 금액(원)"] = (plan_df["넣을 금액($)"] * fx).round(-3)
        st.dataframe(plan_df, hide_index=True, width="stretch",
                     column_config={"넣을 금액(원)": st.column_config.NumberColumn(format="%d")})
        st.caption("한도를 넘은 업종(지금은 반도체가 든 IT)은 새 돈에서 빼요. 지수·배당 ETF는 이미 분산된 돈이라 업종 비중 계산에서 빼요. "
                   "ETF 후보 대신 그 업종의 좋아하는 종목을 사도 돼요.")

    st.markdown("**② 위성 칸 후보 (주도·떠오르는 테마)**")
    themes = [t for t in (lab.get("lead"), lab.get("rising")) if t]
    rows = [{"테마": t, "상태": "주도" if t == lab.get("lead") else "떠오르는", "ETF": (core.THEME_ETFS.get(t, ("", []))[1] or [(core.THEME_ETFS.get(t, ("", []))[0], 1)])[0][0],
             "1배 대표": core.THEME_ETFS.get(t, ("", []))[0]} for t in themes]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    leaders = pd.DataFrame()
    if get_titan_engine() is not None and themes:
        try:
            lv = titan_latest("leader_radar", "US")
            if not lv.empty:
                leaders = (lv[lv["theme"].isin(themes)].sort_values("score", ascending=False)
                           .groupby("theme").head(2)[["theme", "ticker", "price", "score", "ret_3m", "aligned"]])
        except Exception as exc:
            LOGGER.warning("주도주 조회 실패: %s", exc)
    if leaders.empty:
        st.caption("종목 발굴(타이탄)에 이 테마의 주도주 기록이 없어요. 테마 ETF만 후보예요.")
    else:
        st.dataframe(leaders, hide_index=True, width="stretch",
                     column_config={"theme": "테마", "ticker": "주도주", "price": st.column_config.NumberColumn("현재가", format="$%.2f"),
                                    "score": st.column_config.ProgressColumn("주도주 점수", min_value=0, max_value=100, format="%.0f"),
                                    "ret_3m": st.column_config.NumberColumn("3개월", format="%+.1f%%"),
                                    "aligned": st.column_config.CheckboxColumn("정배열")})
    st.caption(f"위성은 계좌의 {lim['satellite'] * 100:.0f}% 안에서만. 테마 ETF와 같은 유지 규칙(주도 테마는 5위 안이면 유지, "
               "떠오르는 테마는 최소 4주)을 지켜야 잦은 매매·양도세를 피할 수 있어요.")

    st.markdown("**③ 올해 남은 공제로 세금 0원 덜어내기 (12월)**")
    plan = {**core.DEFAULT_PRINCIPLES, **load_settings(core.SETTINGS_KEY_PLAN, backend())}
    if "realized_kiwoom_krw" in plan:
        k_real = float(plan.get("realized_kiwoom_krw") or 0)
    else:
        journal, _ = load_table("trade_journal")
        k_real = journal_realized(journal, now_kst().year)[1] if not journal.empty else 0.0
    realized = k_real + float(plan.get("realized_toss_krw", 0) or 0)
    loss = float((plan.get(core.SCENARIO_KEY) or {}).get("loss_krw", 0) or 0)
    auto_room = max(core.TAX["deduction_krw"] - max(realized - loss, 0.0), 0.0)
    c = st.columns(2)
    room = c[0].number_input("남은 공제 (원)", 0, 100_000_000, int(auto_room), 100_000, key="dv_room",
                             help=f"자동 계산: 공제 250만 − (올해 실현 이익 {realized:,.0f} − 12월 손절 {loss:,.0f}). "
                                  "세금·사이클 페이지와 시나리오 설정의 값을 써요.")
    over = set(chk.loc[chk["상태"].str.startswith("⚠️"), "가장 큰 것"].str.split(" ").str[0])
    focus = sorted(set(hv.sort_values("value", ascending=False)["ticker"].head(3)) | over)
    pick = c[1].multiselect("덜어낼 후보", sorted(hv["ticker"]), [t for t in focus if t in set(hv["ticker"])], key="dv_pick")
    trim = core.tax_free_trim(hv, room, fx, pick)
    if trim.empty:
        st.caption("이익 난 후보가 없거나 남은 공제가 0원이에요.")
    else:
        st.dataframe(trim, hide_index=True, width="stretch",
                     column_config={"팔 금액(원)": st.column_config.NumberColumn(format="%d"),
                                    "실현 이익(원)": st.column_config.NumberColumn(format="%d")})
        st.caption("종목마다 '이것 하나만 팔면' 기준이에요. 여러 종목을 나눠 팔면 실현 이익 합계가 남은 공제를 넘지 않게 나눠요. "
                   "키움·토스 손익은 합산 과세라 12월 손절 계획과 같이 맞춰야 하고, 원가는 산 날 환율로 계산돼 실제와 다를 수 있어요. "
                   "공제는 다음 해로 넘어가지 않아요.")

    with st.expander("분산 한도 바꾸기", expanded=False):
        f = st.columns(5)
        new = {"single": f[0].number_input("한 종목(%)", 5, 100, int(lim["single"] * 100), 5, key="dv_l1") / 100,
               "sector": f[1].number_input("한 업종(%)", 10, 100, int(lim["sector"] * 100), 5, key="dv_l2") / 100,
               "leverage": f[2].number_input("레버리지(%)", 0, 100, int(lim["leverage"] * 100), 5, key="dv_l3") / 100,
               "bigtech": f[3].number_input("빅테크(%)", 10, 100, int(lim["bigtech"] * 100), 5, key="dv_l4") / 100,
               "satellite": f[4].number_input("위성(%)", 0, 100, int(lim["satellite"] * 100), 5, key="dv_l5") / 100,
               "monthly_krw": new_krw}
        if st.button("한도 저장", type="primary", key="dv_save") and backend() == "supabase":
            save_portfolio_settings({**settings, core.DIVERSIFY_KEY: new})
            flash("분산 한도를 저장했어요.")
            st.rerun()


def page_portfolio() -> None:
    page_header("MY PORTFOLIO", "내 포트폴리오", "토스 장기 계좌 · SOXL 핵심 + 주도 테마 + 떠오르는 테마 · 리밸런싱 제안")
    holdings, settings = load_portfolio(backend())
    target = {**core.PORTFOLIO_TARGET, **(settings.get("target") or {})}
    state = load_rule_state(backend())
    with st.expander("목표 비율 설정", icon=":material/tune:"):
        c = st.columns(3)
        core_w = c[0].slider("SOXL 핵심", 0, 100, int(target["core"] * 100), 5, key="pf_core")
        lead_w = c[1].slider("주도 테마", 0, 100, int(target["lead"] * 100), 5, key="pf_lead")
        rise_w = c[2].slider("떠오르는 테마", 0, 100, int(target["rising"] * 100), 5, key="pf_rise")
        cash_w = 100 - core_w - lead_w - rise_w
        if cash_w < 0:
            st.error("합이 100%를 넘어요.")
        else:
            st.caption(f"나머지 현금 {cash_w}%. SOXL 핵심 칸은 규칙 v{state['version']}이 매도 상태면 현금으로 쉬어요.")
            if st.button("이 비율 저장", key="pf_save_target") and backend() == "supabase":
                save_portfolio_settings({**settings, "target": {"core": core_w / 100, "lead": lead_w / 100,
                                                                "rising": rise_w / 100}})
                st.rerun()
        target = {"core": core_w / 100, "lead": lead_w / 100, "rising": rise_w / 100}
    with st.spinner("테마 순위와 포트폴리오 선수 계산 중… (처음에는 1분쯤 걸려요)"):
        lab = cached_portfolio_lab(json.dumps(state["rules"]), json.dumps(target), core.CORE_VERSION)
    if not lab:
        st.warning("시세를 불러오지 못했습니다.")
        return

    section("이번 주 목표 포트폴리오", f"{lab['week']:%Y-%m-%d} 금요일 마감 기준. 테마 순위는 타이탄봇과 같은 계산식이에요.")
    variant = st.segmented_control("방식", ["기본", "추세 필터"], default="기본", key="pf_variant") or "기본"
    tgt = lab["base"] if variant == "기본" else lab["trend"]
    cols = st.columns(3)
    cols[0].metric(f"SOXL 핵심 · 규칙 v{state['version']}", "보유" if lab["core_on"] >= 0.5 else "쉬는 중(현금)",
                   f"목표 {target['core'] * 100:.0f}%", delta_color="off", delta_arrow="off", border=True)
    for col, (label, th) in zip(cols[1:], (("주도 테마", lab["lead"]), ("떠오르는 테마", lab["rising"]))):
        veh, k = lab["vehicles"].get(th, (None, 0))
        col.metric(label, th or "—", f"{veh} ({k}배)" if veh else "", delta_color="off", delta_arrow="off", border=True)
    st.dataframe(pd.DataFrame([{"종목": k if k != "CASH" else "현금", "목표 비중(%)": round(v * 100, 1)}
                               for k, v in sorted(tgt.items(), key=lambda x: -x[1])]), hide_index=True, width="stretch")
    if variant == "추세 필터":
        st.caption("추세 필터: 테마의 1배 대표 ETF가 200일선 아래면 그 칸은 현금으로 쉬어요.")
    raw = lab.get("raw", (None, None))
    if raw != (lab["lead"], lab["rising"]):
        st.caption(f"이번 주 순위만 보면 주도 {raw[0]} · 떠오르는 {raw[1]}이지만, 잦은 교체를 막는 유지 규칙(주도 테마는 5위 안이면 유지, "
                   "떠오르는 테마는 최소 4주 유지) 때문에 위 테마를 유지해요.")
    st.caption("레버리지 ETF가 없는 테마는 2배, 그것도 없으면 1배 대표 ETF를 써요. 반도체는 핵심(SOXL)과 겹쳐서 테마 칸에서 빼요. "
               f"{core.PORTFOLIO_START[:4]}년 이후 테마 교체 {lab.get('switches', 0)}번.")

    section("내 토스 계좌", "주식 모으기로 모은 장기 투자 계좌. 표를 직접 고치고 저장하세요 (티커 · 주식 수 · 평균 단가 $).")
    edited = st.data_editor(holdings, num_rows="dynamic", width="stretch", key="pf_editor",
                            column_config={"ticker": st.column_config.TextColumn("티커"),
                                           "shares": st.column_config.NumberColumn("주식 수", format="%.4f", min_value=0),
                                           "avg_price": st.column_config.NumberColumn("평균 단가($)", format="%.2f")})
    if st.button("보유 내역 저장", type="primary", key="pf_save") and backend() == "supabase":
        save_portfolio(edited)
        flash("토스 보유 내역을 저장했어요.")
        st.rerun()
    fx = fetch_usdkrw() or 1350.0
    tick = tuple(sorted({str(t).upper() for t in edited["ticker"].dropna() if str(t).strip()} |
                        {k for k in tgt if k != "CASH"}))
    snap = load_snapshot(tick) if tick else {}
    prices = {t: v[0] for t, v in snap.items()}
    if not edited.empty:
        view = edited.dropna(subset=["ticker"]).copy()
        view["ticker"] = view["ticker"].str.upper()
        view["현재가"] = view["ticker"].map(prices)
        view["평가($)"] = (view["shares"].astype(float) * view["현재가"]).round(2)
        view["손익(%)"] = ((view["현재가"] / view["avg_price"].astype(float) - 1) * 100).round(1)
        tot = view["평가($)"].sum()
        view["비중(%)"] = (view["평가($)"] / tot * 100).round(1) if tot else 0
        m = st.columns(3)
        m[0].metric("평가 금액", fmt_usd(tot), fmt_krw(tot * fx), delta_color="off", delta_arrow="off", border=True)
        cost = (view["shares"].astype(float) * view["avg_price"].astype(float)).sum()
        m[1].metric("평가 손익", fmt_usd(tot - cost), f"{(tot / cost - 1) * 100:+.1f}%" if cost else None, border=True)
        m[2].metric("종목 수", f"{len(view)}개", border=True)
        st.dataframe(view.rename(columns={"ticker": "티커", "shares": "주식 수", "avg_price": "평균 단가"}),
                     hide_index=True, width="stretch")

    try:
        render_diversify(edited, prices, fx, settings, lab)
    except Exception as exc:
        LOGGER.exception("분산 점검 실패")
        st.warning(f"분산 점검을 그리지 못했어요: {exc}")

    section("리밸런싱 제안", "많이 오른 종목은 일부 팔아 현금으로 챙기고, 많이 떨어진 종목은 그 현금으로 다시 사는 방식이 기본이에요. "
                         "토스는 소수점 매매가 돼서 주식 수를 소수로 보여줘요.")
    champ = settings.get("champion", core.PORTFOLIO_CHAMPION)
    st.markdown(f"👑 **지금 쓰는 리밸런싱 방식: {core.PORTFOLIO_PLAYERS[champ]}** · {core.PORTFOLIO_TIMING[champ]}")
    default_mode = core.PORTFOLIO_MODE.get(champ, "수익 실현형")
    mode = st.segmented_control("주문 계산 방식", ["수익 실현형", "새 돈으로만", "목표에 정확히"], default=default_mode,
                                key="pf_mode") or default_mode
    c = st.columns(4)
    cash_krw = c[0].number_input("계좌의 현금 (원)", min_value=0, value=int(settings.get("cash_krw", 0) or 0), step=10000,
                                 key="pf_cash")
    new_krw = c[1].number_input("이번에 넣을 돈 (원)", min_value=0, value=int(settings.get("monthly_krw", 0) or 0),
                                step=10000, key="pf_newcash")
    buf = c[2].slider("현금 완충 비율", 0, 50, int(settings.get("cash_buffer", core.HARVEST["cash"]) * 100), 5,
                      key="pf_buf", help="수익 실현형에서 떨어질 때 다시 살 돈으로 늘 남겨 두는 현금 비율", format="%d%%")
    band = c[3].slider("매매 기준 (목표 대비)", 10, 50, int(settings.get("band", core.HARVEST["band"]) * 100), 5,
                       key="pf_band", help="목표 비중보다 이만큼(상대 %) 커지면 초과분을 팔고, 이만큼 작아지면 다시 사요",
                       format="±%d%%")
    if st.button("이 설정 저장", key="pf_save_reb") and backend() == "supabase":
        save_portfolio_settings({**settings, "cash_krw": cash_krw, "monthly_krw": new_krw,
                                 "cash_buffer": buf / 100, "band": band / 100})
        st.rerun()
    hold_now = edited.dropna(subset=["ticker"]).assign(ticker=lambda d: d["ticker"].str.upper())
    if mode == "수익 실현형":
        tgt_h = core.with_cash_buffer({k: v for k, v in tgt.items()}, buf / 100)
        orders = core.harvest_orders(hold_now, prices, tgt_h, cash=cash_krw / fx, new_cash=new_krw / fx, band=band / 100)
        st.caption(f"목표 비중에 현금 {buf}%를 남겨 두고, 각 종목이 목표보다 {band}% 넘게 커지면 초과분을 팔아 현금으로, "
                   f"{band}% 넘게 작아지면 현금으로 다시 사요. 목표에 없는 기존 종목(예: 장기로 모은 종목)은 자동으로 팔지 않아요.")
    else:
        orders = core.rebalance_orders(hold_now, prices, tgt, new_cash=(cash_krw + new_krw) / fx,
                                       buy_only=(mode == "새 돈으로만"))
    st.dataframe(orders, hide_index=True, width="stretch",
                 column_config={"금액($)": st.column_config.NumberColumn(format="$%.2f"),
                                "지금 금액($)": st.column_config.NumberColumn(format="$%.2f")})
    st.caption(f"환율 {fx:,.0f}원 기준. 제안일 뿐이고 실제 주문은 직접 판단해서 하세요. 이익 난 종목을 팔면 해외주식 양도세(연 250만 원 공제 뒤 22%) "
               "계산에 들어가고, 손실 종목을 팔면 그해 손실로 잡혀요(12월 손실 실현 계획과 함께 고려).")

    _, mins = load_arena(backend())
    pm = mins[mins["ticker"] == "PORTFOLIO"].sort_values("week") if not mins.empty else mins
    with st.expander("AI 위원회 포트폴리오 회의록 (매주 토요일 아침)", icon=":material/groups:", expanded=not pm.empty):
        if pm.empty:
            st.caption("아직 회의록이 없어요. 이번 주 토요일 아침 회의부터 이 계좌의 리밸런싱을 논의해 기록합니다.")
        else:
            last = pm.iloc[-1]
            st.markdown(f"**{str(last['week'])[:10]} 주 · {last['decision']}**")
            st.markdown(last["minutes"] or "—")

    section("포트폴리오 선수 · 리밸런싱 선수 성적",
            f"{core.PORTFOLIO_START[:4]}년부터 매주 금요일에 위 규칙대로 했다면? 같은 목표 비중을 리밸런싱 방식만 바꿔 비교해요. "
            f"실전 기록은 {core.PORTFOLIO_LIVE_START}부터 이어서 쌓여요.")
    tbl = lab["table"].sort_values("칼마", ascending=False).copy()
    verdicts = core.portfolio_verdicts(lab["curves"], champ)
    tbl["선수"] = [("👑 " if i == champ else "") + n for i, n in zip(tbl["id"], tbl["선수"])]
    tbl["교체 판정"] = [("현재 방식" if i == champ else "기준선" if i.startswith("bm_") else verdicts.get(i, ("short", "—"))[1])
                    for i in tbl["id"]]
    st.dataframe(tbl.drop(columns=["id"]), hide_index=True, width="stretch",
                 column_config={**{c_: st.column_config.NumberColumn(format="%+.1f%%")
                                   for c_ in ("연평균(%)", "최대 낙폭(%)", "최근 2년(%)", "실전(%)")},
                                "교체 판정": st.column_config.TextColumn(width="large")})
    th_ = core.PORTFOLIO_PROMOTE
    st.caption(f"교체 기준: {core.PORTFOLIO_LIVE_START}부터의 실전 기록만으로, {th_['weeks']}주 이상 지나고 칼마가 지금 방식보다 높고 "
               f"최대 낙폭이 {th_['mdd_slack']:.0f}%p 넘게 나쁘지 않으면 '교체 추천'. 바꿀지는 직접 결정해요. 과거 성적은 참고만 해요.")
    for pid, (code, text) in verdicts.items():
        if code != "promote":
            continue
        cc = st.columns([3, 1], vertical_alignment="center")
        cc[0].success(f"**{core.PORTFOLIO_PLAYERS[pid]}** — {text}", icon=":material/emoji_events:")
        if cc[1].button("이 방식으로 바꾸기", key=f"pf_crown_{pid}", type="primary", width="stretch") and backend() == "supabase":
            hist_ = list(settings.get("champion_history") or [])
            hist_.append({"from": champ, "to": pid, "at": f"{now_kst():%Y-%m-%d %H:%M}", "why": text})
            save_portfolio_settings({**settings, "champion": pid, "champion_history": hist_})
            st.rerun()
    if settings.get("champion_history"):
        with st.expander("방식 교체 이력"):
            st.dataframe(pd.DataFrame([{"날짜": h["at"], "이전": core.PORTFOLIO_PLAYERS.get(h["from"], h["from"]),
                                        "새 방식": core.PORTFOLIO_PLAYERS.get(h["to"], h["to"]), "이유": h["why"]}
                                       for h in settings["champion_history"]]), hide_index=True, width="stretch")
    curves = lab["curves"]
    fig = go.Figure()
    for i, pid in enumerate(curves.columns):
        fig.add_trace(go.Scatter(x=curves.index, y=curves[pid], name=core.PORTFOLIO_PLAYERS[pid],
                                 line=dict(width=2.5 if pid == "pf_month" else 1.5,
                                           color=PLAYER_COLORS[i % len(PLAYER_COLORS)])))
    base_layout(fig, 360)
    fig.update_yaxes(type="log", title_text="자산 (시작 = 1, 로그)")
    show_chart(fig, key="pf_curves")
    st.caption("칼마 = 연평균 ÷ |최대 낙폭|. 높을수록 위험 대비 수익이 좋아요. 거래 비용 0.1% 반영, 세금은 미반영. "
               "레버리지 ETF가 상장되기 전 기간은 1배 ETF로 대신했어요.")


# ==========================================================================
# 페이지 2: 시장 레이더
# ==========================================================================
def page_radar() -> None:
    page_header("MARKET RADAR", "시장 레이더", "미국 10년물 금리 · 반도체 핵심 종목 · 매크로 뉴스 센티먼트")
    render_rebound_checklist()
    section("미국 10년물 국채 금리", "레버리지 성장주의 할인율·차입비용과 관련된 핵심 거시 변수입니다.")
    tnx = load_treasury()
    if tnx is None:
        st.warning("금리 데이터를 불러오지 못했습니다.", icon=":material/cloud_off:")
    else:
        m = st.columns([1, 1, 1, 1.4])
        m[0].metric("현재 금리", f"{tnx['current']:.3f}%", f"{tnx['trend5']:+.3f}%p (5거래일)",
                    delta_color=kr_delta(-tnx["trend5"]), border=True)
        m[1].metric("6개월 고점", f"{tnx['peak']:.3f}%", f"{tnx['peak_date']:%Y-%m-%d}", delta_color="off",
                    delta_arrow="off", border=True)
        m[2].metric("고점 대비", f"-{tnx['drop_pct']:.1f}%", border=True)
        if tnx["drop_pct"] >= 10 and tnx["trend5"] < 0:
            status, kind = "금리 피크아웃 진행 · 성장주 우호적 환경", "ok"
        elif tnx["drop_pct"] >= 5:
            status, kind = "금리 하락 전환 시도 · 추가 확인 필요", "warn"
        else:
            status, kind = "고금리 유지/상승 · 레버리지 ETF 비용 부담", "stop"
        with m[3].container(border=True):
            st.markdown(f"**금리 환경 진단**<br>{pill(status, kind)}", unsafe_allow_html=True)
            st.caption("기준: 6개월 고점 대비 하락률과 최근 5거래일 방향")
        fig = go.Figure(go.Scatter(x=tnx["series"].index, y=tnx["series"], line=dict(color=ACCENT, width=2),
                                   fill="tozeroy", fillcolor="rgba(59,130,246,.08)", name="10Y"))
        fig.add_hline(y=tnx["peak"], line=dict(color=GOLD, dash="dot", width=1),
                      annotation_text="6개월 고점", annotation_font_color=GOLD)
        base_layout(fig, 240, legend=False)
        fig.update_yaxes(range=[tnx["series"].min() * 0.97, tnx["peak"] * 1.02], ticksuffix="%")
        show_chart(fig, key="tnx")
        with st.expander("금리와 3배 레버리지 반도체 ETF의 관계", icon=":material/menu_book:"):
            st.markdown("""
- **할인율 효과:** 무위험 금리가 오르면 미래 이익 비중이 큰 반도체 성장주의 밸류에이션 배수가 낮아지기 쉽습니다.
- **차입·스왑 비용:** 3배 레버리지 ETF는 노출의 상당 부분을 스왑·차입으로 만들기 때문에 단기 금리가 높을수록 보유 비용이 커집니다.
- **변동성 손실:** 일일 재조정 구조상 방향 없이 출렁이는 장에서는 지수가 제자리여도 ETF 가격이 녹아내릴 수 있습니다.
- **관전 포인트:** 고용 둔화, 근원 물가(CPI·PCE) 안정, 유가 안정 등은 금리 하락 압력으로 작용하는 경우가 많습니다.

과거에 금리 고점 이후 반도체 레버리지 ETF가 크게 반등한 사례가 있었지만, 상관관계는 시기마다 달라지며 인과를 보장하지 않습니다.
""")

    render_two_year()

    section("반도체 생태계 & 매크로 레이더", "Yahoo Finance 최신 헤드라인을 키워드로 분류합니다 (참고용 단순 규칙).")
    c1, c2, _ = st.columns([1, 1.4, 3], vertical_alignment="center")
    run = c1.button("레이더 스캔", type="primary", icon=":material/radar:", width="stretch")
    translate = c2.toggle("헤드라인 한국어 번역", value=True, key="radar_translate")
    if run:
        with st.spinner("시세와 뉴스를 수집하는 중…"):
            st.session_state["radar"] = {
                "semis": scan_group(tuple(SOXL_HOLDINGS), {t: f"{w}%" for t, w in SOXL_HOLDINGS.items()}),
                "macro": scan_group(tuple(MACRO_TICKERS), MACRO_TICKERS),
                "at": now_kst().strftime("%Y-%m-%d %H:%M"),
            }
    radar = st.session_state.get("radar")
    if not radar:
        st.caption("스캔 버튼을 누르면 결과가 이 화면에 유지됩니다.")
        return
    st.caption(f"마지막 스캔: {radar['at']} KST")
    t1, t2 = st.tabs(["반도체 Top 10", "매크로"])
    with t1:
        render_radar(radar["semis"], "비중(추정)", translate)
    with t2:
        render_radar(radar["macro"], "설명", translate)


def scan_group(tickers: tuple[str, ...], meta: dict[str, str]) -> list[dict]:
    snap = load_snapshot(tickers)
    rows = []
    for t in tickers:
        heads = fetch_headlines(t)
        label, score, pos, neg = core.analyze_sentiment(" ".join(h["title"] for h in heads))
        price, chg = snap.get(t, (np.nan, np.nan))
        rows.append({"종목": t, "meta": meta.get(t, ""), "현재가": price, "등락률": chg,
                     "센티먼트": label if heads else "뉴스 없음", "점수": score if heads else 0,
                     "대표 헤드라인": heads[0]["title"] if heads else "", "headlines": heads, "pos": pos, "neg": neg})
    return rows


def render_radar(rows: list[dict], meta_label: str, translate: bool) -> None:
    if not rows:
        st.info("데이터가 없습니다.")
        return
    df = pd.DataFrame(rows).rename(columns={"meta": meta_label})
    st.dataframe(df[["종목", meta_label, "현재가", "등락률", "센티먼트", "점수", "대표 헤드라인"]], hide_index=True,
                 column_config={"현재가": st.column_config.NumberColumn(format="$%.2f"),
                                "등락률": st.column_config.NumberColumn(format="%+.2f%%"),
                                "점수": st.column_config.NumberColumn(format="%+d"),
                                "대표 헤드라인": st.column_config.TextColumn(width="large")})
    for row in rows:
        if not row["headlines"]:
            continue
        kind = {"호재": "▲", "악재": "▼"}.get(row["센티먼트"], "—")
        chg = f"{row['등락률']:+.2f}%" if np.isfinite(row["등락률"]) else "—"
        with st.expander(f"{kind} {row['종목']} · {row['센티먼트']} · {chg}"):
            reasons = []
            if row["pos"]:
                reasons.append(f"호재 키워드: {', '.join(row['pos'])}")
            if row["neg"]:
                reasons.append(f"악재 키워드: {', '.join(row['neg'])}")
            st.caption(" · ".join(reasons) or "매칭된 키워드 없음")
            for h in row["headlines"]:
                link = f' <a href="{h["link"]}" target="_blank" rel="noopener">원문</a>' if h["link"].startswith("http") else ""
                pub = f' <span style="color:#64748B">· {html.escape(h["publisher"])}</span>' if h["publisher"] else ""
                st.markdown(f"{core.highlight_keywords(h['title'])}{pub}{link}", unsafe_allow_html=True)
                if translate:
                    ko = translate_ko(h["title"])
                    st.caption(ko or "번역 서버 응답 없음")


# ==========================================================================
# 페이지 3: AI 리그
# ==========================================================================
def page_league() -> None:
    page_header("VALHALLA LEAGUE", "AI 실전 리그",
                "배치된 요원을 실제 일봉에 훈련과 동일한 규칙으로 적용한 가상 매매 성적")
    models = load_models()
    if not models:
        st.info("배치된 AI 요원이 없습니다.", icon=":material/smart_toy:")
        st.page_link(PAGES["training"], label="훈련소로 이동", icon=":material/arrow_forward:")
        return

    section("참전 요원")
    st.dataframe(pd.DataFrame([{
        "순위": m["rank"], "요원": m["name"], "훈련 종목": m.get("ticker", "—"), "훈련일": m.get("trained_at", "—"),
        "학습 수익": pct_text(m.get("train_ret")), "검증 수익": pct_text(m.get("test_ret"))} for m in models]),
        hide_index=True)

    section("리그 설정", "매수는 전일 종가 기준 지정가, 매도는 평단 기준 목표가 지정가로 체결을 가정합니다. "
                     "매일 아침 7시(KST, 화~토) 자동 실행이 같은 설정으로 장부와 일별 성적을 저장합니다.")
    lead = models[0]
    trained = [m.get("trained_at") for m in models if m.get("trained_at")]
    trained_end = max(trained) if trained else None
    saved_start = lead.get("league_start") or trained_end
    default_start = dt.date.fromisoformat(saved_start) if saved_start else today_kst() - dt.timedelta(days=180)
    c = st.columns(4)
    ticker = c[0].text_input("종목", value=lead.get("league_ticker") or lead.get("ticker", "SOXL"),
                             key="league_ticker").upper().strip()
    start = c[1].date_input("리그 시작일", value=default_start, max_value=today_kst(), key="league_start")
    capital = c[2].number_input("요원별 자본 ($)", min_value=1_000.0, value=float(lead.get("league_capital", 10_000.0)),
                                step=1_000.0, key="league_cap")
    fee_bps = c[3].number_input("편도 비용 (bp)", min_value=0, max_value=100, value=int(lead.get("league_fee", 10)),
                                key="league_fee",
                                help="수수료 + 슬리피지. 키움 해외주식 기본 수수료는 약 0.07~0.25% 수준입니다.")
    if trained_end and start.isoformat() < trained_end:
        st.warning(f"리그 시작일이 훈련일({trained_end})보다 앞입니다. 훈련에 이미 쓴 기간이 섞여서 "
                   "성적이 실제보다 좋아 보일 수 있어요. 진짜 실전 검증은 훈련일 이후부터입니다.",
                   icon=":material/warning:")
    changed = (ticker != (lead.get("league_ticker") or lead.get("ticker")) or start.isoformat() != saved_start
               or float(capital) != float(lead.get("league_capital", 10_000.0))
               or int(fee_bps) != int(lead.get("league_fee", 10)))
    if changed and st.button("이 설정을 자동 실행에 저장", icon=":material/schedule:"):
        try:
            save_models([{**m, "league_ticker": ticker, "league_start": start.isoformat(),
                          "league_capital": float(capital), "league_fee": int(fee_bps)} for m in models])
            flash("자동 실행 설정을 저장했습니다.")
            st.rerun()
        except Exception as exc:
            st.error(f"저장 실패: {exc}")
    with st.spinner("리그 계산 중…"):
        result = run_league(ticker, start.isoformat(), float(capital), float(fee_bps),
                            tuple(tuple(m["genes"]) for m in models), tuple(m["name"] for m in models))
    if result is None:
        latest = load_recent(ticker)
        if latest is not None and pd.Timestamp(start) > latest.index[-1]:
            st.info(f"리그는 {start:%Y-%m-%d} 이후 첫 거래일부터 시작됩니다. 다음 날 아침 자동 실행 뒤 성적이 표시돼요. "
                    "그동안 아래 기간별 안정성 검증으로 요원을 미리 점검할 수 있습니다.", icon=":material/hourglass_top:")
            section("기간별 안정성 검증", "최근 5년을 6개월(126거래일)씩 잘라 각 구간을 처음부터 따로 매매합니다.")
            r_table, r_sum = cached_rolling(ticker, "5y", 126, float(fee_bps), tuple(tuple(m["genes"]) for m in models),
                                            tuple(m["name"] for m in models))
            render_rolling(r_table, r_sum, "league_rolling_wait")
        else:
            st.error("시세가 없거나 시작일 이후 데이터가 부족합니다.", icon=":material/cloud_off:")
        return

    section("리더보드", f"기간 {result['start']} ~ {result['end']} · AI는 리그 기간, 사령관은 매매 일지 전체 기준입니다.")
    board = result["summary"].copy()
    board["구분"] = "AI"
    journal, _ = load_table("trade_journal")
    holdings = core.positions_by_account(journal)
    if not holdings.empty:
        cmd_unreal = 0.0
        for row in holdings[holdings["Qty"] > 0].itertuples():
            px = load_recent(row.Ticker)
            if px is not None:
                cmd_unreal += (float(px["Close"].iloc[-1]) - row.Avg) * row.Qty
        cmd_budget = st.session_state.get("budget_krw_SOXL", int(((load_settings(core.SETTINGS_KEY_PLAN, backend())
                                                                    .get("agent_budget") or {}).get("SOXL", 10_000_000)))) / fx_rate()
        cmd_pnl = holdings["Realized"].sum() + cmd_unreal
        board = pd.concat([board, pd.DataFrame([{
            "요원": "사령관 (실계좌)", "구분": "사령관", "총자산": cmd_budget + cmd_pnl,
            "수익률(%)": cmd_pnl / cmd_budget * 100, "실현손익": holdings["Realized"].sum(),
            "평가손익": cmd_unreal, "MDD(%)": np.nan, "체결수": len(journal), "보유수량": np.nan}])],
            ignore_index=True)
    board = board.sort_values("수익률(%)", ascending=False).reset_index(drop=True)
    board.insert(0, "순위", range(1, len(board) + 1))
    best_ret = float(board["수익률(%)"].iloc[0])
    m = st.columns(4)
    m[0].metric("1위", board["요원"].iloc[0], f"{best_ret:+.2f}%", delta_color=kr_delta(best_ret), border=True)
    m[1].metric("Buy & Hold", f"{result['bh_ret']:+.2f}%", f"MDD {result['bh_mdd']:.1f}%", delta_color="off",
                delta_arrow="off", border=True)
    m[2].metric("기준 종가", fmt_usd(result["last_close"]), result["end"], delta_color="off", delta_arrow="off",
                border=True)
    m[3].metric("AI 총 체결", f"{int(result['summary']['체결수'].sum()):,}건", border=True)
    money = st.column_config.NumberColumn(format="$%,.2f")
    st.dataframe(board[["순위", "요원", "구분", "수익률(%)", "총자산", "실현손익", "평가손익", "MDD(%)", "체결수"]],
                 hide_index=True, column_config={
                     "수익률(%)": st.column_config.NumberColumn(format="%+.2f%%"), "총자산": money,
                     "실현손익": money, "평가손익": money, "MDD(%)": st.column_config.NumberColumn(format="%.1f%%")})

    curve = result["curve"] / capital * 100
    fig = go.Figure()
    for i, col in enumerate(curve.columns):
        is_bh = col == "Buy & Hold"
        fig.add_trace(go.Scatter(x=curve.index, y=curve[col], name=col,
                                 line=dict(color=NEUTRAL if is_bh else SERIES[i % len(SERIES)], width=1.5 if is_bh else 2.2,
                                           dash="dot" if is_bh else "solid")))
    fig.add_hline(y=100, line=dict(color="rgba(148,163,184,.4)", dash="dash", width=1))
    base_layout(fig, 360)
    fig.update_yaxes(title_text="자산 (시작=100)")
    show_chart(fig, key="league_curve")

    section("실전 검증", f"리그 기간의 성적으로 요원 상태를 판정합니다 (최소 {core.LIVE_MIN_DAYS}거래일 관찰 후). "
                       "기준: 보유(Buy & Hold) 대비 −10%p 이내면 정상, 손실 중 낙폭이 훈련 검증 MDD의 1.5배(최소 30%)를 넘으면 교체 권고.")
    by_name = {m["name"]: m for m in models}
    verdicts = []
    for _, row in result["summary"].iterrows():
        name, ret, mdd = row["요원"], float(row["수익률(%)"]), float(row["MDD(%)"])
        mdl = by_name.get(name, {})
        state, why = core.judge_live(ret, mdd, result["bh_ret"], result["days"], mdl.get("test_mdd"))
        label = {"watch": "👀 관찰 중", "ok": "✅ 정상", "warn": "⚠️ 주의", "retire": "❌ 교체 권고"}[state]
        verdicts.append({"요원": name, "판정": label, "리그 수익(%)": round(ret, 2),
                         "보유 대비(%p)": round(ret - result["bh_ret"], 2), "리그 MDD(%)": round(mdd, 1),
                         "훈련 검증 수익(%)": mdl.get("test_ret"), "설명": why})
    vdf = pd.DataFrame(verdicts)
    st.dataframe(vdf, hide_index=True, column_config={
        "리그 수익(%)": st.column_config.NumberColumn(format="%+.2f"),
        "보유 대비(%p)": st.column_config.NumberColumn(format="%+.2f"),
        "훈련 검증 수익(%)": st.column_config.NumberColumn(format="%+.1f")})
    if (vdf["판정"] == "❌ 교체 권고").any():
        st.error("교체 권고 요원이 있습니다. 훈련소에서 다시 훈련해 검증을 통과한 요원으로 바꾸는 것을 권합니다.",
                 icon=":material/report:")

    section("기간별 안정성 검증", "최근 5년을 6개월(126거래일)씩 잘라 각 구간을 처음부터 따로 매매합니다. "
                              "특정 시기에만 운 좋게 맞은 요원인지 확인합니다 (학습에 쓴 기간도 포함되니 참고용).")
    with st.spinner("구간별 검증 중…"):
        r_table, r_sum = cached_rolling(ticker, "5y", 126, float(fee_bps), tuple(tuple(m["genes"]) for m in models),
                                        tuple(m["name"] for m in models))
    render_rolling(r_table, r_sum, "league_rolling")

    runs = load_job_runs(backend())
    with st.expander("자동 실행 기록", icon=":material/schedule:"):
        if runs.empty:
            st.caption("아직 자동 실행 기록이 없습니다. GitHub 저장소 Actions 탭에서 'Run workflow'로 시험해 보세요.")
        else:
            st.dataframe(runs.drop(columns=["id"], errors="ignore"), hide_index=True)

    section("가상 매매 장부 저장", "계산된 체결 내역으로 이 종목의 AI 장부를 교체합니다 (다른 종목 기록은 유지).")
    trades = result["trades"]
    c1, c2 = st.columns([1, 3], vertical_alignment="center")
    if c1.button("장부에 정산 저장", icon=":material/save:", type="primary", width="stretch"):
        try:
            ledger, _ = load_table("ai_ledger", strict=True)
            save_table("ai_ledger", pd.concat([ledger[ledger["Ticker"] != ticker], trades], ignore_index=True))
            flash(f"{ticker} 리그 체결 {len(trades):,}건을 장부에 저장했습니다.")
            st.rerun()
        except Exception as exc:
            LOGGER.exception("장부 저장 실패")
            st.error(f"저장 실패: {exc}")
    c2.caption(f"이번 계산의 체결 {len(trades):,}건")
    with st.expander("체결 내역 미리보기", icon=":material/receipt_long:"):
        st.dataframe(trades.sort_values("Date", ascending=False), hide_index=True,
                     column_config={"Price": st.column_config.NumberColumn(format="$%.4f"),
                                    "Profit": st.column_config.NumberColumn(format="$%,.2f")})


# ==========================================================================
# 페이지 4: 훈련소
# ==========================================================================
def page_training() -> None:
    page_header("BOOTCAMP", "AI 훈련소", "유전 알고리즘 (선택 · 교차 · 변이) + 부트스트랩 시나리오 + 미사용 구간 · 기간별 검증")
    with st.form("train_form", border=True):
        c = st.columns(4)
        ticker = c[0].text_input("훈련 종목", "SOXL").upper().strip()
        years = c[1].selectbox("학습 데이터", [2, 3, 5], index=1, format_func=lambda y: f"최근 {y}년")
        population = c[2].slider("개체 수", 50, 1000, 200, 50)
        generations = c[3].slider("세대 수", 5, 50, 15)
        c = st.columns(4)
        n_scen = c[0].slider("평가 시나리오 수", 1, 12, 6, help="실제 차트 1개 + 부트스트랩 가상 미래 (평균으로 평가)")
        mc_days = c[1].slider("가상 미래 길이 (일)", 50, 400, 200, 50)
        fee_bps = c[2].number_input("편도 비용 (bp)", 0, 100, 10)
        penalty = c[3].slider("낙폭 페널티", 0.0, 2.0, 0.5, 0.1,
                              help="적합도 = (평균 수익 + 최악 시나리오 수익) ÷ 2 − 페널티 × 평균 MDD. 올리면 낙폭 작은 요원이 뽑힙니다.")
        c = st.columns(4)
        train_ratio = c[0].slider("학습 구간 비율", 0.6, 0.9, 0.8, 0.05, help="나머지 뒤쪽 구간은 검증 전용")
        seed = c[1].number_input("난수 시드", 0, 99_999, 42, help="같은 시드 = 같은 결과 (재현 가능)")
        include = c[2].toggle("현재 요원을 초기 개체에 포함", value=False,
                             help="현재 요원이 검증을 통과하지 못했다면 끄는 것이 좋습니다 (과적합 유전자를 물려받음).")
        submitted = c[3].form_submit_button("훈련 시작", type="primary", icon=":material/play_arrow:", width="stretch")

    if submitted:
        history = load_long(ticker, f"{years}y", False)
        if history is None:
            st.error(f"'{ticker}' 시세를 불러오지 못했습니다.")
        else:
            bar = st.progress(0.0, text="훈련 준비 중…")

            def on_progress(gen: int, total: int, best: float) -> None:
                bar.progress(gen / total, text=f"{gen}/{total} 세대 · 최고 적합도 {best:,.2f}")

            seeds = [m["genes"] for m in load_models()] if include else None
            try:
                result = core.run_evolution(history, population, generations, n_scen, mc_days, train_ratio,
                                            fee_bps, 10_000.0, penalty, int(seed), seeds, on_progress)
                st.session_state["train_result"] = {**result, "ticker": ticker, "years": years,
                                                    "fee_bps": fee_bps, "trained_at": today_kst().isoformat()}
                bar.empty()
            except ValueError as exc:
                bar.empty()
                st.error(str(exc))

    result = st.session_state.get("train_result")
    if not result:
        st.caption("설정 후 '훈련 시작'을 누르세요. 기본 설정 기준 수 초~수십 초가 걸립니다.")
        return

    section("훈련 결과", f"{result['ticker']} · 학습 {result['train_period'][0]} ~ {result['train_period'][1]} · "
                     f"검증 {result['test_period'][0]} ~ {result['test_period'][1]} · 시나리오 {result['n_scenarios']}개")
    top = pd.DataFrame(result["top"])
    m = st.columns(4)
    m[0].metric("1위 적합도", f"{top['fitness'].iloc[0]:,.2f}", border=True)
    m[1].metric("1위 학습 수익 (실제 차트)", f"{top['train_ret'].iloc[0]:+.1f}%",
                f"가상 차트 평균 {top['synthetic_ret'].iloc[0]:+.1f}%", delta_color="off", delta_arrow="off", border=True)
    m[2].metric("1위 검증 수익", f"{top['test_ret'].iloc[0]:+.1f}%",
                f"{top['test_ret'].iloc[0] - result['buy_hold_test_ret']:+.1f}%p vs 보유",
                delta_color=kr_delta(top["test_ret"].iloc[0] - result["buy_hold_test_ret"]), border=True)
    m[3].metric("검증 구간 Buy & Hold", f"{result['buy_hold_test_ret']:+.1f}%",
                f"MDD {result['buy_hold_test_mdd']:.1f}%", delta_color="off", delta_arrow="off", border=True)
    if (top["test_ret"] < 0).all():
        st.warning("상위 요원 모두 검증 구간에서 손실입니다. 학습 구간에 과적합됐을 가능성이 큽니다.", icon=":material/warning:")

    left, right = st.columns([3, 2], gap="medium")
    with left:
        prog = result["progress"]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=prog["세대"], y=prog["최고 적합도"], name="최고", line=dict(color=ACCENT, width=2.4)))
        fig.add_trace(go.Scatter(x=prog["세대"], y=prog["평균 적합도"], name="평균", line=dict(color=NEUTRAL, dash="dot")))
        base_layout(fig, 300)
        st.caption("세대별 적합도")
        show_chart(fig, key="train_curve")
    with right:
        table = top.rename(columns={"rank": "순위", "fitness": "적합도", "train_ret": "학습수익(%)",
                                    "train_avg": "시나리오평균(%)", "synthetic_ret": "가상차트(%)",
                                    "train_mdd": "학습MDD(%)", "train_worst": "최악시나리오(%)",
                                    "test_ret": "검증수익(%)", "test_mdd": "검증MDD(%)", "test_trades": "검증체결"})
        pct = st.column_config.NumberColumn(format="%+.1f")
        st.dataframe(table.drop(columns=["genes"]), hide_index=True, column_config={
            "적합도": st.column_config.NumberColumn(format="%.2f"), "학습수익(%)": pct, "최악시나리오(%)": pct,
            "시나리오평균(%)": pct, "가상차트(%)": pct,
            "검증수익(%)": pct, "학습MDD(%)": st.column_config.NumberColumn(format="%.1f"),
            "검증MDD(%)": st.column_config.NumberColumn(format="%.1f")})
        with st.expander("상위 3명 유전자", icon=":material/genetics:"):
            genes = pd.DataFrame([r["genes"] for r in result["top"]], columns=core.GENE_NAMES,
                                 index=[f"Rank {r['rank']}" for r in result["top"]]).T
            st.dataframe(genes, column_config={c: st.column_config.NumberColumn(format="%.3f") for c in genes.columns})

    section("배치 전 검증", "기준: " + " · ".join(core.TRAIN_RULES))
    names = [f"Rank {r['rank']}" for r in result["top"]]
    with st.spinner("기간별 안정성 검증 중…"):
        r_table, r_sum = cached_rolling(result["ticker"], f"{result.get('years', 3)}y", 126, float(result.get("fee_bps", 10)),
                                        tuple(tuple(r["genes"]) for r in result["top"]), tuple(names))
    pos_ratio = dict(zip(r_sum["요원"], r_sum["수익 구간(%)"])) if r_sum is not None and not r_sum.empty else {}
    judged = []
    for r, n in zip(result["top"], names):
        verdict, reasons = core.judge_training(r["test_ret"], r["train_ret"], pos_ratio.get(n), r.get("test_mdd"),
                                               result.get("buy_hold_test_mdd"))
        judged.append({**r, "passed": verdict == "pass", "reasons": reasons})
    st.dataframe(pd.DataFrame([{"요원": n, "판정": "✅ 통과" if j["passed"] else "❌ 불통과",
                                "검증수익(%)": j["test_ret"], "수익 구간(%)": pos_ratio.get(n),
                                "사유": " · ".join(j["reasons"]) or "모든 기준 충족"} for n, j in zip(names, judged)]),
                 hide_index=True, column_config={"검증수익(%)": st.column_config.NumberColumn(format="%+.1f")})
    render_rolling(r_table, r_sum, "train_rolling")

    section("실전 배치", "선택한 요원이 기존 요원을 대체하고, AI 가상 매매 장부는 초기화됩니다. 리그는 오늘부터 시작합니다.")
    only_passed = st.toggle("검증 통과 요원만 배치", value=True, key="deploy_only_passed")
    chosen = [j for j in judged if j["passed"] or not only_passed]
    if not chosen:
        st.warning("검증을 통과한 요원이 없습니다. 학습 기간·시나리오 수·낙폭 페널티를 바꿔 다시 훈련하거나, "
                   "위 토글을 끄고 배치하세요 (권장하지 않음).", icon=":material/warning:")
        return
    c1, c2 = st.columns([2, 1], vertical_alignment="center")
    ok = c1.checkbox(f"{len(chosen)}명 배치 · 기존 요원 교체와 AI 장부 초기화에 동의합니다.", key="deploy_ok")
    if c2.button(f"{len(chosen)}명 배치", type="primary", disabled=not ok, icon=":material/rocket_launch:", width="stretch"):
        models = [{"name": f"Agent_Rank_{i + 1} ({result['ticker']})", "rank": i + 1, "genes": r["genes"],
                   "ticker": result["ticker"], "trained_at": result["trained_at"], "years": result.get("years"),
                   "train_ret": round(r["train_ret"], 2), "test_ret": round(r["test_ret"], 2),
                   "test_mdd": round(r["test_mdd"], 2), "passed": r["passed"],
                   "league_ticker": result["ticker"], "league_start": today_kst().isoformat(),
                   "league_capital": 10_000.0, "league_fee": int(result.get("fee_bps", 10))}
                  for i, r in enumerate(chosen)]
        try:
            save_models(models)
            save_table("ai_ledger", core.empty_table("ai_ledger"))
            run_league.clear()
            flash(f"{len(chosen)}명이 실전 리그에 배치되었습니다.", ":material/rocket_launch:")
            st.session_state.pop("deploy_ok", None)
            st.rerun()
        except Exception as exc:
            LOGGER.exception("배치 실패")
            st.error(f"배치 실패: {exc}")


# ==========================================================================
# 페이지 5: 매매 일지
# ==========================================================================
def page_journal() -> None:
    page_header("TRADE JOURNAL", "매매 일지", "체결 입력 · 편집 · 백업 · 초기화")
    journal, ok = load_table("trade_journal")
    holdings = core.positions_by_account(journal)
    m = st.columns(4)
    m[0].metric("총 체결", f"{len(journal):,}건", border=True)
    m[1].metric("종목 / 계좌", f"{journal['Ticker'].nunique()} / {journal['Account'].nunique()}", border=True)
    realized = float(holdings["Realized"].sum()) if not holdings.empty else 0.0
    m[2].metric("누적 실현 손익", fmt_usd(realized), fmt_krw(realized * fx_rate()), delta_color=kr_delta(realized),
                delta_arrow="off", border=True)
    open_pos = holdings[holdings["Qty"] > 0] if not holdings.empty else holdings
    m[3].metric("보유 중 포지션", f"{len(open_pos)}개", border=True)
    if not open_pos.empty:
        with st.expander("계좌·종목별 보유 현황", icon=":material/account_balance_wallet:"):
            st.dataframe(open_pos, hide_index=True, column_config={
                "Avg": st.column_config.NumberColumn("평단", format="$%.4f"),
                "Cost": st.column_config.NumberColumn("원가", format="$%,.2f"),
                "Realized": st.column_config.NumberColumn("실현손익", format="$%,.2f"),
                "Qty": st.column_config.NumberColumn("수량", format="%.4g")})

    tabs = st.tabs(["체결 입력", "일지 편집", "AI 가상 장부", "백업 · 초기화"])
    with tabs[0]:
        with st.form("trade_form", clear_on_submit=True, border=True):
            c = st.columns(4)
            t_date = c[0].date_input("체결일 (KST)", today_kst())
            t_time = c[1].text_input("체결 시각 (KST)", now_kst().strftime("%H:%M:%S"))
            t_account = c[2].text_input("계좌", "Manual")
            t_ticker = c[3].text_input("티커", "SOXL")
            c = st.columns(4)
            t_action = c[0].segmented_control("구분", ["Buy", "Sell"], default="Buy",
                                              format_func=lambda a: "매수" if a == "Buy" else "매도")
            t_price = c[1].number_input("체결 단가 ($)", min_value=0.0001, value=None, format="%.4f",
                                        placeholder="예: 32.1500")
            t_qty = c[2].number_input("수량 (주)", min_value=0.0001, value=1.0, step=1.0, format="%.4f")
            saved = c[3].form_submit_button("일지에 저장", type="primary", icon=":material/add:", width="stretch")
        if saved:
            row = pd.DataFrame([{"Date": t_date.isoformat(), "Time": t_time, "Account": t_account,
                                 "Ticker": t_ticker, "Action": t_action or "", "Qty": t_qty, "Price": t_price,
                                 "Format": "manual"}])
            try:
                append_rows("trade_journal", row)
                flash(f"{t_ticker.upper()} {'매수' if t_action == 'Buy' else '매도'} {t_qty:g}주 저장 완료")
                st.rerun()
            except ValueError as exc:
                st.error(f"입력값을 확인하세요: {exc}", icon=":material/error:")
            except Exception as exc:
                LOGGER.exception("저장 실패")
                st.error(f"저장 실패: {exc}")

    with tabs[1]:
        if not ok:
            st.error("일지를 읽지 못해 편집을 잠갔습니다 (빈 데이터로 덮어쓰기 방지).")
        else:
            st.caption("셀을 직접 고치거나 행을 추가/삭제한 뒤 저장하세요. 저장 전 전체 행을 검증합니다.")
            edited = st.data_editor(core.sort_trades(journal), num_rows="dynamic", hide_index=True, key="journal_editor",
                                    column_config={
                                        "Action": st.column_config.SelectboxColumn("구분", options=["Buy", "Sell"], required=True),
                                        "Qty": st.column_config.NumberColumn("수량", min_value=0.0, format="%.4g"),
                                        "Price": st.column_config.NumberColumn("단가", min_value=0.0, format="$%.4f"),
                                        "Date": st.column_config.TextColumn("체결일", help="YYYY-MM-DD"),
                                        "Time": st.column_config.TextColumn("시각", help="HH:MM:SS (KST)")})
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("변경 내용 저장", type="primary", icon=":material/save:", width="stretch"):
                try:
                    n = save_table("trade_journal", edited)
                    flash(f"일지 {n:,}건 저장 완료")
                    st.rerun()
                except ValueError as exc:
                    st.error(f"저장하지 않았습니다 — {exc}", icon=":material/error:")
                except Exception as exc:
                    LOGGER.exception("일지 저장 실패")
                    st.error(f"저장 실패: {exc}")
            c2.download_button("CSV 백업", journal.to_csv(index=False).encode("utf-8-sig"),
                               f"trade_journal_{today_kst():%Y%m%d}.csv", "text/csv", icon=":material/download:",
                               width="stretch", on_click="ignore")

    with tabs[2]:
        ledger, _ = load_table("ai_ledger")
        if ledger.empty:
            st.caption("AI 장부가 비어 있습니다. 실전 리그 화면에서 '장부에 정산 저장'을 실행하세요.")
        else:
            summary = ledger.groupby(["Agent", "Ticker"], as_index=False).agg(
                체결=("Action", "size"), 실현손익=("Profit", "sum"))
            st.dataframe(summary, hide_index=True,
                         column_config={"실현손익": st.column_config.NumberColumn(format="$%,.2f")})
            st.dataframe(ledger.sort_values("Date", ascending=False), hide_index=True,
                         column_config={"Price": st.column_config.NumberColumn(format="$%.4f"),
                                        "Profit": st.column_config.NumberColumn(format="$%,.2f")})
            st.download_button("장부 CSV 백업", ledger.to_csv(index=False).encode("utf-8-sig"),
                               f"ai_ledger_{today_kst():%Y%m%d}.csv", "text/csv", icon=":material/download:",
                               on_click="ignore")

    with tabs[3]:
        st.caption("초기화 전에 'CSV 백업'으로 내려받아 두는 것을 권장합니다. 아래 작업은 되돌릴 수 없습니다.")
        danger_action("매매 일지 전체 삭제", "reset_journal",
                      lambda: save_table("trade_journal", core.empty_table("trade_journal")))
        danger_action("AI 가상 장부 초기화", "reset_ledger",
                      lambda: save_table("ai_ledger", core.empty_table("ai_ledger")))

        def wipe_models():
            save_models([])
            run_league.clear()
        danger_action("배치된 AI 요원 전체 삭제", "reset_models", wipe_models)


def danger_action(label: str, key: str, action) -> None:
    with st.container(border=True):
        c1, c2, c3 = st.columns([2.2, 1.6, 1.2], vertical_alignment="center")
        c1.markdown(f"**{label}**")
        ok = c2.checkbox("확인했습니다", key=f"{key}_ok")
        if c3.button("실행", key=f"{key}_btn", disabled=not ok, icon=":material/delete_forever:", width="stretch"):
            try:
                action()
                st.session_state.pop(f"{key}_ok", None)
                flash(f"{label} 완료", ":material/delete:")
                st.rerun()
            except Exception as exc:
                LOGGER.exception("%s 실패", label)
                st.error(f"{label} 실패: {exc}")


# ==========================================================================
# 페이지 6: 예측 검증실
# ==========================================================================
def page_validation() -> None:
    page_header("VALIDATION LAB", "예측 검증실",
                "단순 추세 모델을 '그 시점까지의 데이터'만으로 평가하는 워크포워드 검증 (최근 5년)")
    with st.container(border=True):
        c = st.columns([1, 1, 1, 1], vertical_alignment="bottom")
        ticker = c[0].text_input("검증 티커", "SOXL", key="val_ticker").upper().strip()
        horizon = c[1].selectbox("예측·보유 기간", [5, 10, 20, 60], index=2, format_func=lambda x: f"{x}거래일")
        fee = c[2].number_input("편도 비용 (bp)", 0, 100, 10, key="val_fee")
        run = c[3].button("검증 실행", type="primary", icon=":material/science:", width="stretch")
    if run:
        with st.spinner("워크포워드 검증 중…"):
            res = cached_walk_forward(ticker, horizon, int(fee))
        if res is None:
            st.error("검증에 필요한 가격 데이터가 부족하거나 불러오지 못했습니다.")
        else:
            st.session_state["validation"] = {**res, "ticker": ticker}
    v = st.session_state.get("validation")
    if not v:
        st.caption("티커와 기간을 고른 뒤 '검증 실행'을 누르세요.")
        return
    h = v["horizon"]
    section(f"{v['ticker']} · {h}거래일 예측 성능")
    m = st.columns(4)
    edge = v["hit_rate"] - v["always_up_rate"]
    m[0].metric("방향 적중률", f"{v['hit_rate']:.1f}%", f"{edge:+.1f}%p vs '항상 상승'",
                delta_color="normal", help=f"'항상 상승'이라고만 예측해도 {v['always_up_rate']:.1f}% 적중")
    mae_gap = v["model_mae"] - v["naive_mae"]
    m[1].metric("모델 평균 오차", fmt_usd(v["model_mae"]), f"{mae_gap:+.2f} vs 기준선(현재가 유지)",
                delta_color="inverse")
    m[2].metric("전략 누적수익", f"{v['strategy_total']:+.1f}%", f"보유 {v['buyhold_total']:+.1f}%",
                delta_color="off", delta_arrow="off")
    m[3].metric("전략 MDD", f"{v['mdd']:.1f}%", f"보유 {v['buyhold_mdd']:.1f}%", delta_color="off", delta_arrow="off")
    verdict = []
    if edge <= 0:
        verdict.append("방향 적중률이 '항상 상승' 기준보다 높지 않습니다")
    if mae_gap >= 0:
        verdict.append("가격 오차가 '현재가 유지' 기준선보다 크거나 같습니다")
    if verdict:
        st.warning(" · ".join(verdict) + " → 이 신호에 의존할 근거가 약합니다.", icon=":material/warning:")
    else:
        st.success("두 기준선을 모두 이겼습니다. 다만 과거 성과는 미래를 보장하지 않습니다.", icon=":material/verified:")
    st.caption(f"평가 구간 {v['periods']}회 중 {v['exposures']}회 보유 · 비용 반영 구간당 평균 수익률 {v['avg_return']:+.2f}%")

    fig = go.Figure()
    t = v["trades"]
    fig.add_trace(go.Scatter(x=t.index, y=t["strategy_equity"], name="추세 전략", line=dict(color=ACCENT, width=2.4)))
    fig.add_trace(go.Scatter(x=t.index, y=t["buyhold_equity"], name="Buy & Hold", line=dict(color=NEUTRAL, dash="dot")))
    fig.add_hline(y=1, line=dict(color="rgba(148,163,184,.4)", dash="dash", width=1))
    base_layout(fig, 340)
    fig.update_yaxes(title_text="누적 자본 배수", type="log")
    show_chart(fig, key="val_curve")

    section(f"{h}거래일 후 가격 분포", "최근 1년 실제 일간 수익률을 재표집(부트스트랩)한 1만 회 시뮬레이션")
    p = st.columns(4)
    p[0].metric("현재가", fmt_usd(v["current_price"]))
    p[1].metric("중앙값", fmt_usd(v["median"]), f"{(v['median'] / v['current_price'] - 1) * 100:+.1f}%",
                delta_color=kr_delta(v["median"] - v["current_price"]))
    p[2].metric("50% 구간", f"{fmt_usd(v['p25'])} – {fmt_usd(v['p75'])}")
    p[3].metric("90% 구간", f"{fmt_usd(v['p05'])} – {fmt_usd(v['p95'])}")
    st.info(f"현재가보다 낮을 확률 추정치 {v['loss_probability']:.1f}%. 과거 수익률을 재표집한 결과이며 미래를 보장하지 않습니다.",
            icon=":material/info:")
    with st.expander("측정 방법과 한계", icon=":material/menu_book:"):
        st.markdown(f"""
- **기준선 ①:** 미래 가격 = 현재 가격 (가격 오차 비교용)
- **기준선 ②:** '항상 상승'으로 예측 (방향 적중률 비교용)
- **모델:** 직전 60거래일 로그 추세를 다음 {h}거래일로 연장 (±30% 상한)
- **검증:** 각 시점에는 그날까지의 가격만 사용, 보유 기간마다 한 번만 거래 (중복 표본 방지)
- **분포:** 정규분포 대신 실제 수익률을 재표집해 급락(두꺼운 꼬리)을 반영합니다. 그래도 레버리지 ETF는 오차가 클 수 있습니다.
""")


# ==========================================================================
# 페이지: 신호 관제 (반등 신호 점수판 · 과거 확률 · 예측 장부)
# ==========================================================================
PRED_TABLE = "valhalla_predictions"
PRED_FILE = BASE_DIR / "predictions.csv"
PRED_COLUMNS = ["week", "ticker", "close", "chart_score", "macro_score", "signals", "macro_signals",
                "p_up_4w", "base_4w", "n_4w", "p_up_12w", "base_12w", "n_12w", "ret_4w", "ret_12w"]
PRED_SQL = f"""create table if not exists {PRED_TABLE} (
  id bigserial primary key,
  week date not null,
  ticker text not null default 'SOXL',
  created_at timestamptz default now(),
  close double precision, chart_score int, macro_score int,
  signals text, macro_signals text,
  p_up_4w double precision, base_4w double precision, n_4w int,
  p_up_12w double precision, base_12w double precision, n_12w int,
  ret_4w double precision, ret_12w double precision,
  unique (week, ticker)
);"""
ET = ZoneInfo("America/New_York")


def us_asof() -> pd.Timestamp:
    """미국 정규장이 마감된 마지막 날짜 (주봉 마감 판정용)."""
    now = dt.datetime.now(ET)
    day = pd.Timestamp(now.date())
    return day if now.hour >= 16 else day - pd.Timedelta(days=1)


@st.cache_data(ttl=3600, show_spinner=False)
def load_signal_history(ticker: str, partner: str) -> pd.DataFrame | None:
    daily = load_long(ticker, "max", True)
    if daily is None or len(daily) < 300:
        return None
    partner_df = load_long(partner, "max", True) if partner else None
    macro = {t: load_long(t, "max", False) for t in core.MACRO_TICKERS_SIGNAL.values()}
    return core.build_signal_history(daily, partner_df, macro)


@st.cache_data(ttl=1800, show_spinner=False)
def load_daily_signal_history(ticker: str, partner: str, asof: str) -> pd.DataFrame:
    """일봉 버전 신호 기록 (장이 끝난 날까지만). asof는 캐시를 날짜별로 나누는 용도."""
    daily = load_long(ticker, "max", True)
    if daily is None or len(daily) < 300:
        return pd.DataFrame()
    daily = daily[daily.index <= pd.Timestamp(asof)]
    partner_df = load_long(partner, "max", True) if partner else None
    macro = {t: load_long(t, "max", False) for t in core.MACRO_TICKERS_SIGNAL.values()}
    return core.build_daily_signal_history(daily, partner_df, macro)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_daily_positions(ticker: str, partner: str, rules_key: str, asof: str, core_version: str = "") -> pd.DataFrame:
    """일봉 리그 선수들의 날짜별 비중 (+ close 열)."""
    rules = [(int(v), core.normalize_rules(r)) for v, r in json.loads(rules_key)]
    daily = load_long(ticker, "max", True)
    if daily is None or len(daily) < 300:
        return pd.DataFrame()
    daily = daily[daily.index <= pd.Timestamp(asof)]
    partner_df = load_long(partner, "max", True) if partner else None
    dh = load_daily_signal_history(ticker, partner, asof)
    ref = core.trend_reference(ticker, daily, partner_df)
    pos = core.daily_player_positions(daily, ref, dh, rules, ticker)
    pos["close"] = daily["Close"]
    return pos


def render_daily_rules(ticker: str, partner: str, rules: list[tuple[int, dict]]) -> None:
    """일봉 리그: 모든 선수의 오늘 비중과 오늘 신호."""
    asof = f"{us_asof():%Y-%m-%d}"
    pos = cached_daily_positions(ticker, partner, json.dumps([[v, r] for v, r in rules]), asof, core.CORE_VERSION)
    if pos.empty:
        return
    players = pos.drop(columns=["close"])
    today = core.daily_today(players)
    if today.empty:
        return
    day = players.index[-1]
    with st.container(border=True):
        st.markdown(f"**일봉 리그 · {day:%m/%d} 장 마감 기준** · 모든 선수가 매일 비중을 냅니다. 규칙은 '오늘로 끝나는 최근 "
                    "5거래일'로 매일 판단하고, 무한매수 기법·찰스 시스템은 원래 방식대로 매일 매매해요. "
                    f"비중이 25%p 이상 바뀐 날을 매수·매도로 표시해요. ({ticker} ${pos['close'].iloc[-1]:.2f})")
        today.insert(0, "선수", [core.player_label(i) for i in today["id"]])
        today["오늘 비중"] = (today["오늘 비중"] * 100).round(0)
        fired = today[today["오늘 신호"] != ""]
        if not fired.empty:
            st.markdown("오늘 신호: " + " · ".join(
                pill(f"{r['선수']} {r['오늘 신호']}", "stop" if r["오늘 신호"] == "매수" else "info")
                for _, r in fired.iterrows()), unsafe_allow_html=True)
        st.dataframe(today.drop(columns=["id"]), hide_index=True, width="stretch",
                     column_config={"오늘 비중": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
                                    "어제 대비(%p)": st.column_config.NumberColumn(format="%+.0f")})


@st.cache_data(ttl=3600, show_spinner=False)
def cached_daily_vs_weekly(ticker: str, partner: str, rules_key: str, asof: str, core_version: str = "") -> pd.DataFrame:
    """일봉 리그 모든 선수 + 주봉 규칙(금요일에 정한 비중을 다음 주 내내 유지)을 일 단위로 비교."""
    rules = [(int(v), core.normalize_rules(r)) for v, r in json.loads(rules_key)]
    pos = cached_daily_positions(ticker, partner, rules_key, asof, core_version)
    hist = load_signal_history(ticker, partner)
    if pos.empty or hist is None:
        return pd.DataFrame()
    wk = core.complete_weeks(hist, us_asof())
    close = pos["close"]
    players = pos.drop(columns=["close"])
    names = {c: core.player_label(c) + " · 일봉" for c in players.columns}
    names["hold"] = "그냥 보유"
    for v, rule in rules:
        players[f"w{v}"] = core.weekly_to_daily_positions(core.rule_positions(core.action_signals(wk, rule)), close.index)
        names[f"w{v}"] = f"규칙 v{v} · 주봉"
    start = max(players[c].first_valid_index() for c in [f"rule_v{rules[0][0]}", f"w{rules[0][0]}"])
    P, C = players[players.index >= start], close[close.index >= start]
    bt = core.backtest_daily(P, C)
    late = core.backtest_daily(P, C, lag=1)[["전략", "연평균(%)", "최대 낙폭(%)", "칼마", "최근 2년 누적(%)"]].rename(columns={
        "연평균(%)": "하루 늦게 연평균(%)", "최대 낙폭(%)": "하루 늦게 최대 낙폭(%)", "칼마": "하루 늦게 칼마",
        "최근 2년 누적(%)": "하루 늦게 최근 2년(%)"})
    bt = bt.merge(late, on="전략", how="left")
    bt["늦을 때 연평균 차이(%p)"] = (bt["하루 늦게 연평균(%)"] - bt["연평균(%)"]).round(1)
    bt["전략"] = bt["전략"].map(names)
    return bt


@st.cache_data(ttl=300, show_spinner=False)
def load_daily_ledger(backend_name: str) -> pd.DataFrame:
    if backend_name != "supabase":
        return pd.DataFrame()
    try:
        return pd.DataFrame(core.sb_fetch_all(get_supabase(), core.DAILY_TABLE, {}))
    except Exception as exc:
        LOGGER.warning("일봉 리그 기록 조회 실패: %s", exc)
        return pd.DataFrame()


@st.cache_data(ttl=60, show_spinner=False)
def load_predictions(backend_name: str) -> tuple[pd.DataFrame, str | None]:
    """(장부, 오류 메시지). Supabase 테이블이 없으면 오류 메시지를 돌려줌."""
    try:
        if backend_name == "supabase":
            rows = get_supabase().table(PRED_TABLE).select("*").order("week").execute().data or []
            df = pd.DataFrame(rows)
        else:
            df = pd.read_csv(PRED_FILE) if PRED_FILE.exists() else pd.DataFrame()
    except Exception as exc:
        LOGGER.warning("예측 장부 조회 실패: %s", exc)
        return pd.DataFrame(columns=PRED_COLUMNS), str(exc)
    for col in PRED_COLUMNS:
        if col not in df:
            df[col] = np.nan
    return df[PRED_COLUMNS], None


@st.cache_data(ttl=120, show_spinner=False)
def load_rule_state(backend_name: str) -> dict:
    """활성 규칙·승인 대기 제안·이력 (Supabase 없으면 기본 규칙)."""
    default = {"version": 1, "rules": core.normalize_rules(core.ACTION_RULES), "pending": None, "history": [],
               "challengers": [], "live": pd.DataFrame()}
    if backend_name != "supabase":
        return default
    try:
        sb = get_supabase()
        version, rules = core.load_active_rule(sb)
        try:
            live = pd.DataFrame(_sb_fetch_all(core.RULE_SIGNAL_TABLE))
        except Exception:
            live = pd.DataFrame()
        return {"version": version, "rules": rules, "pending": core.pending_proposal(sb), "history": core.rule_history(sb),
                "challengers": core.load_challengers(sb), "live": live}
    except Exception as exc:
        LOGGER.warning("규칙 조회 실패 (테이블 없음?): %s", exc)
        return default


@st.cache_data(ttl=600, show_spinner=False)
def load_reports(backend_name: str) -> pd.DataFrame:
    """매일 자동 점검 스냅샷 (Supabase 전용)."""
    if backend_name != "supabase":
        return pd.DataFrame()
    try:
        return pd.DataFrame(_sb_fetch_all(core.REPORT_TABLE))
    except Exception as exc:
        LOGGER.warning("자동 점검 기록 조회 실패: %s", exc)
        return pd.DataFrame()


def save_prediction(pred: dict) -> None:
    row = {k: pred.get(k) for k in PRED_COLUMNS if k in pred}
    if backend() == "supabase":
        get_supabase().table(PRED_TABLE).upsert(row, on_conflict="week,ticker").execute()
    else:
        df, _ = load_predictions("local")
        df = df[~((df["week"].astype(str) == row["week"]) & (df["ticker"] == row["ticker"]))]
        df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
        _atomic_write(PRED_FILE, df.to_csv(index=False))
    load_predictions.clear()


def _signal_rows(last: pd.Series) -> pd.DataFrame:
    rows = []
    for key, label, desc in core.CHART_SIGNALS:
        v = last.get(key)
        rows.append({"구분": "차트", "신호": label, "상태": "—" if pd.isna(v) else ("✅ 켜짐" if v else "⬜ 꺼짐"),
                     "기준": desc})
    for key, label, desc, ticker in core.MACRO_SIGNALS:
        v = last.get(key)
        rows.append({"구분": "거시", "신호": label, "상태": "—" if pd.isna(v) else ("✅ 켜짐" if v else "⬜ 꺼짐"),
                     "기준": f"{desc} ({ticker})"})
    return pd.DataFrame(rows)


def _streak(history: pd.DataFrame, threshold: int = 3) -> int:
    n = 0
    for score in history["chart_score"].iloc[::-1]:
        if score >= threshold:
            n += 1
        else:
            break
    return n


def render_actions(done: pd.DataFrame, ticker: str, partner: str) -> None:
    """매수·매도 행동 신호: 현재 상태, 차트 표시, 과거 적중률, '신호대로 했다면' 비교."""
    state = load_rule_state(backend())
    rules, text = state["rules"], core.rule_text(state["rules"])
    section(f"매수 · 매도 신호 · 규칙 v{state['version']}", f"매수: {text['매수']} · 매도: {text['매도']}. "
                             "마감된 주봉 기준이며, 조건이 처음 켜진 주에만 표시합니다.")
    sig = core.action_signals(done, rules)
    if sig.empty:
        st.caption("신호를 계산할 데이터가 부족합니다.")
        return
    last = sig.iloc[-1]
    last_act = sig[sig["action"] != ""].tail(1)
    b, sl = rules["buy"], rules["sell"]
    recent = sig["chart_score"].tail(b["weeks"]).tolist()
    c = st.columns([1.3, 1, 1])
    with c[0].container(border=True):
        if last["action"] == "매수":
            st.markdown(f"**이번 주 신호** {pill('매수 신호 발생', 'stop')}", unsafe_allow_html=True)
        elif last["action"] == "매도":
            st.markdown(f"**이번 주 신호** {pill('매도 신호 발생', 'info')}", unsafe_allow_html=True)
        else:
            st.markdown(f"**이번 주 신호** {pill('새 신호 없음', 'warn')}", unsafe_allow_html=True)
        state_txt = {"매수": "매수 신호 이후 구간 (조건이 다시 켜져도 매도 신호 전까지는 새로 표시하지 않음)",
                     "매도": "매도 신호 이후 구간 (매수 신호를 기다리는 중)"}.get(last["state"], "아직 신호 없음")
        st.caption(f"현재 상태: {state_txt}")
        if not last_act.empty:
            r = last_act.iloc[0]
            st.caption(f"마지막 신호: {r.name:%Y-%m-%d} {r['action']} (그때 종가 {fmt_usd(r['close'])}, "
                       f"지금 {(last['close'] / r['close'] - 1) * 100:+.1f}%)")
    c[1].metric("매수 조건 진행", f"{sum(x >= b['chart_min'] for x in recent)} / {b['weeks']}주",
                f"거시 {int(last['macro_score'])}점 (필요 {b['macro_min']}점)", delta_color="off", delta_arrow="off",
                border=True, help=text["매수"])
    c[2].metric("매도 조건 진행", f"{sum(x <= sl['chart_max'] for x in sig['chart_score'].tail(sl['weeks']))} / {sl['weeks']}주",
                "20일선 아래" if last["above_ma20d"] == False else "20일선 위",  # noqa: E712
                delta_color="off", delta_arrow="off", border=True, help=text["매도"])

    for cv, crule in state.get("challengers", []):
        last_c = core.action_signals(done, crule).iloc[-1]
        st.caption(f"도전 규칙 v{cv} ({core.rule_text(crule)['매수']}): 이번 주 "
                   f"{last_c['action'] + ' 신호' if last_c['action'] else '새 신호 없음'} · 현재 상태 {last_c['state'] or '신호 없음'}")
    render_daily_rules(ticker, partner, [(state["version"], rules)] + list(state.get("challengers", [])))
    render_player_chart(ticker, partner, sig.index[-1] - pd.Timedelta(weeks=156))

    bt = core.action_backtest(sig)
    if not bt:
        return
    fmt = {"적중률(%)": st.column_config.NumberColumn(format="%.1f%%"),
           "평소 확률(%)": st.column_config.NumberColumn(format="%.1f%%"),
           "평균 수익(%)": st.column_config.NumberColumn(format="%+.1f%%"),
           "평소 평균(%)": st.column_config.NumberColumn(format="%+.1f%%")}
    t1, t2, t3 = st.tabs(["매수 신호 성적", "매도 신호 성적", "신호대로 했다면"])
    for tab, kind, note in ((t1, "buy", "적중 = 신호 뒤 실제로 오름"), (t2, "sell", "적중 = 신호 뒤 실제로 내림 (피한 하락)")):
        with tab:
            st.caption(f"{note}. '평소 확률'보다 높아야 쓸모 있는 신호입니다. 학습 {bt['start']:%Y-%m}~{bt['cutoff']:%Y-%m} / 검증 = 최근 2년.")
            a, bcol = st.columns(2)
            a.markdown("**학습 구간**")
            a.dataframe(bt[f"train_{kind}"], hide_index=True, width="stretch", column_config=fmt)
            bcol.markdown("**검증 구간 (최근 2년)**")
            bcol.dataframe(bt[f"test_{kind}"], hide_index=True, width="stretch", column_config=fmt)
    with t3:
        sm = bt["summary"]
        k = st.columns(4)
        k[0].metric("신호대로 누적", f"{sm['strategy']:+.0f}%", f"보유 {sm['hold']:+.0f}%", delta_color="off", delta_arrow="off")
        k[1].metric("최대 낙폭", f"{sm['strategy_mdd']:.0f}%", f"보유 {sm['hold_mdd']:.0f}%", delta_color="off", delta_arrow="off")
        k[2].metric("보유 기간 비율", f"{sm['exposure']:.0f}%")
        k[3].metric("신호 횟수", f"{sm['trades']}회")
        eq = bt["equity"]
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=eq.index, y=eq["신호대로"], name="신호대로 (매수→보유, 매도→현금)", line=dict(color=ACCENT, width=2.2)))
        fig2.add_trace(go.Scatter(x=eq.index, y=eq["계속 보유"], name="계속 보유", line=dict(color=NEUTRAL, dash="dot")))
        base_layout(fig2, 300)
        fig2.update_yaxes(type="log", title_text="누적 자본 배수")
        show_chart(fig2, key="act_equity")
        st.caption("매수 신호 다음 주부터 보유, 매도 신호 다음 주부터 현금으로 가정 (편도 비용 0.1% 반영). "
                   "과거 성과는 미래를 보장하지 않으며, 이 신호는 매수·매도 권유가 아닙니다.")
        render_signal_compare(ticker, partner, state)
    try:
        th = titan_latest("theme_radar", "US") if get_titan_engine() is not None else pd.DataFrame()
        semi = th[th["theme"] == "반도체"] if not th.empty else th
        if not semi.empty:
            r = semi.iloc[0]
            st.info(f"함께 볼 것 · 반도체 테마: {int(r['rank'])}위 / {len(th)}개 {('· ' + r['status']) if r['status'] else ''} "
                    f"(4주 전 {int(r['rank_prev']) if pd.notna(r['rank_prev']) else '—'}위). "
                    "매수 신호가 '떠오르는 테마'와 겹치면 더 믿을 만합니다.", icon=":material/hub:")
    except Exception:
        LOGGER.warning("반도체 테마 상태 조회 실패")


def _ev_table(ev_cur: dict | None, ev_new: dict | None) -> pd.DataFrame:
    labels = {"plus_share": "평소보다 나은 종목(%)", "avg_diff": "평균 적중률 차이(%p)", "signals": "매수 신호 수",
              "median_mdd": "신호대로 MDD 중앙값(%)", "median_ret": "신호대로 누적 중앙값(%)", "n_tickers": "평가 종목 수"}
    return pd.DataFrame([{"항목": v, "지금 규칙": (ev_cur or {}).get(k), "제안 규칙": (ev_new or {}).get(k)}
                         for k, v in labels.items()])


def render_rule_improvement() -> None:
    state = load_rule_state(backend())
    section("규칙 개선 · 대표 규칙 vs 도전 규칙", "매달 1일 자동 점검: 후보 432개 중 학습 구간으로 1개를 고르고, 최근 2년에서 지금 규칙보다 "
                     "확실히 나을 때만 제안합니다. 바로 적용하거나, 도전자로 등록해 실전 신호로 경쟁시킬 수 있어요.")
    if backend() != "supabase":
        st.caption("Supabase 연결이 있어야 규칙 버전 관리가 동작합니다.")
        return
    text = core.rule_text(state["rules"])
    st.markdown(f"**대표 규칙 v{state['version']}** · 매수: {text['매수']} · 매도: {text['매도']}")
    p = state["pending"]
    if p:
        params = p["params"] if isinstance(p["params"], dict) else json.loads(p["params"])
        ntext = core.rule_text(core.normalize_rules(params))
        ev = p.get("evaluation") or {}
        if isinstance(ev, str):
            ev = json.loads(ev)
        with st.container(border=True):
            st.markdown(f"**새 규칙 제안 v{p['version']}** {pill('승인 대기', 'warn')}", unsafe_allow_html=True)
            st.markdown(f"- 매수: {ntext['매수']}\n- 매도: {ntext['매도']}")
            st.caption(f"제안 이유: {p.get('reason') or '—'}")
            a, b = st.columns(2)
            a.markdown("**검증 구간 (최근 2년, 고를 때 안 쓴 구간)**")
            a.dataframe(_ev_table(ev.get("current_test"), ev.get("candidate_test")), hide_index=True, width="stretch")
            b.markdown("**학습 구간 (참고)**")
            b.dataframe(_ev_table(ev.get("current_train"), ev.get("candidate_train")), hide_index=True, width="stretch")
            c1, c2, c3, _ = st.columns([1, 1.3, 1, 2])
            now_iso = now_kst().isoformat()
            if c1.button("적용", type="primary", icon=":material/check:", key="rule_accept",
                         help="지금 규칙을 이 규칙으로 바로 교체합니다."):
                core.decide_proposal(get_supabase(), int(p["id"]), "accept", now_iso)
                load_rule_state.clear()
                load_champion_state.clear()
                flash(f"규칙 v{p['version']}을 적용했습니다.")
                st.rerun()
            full = len(state.get("challengers", [])) >= core.MAX_CHALLENGERS
            if c2.button("경쟁시키기", icon=":material/sports_score:", key="rule_challenge", disabled=full,
                         help="지금 규칙은 그대로 두고, 오늘부터 실전 신호로 승부를 가립니다."):
                core.decide_proposal(get_supabase(), int(p["id"]), "challenge", now_iso)
                load_rule_state.clear()
                load_champion_state.clear()
                flash(f"규칙 v{p['version']}을 도전자로 등록했습니다. 매일 실전 신호로 경쟁합니다.")
                st.rerun()
            if c3.button("거절", icon=":material/close:", key="rule_reject"):
                core.decide_proposal(get_supabase(), int(p["id"]), "reject", now_iso)
                load_rule_state.clear()
                load_champion_state.clear()
                flash("제안을 거절했습니다. 지금 규칙을 유지합니다.")
                st.rerun()
    else:
        st.caption("승인 대기 중인 제안이 없습니다.")
    challengers = state.get("challengers", [])
    if challengers:
        st.markdown("**대표 규칙 vs 도전 규칙 (오늘부터 쌓이는 실전 신호로만 비교)**")
        roles = {state["version"]: "대표", **{v: "도전" for v, _ in challengers}}
        live = state.get("live", pd.DataFrame())
        live = live[live["rule_version"].isin(list(roles))] if not live.empty else live
        table = core.rule_competition(live, roles)
        if table.empty:
            st.caption("아직 실전 신호가 없습니다. 매일 아침 자동 점검이 마감된 주의 신호를 기록하고, 4주 뒤 채점합니다.")
        else:
            st.dataframe(table, hide_index=True, width="stretch")
        verdicts = core.promotion_verdicts(table, state["version"]) if not table.empty else {}
        now_iso = now_kst().isoformat()
        for v, crule in challengers:
            row = next((h for h in state["history"] if int(h["version"]) == v), None)
            verdict = verdicts.get(v, "표본 부족 (실전 신호 기록 대기)")
            kind = "ok" if verdict.startswith("승격") else "stop" if verdict.startswith("열세") else "warn"
            with st.container(border=True):
                st.markdown(f"**도전자 v{v}** {pill(verdict.split(' (')[0], kind)} · 매수: {core.rule_text(crule)['매수']}",
                            unsafe_allow_html=True)
                st.caption(verdict + f" · 승격 기준: 매수 채점 {core.PROMOTE_MIN['graded']}건·서로 다른 {core.PROMOTE_MIN['weeks']}주 이상, "
                           f"대표 규칙보다 적중률 +{core.PROMOTE_MIN['hit_gain']:.0f}%p")
                b1, b2, _ = st.columns([1, 1, 3])
                if row and b1.button("대표 규칙으로 승격", key=f"promote_{v}", icon=":material/military_tech:",
                                     type="primary" if verdict.startswith("승격") else "secondary"):
                    core.decide_proposal(get_supabase(), int(row["id"]), "accept", now_iso)
                    load_rule_state.clear()
                    load_champion_state.clear()
                    flash(f"v{v}을 대표 규칙으로 올렸습니다.")
                    st.rerun()
                if row and b2.button("경쟁 종료", key=f"retire_{v}", icon=":material/flag:"):
                    core.decide_proposal(get_supabase(), int(row["id"]), "retire", now_iso)
                    load_rule_state.clear()
                    load_champion_state.clear()
                    flash(f"v{v}의 경쟁을 종료했습니다.")
                    st.rerun()
    runs = load_job_runs(backend())
    if not runs.empty and "source" in runs:
        last = runs[runs["source"] == "rules"].head(1)
        if not last.empty:
            st.caption(f"마지막 규칙 점검 {last.iloc[0]['ran_at']}: {last.iloc[0]['summary']}")
    if state["history"]:
        with st.expander("규칙 버전 이력", icon=":material/history:"):
            rows = []
            for h in state["history"]:
                prm = h["params"] if isinstance(h["params"], dict) else json.loads(h["params"])
                t = core.rule_text(core.normalize_rules(prm))
                rows.append({"버전": h["version"], "상태": {"active": "대표(사용 중)", "proposed": "승인 대기", "rejected": "거절",
                                                          "challenger": "도전자", "retired": "이전 규칙"}.get(h["status"], h["status"]),
                             "매수": t["매수"], "매도": t["매도"], "이유": h.get("reason"),
                             "등록": str(h.get("created_at"))[:16], "결정": str(h.get("decided_at") or "")[:16]})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


@st.cache_data(ttl=300, show_spinner=False)
def load_arena(backend_name: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(선수 비중 기록, AI 위원회 회의록)."""
    if backend_name != "supabase":
        return pd.DataFrame(), pd.DataFrame()
    try:
        pos = pd.DataFrame(_sb_fetch_all(core.POSITION_TABLE))
    except Exception as exc:
        LOGGER.warning("선수 기록 조회 실패: %s", exc)
        pos = pd.DataFrame()
    try:
        mins = pd.DataFrame(_sb_fetch_all(core.MINUTES_TABLE))
    except Exception:
        mins = pd.DataFrame()
    return pos, mins


@st.cache_data(ttl=3600, show_spinner=False)
def cached_player_positions(ticker: str, partner: str, rules_key: str) -> pd.DataFrame:
    """계산 가능한 선수들의 주별 비중표 (마감된 주까지). 마지막 열에 종가."""
    daily = load_long(ticker, "max", True)
    if daily is None:
        return pd.DataFrame()
    partner_df = load_long(partner, "max", True) if partner else None
    hist = core.complete_weeks(load_signal_history(ticker, partner), us_asof())
    rules = [(int(v), core.normalize_rules(r)) for v, r in json.loads(rules_key)]
    pos = core.player_positions(hist, daily, core.trend_reference(ticker, daily, partner_df), rules, ticker)
    if ticker == "SOXL":                       # H안 대기금 (v2027.1) — 화면 비교용, 챔피언 경쟁에는 안 들어가요
        sox = load_long("^SOX", "max", False)
        if sox is not None and not sox.empty:
            pos["h_reserve"] = core.h_reserve_positions(pos.index, sox["Close"], 1)
            pos["h_reserve20"] = core.h_reserve_positions(pos.index, sox["Close"], 20)
    pos["close"] = hist["close"]
    return pos


@st.cache_data(ttl=3600, show_spinner=False)
def cached_agent_compare(ticker: str, partner: str, rules_key: str, champ: str, agents_key: str,
                         core_version: str = "") -> pd.DataFrame:
    """AI 요원 vs 챔피언 vs 무한매수 원칙(① 40분할): 훈련 전·훈련 기간·훈련 뒤 구간별 같은 잣대."""
    pos = cached_player_positions(ticker, partner, rules_key)
    ags = core.agents_for(ticker)
    if pos.empty or not ags:
        return pd.DataFrame()
    meta = next(iter(ags.values()))
    pids = [champ, "inf_mine", *ags.keys()]
    return core.segment_compare(pos.drop(columns=["close"]), pos["close"], pids, core.agent_segments(meta))


@st.cache_data(ttl=3600, show_spinner=False)
def cached_player_backtest(ticker: str, partner: str, rules_key: str, core_version: str = "") -> pd.DataFrame:
    pos = cached_player_positions(ticker, partner, rules_key)
    if pos.empty:
        return pd.DataFrame()
    players = pos.drop(columns=["close"])
    rules = [(int(v), core.normalize_rules(r)) for v, r in json.loads(rules_key)]
    exps = core.experiment_rules(rules[0][1], rules[1:])
    if exps:
        hist = core.complete_weeks(load_signal_history(ticker, partner), us_asof())
        for pid, rule in exps.items():
            players[pid] = core.rule_positions(core.action_signals(hist, rule)).reindex(players.index)
    return core.backtest_players(players, pos["close"])


PLAYER_COLORS = ["#F04452", "#3182F6", "#F5A524", "#22C55E", "#A855F7", "#14B8A6", "#EC4899", "#94A3B8",
                 "#EAB308", "#06B6D4", "#F97316", "#84CC16"]


def signal_compare_table(pos: pd.DataFrame, picked: list[str], fee_bps: float = 10) -> tuple[pd.DataFrame, pd.DataFrame]:
    """주별 비중표 → 고른 선수들의 누적 자본(같은 시작일) + 요약표. 이번 주 비중 × 다음 주 수익률."""
    cols = [p for p in picked if p in pos.columns and pos[p].notna().any()]
    if not cols:
        return pd.DataFrame(), pd.DataFrame()
    start = max(pos[c].first_valid_index() for c in cols)
    p = pos[pos.index >= start]
    ret = p["close"].pct_change().fillna(0)
    eq, rows = {}, []
    for c in cols:
        w = p[c].astype(float).ffill().fillna(0).clip(0, 1)
        held = w.shift(1).fillna(w.iloc[0])
        turn = held.diff().abs().fillna(0)
        e = (1 + held * ret - turn * fee_bps / 10_000).cumprod()
        eq[c] = e
        yrs = max((e.index[-1] - e.index[0]).days / 365.25, 1e-9)
        cagr = (e.iloc[-1] ** (1 / yrs) - 1) * 100
        mdd = ((e / e.cummax()) - 1).min() * 100
        rows.append({"id": c, "누적(배)": round(float(e.iloc[-1]), 2), "연평균(%)": round(float(cagr), 1),
                     "최대 낙폭(%)": round(float(mdd), 1),
                     "칼마": round(float(cagr / abs(mdd)), 2) if mdd < 0 else None,
                     "보유 비율(%)": round(float(held.mean() * 100), 0),
                     "연 매매(회)": round(float(len(core.position_moves(w)) / yrs), 1)})
    return pd.DataFrame(eq), pd.DataFrame(rows)


def render_signal_compare(ticker: str, partner: str, state: dict) -> None:
    """'신호대로 했다면'을 여러 선수(규칙 버전·그냥 보유·H안 대기금·추세 등)로 나란히."""
    rules = [(state["version"], state["rules"])] + list(state.get("challengers", []))
    pos = cached_player_positions(ticker, partner, json.dumps([[v, r] for v, r in rules]))
    if pos.empty:
        return
    players = [c for c in pos.columns if c != "close" and pos[c].notna().any()]
    default = [p for p in (f"rule_v{rules[0][0]}", *[f"rule_v{v}" for v, _ in rules[1:]], "hold", "h_reserve20")
               if p in players]
    st.markdown("**여러 선수 나란히 비교 (주봉 기준, 같은 시작일)**")
    picked = st.multiselect("비교할 선수", players, default=default, format_func=core.player_label,
                            key=f"sig_compare_{ticker}")
    eq, tbl = signal_compare_table(pos, picked)
    if eq.empty:
        st.caption("선수를 골라 주세요.")
        return
    fig = go.Figure()
    for i, c in enumerate(eq.columns):
        fig.add_trace(go.Scatter(x=eq.index, y=eq[c], name=core.player_label(c),
                                 line=dict(color=PLAYER_COLORS[i % len(PLAYER_COLORS)], width=2,
                                           dash="dot" if c == "hold" else None)))
    base_layout(fig, 320)
    fig.update_yaxes(type="log", title_text="누적 자본 배수")
    show_chart(fig, key=f"sig_compare_chart_{ticker}")
    tbl["선수"] = tbl["id"].map(core.player_label)
    st.dataframe(tbl.drop(columns=["id"])[["선수", "누적(배)", "연평균(%)", "최대 낙폭(%)", "칼마", "보유 비율(%)", "연 매매(회)"]],
                 hide_index=True, width="stretch",
                 column_config={"칼마": st.column_config.NumberColumn(format="%.2f", help="연평균 ÷ |최대 낙폭|. 높을수록 위험 대비 수익이 좋음")})
    st.caption(f"고른 선수 모두 데이터가 있는 {eq.index[0]:%Y-%m}부터 같은 자금으로 계산 (이번 주 비중 × 다음 주 수익률, 편도 비용 0.1%). "
               "마감된 주봉까지만 들어가요. 일봉으로 매일 판단했을 때 성적은 '선수 경기장 → 과거 성적 → 일봉 리그 과거 성적' 표에 있어요.")


def render_player_chart(ticker: str, partner: str, view_start: pd.Timestamp) -> None:
    """선수를 골라 차트에 매수·매도 시점과 주별 비중을 겹쳐 봄."""
    state = load_rule_state(backend())
    rules = [(state["version"], state["rules"])] + list(state.get("challengers", []))
    pos = cached_player_positions(ticker, partner, json.dumps([[v, r] for v, r in rules]))
    if pos.empty:
        return
    close = pos["close"]
    players = [c for c in pos.columns if c != "close" and pos[c].notna().any()]
    live, _ = load_arena(backend())
    live = live[live["ticker"] == ticker] if not live.empty else live
    for pid in ("ai_council", "ensemble"):
        if not live.empty and (live["player"] == pid).any():
            players.append(pid)
    champ = load_champion_state(backend())["champion"]["player"]
    lead = f"rule_v{state['version']}"
    default = [p for p in dict.fromkeys([champ, lead]) if p in players] or players[:1]
    label = {p: ("👑 " if p == champ else "") + core.player_label(p) for p in players}
    picked = st.multiselect("차트에 표시할 선수 (최대 4명)", players, default=default, max_selections=4,
                            format_func=lambda p: label[p], key=f"chart_players_{ticker}")
    if not picked:
        st.caption("선수를 골라 주세요.")
        return
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.72, 0.28], vertical_spacing=0.04)
    view_close = close[close.index >= view_start]
    fig.add_trace(go.Scatter(x=view_close.index, y=view_close, name=f"{ticker} 주봉 종가",
                             line=dict(color=GOLD, width=2)), row=1, col=1)
    single = len(picked) == 1
    notes = []
    for i, pid in enumerate(picked):
        color = PLAYER_COLORS[players.index(pid) % len(PLAYER_COLORS)]
        if pid in pos.columns:
            series = pos[pid]
        else:
            g = live[live["player"] == pid].copy()
            series = pd.Series(g["position"].astype(float).to_numpy(), index=pd.to_datetime(g["week"])).sort_index()
        moves = core.position_moves(series)
        moves = moves[moves.index >= view_start]
        for kind, sym in (("매수", "triangle-up"), ("매도", "triangle-down")):
            pts = moves[moves["action"] == kind]
            if pts.empty:
                continue
            y = close.reindex(pts.index)
            txt = [f"{kind} {a * 100:.0f}→{b * 100:.0f}%" for a, b in zip(pts["from"], pts["to"])]
            fill = (UP if kind == "매수" else DOWN) if single else color
            fig.add_trace(go.Scatter(x=pts.index, y=y, mode="markers+text" if single else "markers",
                                     name=f"{label[pid]} {kind}", text=[kind] * len(pts) if single else None,
                                     textposition="bottom center" if kind == "매수" else "top center",
                                     textfont=dict(color=fill, size=11), hovertext=txt, hoverinfo="text+x",
                                     marker=dict(symbol=sym, size=13, color=fill, line=dict(width=1.5, color="#0B1220")),
                                     legendgroup=pid), row=1, col=1)
        w = series[series.index >= view_start] * 100
        fig.add_trace(go.Scatter(x=w.index, y=w, name=f"{label[pid]} 비중", line=dict(color=color, width=2, shape="hv"),
                                 legendgroup=pid, showlegend=not single), row=2, col=1)
        cur = series.dropna()
        if not cur.empty:
            last_move = core.position_moves(series).tail(1)
            lm = (f" · 마지막 {last_move['action'].iloc[0]} {last_move.index[0]:%Y-%m-%d}"
                  if not last_move.empty else "")
            notes.append(f"**{label[pid]}** 이번 주 비중 {cur.iloc[-1] * 100:.0f}%{lm}")
    base_layout(fig, 460)
    fig.update_yaxes(type="log", title_text="가격 (로그)", row=1, col=1)
    fig.update_yaxes(range=[-5, 105], title_text="비중 %", row=2, col=1)
    show_chart(fig, key=f"player_chart_{ticker}")
    st.caption(" · ".join(notes) + ". 비중이 25%p 이상 늘면 매수(▲), 줄면 매도(▼)로 표시합니다. "
               "AI 위원회·앙상블은 실전 기록이 있는 주만 나옵니다.")


@st.cache_data(ttl=120, show_spinner=False)
def load_champion_state(backend_name: str) -> dict:
    """경기장 챔피언과 이력."""
    if backend_name != "supabase":
        return {"champion": {"player": "rule_v1", "reason": "기본"}, "history": []}
    try:
        sb = get_supabase()
        return {"champion": core.load_champion(sb), "history": core.champion_history(sb)}
    except Exception as exc:
        LOGGER.warning("챔피언 조회 실패 (테이블 없음?): %s", exc)
        return {"champion": {"player": "rule_v1", "reason": "기본"}, "history": []}


OUTCOME_TXT = {1.0: "추세 전환", 0.0: "일시 반등"}


@st.cache_data(ttl=3600, show_spinner=False)
def cached_rebound_history(rules_key: str, core_version: str = "") -> tuple[pd.DataFrame, pd.DataFrame]:
    """SOX 반등 사건(1994~)과 정답, 그리고 사건 주의 선수별 SOXL 비중(= 추세 전환 확률)."""
    df = load_long("^SOX", "max", False)
    if df is None or df.empty:
        df = load_long("SOXX", "max", True)
    if df is None or df.empty:
        return pd.DataFrame(), pd.DataFrame()
    close = df["Close"].dropna()
    lab = core.label_rebounds(core.detect_rebounds(close), close)
    if lab.empty:
        return lab, pd.DataFrame()
    lab["base_rate"] = core.rebound_base_rates(lab).to_numpy()
    pos = cached_player_positions("SOXL", core.partner_of("SOXL"), rules_key)
    calls = pos.drop(columns=["close"]).reindex(pd.DatetimeIndex(lab["week"])) if not pos.empty else pd.DataFrame(
        index=pd.DatetimeIndex(lab["week"]))
    calls[core.REBOUND_BASE_PLAYER] = lab["base_rate"].to_numpy()
    data = load_check_inputs()
    if data["credit"] is not None and not data["tnx"].empty and not data["vix"].empty:
        ck = core.check_conditions(data["tnx"], data["vix"], data["credit"])
        calls[core.MACRO_CHECK_PLAYER] = core.check_calls_at(ck, lab["week"]).to_numpy()
    return lab, calls


def _rebound_board(lab: pd.DataFrame, calls: pd.DataFrame) -> None:
    board = core.rebound_scoreboard(lab, calls)
    if board.empty:
        st.caption("아직 채점된 사건이 없습니다.")
        return
    board.insert(0, "선수", [core.player_label(i) for i in board["id"]])
    st.dataframe(board.drop(columns=["id"]), hide_index=True, width="stretch",
                 column_config={"브라이어": st.column_config.NumberColumn(format="%.3f", help="0에 가까울수록 정확"),
                                "기준 대비": st.column_config.NumberColumn(format="%+.3f",
                                                                       help="음수면 '과거 확률'보다 잘 맞힘"),
                                "적중률(%)": st.column_config.NumberColumn(format="%.0f%%"),
                                "전환 예상 평균(%)": st.column_config.NumberColumn(format="%.0f%%")})


def render_rebound_league(rules: list, pos: pd.DataFrame) -> None:
    th = core.REBOUND_RULES
    st.caption(f"반도체 지수(SOX)가 고점 대비 {th['dd_min']:.0f}% 넘게 빠진 상태에서 하루 +{th['day_jump']:.0f}% 이상 "
               f"또는 20일 저점 대비 +{th['from_low']:.0f}% 반등하면 '반등 사건'이 열립니다. 그 주 금요일에 각 선수의 "
               f"SOXL 비중을 '추세 전환 확률'로 보고, {th['horizon_weeks']}주 동안 직전 저점을 깨지 않고 13주 뒤 더 높으면 "
               "추세 전환, 저점을 깨면 그 즉시 일시 반등으로 채점합니다. 기준 선수 '과거 확률'보다 잘 맞혀야 실력입니다.")
    lab, calls = cached_rebound_history(json.dumps([[v, r] for v, r in rules]), core.CORE_VERSION)
    if lab.empty:
        st.caption("지수 데이터를 불러오지 못했습니다.")
        return
    last = lab.iloc[-1]
    done = lab.dropna(subset=["outcome"])
    day = done[done["trigger"].str.startswith("하루")]
    with st.container(border=True):
        status = OUTCOME_TXT.get(last["outcome"]) if pd.notna(last["outcome"]) else "판정 대기"
        st.markdown(f"**가장 최근 사건** · {last['event_date']:%Y-%m-%d} {last['trigger']} "
                    f"(고점 대비 {last['depth']:.0f}% 빠진 뒤) · {pill(status, 'warn' if status == '판정 대기' else 'info')}",
                    unsafe_allow_html=True)
        if status == "판정 대기":
            end = last["week"] + pd.Timedelta(weeks=th["horizon_weeks"])
            st.caption(f"SOX가 {last['prior_low']:,.0f} 아래로 내려가면 바로 '일시 반등' 확정, 그렇지 않고 "
                       f"{end:%Y-%m-%d} 무렵 {last['judge_close'] if pd.notna(last['judge_close']) else 0:,.0f}보다 높으면 '추세 전환'.")
        live_week = last["week"]
        mine = pos[(pos["ticker"] == "SOXL") & (pd.to_datetime(pos["week"]) == live_week)] if not pos.empty else pos
        if mine is not None and not mine.empty:
            pv = mine.set_index("player")["position"].astype(float)
        elif live_week in calls.index:
            pv = calls.loc[live_week].drop(core.REBOUND_BASE_PLAYER, errors="ignore").dropna()
        else:
            pv = pd.Series(dtype=float)
        if core.MACRO_CHECK_PLAYER in calls.columns and live_week in calls.index and pd.notna(calls.loc[live_week, core.MACRO_CHECK_PLAYER]):
            pv = pd.concat([pd.Series({core.MACRO_CHECK_PLAYER: float(calls.loc[live_week, core.MACRO_CHECK_PLAYER])}),
                            pv.drop(core.MACRO_CHECK_PLAYER, errors="ignore")])
        if not pv.empty:
            pv = pd.concat([pd.Series({core.REBOUND_BASE_PLAYER: float(last["base_rate"])}), pv])
            st.caption("이번 사건에 대한 선수별 추세 전환 확률: " + " · ".join(
                f"{core.player_label(k)} {v * 100:.0f}%" for k, v in pv.items()))
        else:
            st.caption(f"선수들의 답은 그 주 금요일 마감 뒤 기록됩니다. 기준 선수(과거 확률)는 {last['base_rate'] * 100:.0f}%.")
    m = st.columns(3)
    m[0].metric("과거 반등 사건", f"{len(done)}건", f"{done['event_date'].min():%Y}년부터" if len(done) else None,
                delta_color="off", delta_arrow="off")
    m[1].metric("그중 추세 전환", f"{done['outcome'].mean() * 100:.0f}%" if len(done) else "—")
    m[2].metric("하루 +5% 반등만 보면", f"{day['outcome'].mean() * 100:.0f}%" if len(day) else "—",
                f"{len(day)}건", delta_color="off", delta_arrow="off")
    a, b = st.tabs(["연습 경기 (과거 사건)", "실전 경기"])
    with a:
        st.caption("SOXL 상장(2010) 이후 사건으로, 계산 가능한 선수들이 그때 어떻게 판단했을지 채점합니다.")
        _rebound_board(lab[lab["week"] >= pd.Timestamp("2010-06-01")], calls)
        if core.MACRO_CHECK_PLAYER in calls.columns:
            long_board = core.rebound_scoreboard(lab, calls[[core.MACRO_CHECK_PLAYER, core.REBOUND_BASE_PLAYER]])
            if not long_board.empty:
                lb = long_board.set_index("id")
                if core.MACRO_CHECK_PLAYER in lb.index:
                    m = lb.loc[core.MACRO_CHECK_PLAYER]
                    st.caption(f"거시 체크리스트는 1994년부터 채점할 수 있어요: {int(m['사건 수'])}건 · 브라이어 {m['브라이어']:.3f} "
                               f"(과거 확률 대비 {m['기준 대비']:+.3f}, 음수면 더 잘 맞힘) · 적중률 {m['적중률(%)']:.0f}%.")
        show = lab.tail(15).iloc[::-1]
        st.dataframe(pd.DataFrame({"날짜": show["event_date"].dt.strftime("%Y-%m-%d"), "계기": show["trigger"],
                                   "직전 낙폭": show["depth"].map(lambda v: f"{v:.0f}%"),
                                   "결과": show["outcome"].map(lambda v: OUTCOME_TXT.get(v, "판정 대기")),
                                   "과거 확률": show["base_rate"].map(lambda v: f"{v * 100:.0f}%")}),
                     hide_index=True, width="stretch")
    with b:
        st.caption(f"{core.REBOUND_LIVE_START} 이후 사건만 실전으로 기록합니다. 사건 주의 실제 기록된 비중으로 채점해요.")
        live_lab = lab[lab["week"] >= pd.Timestamp(core.REBOUND_LIVE_START)]
        if live_lab.empty or pos.empty:
            st.caption("아직 실전 사건이 없습니다.")
        else:
            soxl = pos[pos["ticker"] == "SOXL"].copy()
            soxl["week"] = pd.to_datetime(soxl["week"])
            live_calls = soxl.pivot_table(index="week", columns="player", values="position", aggfunc="last")
            live_calls = live_calls.reindex(pd.DatetimeIndex(live_lab["week"]))
            live_calls[core.REBOUND_BASE_PLAYER] = live_lab["base_rate"].to_numpy()
            if core.MACRO_CHECK_PLAYER in calls.columns:
                live_calls[core.MACRO_CHECK_PLAYER] = calls[core.MACRO_CHECK_PLAYER].reindex(live_calls.index).to_numpy()
            _rebound_board(live_lab, live_calls)
            st.caption(f"실전 사건 {len(live_lab)}건 · 채점 완료 {int(live_lab['outcome'].notna().sum())}건. "
                       "사건이 드물어서 실력 차이가 보이려면 몇 년이 걸려요.")


def render_arena(ticker: str, partner: str) -> None:
    section("선수 경기장", "모든 선수가 매주 종목별 비중(0~100%)을 내고, 다음 주 실제 수익률로 똑같이 채점합니다. "
                       "규칙이든 기준 선수든 AI 위원회든 앙상블이든, 챔피언을 이기면 누구나 챔피언이 될 수 있어요.")
    state = load_rule_state(backend())
    rules = [(state["version"], state["rules"])] + list(state.get("challengers", []))
    pos, mins = load_arena(backend())
    champ_state = load_champion_state(backend())
    champ = champ_state["champion"]["player"]
    alive = {f"rule_v{state['version']}"} | {f"rule_v{v}" for v, _ in state.get("challengers", [])}
    cur_pos = None
    if not pos.empty:
        mine = pos[(pos["ticker"] == ticker) & (pos["player"] == champ)]
        if not mine.empty:
            cur_pos = float(mine.sort_values("week")["position"].iloc[-1])
    msg = f"👑 현재 챔피언: **{core.player_label(champ)}**"
    if cur_pos is not None:
        msg += f" · 이번 주 {ticker} 비중 **{cur_pos * 100:.0f}%**"
    st.info(msg + " — 경기장의 공식 판단은 챔피언의 비중을 따릅니다.", icon=":material/military_tech:")
    if champ.startswith("rule_v") and champ not in alive:
        st.warning(f"챔피언 {core.player_label(champ)}은 경쟁이 종료되어 더 이상 기록되지 않습니다. 아래에서 새 챔피언을 정해 주세요.",
                   icon=":material/warning:")
    t1, t2, t5, t4, t3 = st.tabs(["실전 경기표", f"{ticker} 과거 성적", "일봉 리그", "반등 판별전", "AI 위원회 회의록"])
    with t5:
        st.caption(f"모든 선수가 매일 장 마감 비중을 내고, 다음 거래일 수익률로 채점합니다 ({core.DAILY_LIVE_START}부터). "
                   "매일 아침 자동 점검이 기록해요. 과거 성적은 옆 탭 아래쪽 표에 있어요.")
        led = load_daily_ledger(backend())
        if led.empty:
            st.caption("아직 일봉 리그 기록이 없습니다. 다음 자동 점검부터 쌓여요.")
        else:
            lev = [t for t in core.SIGNAL_UNIVERSE if core.category_of(t) in core.TECHNIQUE_CATEGORIES]
            dscope = st.segmented_control("범위", ["이 종목", f"레버리지 ETF {len(lev)}개", "전체"], default="이 종목",
                                          key="daily_scope") or "이 종목"
            tick = [ticker] if dscope == "이 종목" else (lev if dscope.startswith("레버리지") else None)
            tbl = core.daily_league_table(led, tick)
            if tbl.empty:
                st.caption("채점된 기록이 아직 없습니다 (기록 다음 거래일에 채점).")
            else:
                # 실전 후보 조건 ①: 이 종목 과거 성적(하루 늦게) 칼마 — 일봉 선수 이름으로 맞춤
                hist = {}
                if dscope == "이 종목":
                    try:
                        dvw_ = cached_daily_vs_weekly(ticker, partner, json.dumps([[v, r] for v, r in rules]),
                                                      f"{us_asof():%Y-%m-%d}", core.CORE_VERSION)
                        hist = dict(zip(dvw_["전략"], dvw_["하루 늦게 칼마"])) if not dvw_.empty else {}
                    except Exception as exc:
                        LOGGER.warning("과거 성적 불러오기 실패: %s", exc)
                hold_h = hist.get("그냥 보유")
                tbl["실전 후보"] = [core.live_candidate_status(r, hist.get(core.player_label(r["id"]) + " · 일봉", hist.get(r["선수"])), hold_h)
                                  for _, r in tbl.iterrows()]
                cols = ["선수", "실전 후보", "하루 늦게 누적(%)", "하루 늦게 보유 대비(%p)", "하루 늦게 최대 낙폭(%)", "누적(%)", "보유 대비(%p)",
                        "채점 일수", "종목 수", "평균 비중(%)"]
                st.dataframe(tbl[cols], hide_index=True, width="stretch",
                             column_config={c: st.column_config.NumberColumn(format="%+.2f%%")
                                            for c in ("누적(%)", "하루 늦게 누적(%)", "하루 늦게 최대 낙폭(%)")} |
                                           {c: st.column_config.NumberColumn(format="%+.2f") for c in ("보유 대비(%p)", "하루 늦게 보유 대비(%p)")})
                lo, hi = core.LIVE_CANDIDATE["budget_krw"]
                st.caption(f"채점 {int(tbl['채점 일수'].max())}거래일째. '하루 늦게' = 장 마감 뒤 비중을 보고 다음 날 종가(LOC)에 체결한 현실 기준, "
                           "'누적' = 그날 종가에 체결했다고 친 이상적 기준. 순서는 하루 늦게 기준이에요. "
                           f"실전 후보 조건: ① 이 종목 과거 성적(하루 늦게) 칼마가 그냥 보유보다 높음 ② 실전 기록 {core.LIVE_CANDIDATE['min_days']}거래일(약 3개월) 이상 "
                           f"③ 실전(하루 늦게)도 보유보다 나음. 통과하면 세트와 다른 계좌에서 {lo / 1e4:,.0f}만~{hi / 1e4:,.0f}만 원으로 시작해요.")
    with t4:
        render_rebound_league(rules, pos)
    with t1:
        if pos.empty:
            st.caption("아직 실전 기록이 없습니다. 매일 아침 자동 점검이 선수별 비중을 기록하고, 1주 뒤부터 채점합니다.")
        else:
            lev = [t for t in core.SIGNAL_UNIVERSE if core.category_of(t) in core.TECHNIQUE_CATEGORIES]
            scopes = {"AI 위원회 10개 종목": core.COUNCIL_TICKERS, f"레버리지 ETF {len(lev)}개": lev,
                      "전체 53개 종목": None}
            scope = st.segmented_control("범위", list(scopes), default="AI 위원회 10개 종목",
                                         key="arena_scope") or "AI 위원회 10개 종목"
            tick_scope = scopes[scope]
            table = core.arena_table(pos, tick_scope)
            st.caption("① 내 방식 · ② V2형 · ④ V2+손절+200일선 · ⑥ 50:50(매매기법 연구소와 같은 규칙)과 찰스 SOXL 시스템(TradingView 공개 스크립트)은 "
                       "레버리지 ETF에서만 뜁니다. 같은 조건끼리 비교하려면 '레버리지 ETF' 범위를 보세요. "
                       "챔피언 도전 판정은 항상 같은 종목·같은 주끼리만 맞대어 계산합니다.")
            if table.empty:
                st.caption("채점된 기록이 아직 없습니다 (비중을 낸 다음 주 금요일 종가가 나오면 채점).")
            else:
                verdicts = core.arena_verdicts(pos, champ, tick_scope)
                table["선수"] = [("👑 " if i == champ else "") + n for i, n in zip(table["id"], table["선수"])]
                table["챔피언 도전 판정"] = [("현재 챔피언" if i == champ else verdicts.get(i, ("short", "기록 없음"))[1])
                                     for i in table["id"]]
                st.dataframe(table.drop(columns=["id"]), hide_index=True, width="stretch",
                             column_config={"누적(%)": st.column_config.NumberColumn(format="%+.2f%%"),
                                            "보유 대비(%p)": st.column_config.NumberColumn(format="%+.2f"),
                                            "챔피언 도전 판정": st.column_config.TextColumn(width="large")})
                weeks = int(table["채점 주 수"].max())
                th = core.ARENA_PROMOTE
                st.caption(f"승격 기준: 챔피언과 같은 종목·같은 주로 {th['weeks']}주 이상 맞대결해서 누적 수익이 "
                           f"{th['gain']:.0f}%p 이상 높고, 최대 낙폭이 {th['mdd_slack']:.0f}%p 넘게 나쁘지 않을 것. "
                           "기준을 넘으면 '승격 추천'이 뜨고, 올릴지는 직접 결정합니다."
                           + (f" 지금은 채점 {weeks}주째라 아직 아무도 도전 자격이 없어요." if weeks < th["weeks"] else ""))
                ready = [i for i, (code, _) in verdicts.items() if code == "promote"]
                for pid in ready:
                    cols = st.columns([3, 1], vertical_alignment="center")
                    cols[0].success(f"**{core.player_label(pid)}** — {verdicts[pid][1]}", icon=":material/emoji_events:")
                    if cols[1].button("챔피언으로 올리기", key=f"crown_{pid}", type="primary", width="stretch"):
                        core.crown_champion(get_supabase(), pid, f"{scope} 경기에서 승격: {verdicts[pid][1]}",
                                            pd.Timestamp.now(tz="Asia/Seoul").isoformat())
                        load_champion_state.clear()
                        st.rerun()
            hist_rows = champ_state.get("history") or []
            if hist_rows:
                with st.expander("챔피언 이력"):
                    st.dataframe(pd.DataFrame([{"선수": core.player_label(h["player"]),
                                                "상태": "현재" if h.get("status") == "champion" else "이전",
                                                "이유": h.get("reason"), "등극": str(h.get("created_at") or "")[:16],
                                                "물러남": str(h.get("ended_at") or "")[:16]} for h in hist_rows]),
                                 hide_index=True, width="stretch")
            latest = pos[(pos["ticker"] == ticker)]
            if not latest.empty:
                wk = latest["week"].max()
                cur = latest[latest["week"] == wk].copy()
                cur["선수"] = cur["player"].map(core.player_label)
                cur["이번 주 비중"] = (cur["position"].astype(float) * 100).round(0)
                st.markdown(f"**{ticker} · {str(wk)[:10]} 주 선수별 비중**")
                st.dataframe(cur[["선수", "이번 주 비중", "note"]].rename(columns={"note": "메모"}), hide_index=True,
                             width="stretch", column_config={"이번 주 비중": st.column_config.ProgressColumn(
                                 min_value=0, max_value=100, format="%.0f%%")})
    with t2:
        st.caption("계산 가능한 선수(규칙·추세 필터·변동성 조절·그냥 보유, 레버리지 ETF면 연구소 기법 4개)를 과거 전체에 적용한 결과입니다. "
                   "AI 위원회와 앙상블은 과거로 검증할 수 없어 실전 기록만 봅니다.")
        bt = cached_player_backtest(ticker, partner, json.dumps([[v, r] for v, r in rules]), core.CORE_VERSION)
        if bt.empty:
            st.caption("데이터가 부족합니다.")
        else:
            sort_by = st.segmented_control("정렬", ["칼마", "연평균(%)", "전체 MDD(%)", "최근 2년 칼마"],
                                           default="칼마", key=f"bt_sort_{ticker}") or "칼마"
            bt = bt.sort_values(sort_by, ascending=False, na_position="last")
            pct = {c: st.column_config.NumberColumn(format="%+.1f%%")
                   for c in ("전체 누적(%)", "연평균(%)", "전체 MDD(%)", "최근 2년 누적(%)", "최근 2년 MDD(%)")}
            st.dataframe(bt.drop(columns=["id"]), hide_index=True, width="stretch",
                         column_config={**pct,
                                        "칼마": st.column_config.NumberColumn(format="%.2f", help="연평균 ÷ |최대 낙폭|. 높을수록 위험 대비 수익이 좋음"),
                                        "최근 2년 칼마": st.column_config.NumberColumn(format="%.2f"),
                                        "최장 회복(주)": st.column_config.NumberColumn(help="고점 아래에 머문 가장 긴 기간"),
                                        "연 매매(회)": st.column_config.NumberColumn(format="%.1f", help="비중이 25%p 이상 바뀐 횟수, 1년 평균")})
            if "exp_v3" in set(bt["id"]):
                v3 = bt.set_index("id").loc["exp_v3"]
                lead = bt.set_index("id").get("최근 2년 칼마", pd.Series(dtype=float))
                champ_id = f"rule_v{rules[0][0]}"
                note = ""
                if champ_id in lead.index and pd.notna(v3["최근 2년 칼마"]):
                    better = v3["최근 2년 칼마"] > lead[champ_id] and v3["최근 2년 누적(%)"] > bt.set_index("id").loc[champ_id, "최근 2년 누적(%)"]
                    note = (" 최근 2년(학습에 안 쓴 구간)에서 대표 규칙보다 수익과 칼마가 모두 높아요. 도전 규칙으로 올려볼 만해요."
                            if better else " 최근 2년(학습에 안 쓴 구간)에서는 대표 규칙보다 확실히 낫지 않아요. 아직 올릴 근거가 부족해요.")
                st.caption("🧪 실험 v3는 과거 성적 비교 전용이라 실전 장부·경기장 순위·앙상블에는 들어가지 않아요." + note)
            st.caption("모든 선수가 같은 자금, 이번 주 비중 × 다음 주 수익률, 거래 비용 0.1%로 계산했어요.")
        if core.agents_for(ticker):
            champ_pid = load_champion_state(backend())["champion"]["player"]
            ags = core.agents_for(ticker)
            akey = json.dumps({k: v["genes"] for k, v in ags.items()})
            cmp_ = cached_agent_compare(ticker, partner, json.dumps([[v, r] for v, r in rules]), champ_pid, akey,
                                        core.CORE_VERSION)
            st.markdown(f"**🤖 AI 요원 vs 👑 {core.player_label(champ_pid)} vs 무한매수 원칙 · 구간별 대결**")
            if cmp_.empty:
                st.caption("비교할 데이터가 부족해요.")
            else:
                st.dataframe(cmp_.drop(columns=["id"]), hide_index=True, width="stretch",
                             column_config={c: st.column_config.NumberColumn(format="%+.1f%%")
                                            for c in ("누적(%)", "연평균(%)", "MDD(%)")} |
                                           {"칼마": st.column_config.NumberColumn(format="%.2f")})
                meta = next(iter(ags.values()))
                yrs_txt = f"최근 {meta['years']}년" if meta.get("years") else "최근 몇 년인지 기록이 없어 가장 긴 5년으로 가정한"
                st.caption(f"요원은 {meta.get('trained_at') or '—'}에 {yrs_txt} 차트로 훈련됐어요. "
                           "'훈련에 쓴 기간' 성적은 시험 문제를 미리 본 셈이라 부풀려져 있어요. 진짜 실력은 '훈련 전(본 적 없는 과거)'과 "
                           "'훈련 뒤(실전)' 구간으로 보세요. 무한매수 원칙 = ① 40분할·평단 +10%(하루 1회분 고정). "
                           "요원은 유전자 그대로(분할·공포 매수배수 최대 3배·지정가·익절을 스스로 결정). 셋 다 같은 자금으로 계산.")
        st.markdown("**일봉 리그 과거 성적 · 모든 선수를 매일 판단하면? (주봉 규칙과 비교)**")
        dvw = cached_daily_vs_weekly(ticker, partner, json.dumps([[v, r] for v, r in rules]),
                                     f"{us_asof():%Y-%m-%d}", core.CORE_VERSION)
        if dvw.empty:
            st.caption("비교할 데이터가 부족합니다.")
        else:
            st.dataframe(dvw, hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="%+.1f%%")
                                        for c in ("연평균(%)", "최대 낙폭(%)", "최근 2년 누적(%)", "최근 2년 MDD(%)", "하루 늦게 연평균(%)",
                                                  "하루 늦게 최대 낙폭(%)", "하루 늦게 최근 2년(%)")})
            st.caption("일 단위로 채점했어요(거래 비용 0.1%). 앞쪽 칸 = 신호 나온 그날 종가에 체결(장중 신호를 받아 마감 직전에 주문한 것과 거의 같음). "
                       "'하루 늦게' 칸 = 장 마감 뒤 신호를 보고 다음 날 종가에 체결(아침에 보고 LOC 주문하는 현실). "
                       "차이가 크게 마이너스인 선수는 장중에 대응할 수 없으면 따라 하기 어려운 선수예요. 주봉 규칙은 금요일에 정한 비중을 다음 주 내내 유지해요.")
    with t3:
        if mins.empty:
            st.caption("아직 회의록이 없습니다. AI 위원회(Claude)가 매주 토요일 아침 10개 종목을 회의하고 여기에 기록합니다.")
        else:
            mins = mins.sort_values(["week", "ticker"], ascending=[False, True])
            wk = mins["week"].max()
            st.markdown(f"**{str(wk)[:10]} 주 회의 결과**")
            this = mins[mins["week"] == wk]
            st.dataframe(this[["ticker", "decision", "position", "prob_up"]].rename(columns={
                "ticker": "종목", "decision": "결정", "position": "비중", "prob_up": "4주 상승 확률(%)"}),
                hide_index=True, width="stretch",
                column_config={"비중": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})
            pick = st.selectbox("회의록 보기", this["ticker"].tolist(),
                                index=this["ticker"].tolist().index(ticker) if ticker in this["ticker"].tolist() else 0,
                                key="minutes_pick")
            st.markdown(this[this["ticker"] == pick]["minutes"].iloc[0] or "—")


def signal_selector(prefix: str) -> tuple[str, str]:
    """섹터 → 유형 → 종목 선택 (페이지마다 같은 모양)."""
    c = st.columns([1, 1, 1, 1, 1.4], vertical_alignment="bottom")
    sector = c[0].selectbox("섹터", core.SECTORS + ["직접 입력"], key=f"{prefix}_sector")
    if sector == "직접 입력":
        ticker = c[2].text_input("종목", "SOXL", key=f"{prefix}_ticker").upper().strip()
        partner = c[3].text_input("비교 지수", core.partner_of(ticker), key=f"{prefix}_partner").upper().strip()
    else:
        cats = [k for k in core.CATEGORIES if any(v[1] == k and v[2] == sector for v in core.SIGNAL_UNIVERSE.values())]
        cat = c[1].selectbox("유형", cats, key=f"{prefix}_cat_{sector}")
        options = [t for t, (_, k, sec) in core.SIGNAL_UNIVERSE.items() if k == cat and sec == sector]
        ticker = c[2].selectbox("종목", options, key=f"{prefix}_pick_{sector}_{cat}")
        partner = core.partner_of(ticker)
        c[3].text_input("비교 지수", partner, disabled=True, key=f"{prefix}_partner_{ticker}")
    c[4].caption("섹터와 레버리지(3배·2배·1배·개별 종목)가 다르면 확률과 적중률을 섞지 않고 따로 계산합니다.")
    return ticker, partner


def page_signals() -> None:
    page_header("SIGNAL ROOM", "신호 관제",
                "반등 신호 점수판 · 과거 같은 점수의 실제 결과 · 매주 남기는 예측과 채점",
                [("주봉 기준", ACCENT), ("확률 = 과거 실제 비율", GOLD)])
    ticker, partner = signal_selector("sig")
    with st.spinner("10년 이상 주봉 데이터로 신호를 계산하는 중…"):
        hist = load_signal_history(ticker, partner)
    if hist is None or hist.empty:
        st.error("가격 데이터를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.", icon=":material/cloud_off:")
        return

    asof = us_asof()
    done = core.complete_weeks(hist, asof)
    partial = len(done) < len(hist)
    last = hist.iloc[-1]
    week_label = hist.index[-1].strftime("%Y-%m-%d")
    bt = core.score_backtest(done)
    n_chart, n_macro = len(core.CHART_SIGNALS), len(core.MACRO_SIGNALS)

    section(f"이번 주 점수판 · {week_label} 주" + (" (진행 중)" if partial else " (마감)"),
            "진행 중인 주는 금요일 종가가 나오기 전이라 점수가 바뀔 수 있습니다. 판단은 마감된 주봉으로 하세요.")
    m = st.columns(4)
    m[0].metric("차트 신호", f"{int(last['chart_score'])} / {n_chart}", border=True)
    m[1].metric("거시 신호", f"{int(last['macro_score'])} / {n_macro}", border=True)
    done_score = int(done["chart_score"].iloc[-1]) if len(done) else int(last["chart_score"])
    for i, hz in enumerate(core.HORIZONS):
        p, n = core.shrunk_probability(bt[f"train_{hz}"], done_score)
        base = bt[f"train_{hz}"].attrs.get("base", float("nan"))
        if np.isfinite(p):
            m[2 + i].metric(f"{hz}주 뒤 상승 확률", f"{p:.0f}%", f"{p - base:+.0f}%p vs 평소 {base:.0f}%",
                            delta_color=kr_delta(p - base), border=True,
                            help=f"마감된 주 점수({done_score}점)와 같은 점수였던 과거 {n}주의 실제 결과 (표본 보정 포함)")
        else:
            m[2 + i].metric(f"{hz}주 뒤 상승 확률", "—", border=True)

    streak = _streak(done)
    if streak >= 2:
        st.success(f"마감된 주봉 기준으로 차트 신호 3점 이상이 {streak}주 연속입니다. 반등 가능성이 높아진 구간이에요.",
                   icon=":material/trending_up:")
    elif streak == 1:
        st.info("마감된 주봉 기준으로 차트 신호 3점 이상이 1주 나왔습니다. 다음 주에도 이어지는지 확인하세요.",
                icon=":material/hourglass_top:")
    else:
        st.warning("마감된 주봉 기준으로 아직 반등 신호가 모이지 않았습니다 (3점 미만).", icon=":material/trending_down:")

    st.dataframe(_signal_rows(last), hide_index=True, width="stretch",
                 column_config={"기준": st.column_config.TextColumn(width="large")})

    recent = hist.tail(52)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    colors = [UP if s >= 3 else NEUTRAL for s in recent["chart_score"]]
    fig.add_trace(go.Bar(x=recent.index, y=recent["chart_score"], name="차트 신호 점수", marker_color=colors,
                         opacity=.75), secondary_y=False)
    fig.add_trace(go.Scatter(x=recent.index, y=recent["close"], name=f"{ticker} 주봉 종가",
                             line=dict(color=GOLD, width=2)), secondary_y=True)
    fig.add_hline(y=3, line=dict(color="rgba(240,68,82,.5)", dash="dot", width=1), secondary_y=False)
    base_layout(fig, 320)
    fig.update_yaxes(range=[0, n_chart], dtick=1, title_text="점수", secondary_y=False)
    fig.update_yaxes(type="log", title_text="가격", secondary_y=True, showgrid=False)
    show_chart(fig, key="sig_trend")

    render_actions(done, ticker, partner)
    st.caption("선수 경기장(챔피언·일봉 리그·반등 판별전·회의록)과 규칙 개선은 '선수 경기장' 페이지로, 점수별 과거 성적·섹터 비교·예측 장부는 "
               "'연구실' 페이지로 옮겼어요.")

def page_arena() -> None:
    page_header("ARENA", "선수 경기장", "규칙·기준 선수·연구소 기법·AI 위원회·앙상블의 실전 경기 · 챔피언 · 일봉 리그 · 반등 판별전",
                [("실전 채점", ACCENT), ("챔피언은 직접 결정", GOLD)])
    ticker, partner = signal_selector("arena")
    render_arena(ticker, partner)
    render_rule_improvement()


def render_stress(st_: dict) -> None:
    """스트레스 테스트 · 비교 상대 (매달 1일 자동, 수동 실행 가능)."""
    section("스트레스 테스트 · 비교 상대", "반도체 지수(^SOX)를 하루 3배로 만든 합성 SOXL로 2000년부터 40분할 규칙을 돌려 봤어요. "
            "SOXL이 없던 닷컴 붕괴·금융위기까지 넣은 시험이에요.")
    if not st_:
        st.caption("아직 결과가 없어요. GitHub Actions '스트레스 테스트 · 비교 상대'가 매달 1일에 돌아요.")
        return
    pct = lambda x: f"{x * 100:+.0f}%" if x is not None else "—"
    v = st_.get("validation") or {}
    st.caption(f"실행 {st_.get('run_at', '')} · 합성 검증: 실제 SOXL({v.get('from', '')}~)과 일간 상관 {v.get('corr', 0):.3f}, "
               f"연복리 합성 {pct(v.get('cagr_synth'))} vs 실제 {pct(v.get('cagr_soxl'))}. 가정: {(st_.get('assumptions') or {}).get('rule', '')}, "
               "보수 0.95%·차입금리(FRED 3개월 국채×2)·수수료 0.25%, 2년(504거래일) 단위, 전멸 = 자금 20% 이하.")
    b = st_.get("benchmark") or {}
    if b and "_error" not in b:
        st.markdown("**① 내 실제 입출금으로 비교 (원금 기준)**")
        net = float(b.get("_net_principal") or 0)
        rows = [{"방식": k, "지금 평가(원)": round(vv), "원금 대비": (vv / net - 1) * 100 if net else np.nan}
                for k, vv in b.items() if not k.startswith("_")]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"지금 평가(원)": st.column_config.NumberColumn(format="localized"),
                                    "원금 대비": st.column_config.NumberColumn(format="%+.1f%%")})
        st.caption(f"순원금 {net:,.0f}원을 입금한 날 기준환율로 바꿔 그대로 사서 들고 있었다면(수수료 0.25%, 배당 재투자, 팔지 않아 세금 없음). "
                   f"기준일 {b.get('_asof', '')} · 환율 {b.get('_fx', 0):,.0f}원. ✅ 외부 확인: 야후 종가·서울외국환중개 환율로 누구나 다시 계산 가능.")
    cr = st_.get("crises") or {}
    if cr:
        st.markdown("**② 위기 구간에서 시작했다면 (2년)**")
        rows = [{"구간": k, "SOXL 그냥 보유(합성)": pct(x["underlying"] - 1), "무한매수 결과": pct(x["final"] - 1), "최대 낙폭": pct(x["mdd"]),
                 "전멸": "💀" if x["ruin"] else "", "익절 사이클": x["cycles"],
                 "최저점 뒤 원금 회복": f"{x['recover_days']}일" if x.get("recover_days") is not None else "못 함",
                 "QQQ 나눠 사기": pct(x["qqq_dca_final"] - 1) if x.get("qqq_dca_final") else "—"} for k, x in cr.items()]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    ro = st_.get("rolling") or {}
    if ro:
        st.markdown("**③ 2000년부터 매달 시작해 본 2년 성적 (롤링)**")
        rows = [{"방식": k, "시작 횟수": x.get("n"), "손실로 끝난 비율": pct(x.get("loss_share")).lstrip("+"),
                 "중간값": pct(x.get("median_final", 1) - 1), "나쁜 5%": pct(x.get("p5_final", 1) - 1),
                 "좋은 5%": pct(x.get("p95_final", 1) - 1), "최대 낙폭(최악)": pct(x.get("worst_mdd")),
                 "전멸 비율": pct(x.get("ruin_share")).lstrip("+") if x.get("ruin_share") is not None else "—"} for k, x in ro.items()]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    bo = st_.get("bootstrap") or {}
    if bo:
        st.markdown("**④ 몬테카를로 (반도체 지수 20일 묶음을 섞은 가상 2년 × 1,000개)**")
        m = st.columns(4)
        m[0].metric("전멸 확률", pct(bo.get("ruin_share")).lstrip("+"), border=True)
        m[1].metric("손실로 끝날 확률", pct(bo.get("loss_share")).lstrip("+"), border=True)
        m[2].metric("중간 결과", pct(bo.get("median_final", 1) - 1), f"나쁜 5% {pct(bo.get('p5_final', 1) - 1)}", delta_color="off",
                    delta_arrow="off", border=True)
        m[3].metric("최대 낙폭 중간값", pct(bo.get("median_mdd")), f"원금 회복 못 함 {pct(bo.get('never_recover_share')).lstrip('+')}",
                    delta_color="off", delta_arrow="off", border=True)
    er = st_.get("eras") or []
    if er:
        st.markdown("**⑤ 구간별 파라미터 (걸어가기 검증)**")
        st.dataframe(pd.DataFrame(er), hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.2f배") for c in ("40분할+10%", "1등 값", "앞 구간 1등을 썼다면")})
        st.caption("각 구간 안의 2년 롤링 중간값(배수). '앞 구간 1등을 썼다면'이 '40분할+10%'보다 못하면, 과거 최적값을 쫓는 건 의미가 없다는 뜻이에요. "
                   "AI 요원은 이 시험에 아직 넣지 않았어요(요원은 실제 SOXL 데이터로만 학습돼 합성 구간 적용이 추정이 돼요).")


def render_scout(pct, share) -> None:
    """세트 후보 발굴 (매달 1일 자동)."""
    sc = load_settings(core.SCOUT_KEY, backend()) or {}
    cand = sc.get("candidates") or {}
    st.markdown("### 세트 후보 발굴 (매달 1일 자동)")
    if not cand:
        st.caption("아직 결과가 없어요. GitHub Actions '세트 후보 발굴'을 돌리면 채워져요.")
        return
    won = lambda u: "—" if u is None else f"{u * 1000:,.0f}만"
    usd = lambda v: "—" if v is None else f"${v / 1e6:,.0f}M"
    st.caption("첫 세트 = SOXL H안. 두 번째 세트는 첫 세트 30회차쯤 시작 + 대기금 20일 분할로 같게 두고 구조만 바꿨어요 "
               "(a 전부 SOXL · b 무한매수 SOXL + 대기금만 후보 · c 무한매수·대기금 전부 후보). 같은 후보 안에서는 같은 기간이에요.")
    rk = core.scout_rank(cand, sc.get("rules"))
    rows = []
    for k, x in cand.items():
        S = {sk: (v.get("summary") or {}) for sk, v in (x.get("structs") or {}).items()}
        a, b, c = S.get("a", {}), S.get("b", {}), S.get("c", {})
        ps = x.get("passes") or {}
        ok = [n for n in ("b", "c") if ps.get(n)] if (x.get("liquid") and x.get("low_corr")) else []
        rr = rk.get(k) or {}
        rows.append({"순위": rr.get("rank"), "후보": k, "비고": rr.get("note", ""), "분류": x.get("category"), "통과": " · ".join(ok) if ok else "",
                     "SOXL 상관 (전체/최근2년)": f"{x.get('corr', 0):.2f} / {x.get('corr_recent', 0):.2f}",
                     "반도체 급락일 상관": f"{x.get('corr_down', 0):.2f}", "하루 거래대금": usd(x.get("dollar_vol")),
                     "지금 추세": "켜짐" if x.get("trend_on_now") else "꺼짐",
                     "a 순이익 중간": won(a.get("median_net")), "b 순이익 중간": won(b.get("median_net")), "c 순이익 중간": won(c.get("median_net")),
                     "a 나쁜 5% 손실": won(a.get("p5_worst_net")), "b 나쁜 5% 손실": won(b.get("p5_worst_net")),
                     "c 나쁜 5% 손실": won(c.get("p5_worst_net")),
                     "a 최악": won(a.get("worst_net")), "b 최악": won(b.get("worst_net")), "c 최악": won(c.get("worst_net")),
                     "비교 시작": x.get("from")})
    df = pd.DataFrame(rows)
    df["_o"] = df["순위"].fillna(999)
    df["_b"] = ~df["비고"].str.startswith("기준")
    st.dataframe(df.sort_values(["_o", "_b", "후보"]).drop(columns=["_o", "_b"]), hide_index=True, width="stretch",
                 column_config={"순위": st.column_config.NumberColumn(format="%d위")})
    st.caption("순위 = 통과한 후보 중 '나쁜 5% 손실이 SOXL보다 얕아진 비율 + 순이익 유지(SOXL 대비)의 절반' 점수 순. "
               "구조는 b·c 중 점수가 높은 쪽을 적었어요.")
    r = sc.get("rules") or core.SCOUT_RULES
    st.caption(f"통과 = SOXL 상관 < {r['corr_max']} · 하루 거래대금 ≥ ${r['dollar_vol_min'] / 1e6:.0f}M · 그 구조의 나쁜 5% 손실이 a(전부 SOXL)보다 얕고 "
               f"순이익 중간이 a의 {r['net_keep'] * 100:.0f}% 이상. 금액 = 두 세트 합계 8,000만 기준 순이익(평가 − 넣은 돈).")
    with st.expander("무한매수 그 자체로는 어느 종목이 맞나 (60분할 +10%, 2년 롤링)"):
        st.dataframe(pd.DataFrame([{"종목": k, "1년 변동성": f"{x.get('vol', 0) * 100:.0f}%",
                                    "손실로 끝난 비율": share((x.get("infinite") or {}).get("loss_share")),
                                    "2년 중간 결과": pct(((x.get("infinite") or {}).get("median_final") or 1) - 1),
                                    "나쁜 5%": pct(((x.get("infinite") or {}).get("p5_final") or 1) - 1),
                                    "전멸": share((x.get("infinite") or {}).get("ruin_share")),
                                    "1년 익절 횟수": f"{(x.get('infinite') or {}).get('cycles_per_year') or 0:.1f}",
                                    "1,000만당 월평균 실현": f"{((x.get('infinite') or {}).get('realized_per_month') or 0) * 1000:,.0f}만"}
                                   for k, x in cand.items()]), hide_index=True, width="stretch")
    with st.expander("위기 구간 · 실제 가격 (2025-03~)"):
        cr = []
        for k, x in cand.items():
            for sk, v in (x.get("structs") or {}).items():
                for cn, cv in (v.get("crises") or {}).items():
                    cr.append({"후보·구조": f"{k} · {sk}", "위기": cn, "최대 손실": won(cv.get("worst_net"))})
        if cr:
            st.dataframe(pd.DataFrame(cr).pivot(index="후보·구조", columns="위기", values="최대 손실"), width="stretch")
        st.dataframe(pd.DataFrame([{"후보": k, **{f"실제 {sk}": won(v) for sk, v in (x.get("real") or {}).items()}} for k, x in cand.items()]),
                     hide_index=True, width="stretch")
    st.caption(f"계산 {sc.get('run_at', '')}. 2배 상품(금·은·에너지·원유·금광)은 실제 배수(2배)로 합성했어요.")


def render_robust(pct, share) -> None:
    """세금·환전·환율 넣은 원화 성적 · 앞 구간으로 고르고 뒤 구간 시험 · 추세 기준 민감도."""
    rb = load_settings(core.ROBUST_KEY, backend()) or {}
    if not rb:
        st.caption("아직 결과가 없어요. GitHub Actions '규칙 검증'을 돌리면 채워져요.")
        return
    won = lambda u: "—" if u is None else f"{u * 1000:,.0f}만"
    full, wf, sens = rb.get("full") or {}, rb.get("walk_forward") or {}, rb.get("sensitivity") or {}
    a = rb.get("assumptions") or {}
    st.markdown("**1. 세금·환전·환율을 넣은 원화 기준 성적** (2년씩 굴린 창, 중간값)")
    st.dataframe(pd.DataFrame([{"구성": k, "넣는 돈": won(m.get("deposited")),
                                "순이익 중간 (세전·달러)": won(m.get("pre_median_net")), "순이익 중간 (세후·원화)": won(m.get("median_net")),
                                "낸 세금 중간": won(m.get("median_tax")), "나쁜 5% 손실 (세전)": won(m.get("pre_p5_worst")),
                                "나쁜 5% 손실 (세후·원화)": won(m.get("p5_worst")), "최악 (세후·원화)": won(m.get("worst")),
                                "손실로 끝난 비율 (세후)": share(m.get("loss_share"))} for k, m in full.items()]),
                 hide_index=True, width="stretch")
    st.caption(f"양도세 {a.get('tax_rate', 0.22) * 100:.0f}% (해마다 실현 이익 − {a.get('deduction_krw', 2_500_000) / 1e4:,.0f}만 공제, 여러 세트는 공제 하나를 같이 씀, "
               f"다음 해 5월에 냄) · 환전 비용 {a.get('fx_cost', 0.002) * 100:.1f}%씩 · 원/달러 환율 실제 경로(FRED). "
               "QQQ는 팔지 않아 세금이 없다고 봤어요(끝에 팔면 그때 세금).")
    st.markdown("**2. 앞 구간으로 고르고 뒤 구간에 시험** (점수 = 세후 순이익 중간 + 나쁜 5% 손실의 절반)")
    for g, w in wf.items():
        names = list((w.get("train_rank") or {}).keys())
        st.dataframe(pd.DataFrame([{"구성": k, "앞 구간 (2005~2013 시작) 순위": w["train_rank"][k], "뒤 구간 (2016~ 시작) 순위": w["test_rank"][k],
                                    "전체 세전 순위": (w.get("pre_rank") or {}).get(k), "전체 세후 순위": (w.get("after_rank") or {}).get(k)}
                                   for k in names]).sort_values("앞 구간 (2005~2013 시작) 순위"), hide_index=True, width="stretch")
        rc = w.get("rank_corr")
        st.caption(f"{g}: 앞 구간 1등 '{w.get('pick')}' → 뒤 구간 {w.get('pick_test_rank')}등"
                   + (f" · 두 구간 순위 상관 {rc:+.2f} (1에 가까울수록 과거 1등이 미래에도 잘함)" if rc is not None else ""))
    st.markdown("**3. 추세 기준 바꿔 보기** (세후·원화 순이익 중간 / 나쁜 5% 손실)")
    if sens:
        names = list(next(iter(sens.values())).keys())
        st.dataframe(pd.DataFrame({key: {n: f"{won(v[n].get('median_net'))} / {won(v[n].get('p5_worst'))}" for n in names}
                                   for key, v in sens.items()}), width="stretch")
        st.caption("열 = 50일선/200일선 같은 추세 기준. 지금 쓰는 건 50/200. 기준을 바꿔도 순서가 비슷하면 우연이 아니라는 뜻이에요.")
    st.caption(f"{rb.get('from', '')}부터 · 계산 {rb.get('run_at', '')}")


def render_second_set(pct, share) -> None:
    """두 번째 세트(4,000만)를 SOXL로 한 번 더 vs 다른 3배 ETF — 같은 H안 구조, 같은 날 시작."""
    sd = load_settings(core.SECOND_KEY, backend()) or {}
    sets = sd.get("sets") or {}
    st.caption("첫 세트 = SOXL H안(무한매수 1,000만 + QQQ 1,000만 + 대기금 2,000만, 반도체 지수 추세). "
               "두 번째 세트 = 같은 H안 구조에 종목만 바꿈(추세는 그 종목 기초지수의 200일선). 두 세트 합계 8,000만 기준이에요.")
    if not sets:
        st.caption("아직 결과가 없어요. GitHub Actions '두 번째 세트 비교'를 돌리면 채워져요.")
        return
    won = lambda u: "—" if u is None else f"{u * 1000:,.0f}만"
    base = next((x for k, x in sets.items() if k.startswith("SOXL")), {})
    rows = []
    for k, x in sets.items():
        rows.append({"두 번째 세트": k, "SOXL과 같이 움직임": f"{x.get('corr', 0):.2f}",
                     "반도체 급락일 상관": f"{x.get('corr_down', 0):.2f}",
                     "반도체 -10% 달의 평균": pct(x.get("bad_month_mean")),
                     "손실로 끝난 비율": share(x.get("loss_share")), "2년 중간 결과": pct((x.get("median_final") or 1) - 1),
                     "나쁜 5%": pct((x.get("p5_final") or 1) - 1), "전멸": share(x.get("ruin_share")),
                     "순이익 중간": won(x.get("median_net")), "보통 최대 손실": won(x.get("median_worst_net")),
                     "나쁜 5% 최대 손실": won(x.get("p5_worst_net")), "최악 손실": won(x.get("worst_net")),
                     "두 세트 동시 손실": share(x.get("both_down_share")),
                     "지금 추세": "켜짐" if x.get("trend_on_now") else "꺼짐", "비교 시작": x.get("from")})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if base:
        better = [k for k, x in sets.items() if not k.startswith("SOXL")
                  and (x.get("p5_worst_net") or -99) > (base.get("p5_worst_net") or -99)
                  and (x.get("median_net") or 0) >= 0.7 * (base.get("median_net") or 0)]
        st.markdown("**기준 통과 (나쁜 5% 최대 손실이 SOXL 두 세트보다 얕고, 순이익 중간은 70% 이상)**: "
                    + (", ".join(better) if better else "없음"))
    cr_rows = []
    for k, x in sets.items():
        for cname, v in (x.get("crises") or {}).items():
            cr_rows.append({"두 번째 세트": k, "위기": cname, "최대 손실": won(v.get("worst_net")), "2년 뒤 순이익": won(v.get("net")),
                            "SOXL 세트": won(v.get("net1")), "두 번째 세트 몫": won(v.get("net2"))})
    if cr_rows:
        with st.expander("위기 구간별 (2년)"):
            cdf = pd.DataFrame(cr_rows)
            st.dataframe(cdf.pivot(index="두 번째 세트", columns="위기", values="최대 손실"), width="stretch")
            st.caption("칸 = 그 위기에서 시작했을 때 두 세트 합계의 최대 순손실(평가 − 넣은 돈).")
            st.dataframe(cdf, hide_index=True, width="stretch")
    re_rows = [{"두 번째 세트": k, "실제 ETF": x.get("etf"), **{p: won(v.get("net")) for p, v in (x.get("real") or {}).items()},
                "합성 검증(상관)": f"{(x.get('validation') or {}).get('corr', 0):.3f}"} for k, x in sets.items()]
    with st.expander("실제 ETF 가격으로 (최근)"):
        st.dataframe(pd.DataFrame(re_rows), hide_index=True, width="stretch")
    sg = sd.get("stagger") or {}
    if sg:
        st.markdown("**SOXL로 두 번째 세트를 만든다면 · 시작 시점 엇갈리기**")
        rows = []
        for k, x in sg.items():
            rl = x.get("real") or {}
            rows.append({"방식": k, "손실로 끝난 비율": share(x.get("loss_share")), "2년 중간 결과": pct((x.get("median_final") or 1) - 1),
                         "가장 깊이 빠졌을 때 (나쁜 5%)": pct((x.get("worst_ratio_p5") or 1) - 1),
                         "순이익 중간": won(x.get("median_net")), "보통 최대 손실": won(x.get("median_worst_net")),
                         "나쁜 5% 최대 손실": won(x.get("p5_worst_net")), "최악 손실": won(x.get("worst_net")),
                         "두 번째 세트 시작(거래일, 중간)": f"{x.get('median_start2') or 0:.0f}일 뒤",
                         **{f"실제 {n}": won(v.get("net")) for n, v in rl.items()}})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        crs = {k: {c: won((v or {}).get("worst_net")) for c, v in (x.get("crises") or {}).items()} for k, x in sg.items()}
        st.dataframe(pd.DataFrame(crs).T, width="stretch")
        st.caption("위 표 = 위기에서 시작했을 때 두 세트 합계 최대 순손실. ②·③은 두 번째 세트 돈이 늦게 들어가는 만큼 손실도 이익도 작아질 수 있어서, "
                   "'가장 깊이 빠졌을 때'(넣은 돈 대비 %)도 같이 보세요.")
    mu = sd.get("multi") or {}
    if mu:
        st.markdown("**대기금 한 번에 vs 20일 분할 · 세 세트까지**")

        def mrow(k, x, part):
            m = x.get(part) or {}
            return {"방식": k, "넣는 돈": won(m.get("deposited")), "손실로 끝난 비율": share(m.get("loss_share")),
                    "2년 중간 결과": pct((m.get("median_final") or 1) - 1), "가장 깊이 빠졌을 때 (나쁜 5%)": pct((m.get("worst_ratio_p5") or 1) - 1),
                    "순이익 중간": won(m.get("median_net")), "순이익 좋은 5%": won(m.get("p95_net")),
                    "보통 최대 손실": won(m.get("median_worst_net")), "나쁜 5% 최대 손실": won(m.get("p5_worst_net")),
                    "최악 손실": won(m.get("worst_net"))}
        st.caption("2000년~ (금 3배는 자료가 2004년 말부터라 2005년~ 표에서 비교)")
        st.dataframe(pd.DataFrame([mrow(k, x, "full") for k, x in mu.items() if (x.get("full") or {}).get("n")]),
                     hide_index=True, width="stretch")
        st.caption("2005년~ 같은 기간 (금·부동산 포함 공정 비교)")
        st.dataframe(pd.DataFrame([mrow(k, x, "since2005") for k, x in mu.items()]), hide_index=True, width="stretch")
        with st.expander("위기 구간 · 실제 가격"):
            st.dataframe(pd.DataFrame({k: {c: won(v.get("worst_net")) for c, v in ((x.get("full") or x.get("since2005") or {}).get("crises") or {}).items()}
                                       for k, x in mu.items()}).T, width="stretch")
            st.caption("위기에서 시작했을 때 최대 순손실.")
            st.dataframe(pd.DataFrame({k: {p: won(v.get("net")) for p, v in (x.get("real") or {}).items()} for k, x in mu.items()}).T,
                         width="stretch")
            st.caption("실제 SOXL·QQQ 가격(금·부동산은 합성 3배)으로 돌린 순이익.")
    st.caption(f"롤링 = 2000년(또는 자료 시작)부터 21거래일마다 2년씩. 합성 3배 = 기초지수 하루 수익률 × 3 − 비용 − 2×단기금리. "
               f"ERX·금은 실제 ETF가 2배라 3배 합성 결과와 실제가 달라요. 계산 {sd.get('run_at', '')}.")


def render_stress_plans(sp: dict) -> None:
    """2027 계획 시뮬레이션 3가지."""
    section("2027 계획 시뮬레이션", "같은 합성 데이터(2000~)로 ① 계좌를 늘리는 방식 ② 분할 수 ③ 1배 상품 섞기를 비교했어요. "
            "계좌 1개 = 1,000만 원 = 1로 계산해요.")
    if not sp:
        st.caption("아직 결과가 없어요. GitHub Actions '스트레스 테스트 · 비교 상대'를 돌리면 채워져요.")
        return
    pct = lambda x: "—" if x is None else f"{x * 100:+.0f}%"
    share = lambda x: "—" if x is None else f"{x * 100:.0f}%"
    won = lambda u: "—" if u is None else f"{u * 1000:,.0f}만"
    tabs = st.tabs(["④ 최종 비교 · 2026 방식 vs 2027 조합", "① 계좌 늘리기 vs 고정", "② 분할 수", "③ 1배 상품 섞기",
                    "⑤ 매달 수익 구조 (QQQ 무한매수)", "⑥ 추세 확인될 때만 키우기 (G·H안)", "⑦ 두 번째 세트 비교",
                    "⑧ 규칙 검증 (세금·환율 · 과적합 · 기준)"])
    with tabs[7]:
        render_robust(pct, share)
    with tabs[6]:
        render_second_set(pct, share)
        render_scout(pct, share)
    with tabs[5]:
        tr = (load_settings(core.TREND_KEY, backend()) or {}).get("plans") or {}
        if tr:
            rows = []
            for k, x in sorted(tr.items()):
                rl = x.get("real") or {}
                rows.append({"방식": k, "손실로 끝난 비율": share(x.get("loss_share")), "넣은 돈 대비 중간": pct(x.get("median_final", 1) - 1),
                             "전멸(롤링/가상)": f"{share(x.get('ruin_share'))} / {share(x.get('boot_ruin'))}",
                             "순이익 중간": won(x.get("median_net")), "순이익 좋은 5%": won(x.get("p95_net")),
                             "보통 최대 손실": won(x.get("median_worst_net")), "최악 손실": won(x.get("worst_net")),
                             "넣는 돈": won(x.get("median_deposited")),
                             **{f"실제 {n}": won(v.get("net")) for n, v in rl.items()}})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            on_sh = next(iter(tr.values())).get("trend_on_share")
            st.caption(f"추세 켜짐 = 반도체 지수 종가 > 200일선 그리고 50일선 > 200일선 (하루 늦게 적용). 2000년 이후 켜져 있던 날 {share(on_sh)}. "
                       "금액은 계좌 1개 = 1,000만 원 기준 순이익(평가 − 넣은 돈). '실제'는 실제 SOXL·QQQ 가격으로 돌린 값.")
    with tabs[4]:
        inc = (load_settings("stress_income", backend()) or {}).get("income") or {}
        if inc:
            rows = [{"방식": k, "손실로 끝난 비율": share(x.get("loss_share")), "2년 중간 결과": pct(x.get("median_final", 1) - 1),
                     "나쁜 5%": pct(x.get("p5_final", 1) - 1), "전멸": share(x.get("ruin_share")), "최대 낙폭(최악)": pct(x.get("worst_mdd")),
                     "1,000만당 월평균 실현": f"{(x.get('realized_per_month') or 0) * 1000:,.0f}만",
                     "1년 익절 횟수": f"{x.get('cycles_per_year') or 0:.1f}", "익절 난 달 비율": share(x.get("months_with_profit"))}
                    for k, x in inc.items()]
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("월평균 실현 = 2년 동안 익절로 확정한 이익 ÷ 24 (중간값). 실제로는 몇 달에 한 번 몰아서 나와요('익절 난 달 비율').")
    with tabs[0]:
        cb = (load_settings(core.COMBO_KEY, backend()) or {}).get("combos") or {}
        if not cb:
            st.caption("최종 비교 결과가 아직 없어요.")
        else:
            rows = []
            for k, x in sorted(cb.items()):
                rr = x.get("real_2025") or {}
                rows.append({"방식": k, "손실로 끝난 비율": share(x.get("loss_share")), "중간 결과": pct(x.get("median_final", 1) - 1),
                             "나쁜 5%": pct(x.get("p5_final", 1) - 1), "전멸(롤링)": share(x.get("ruin_share")),
                             "전멸(몬테카를로)": share(x.get("boot_ruin")), "보통 최대 손실액": won(x.get("median_worst_loss_units")),
                             "최악 손실액": won(x.get("worst_loss_units")),
                             "실제 2025-03~지금": pct((rr.get("final") or 1) - 1),
                             **{n: ("💀 " if v.get("ruin") else "") + pct((v.get("final") or 1) - 1) for n, v in (x.get("crises") or {}).items()}})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("모두 '넣은 돈 대비'. 손실액은 계좌 1개 = 1,000만 원 기준. '실제 2025-03~지금'은 첫 계좌를 연 날부터 실제 SOXL·QQQ 가격으로 돌린 결과예요. "
                       "몬테카를로는 반도체 지수와 QQQ를 같은 날짜 묶음으로 섞은 가상 2년 500개.")
    tabs = tabs[1:]
    with tabs[0]:
        rows = []
        for k, x in (sp.get("sizing") or {}).items():
            cr = x.get("crises") or {}
            rows.append({"방식": k, "손실로 끝난 비율": share(x.get("loss_share")), "넣은 돈 대비 중간": pct(x.get("median_final", 1) - 1),
                         "나쁜 5%": pct(x.get("p5_final", 1) - 1), "전멸 비율": share(x.get("ruin_share")),
                         "평균 넣은 돈": won(x.get("median_deposited")), "최악 손실액": won(x.get("worst_loss_units")),
                         **{f"{n} 손실액": won(v.get("worst_loss_units")) for n, v in cr.items()}})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("'최악 손실액' = 2년 동안 (평가액 − 넣은 돈)이 가장 나빴던 금액. 추격 방식은 수익률이 비슷해 보여도 돈을 더 넣은 뒤에 빠져서 손실 '금액'이 커져요.")
    with tabs[1]:
        rows = []
        for k, x in (sp.get("splits") or {}).items():
            rows.append({"분할": k, "손실로 끝난 비율": share(x.get("loss_share")), "중간": pct(x.get("median_final", 1) - 1),
                         "나쁜 5%": pct(x.get("p5_final", 1) - 1), "전멸(롤링)": share(x.get("ruin_share")),
                         "전멸(몬테카를로)": share(x.get("boot_ruin")), "최대 낙폭 중간": pct(x.get("median_mdd")),
                         "1년 익절 횟수": f"{x.get('cycles_per_year', 0):.1f}",
                         **{f"{n}": ("💀 " if v.get("ruin") else "") + pct(v.get("final", 1) - 1) for n, v in (x.get("crises") or {}).items()}})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("분할이 많을수록 하루 매수가 작아져 급락을 더 오래 버티지만, 오를 때 들고 있는 양이 적어 익절이 늦어져요.")
    with tabs[2]:
        rows = []
        for k, x in (sp.get("mix") or {}).items():
            rows.append({"새 돈 나누기": k, "손실로 끝난 비율": share(x.get("loss_share")), "중간": pct(x.get("median_final", 1) - 1),
                         "나쁜 5%": pct(x.get("p5_final", 1) - 1), "좋은 5%": pct(x.get("p95_final", 1) - 1),
                         "전멸": share(x.get("ruin_share")), "최대 낙폭(최악)": pct(x.get("worst_mdd")),
                         **{f"{n}": ("💀 " if v.get("ruin") else "") + pct((v.get("final") or 1) - 1) for n, v in (x.get("crises") or {}).items()}})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("1배 상품은 24개월에 나눠 사서 보유. 무한매수 비중을 줄이면 좋은 경우의 수익은 줄지만 전멸·큰 손실이 빠르게 줄어요.")
    st.caption(f"실행 {sp.get('run_at', '')} · 과거 합성 데이터 결과라 앞으로를 보장하지 않아요. ✅ 외부 확인: testfol.io 같은 백테스트 도구에서 "
               "SOXL·QQQ 조합을 같은 기간으로 돌려 비슷한 방향이 나오는지 볼 수 있어요.")


def page_research() -> None:
    page_header("RESEARCH", "연구실", "점수별 과거 성적 · 섹터·유형별 비교 · 예측 장부 (매일 볼 필요는 없는 연구용 자료)",
                [("주봉 기준", ACCENT)])
    try:
        render_stress(load_settings(core.STRESS_KEY, backend()))
        render_stress_plans(load_settings(core.STRESS_PLANS_KEY, backend()))
    except Exception as exc:
        LOGGER.exception("스트레스 테스트 표시 실패")
        st.warning(f"스트레스 테스트를 그리지 못했어요: {exc}")
    ticker, partner = signal_selector("res")
    with st.spinner("10년 이상 주봉 데이터로 신호를 계산하는 중…"):
        hist = load_signal_history(ticker, partner)
    if hist is None or hist.empty:
        st.error("가격 데이터를 불러오지 못했습니다.", icon=":material/cloud_off:")
        return
    asof = us_asof()
    done = core.complete_weeks(hist, asof)
    bt = core.score_backtest(done)
    section("점수별 과거 성적", f"{bt['start']:%Y-%m} ~ {bt['cutoff']:%Y-%m}은 학습 구간, 그 뒤 최근 2년은 확률 계산에 쓰지 않은 "
                         "검증 구간입니다. 두 구간의 방향이 비슷해야 믿을 만한 신호예요.")
    tabs = st.tabs([f"{hz}주 뒤" for hz in core.HORIZONS] + ["거시 점수별"])
    fmt = {"상승 확률(%)": st.column_config.NumberColumn(format="%.1f%%"),
           "평균 수익(%)": st.column_config.NumberColumn(format="%+.1f%%"),
           "중앙값(%)": st.column_config.NumberColumn(format="%+.1f%%")}
    for tab, hz in zip(tabs, core.HORIZONS):
        with tab:
            a, b = st.columns(2)
            for col, key, name in ((a, f"train_{hz}", "학습 구간"), (b, f"test_{hz}", "검증 구간 (최근 2년)")):
                table = bt[key]
                col.markdown(f"**{name}** · 평소 상승 확률 {table.attrs['base']:.1f}% · {table.attrs['n']}주")
                col.dataframe(table, hide_index=True, width="stretch", column_config=fmt)
    with tabs[-1]:
        mbt = core.score_backtest(done, "macro_score")
        a, b = st.columns(2)
        for col, key, name in ((a, "train_4", "학습 구간 · 4주 뒤"), (b, "test_4", "검증 구간 · 4주 뒤")):
            table = mbt[key]
            col.markdown(f"**{name}** · 평소 {table.attrs['base']:.1f}%")
            col.dataframe(table, hide_index=True, width="stretch", column_config=fmt)

    section("섹터 · 유형별 과거 비교", "같은 매수 규칙을 13개 섹터의 3배·2배·1배 ETF·개별 종목에 똑같이 적용한 과거 성적입니다. "
                                  "'차이(%p)'가 한 섹터가 아니라 여러 섹터에서 꾸준히 플러스여야 우연이 아닌 신호예요.")
    n_uni = len(core.SIGNAL_UNIVERSE)
    reports = load_reports(backend())
    latest_day = str(reports["date"].max())[:10] if not reports.empty else None
    if latest_day:
        st.caption(f"매일 아침 자동 점검 결과 · 기준일 {latest_day} (미국 장 마감 기준). 아래 버튼은 지금 바로 다시 계산할 때만 쓰세요.")
    if st.button(f"지금 다시 계산 ({n_uni}개 종목 · 3~5분)", icon=":material/compare_arrows:", key="cmp_run"):
        rows = []
        prog = st.progress(0.0, text="종목별 신호 계산 중…")
        for i, (t, (p, _, _)) in enumerate(core.SIGNAL_UNIVERSE.items()):
            try:
                h = load_signal_history(t, p)
                if h is not None and not h.empty:
                    row = core.ticker_summary(core.action_signals(core.complete_weeks(h, us_asof()),
                                                              load_rule_state(backend())["rules"]), t)
                    if row:
                        rows.append(row)
            except Exception:
                LOGGER.exception("비교 계산 실패: %s", t)
            prog.progress((i + 1) / n_uni, text=f"{t} 완료 ({i + 1}/{n_uni})")
        prog.empty()
        st.session_state["sig_compare"] = pd.DataFrame(rows)
    cmp_df = st.session_state.get("sig_compare")
    if cmp_df is None and latest_day:
        cmp_df = core.report_to_compare(reports[reports["date"].astype(str).str[:10] == latest_day])
    tables = core.compare_tables(cmp_df) if cmp_df is not None and not cmp_df.empty else {}
    if tables:
        share = tables["plus_share"]
        if np.isfinite(share):
            msg = f"검증 구간(최근 2년)에서 매수 신호가 평소보다 나았던 종목: {share:.0f}%"
            (st.success if share >= 60 else st.warning if share >= 40 else st.error)(
                msg + (" → 여러 섹터에서 통하는 편" if share >= 60 else " → 섹터·종목에 따라 갈림" if share >= 40
                       else " → 이 규칙은 믿기 어려움"), icon=":material/fact_check:")
        g1, g2, g3, g4 = st.tabs(["섹터 × 유형 격자", "유형별", "섹터별", "날짜별 추이"])
        with g4:
            trend = core.plus_share_trend(reports)
            if trend.empty or len(trend) < 2:
                st.caption("자동 점검이 이틀 이상 쌓이면 추이가 표시됩니다. 이 선이 꾸준히 50% 위에 있어야 신호가 계속 통하는 거예요.")
            else:
                figt = go.Figure()
                for i, col in enumerate(trend.columns):
                    figt.add_trace(go.Scatter(x=trend.index, y=trend[col], name=col, mode="lines+markers",
                                              line=dict(width=3 if col == "전체" else 1.5,
                                                        color=ACCENT if col == "전체" else SERIES[(i + 1) % len(SERIES)])))
                figt.add_hline(y=50, line=dict(color="rgba(148,163,184,.5)", dash="dot"))
                base_layout(figt, 300)
                figt.update_yaxes(range=[0, 100], ticksuffix="%", title_text="평소보다 나은 종목 비율")
                show_chart(figt, key="cmp_trend")
        with g1:
            st.caption("칸의 숫자 = 검증 구간 매수 신호 4주 적중률 − 평소 확률 (%p). 빨강이 많을수록 신호가 통한 곳입니다.")
            def _cell(v):
                if pd.isna(v):
                    return ""
                a = min(abs(float(v)) / 20, 1) * .55
                rgb = "240,68,82" if v > 0 else "49,130,246"
                return f"background-color: rgba({rgb},{a:.2f})"
            st.dataframe(tables["grid"].style.format("{:+.1f}", na_rep="—").map(_cell), width="stretch",
                         height=36 * (len(tables["grid"]) + 1) + 4)
        with g2:
            st.dataframe(tables["by_cat"], hide_index=True, width="stretch")
        with g3:
            st.dataframe(tables["by_sec"], hide_index=True, width="stretch")
        with st.expander("종목별 상세", icon=":material/table_chart:"):
            st.dataframe(cmp_df, hide_index=True, width="stretch")
    else:
        st.caption("버튼을 누르면 결과가 이 화면에 유지됩니다.")

    section("예측 장부", "매일 아침 자동 점검이 마감된 주의 예측을 주 1건씩 남기고, 4·12주가 지나면 실제 결과로 채점합니다. "
                     "기록된 예측은 고치지 않습니다.")
    ledger, err = load_predictions(backend())
    if err and backend() == "supabase":
        st.warning("예측 장부 테이블이 아직 없습니다. Supabase → SQL Editor에서 아래 SQL을 한 번 실행하세요.",
                   icon=":material/table_chart:")
        st.code(PRED_SQL, language="sql")
    else:
        all_ledger = ledger
        health = core.live_health(all_ledger)
        if health:
            kinds = {"정상": "ok", "주의": "stop", "표본 부족": "warn"}
            st.markdown("**실전 건강 상태 (매일 자동 채점)** &nbsp;" + " ".join(
                pill(f"{h['유형']}: {h['상태']}", kinds[h["상태"]]) for h in health), unsafe_allow_html=True)
            st.caption(" · ".join(f"{h['유형']} {h['설명']}" for h in health))
            if any(h["상태"] == "주의" for h in health):
                st.warning("실전에서 '평소 확률'보다 못한 유형이 있습니다. 그 유형의 신호는 당분간 참고하지 마세요.",
                           icon=":material/health_and_safety:")
        ledger = ledger[ledger["ticker"] == ticker] if not ledger.empty else ledger
        by_cat = core.ledger_by_category(all_ledger, 4)
        if not by_cat.empty:
            st.markdown("**실전 성적 (4주 예측)** · 종목 하나보다 유형·섹터 전체가 더 믿을 만한 근거예요.")
            a, b = st.columns(2)
            a.dataframe(by_cat, hide_index=True, width="stretch")
            b.dataframe(core.ledger_by_sector(all_ledger, 4), hide_index=True, width="stretch")
        st.markdown(f"**{ticker} 예측 기록**")
        graded = core.grade_predictions(ledger, done["close"])
        if graded is None or graded.empty:
            st.caption("아직 기록된 예측이 없습니다. 자동 실행이 돌거나 아래 버튼으로 첫 예측을 남기면 여기에 쌓입니다.")
        else:
            for hz in core.HORIZONS:
                table, summ = core.calibration(graded, hz)
                if not summ or summ.get("n", 0) == 0:
                    st.caption(f"{hz}주 예측: 채점할 수 있는 기록이 아직 없습니다 ({hz}주가 지나야 채점).")
                    continue
                k = st.columns(4)
                k[0].metric(f"{hz}주 예측 채점 수", f"{summ['n']}건")
                k[1].metric("방향 적중률", f"{summ['direction_hit']:.0f}%",
                            help="50% 이상이라고 한 주에 실제로 올랐고, 50% 미만이라고 한 주에 실제로 내린 비율")
                k[2].metric("확률 오차 (브라이어)", f"{summ['brier']:.3f}",
                            f"{summ['brier'] - summ['brier_base']:+.3f} vs 평소 확률", delta_color="inverse",
                            help="낮을수록 좋습니다. '평소 상승 확률'만 말했을 때보다 낮아야 신호가 쓸모 있어요.")
                k[3].metric("실제 상승 비율", f"{summ['up_rate']:.0f}%")
                st.dataframe(table, hide_index=True, width="stretch")
                if summ["n"] < 20:
                    st.caption("채점 건수가 20건 미만이라 아직 판단하기 이릅니다. 최소 20~30건이 쌓인 뒤 평가하세요.")
            show = graded.sort_values("week", ascending=False)
            st.dataframe(show, hide_index=True, width="stretch",
                         column_order=["week", "close", "chart_score", "macro_score", "p_up_4w", "ret_4w",
                                       "p_up_12w", "ret_12w", "signals", "macro_signals"],
                         column_config={"week": "주(금)", "close": st.column_config.NumberColumn("종가", format="$%.2f"),
                                        "chart_score": "차트 점수", "macro_score": "거시 점수",
                                        "signals": "켜진 차트 신호", "macro_signals": "켜진 거시 신호",
                                        "p_up_4w": st.column_config.NumberColumn("4주 상승확률", format="%.0f%%"),
                                        "p_up_12w": st.column_config.NumberColumn("12주 상승확률", format="%.0f%%"),
                                        "ret_4w": st.column_config.NumberColumn("4주 실제", format="%+.1f%%"),
                                        "ret_12w": st.column_config.NumberColumn("12주 실제", format="%+.1f%%")})
        last_done = done.index[-1].strftime("%Y-%m-%d") if len(done) else None
        recorded = set(ledger["week"].astype(str).str[:10]) if not ledger.empty else set()
        if last_done and last_done not in recorded:
            if st.button(f"마감된 주({last_done}) 예측 지금 기록", icon=":material/edit_note:"):
                pred = core.make_prediction(done, ticker)
                try:
                    save_prediction(pred)
                    flash("예측을 기록했습니다.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"기록 실패: {exc}")

    with st.expander("이 점수판을 쓰는 방법과 한계", icon=":material/menu_book:"):
        st.markdown("""
- **한 주가 아니라 흐름으로 보세요.** 차트 신호 3점 이상이 **2주 연속**(마감 주봉 기준)일 때를 반등 확인 신호로 봅니다.
- **확률은 과거 실제 비율입니다.** 같은 점수가 나왔던 주 이후 4·12주 동안 실제로 올랐던 비율이며, 표본이 적은 점수는 평소 확률 쪽으로 보정합니다.
- **검증 구간을 꼭 확인하세요.** 학습 구간에서만 좋고 최근 2년 검증 구간에서 다르면 우연이었을 가능성이 큽니다.
- **조건을 자주 바꾸지 마세요.** 결과를 보고 신호 기준을 계속 고치면 과거에만 맞는 규칙이 됩니다. 점검은 예측이 20~30건 쌓인 뒤 한 달에 한 번이면 충분합니다.
- **3배 레버리지 ETF는 오차가 큽니다.** 이 화면은 판단을 돕는 참고 자료이며 매수·매도를 권유하지 않습니다.
""")


# ==========================================================================
# 페이지: 종목 발굴 (타이탄봇이 매일 계산한 테마·주도주·수급을 읽기만 함)
# ==========================================================================
TITAN_APP_URL = "https://titanbot.streamlit.app"


@st.cache_resource(show_spinner=False)
def _titan_engine(uri: str):
    from sqlalchemy import create_engine
    return create_engine(uri, pool_pre_ping=True, pool_recycle=1800)


def get_titan_engine():
    """Secrets를 매번 읽음 (연결 정보가 없던 상태가 캐시에 남지 않도록)."""
    try:
        uri = st.secrets.get("TITAN_DB_URI")
    except Exception:
        uri = None
    uri = uri or os.environ.get("TITAN_DB_URI")
    return _titan_engine(uri) if uri else None


@st.cache_data(ttl=600, show_spinner=False)
def titan_query(sql: str, params: tuple = ()) -> pd.DataFrame:
    from sqlalchemy import text
    eng = get_titan_engine()
    if eng is None:
        return pd.DataFrame()
    try:
        with eng.connect() as conn:
            return pd.read_sql(text(sql), conn, params=dict(params))
    except Exception as exc:
        LOGGER.warning("타이탄 DB 조회 실패: %s", exc)
        return pd.DataFrame()


def titan_latest(table: str, market: str) -> pd.DataFrame:
    return titan_query(f"SELECT * FROM {table} WHERE market=:m AND date = "
                       f"(SELECT MAX(date) FROM {table} WHERE market=:m) ORDER BY id", (("m", market),))


def hit_stats(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for hz, label in (("ret_5d", "5거래일 뒤"), ("ret_20d", "20거래일 뒤")):
        s = pd.to_numeric(df.get(hz), errors="coerce").dropna() if not df.empty else pd.Series(dtype=float)
        rows.append({"기간": label, "채점 수": len(s),
                     "적중률(%)": round(float((s > 0).mean() * 100), 1) if len(s) else None,
                     "평균 수익(%)": round(float(s.mean()), 2) if len(s) else None})
    return pd.DataFrame(rows)


def page_discover() -> None:
    page_header("DISCOVERY", "종목 발굴", "돈이 몰리는 테마 · 주도주 · 수급 (타이탄봇이 매일 아침 계산한 결과)",
                [("계산: 타이탄봇", MAGENTA), ("매일 자동 채점", GOLD)])
    if get_titan_engine() is None:
        st.warning("타이탄봇 DB 연결 정보가 없습니다. Streamlit → 발할라 앱 Settings → Secrets에 아래 한 줄을 추가하세요. "
                   "값은 타이탄봇의 DB_URI와 같습니다.", icon=":material/link_off:")
        st.code('TITAN_DB_URI = "postgresql+psycopg2://사용자:비밀번호@호스트:6543/postgres"', language="toml")
        return
    market = st.segmented_control("시장", ["US", "KR"], default="US", key="disc_mkt",
                                  format_func=lambda m: "미국" if m == "US" else "한국") or "US"
    themes_df = titan_latest("theme_radar", market)
    if themes_df.empty:
        st.info("아직 기록이 없습니다. 타이탄봇의 '테마·주도주·수급' 탭에서 계산하거나 내일 아침 자동 실행을 기다려 주세요.",
                icon=":material/hourglass_top:")
        st.link_button("타이탄봇 열기", TITAN_APP_URL, icon=":material/open_in_new:")
        return

    themes_df = themes_df.sort_values("rank")
    section(f"테마 순위 · 기준일 {themes_df['date'].iloc[0]}",
            "테마 점수 = 1주(20%) · 1개월(30%) · 3개월(50%) 수익률 순위의 가중 합. 4주 전보다 순위가 3계단 이상 오르면 '떠오르는 테마'.")
    hot = themes_df[themes_df["status"].isin(["주도 테마", "떠오르는 테마"])]
    cards = st.columns(max(min(len(hot), 4), 1))
    if hot.empty:
        st.caption("지금은 뚜렷하게 돈이 몰리는 테마가 없습니다.")
    for col, (_, r) in zip(cards, hot.head(4).iterrows()):
        col.metric(r["status"], r["theme"], f"3개월 {r['ret_3m']:+.1f}% · {int(r['rank'])}위",
                   delta_color=kr_delta(r["ret_3m"]), border=True)
    fig = go.Figure(go.Bar(x=themes_df["score"], y=themes_df["theme"], orientation="h",
                           marker_color=[UP if s in ("주도 테마", "떠오르는 테마") else NEUTRAL for s in themes_df["status"]],
                           text=[f"{v:.0f}" for v in themes_df["score"]], textposition="outside"))
    base_layout(fig, max(260, 26 * len(themes_df)), legend=False)
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(range=[0, 105], title_text="테마 점수")
    show_chart(fig, key="disc_themes")
    with st.expander("테마 상세 표", icon=":material/table_chart:"):
        st.dataframe(themes_df[["rank", "theme", "ticker", "status", "score", "ret_1w", "ret_1m", "ret_3m", "rs_3m",
                                "rank_prev"]], hide_index=True, width="stretch",
                     column_config={"rank": "순위", "theme": "테마", "ticker": "대표 ETF", "status": "상태",
                                    "score": st.column_config.NumberColumn("점수", format="%.0f"),
                                    "ret_1w": st.column_config.NumberColumn("1주", format="%+.1f%%"),
                                    "ret_1m": st.column_config.NumberColumn("1개월", format="%+.1f%%"),
                                    "ret_3m": st.column_config.NumberColumn("3개월", format="%+.1f%%"),
                                    "rs_3m": st.column_config.NumberColumn("지수 대비", format="%+.1f%%p"),
                                    "rank_prev": "4주 전 순위"})

    section("주도주 후보", "지수 대비 강도(50) + 52주 고점 근접(30) + 이동평균선 정배열(20). 상위 테마 종목을 먼저 보여 줍니다.")
    leaders = titan_latest("leader_radar", market)
    if market == "KR":
        kr = titan_query("SELECT * FROM radar_signals WHERE market='KR' AND date = "
                         "(SELECT MAX(date) FROM radar_signals WHERE market='KR') ORDER BY rs DESC")
        if kr.empty:
            st.caption("한국 주도주 후보(타이탄 KRX 레이더) 기록이 아직 없습니다.")
        else:
            st.caption(f"타이탄 KRX 레이더 · 기준일 {kr['date'].iloc[0]} (거래대금 상위 · 정배열 · 코스피 대비 RS)")
            st.dataframe(kr[["ticker", "name", "price", "rs", "gap"]].head(20), hide_index=True, width="stretch",
                         column_config={"ticker": "코드", "name": "종목", "price": st.column_config.NumberColumn("현재가", format="localized"),
                                        "rs": st.column_config.NumberColumn("코스피 대비(%p)", format="%+.1f"),
                                        "gap": st.column_config.NumberColumn("20일선 이격(%)", format="%+.1f")})
    elif leaders.empty:
        st.caption("기록 없음")
    else:
        top = list(themes_df.head(5)["theme"])
        lv = leaders.assign(_top=leaders["theme"].isin(top)).sort_values(["_top", "score"], ascending=[False, False])
        st.dataframe(lv[["theme", "ticker", "price", "score", "rs_3m", "ret_3m", "from_high", "aligned"]].head(25),
                     hide_index=True, width="stretch",
                     column_config={"theme": "테마", "ticker": "종목", "price": st.column_config.NumberColumn("현재가", format="$%.2f"),
                                    "score": st.column_config.ProgressColumn("주도주 점수", min_value=0, max_value=100, format="%.0f"),
                                    "rs_3m": st.column_config.NumberColumn("지수 대비", format="%+.1f%%p"),
                                    "ret_3m": st.column_config.NumberColumn("3개월", format="%+.1f%%"),
                                    "from_high": st.column_config.NumberColumn("52주 고점 대비", format="%+.1f%%"),
                                    "aligned": st.column_config.CheckboxColumn("정배열")})

    section("수급", "한국: 최근 5거래일 외국인·기관 순매수 · 미국: 평소의 2배 이상 거래되며 상승 (매수세 유입 추정)")
    flows = titan_latest("flow_radar", market)
    if flows.empty:
        st.caption("기록 없음")
    elif market == "KR":
        st.dataframe(flows[["ticker", "name", "foreign_net", "inst_net"]], hide_index=True, width="stretch",
                     column_config={"ticker": "코드", "name": "종목",
                                    "foreign_net": st.column_config.NumberColumn("외국인 순매수(원)", format="localized"),
                                    "inst_net": st.column_config.NumberColumn("기관 순매수(원)", format="localized")})
    else:
        st.dataframe(flows[["ticker", "price", "chg_1d", "vol_ratio"]], hide_index=True, width="stretch",
                     column_config={"ticker": "종목", "price": st.column_config.NumberColumn("현재가", format="$%.2f"),
                                    "chg_1d": st.column_config.NumberColumn("등락", format="%+.1f%%"),
                                    "vol_ratio": st.column_config.NumberColumn("거래량 배수", format="%.1fx")})

    section("이 신호들은 실제로 맞았나", "기록한 종목의 5·20거래일 뒤 수익률로 채점합니다. 표본이 30개는 넘어야 의미가 있어요.")
    a, b = st.columns(2)
    a.markdown("**주도주 후보**")
    a.dataframe(hit_stats(titan_query("SELECT ret_5d, ret_20d FROM leader_radar WHERE market=:m", (("m", market),))),
                hide_index=True, width="stretch")
    b.markdown("**수급 종목**")
    b.dataframe(hit_stats(titan_query("SELECT ret_5d, ret_20d FROM flow_radar WHERE market=:m", (("m", market),))),
                hide_index=True, width="stretch")
    st.caption("이 화면은 후보를 좁혀 주는 참고 자료입니다. 새 종목을 사기 전에 '신호 관제'로 타이밍을 함께 확인하세요.")
    st.link_button("타이탄봇에서 테마 구성 편집 · 다시 계산", TITAN_APP_URL, icon=":material/open_in_new:")


# ==========================================================================
# 진입점
# ==========================================================================
PAGES: dict[str, st.Page] = {}


def main() -> None:
    st.set_page_config(page_title="Valhalla 관제소", page_icon=":material/monitoring:", layout="wide",
                       initial_sidebar_state="expanded")
    st.markdown(CSS, unsafe_allow_html=True)
    init_local_storage()
    PAGES.update({
        "dashboard": st.Page(page_dashboard, title="전술 관제", icon=":material/monitoring:", url_path="dashboard"),
        "signals": st.Page(page_signals, title="신호 관제", icon=":material/insights:", url_path="signals"),
        "discover": st.Page(page_discover, title="종목 발굴", icon=":material/travel_explore:", url_path="discover"),
        "radar": st.Page(page_radar, title="시장 레이더", icon=":material/radar:", url_path="radar"),
        "briefing": st.Page(page_briefing, title="브리핑", icon=":material/today:", url_path="briefing", default=True),
        "arena": st.Page(page_arena, title="선수 경기장", icon=":material/emoji_events:", url_path="arena"),
        "research": st.Page(page_research, title="연구실", icon=":material/biotech:", url_path="research"),
        "principles": st.Page(page_principles, title="원칙 · 위험", icon=":material/shield:", url_path="principles"),
        "ledger": st.Page(page_ledger, title="세금 · 사이클", icon=":material/receipt_long:", url_path="ledger"),
        "portfolio": st.Page(page_portfolio, title="내 포트폴리오", icon=":material/account_balance_wallet:",
                             url_path="portfolio"),
        "league": st.Page(page_league, title="AI 실전 리그", icon=":material/emoji_events:", url_path="league"),
        "training": st.Page(page_training, title="AI 훈련소", icon=":material/model_training:", url_path="training"),
        "journal": st.Page(page_journal, title="매매 일지", icon=":material/menu_book:", url_path="journal"),
        "validation": st.Page(page_validation, title="예측 검증실", icon=":material/science:", url_path="validation"),
    })
    nav = st.navigation({"운용": [PAGES["briefing"], PAGES["dashboard"], PAGES["portfolio"], PAGES["signals"],
                                 PAGES["arena"], PAGES["discover"], PAGES["radar"]],
                         "계좌 · 원칙": [PAGES["principles"], PAGES["ledger"]],
                         "연구 · 관리": [PAGES["research"], PAGES["journal"]],
                         "보관함": [PAGES["league"], PAGES["training"], PAGES["validation"]]})
    try:
        core.set_agents(load_models())          # AI 요원을 선수 경기장 선수로 등록 (유전자 그대로)
    except Exception:
        LOGGER.exception("요원 선수 등록 실패")
    render_sidebar()
    show_flash()
    nav.run()


if __name__ == "__main__":
    main()
