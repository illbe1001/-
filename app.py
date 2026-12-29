import concurrent.futures
import copy
import datetime
import gc
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__)


@app.after_request
def _no_store_api(resp):
    """API 응답은 브라우저 임시 캐시에 묻혀 옛 데이터(새 필드 누락)가 보이지 않게 항상 새로 받는다."""
    try:
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
    except Exception:
        pass
    return resp


HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

CATEGORY_PRESETS = {
    "coins": [
        {"label": "비트코인", "query": "BTC"},
        {"label": "이더리움", "query": "ETH"},
        {"label": "솔라나", "query": "SOL"},
        {"label": "엑스알피(리플)", "query": "XRP"},
        {"label": "에테나", "query": "ENA"},
        {"label": "스타크넷", "query": "STRK"},
    ],
    "kr_stocks": [
        {"label": "코스피", "query": "^KS11"},
        {"label": "삼성전자", "query": "005930.KS"},
        {"label": "SK하이닉스", "query": "000660.KS"},
        {"label": "LG에너지솔루션", "query": "373220.KS"},
        {"label": "삼성바이오로직스", "query": "207940.KS"},
        {"label": "현대차", "query": "005380.KS"},
        {"label": "기아", "query": "000270.KS"},
        {"label": "셀트리온", "query": "068270.KS"},
        {"label": "KB금융", "query": "105560.KS"},
        {"label": "NAVER", "query": "035420.KS"},
    ],
    "us_stocks": [
        {"label": "나스닥", "query": "^IXIC"},
        {"label": "AAPL (애플)", "query": "AAPL"},
        {"label": "NVDA (엔비디아)", "query": "NVDA"},
        {"label": "MSFT (마이크로소프트)", "query": "MSFT"},
        {"label": "AMZN (아마존)", "query": "AMZN"},
        {"label": "GOOGL (구글)", "query": "GOOGL"},
        {"label": "META (메타)", "query": "META"},
        {"label": "TSLA (테슬라)", "query": "TSLA"},
        {"label": "SOXL (반도체 3배)", "query": "SOXL"},
    ],
}

UPBIT_NAME_MAP = {
    "BTC": "비트코인", "ETH": "이더리움", "XRP": "엑스알피(리플)", "SOL": "솔라나",
    "ENA": "에테나", "HYPE": "하이퍼리퀴드", "STRK": "스타크넷", "DOGE": "도지코인",
}

US_NAME_MAP = {
    "^IXIC": "나스닥 지수",
    "AAPL": "AAPL (애플)", "NVDA": "NVDA (엔비디아)", "MSFT": "MSFT (마이크로소프트)",
    "AMZN": "AMZN (아마존)", "GOOGL": "GOOGL (구글)", "META": "META (메타)",
    "TSLA": "TSLA (테슬라)", "SOXL": "SOXL (반도체 3배)", "PLTR": "PLTR (팔란티어)",
    "QQQ": "QQQ (나스닥100)", "AVGO": "AVGO (브로드컴)", "AMD": "AMD (에이엠디)",
    "GLD": "GLD (금 ETF)", "GC=F": "국제 금 선물 (GC=F)",
}

KR_NAME_MAP = {
    "^KS11": "코스피 지수",
    "005930.KS": "삼성전자", "000660.KS": "SK하이닉스", "373220.KS": "LG에너지솔루션",
    "207940.KS": "삼성바이오로직스", "005380.KS": "현대차", "000270.KS": "기아",
    "068270.KS": "셀트리온", "105560.KS": "KB금융", "035420.KS": "NAVER",
    "126640.KQ": "화신정공", "196170.KQ": "알테오젠", "411060.KS": "KRX금현물",
}

CRYPTO_ALIASES = {
    "비트코인": "BTC", "비트": "BTC", "이더리움": "ETH", "이더": "ETH",
    "리플": "XRP", "엑스알피": "XRP", "엑스알피(리플)": "XRP",
    "솔라나": "SOL", "에테나": "ENA", "하이퍼리퀴드": "HYPE",
    "스타크넷": "STRK", "도지": "DOGE", "도지코인": "DOGE",
    "BOME": "BOME", "북오브밈": "BOME", "보미": "BOME",
}

STOCK_ALIASES = {
    "삼성전자": "005930.KS", "SK하이닉스": "000660.KS", "하이닉스": "000660.KS",
    "LG에너지솔루션": "373220.KS", "삼성바이오로직스": "207940.KS",
    "현대차": "005380.KS", "기아": "000270.KS", "셀트리온": "068270.KS",
    "KB금융": "105560.KS", "NAVER": "035420.KS", "네이버": "035420.KS",
    "화신정공": "126640.KQ", "알테오젠": "196170.KQ",
    "애플": "AAPL", "엔비디아": "NVDA", "마이크로소프트": "MSFT",
    "아마존": "AMZN", "구글": "GOOGL", "메타": "META", "테슬라": "TSLA",
    "금": "411060.KS", "KRX금현물": "411060.KS", "골드": "GLD", "국제금": "GC=F",
    "코스피": "^KS11", "코스피지수": "^KS11", "KOSPI": "^KS11",
    "나스닥": "^IXIC", "나스닥지수": "^IXIC", "NASDAQ": "^IXIC",
}

COIN_RULES_USD = {
    "BTC": {
        "note": "월·주·일봉 큰 파동과 피보나치(0.236 안착 여부) 기준으로 잡았어요.",
        "buy1_usd": (38800, 39100, "1차 매수존 (30% · 피보 지지)"),
        "buy2_usd": (37500, 38500, "2차 매수존 (70% · 피보 하단)"),
        "stop_usd": (35000, "일봉 이탈 시 현금 살려 아래 재매수"),
        "sc1_usd": (46800, 49500, "단기 반등 목표"),
        "sc2_usd": (65000, 72000, "대세 상승 목표"),
    },
    "STRK": {
        "note": "월·주·일봉 파동과 해외 현물 피보나치 비율 기준으로 잡았어요.",
        "buy1_usd": (0.040, 0.041, "1차 매수존 (30% · 피보 0.786)"),
        "buy2_usd": (0.035, 0.0363, "2차 매수존 (70% · 바닥권)"),
        "stop_usd": (0.0245, "파동 깨짐 시 현금 살려 아래 재매수"),
        "sc1_usd": (0.073, 0.102, "1차 피보 1.618 반등"),
        "sc2_usd": (0.38, 0.42, "대세 장기 로그 1.618"),
    },
    "ENA": {
        "note": "현물 분할매수 원칙 (1차 40% · 2차 60%).",
        "buy1_usd": (0.095, 0.098, "1차 매수존 (40% · 피보 지지)"),
        "buy2_usd": (0.078, 0.080, "2차 매수존 (60% · 피보 하단)"),
        "stop_usd": (0.068, "일봉 이탈 시 손절 후 재매수"),
        "sc1_usd": (0.15, 0.16, "1차 피보 0.382 반등"),
        "sc2_usd": (0.30, 0.34, "대세 로그 0.5 목표"),
    },
    "SOL": {
        "note": "큰 파동 지지 확인 후 분할매수. 돌파 확인 시 탄력 구간이에요.",
        "buy1_usd": (52.0, 53.0, "1차 매수존 (30% · 피보 지지)"),
        "buy2_usd": (45.0, 46.0, "2차 매수존 (70% · 피보 하단)"),
        "stop_usd": (38.0, "이탈 시 현금 확보 후 아래 재매수"),
        "sc1_usd": (85, 100, "1차 반등 목표"),
        "sc2_usd": (120, 150, "대세 상승 목표"),
    },
    "XRP": {
        "note": "1차(30%) · 2차(70%) 분할매수 후 시나리오 1·2 대응 원칙이에요.",
        "buy1_usd": (0.62, 0.64, "1차 매수존 (30% · 피보 지지)"),
        "buy2_usd": (0.50, 0.56, "2차 매수존 (70% · 피보 하단)"),
        "stop_usd": (0.44, "파동 깨짐 시 현금 살려 $0.30~$0.40 재매수"),
        "sc1_usd": (1.00, 1.35, "1차 B파 반등 (익절 후 재매수 대비)"),
        "sc2_usd": (3.66, 6.00, "전고점 돌파 · 대세 3파"),
    },
}

_MACRO_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_UPBIT_LIST_CACHE: Dict[str, Any] = {"ts": 0.0, "items": []}
_MCAP_CACHE: Dict[str, Any] = {"ts": 0.0, "map": {}}

# ── 캐시 상한 (Render 무료 512MB 서버 메모리 보호) ────────────────────────────
# 장시간 켜 둬도 캐시가 계속 불어나지 않도록 항목 수 상한과 나이 제한을 둔다.
_MAX_FUTURES = 200      # OKX 선물 심리 캐시
_MAX_LIQ = 200          # CoinBoss 청산 자석 캐시
_MAX_CG_SYM = 300       # CoinGecko 티커별 시총 캐시
_MAX_KR_EXTRA = 300     # 네이버 종목 시총 보충 캐시
_MAX_PICK_ITEMS = 60    # 추천 후보 저장소(분류별)
_MAX_ANALYZE = 60       # 분석 결과 캐시(항목당 약 170KB)


def _prune_ts_cache(cache: Dict[str, Any], max_items: int, max_age: Optional[float] = None) -> None:
    """{"키": {"ts": 저장시각, ...}} 캐시에서 오래된 항목부터 지운다(나이 제한 → 항목 수 상한 순)."""
    now = time.time()
    if max_age is not None:
        for k in [k for k, v in list(cache.items()) if now - float((v or {}).get("ts") or 0.0) > max_age]:
            cache.pop(k, None)
    over = len(cache) - max_items
    if over > 0:
        for k in sorted(cache, key=lambda x: float((cache.get(x) or {}).get("ts") or 0.0))[:over]:
            cache.pop(k, None)


def get_coin_mcap_map() -> Dict[str, float]:
    """CoinLore 시총 상위 1,000개(symbol → USD 시총). 10분 캐시."""
    now = time.time()
    if _MCAP_CACHE["map"] and now - _MCAP_CACHE["ts"] < 600:
        return _MCAP_CACHE["map"]
    pages = list(range(0, 1000, 100))

    def _one(st: int, to: float = 5.0) -> Optional[List[Dict[str, Any]]]:
        try:
            r = requests.get(f"https://api.coinlore.net/api/tickers/?start={st}&limit=100", timeout=to)
            if r.status_code == 200:
                return r.json().get("data") or []
        except Exception:
            pass
        return None

    mp, rk = {}, {}

    def _take(rows: List[Dict[str, Any]]) -> None:
        for it in rows or []:
            sym = (it.get("symbol") or "").upper()
            try:
                mc = float(it.get("market_cap_usd") or 0)
            except Exception:
                mc = 0.0
            if sym and mc > 0 and sym not in mp:
                mp[sym] = mc
                try:
                    if it.get("rank"):
                        rk[sym] = int(it["rank"])
                except Exception:
                    pass

    ok_pages = set()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(_one, st): st for st in pages}
            for f in concurrent.futures.as_completed(futs, timeout=12.0):
                st = futs[f]
                try:
                    rows = f.result()
                except Exception:
                    rows = None
                if rows:
                    ok_pages.add(st)
                    _take(rows)
    except Exception:
        pass
    # 빠진 페이지(무료 서버 타임아웃 등)는 순차로 다시 받아 상위 1,000개를 채운다
    for st in pages:
        if st in ok_pages:
            continue
        rows = _one(st, 6.0)
        if rows:
            ok_pages.add(st)
            _take(rows)
        time.sleep(0.12)
    if mp:
        _MCAP_CACHE["ts"] = now
        _MCAP_CACHE["map"] = mp
        _MCAP_CACHE["rank"] = rk
        return mp
    return _MCAP_CACHE["map"]


# ── 시총 상세(CoinGecko 우선 → CoinLore 폴백) ────────────────────────────────
# CoinGecko는 무료 API라 요청이 몰리면 429가 날 수 있어, 429가 나면 2분간 쉬고
# 이미 받아 둔 맵(CoinGecko 상위 1,000 · CoinLore 상위 1,000)으로 계속 동작한다.
_CG_SYM_CACHE: Dict[str, Any] = {"data": {}, "fail_until": 0.0}


def _cg_markets(params: Dict[str, Any], timeout: float = 4.5) -> Optional[List[Dict[str, Any]]]:
    try:
        r = requests.get("https://api.coingecko.com/api/v3/coins/markets", params=params, headers=HEADERS, timeout=timeout)
        if r.status_code == 429:
            _CG_SYM_CACHE["fail_until"] = time.time() + 120.0
            return None
        if r.status_code == 200 and isinstance(r.json(), list):
            return r.json()
    except Exception:
        pass
    return None


def _cg_row_to_mcap(it: Dict[str, Any]) -> Dict[str, Any]:
    try:
        mc = float(it.get("market_cap") or 0.0)
    except Exception:
        mc = 0.0
    try:
        vol = float(it.get("total_volume") or 0.0)
    except Exception:
        vol = 0.0
    rk = it.get("market_cap_rank")
    try:
        rk = int(rk) if rk is not None else None
    except Exception:
        rk = None
    return {"mcap_usd": mc, "rank": rk, "vol_usd": vol, "id": it.get("id"), "name": it.get("name")}


def get_coingecko_symbols(symbols: List[str], max_age: float = 600.0) -> Dict[str, Dict[str, Any]]:
    """티커 목록으로 CoinGecko 시총·거래량 조회(최대 50개씩 1회 요청 · 티커별 10분 캐시)."""
    now = time.time()
    want: List[str] = []
    for s in symbols or []:
        u = str(s or "").upper()
        if u and u not in want:
            want.append(u)
    out: Dict[str, Dict[str, Any]] = {}
    need: List[str] = []
    for u in want:
        ent = _CG_SYM_CACHE["data"].get(u)
        if ent and now - float(ent.get("ts") or 0.0) < max_age:
            out[u] = ent
        elif u not in need:
            need.append(u)
    if need and now >= float(_CG_SYM_CACHE.get("fail_until") or 0.0):
        got: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(need), 50):
            chunk = need[i:i + 50]
            js = _cg_markets({"vs_currency": "usd", "symbols": ",".join(x.lower() for x in chunk),
                              "per_page": 250, "page": 1}, timeout=4.5)
            if js is None:
                break
            for it in js:
                sym = str(it.get("symbol") or "").upper()
                if not sym or sym in got:
                    continue
                row = _cg_row_to_mcap(it)
                if row["mcap_usd"] > 0:
                    got[sym] = row
        for u, ent in got.items():
            _CG_SYM_CACHE["data"][u] = {**ent, "ts": now}
        _prune_ts_cache(_CG_SYM_CACHE["data"], _MAX_CG_SYM, 1800.0)
        for u in need:
            if u in got:
                out[u] = got[u]
    return out


def _lookup_coin_mcap_cached(coin: str) -> Dict[str, Any]:
    """네트워크 없이 캐시만으로 코인 시총 조회: CoinGecko 티커별 → CoinLore 상위 1,000."""
    c = str(coin or "").upper()
    ent = _CG_SYM_CACHE["data"].get(c)
    if ent and time.time() - float(ent.get("ts") or 0.0) < 600:
        return {"mcap_usd": ent["mcap_usd"], "rank": ent.get("rank"), "src": "coingecko"}
    cl = _MCAP_CACHE.get("map") or {}
    if c in cl:
        return {"mcap_usd": float(cl[c]), "rank": (_MCAP_CACHE.get("rank") or {}).get(c), "src": "coinlore"}
    return {"mcap_usd": None, "rank": None, "src": ""}


def get_coin_mcap_detail(coin: str, allow_net: bool = True) -> Dict[str, Any]:
    """코인 시총(USD) 조회. 캐시에 없으면 CoinLore 상위 맵 → CoinGecko 티커 1회 조회."""
    c = str(coin or "").upper()
    d = _lookup_coin_mcap_cached(c)
    if d.get("mcap_usd"):
        return d
    cl = get_coin_mcap_map().get(c)
    if cl:
        return {"mcap_usd": float(cl), "rank": (_MCAP_CACHE.get("rank") or {}).get(c), "src": "coinlore"}
    if allow_net:
        got = get_coingecko_symbols([c]).get(c)
        if got:
            return {"mcap_usd": got["mcap_usd"], "rank": got.get("rank"), "src": "coingecko"}
    return d


def get_upbit_krw_list() -> List[Dict[str, str]]:
    now = time.time()
    if _UPBIT_LIST_CACHE["items"] and now - _UPBIT_LIST_CACHE["ts"] < 600:
        return _UPBIT_LIST_CACHE["items"]
    try:
        r = requests.get("https://api.upbit.com/v1/market/all?isDetails=false", timeout=4)
        if r.status_code == 200:
            items = [
                {"coin": m["market"].replace("KRW-", ""), "name": m["korean_name"]}
                for m in r.json() if m["market"].startswith("KRW-")
            ]
            _UPBIT_LIST_CACHE["ts"] = now
            _UPBIT_LIST_CACHE["items"] = items
            return items
    except Exception:
        pass
    return [{"coin": k, "name": v} for k, v in UPBIT_NAME_MAP.items()]


def get_upbit_krw_names() -> Dict[str, str]:
    return {x["coin"]: x["name"] for x in get_upbit_krw_list()}


# ---------------------------------------------------------------------------
# 업비트 + 빗썸 원화 마켓 통합 (종목/유의 플래그/시세/캔들)
# ---------------------------------------------------------------------------
_BITHUMB_DETAIL_CACHE: Dict[str, Any] = {"ts": 0.0, "items": [], "map": {}}
_UPBIT_DETAIL_CACHE: Dict[str, Any] = {"ts": 0.0, "map": {}}
_UNIVERSE_CACHE: Dict[str, Any] = {"ts": 0.0, "map": {}}
_MERGED_TICKER_CACHE: Dict[str, Any] = {"ts": 0.0, "map": {}}
_UPBIT_RATE_LOCK = None
_UPBIT_NEXT_SLOT = [0.0]


import threading as _th_lock
_UPBIT_RATE_LOCK = _th_lock.Lock()


def _upbit_throttle(min_interval: float = 0.115) -> None:
    """Upbit 공개 API 초당 요청 제한(약 10회)을 넘지 않도록 간격을 맞춘다."""
    with _UPBIT_RATE_LOCK:
        now = time.time()
        wait_s = _UPBIT_NEXT_SLOT[0] - now
        _UPBIT_NEXT_SLOT[0] = max(now, _UPBIT_NEXT_SLOT[0]) + min_interval
    if wait_s > 0:
        time.sleep(wait_s)


def get_upbit_krw_details() -> Dict[str, Dict[str, Any]]:
    """업비트 KRW 마켓 + market_event(유의/상폐 주의) 플래그."""
    now = time.time()
    if _UPBIT_DETAIL_CACHE["map"] and now - _UPBIT_DETAIL_CACHE["ts"] < 300:
        return _UPBIT_DETAIL_CACHE["map"]
    mp: Dict[str, Dict[str, Any]] = {}
    try:
        _upbit_throttle()
        r = requests.get("https://api.upbit.com/v1/market/all?isDetails=true", timeout=5)
        if r.status_code == 200 and isinstance(r.json(), list):
            for m in r.json():
                mk = m.get("market", "")
                if not mk.startswith("KRW-"):
                    continue
                coin = mk.replace("KRW-", "")
                ev = m.get("market_event") or {}
                caution = ev.get("caution") or {}
                reasons: List[str] = []
                if ev.get("warning"):
                    reasons.append("업비트 거래지원 종료·상폐 주의")
                if any(bool(v) for v in caution.values()):
                    reasons.append("업비트 투자유의(가격급변·거래량 급증 등)")
                mp[coin] = {
                    "coin": coin,
                    "name": m.get("korean_name") or coin,
                    "warning": bool(reasons),
                    "reasons": reasons,
                }
            if mp:
                _UPBIT_DETAIL_CACHE["ts"] = now
                _UPBIT_DETAIL_CACHE["map"] = mp
                return mp
    except Exception:
        pass
    if _UPBIT_DETAIL_CACHE["map"]:
        return _UPBIT_DETAIL_CACHE["map"]
    return {x["coin"]: {"coin": x["coin"], "name": x["name"], "warning": False, "reasons": []} for x in get_upbit_krw_list()}


def get_bithumb_krw_details() -> Dict[str, Dict[str, Any]]:
    """빗썸 KRW 마켓 + market_warning(CAUTION = 거래유의) 플래그."""
    now = time.time()
    if _BITHUMB_DETAIL_CACHE["map"] and now - _BITHUMB_DETAIL_CACHE["ts"] < 300:
        return _BITHUMB_DETAIL_CACHE["map"]
    mp: Dict[str, Dict[str, Any]] = {}
    try:
        r = requests.get("https://api.bithumb.com/v1/market/all?isDetails=true", timeout=5)
        if r.status_code == 200 and isinstance(r.json(), list):
            for m in r.json():
                mk = m.get("market", "")
                if not mk.startswith("KRW-"):
                    continue
                coin = mk.replace("KRW-", "")
                warn = str(m.get("market_warning") or "NONE").upper() == "CAUTION"
                mp[coin] = {
                    "coin": coin,
                    "name": m.get("korean_name") or coin,
                    "warning": warn,
                    "reasons": ["빗썸 거래유의(상폐·급락 주의)"] if warn else [],
                }
            if mp:
                _BITHUMB_DETAIL_CACHE["ts"] = now
                _BITHUMB_DETAIL_CACHE["items"] = list(mp.values())
                _BITHUMB_DETAIL_CACHE["map"] = mp
                return mp
    except Exception:
        pass
    return _BITHUMB_DETAIL_CACHE["map"]


def get_bithumb_krw_list() -> List[Dict[str, str]]:
    return [{"coin": c, "name": d["name"]} for c, d in get_bithumb_krw_details().items()]


def get_coin_universe() -> Dict[str, Dict[str, Any]]:
    """업비트 + 빗썸 원화 통합 종목 지도. 둘 다 상장이면 업비트가 대표 거래소.
    티커가 다른 동일 코인(예: 업비트 UP2 ↔ 빗썸 UP 슈퍼폼)은 한글명으로 묶어 중복을 막는다.
    coin -> {coin, name, exchange('upbit'|'bithumb'), on_upbit, on_bithumb, bithumb_coin, warning, reasons}"""
    now = time.time()
    if _UNIVERSE_CACHE["map"] and now - _UNIVERSE_CACHE["ts"] < 300:
        return _UNIVERSE_CACHE["map"]
    up = get_upbit_krw_details()
    bt = get_bithumb_krw_details()
    mp: Dict[str, Dict[str, Any]] = {}
    up_by_name: Dict[str, str] = {}
    for c, d in up.items():
        nm_key = _norm_kr_name(d.get("name") or "")
        if nm_key and nm_key not in up_by_name:
            up_by_name[nm_key] = c
        mp[c] = {
            "coin": c, "name": d["name"], "exchange": "upbit",
            "on_upbit": True, "on_bithumb": False, "bithumb_coin": None,
            "warning": bool(d.get("reasons")), "reasons": list(d.get("reasons") or []),
        }
    for c, d in bt.items():
        if c in mp:
            m = mp[c]
            m["on_bithumb"] = True
            m["bithumb_coin"] = c
            for rs in (d.get("reasons") or []):
                if rs not in m["reasons"]:
                    m["reasons"].append(rs)
            m["warning"] = bool(m["reasons"])
            continue
        nc = up_by_name.get(_norm_kr_name(d.get("name") or ""))
        if nc and nc in mp:
            m = mp[nc]
            m["on_bithumb"] = True
            m["bithumb_coin"] = c
            for rs in (d.get("reasons") or []):
                if rs not in m["reasons"]:
                    m["reasons"].append(rs)
            m["warning"] = bool(m["reasons"])
            continue
        mp[c] = {
            "coin": c, "name": d["name"], "exchange": "bithumb",
            "on_upbit": False, "on_bithumb": True, "bithumb_coin": c,
            "warning": bool(d.get("warning")), "reasons": list(d.get("reasons") or []),
        }
    for m in mp.values():
        on_u, on_b = bool(m.get("on_upbit")), bool(m.get("on_bithumb"))
        both = on_u and on_b
        m["listed_both"] = both
        m["exclusive_exchange"] = None if both else ("upbit" if on_u else ("bithumb" if on_b else None))
    if mp:
        _UNIVERSE_CACHE["ts"] = now
        _UNIVERSE_CACHE["map"] = mp
    return mp


def coin_exchange_badge(exchange: str) -> str:
    """경주마 픽처럼 거래소 시세 기준을 항상 보여줘야 하는 곳의 배지."""
    return "[빗썸]" if exchange == "bithumb" else "[업비트]"


def coin_listing_badge(meta: Dict[str, Any]) -> str:
    """검색·추천·상세용 거래소 배지: 한쪽 거래소에만 상장된 코인에만 붙이고, 양쪽 상장 코인은 빈 문자열."""
    ex = meta.get("exclusive_exchange")
    if ex == "upbit":
        return "[업비트]"
    if ex == "bithumb":
        return "[빗썸]"
    if meta.get("listed_both"):
        return ""
    on_u, on_b = bool(meta.get("on_upbit")), bool(meta.get("on_bithumb"))
    if on_u and on_b:
        return ""
    if on_u:
        return "[업비트]"
    if on_b:
        return "[빗썸]"
    return "[빗썸]" if meta.get("exchange") == "bithumb" else ""


def fetch_bithumb_price(coin: str) -> Optional[float]:
    try:
        r = requests.get("https://api.bithumb.com/v1/ticker", params={"markets": f"KRW-{coin}"}, timeout=4)
        if r.status_code == 200:
            rows = r.json()
            if rows:
                return float(rows[0]["trade_price"])
    except Exception:
        pass
    return None


def fetch_coin_krw_price(coin: str, exchange: str = "upbit") -> Optional[float]:
    if exchange == "bithumb":
        p = fetch_bithumb_price(coin)
        if p and p > 0:
            return p
    return fetch_upbit_price(coin)


def fetch_bithumb_candles(coin: str, tf: str, count: int = 180) -> List[Dict[str, Any]]:
    ep = {
        "1m": f"minutes/1?market=KRW-{coin}&count={count}",
        "5m": f"minutes/5?market=KRW-{coin}&count={count}",
        "15m": f"minutes/15?market=KRW-{coin}&count={count}",
        "1h": f"minutes/60?market=KRW-{coin}&count={count}",
        "4h": f"minutes/240?market=KRW-{coin}&count={min(count, 200)}",
        "1d": f"days?market=KRW-{coin}&count={count}",
        "1w": f"weeks?market=KRW-{coin}&count={count}",
        "1M": f"months?market=KRW-{coin}&count={min(count, 60)}",
    }[tf]
    try:
        r = requests.get(f"https://api.bithumb.com/v1/candles/{ep}", timeout=4)
        if r.status_code == 200 and isinstance(r.json(), list):
            rows = list(reversed(r.json()))
            out = []
            for row in rows:
                kst = str(row.get("candle_date_time_kst") or "")
                out.append({
                    "t": kst[:16].replace("T", " ") if tf in ("1m", "5m", "15m", "1h", "4h") else kst[:10],
                    "o": float(row["opening_price"]), "h": float(row["high_price"]),
                    "l": float(row["low_price"]), "c": float(row["trade_price"]),
                    "v": float(row.get("candle_acc_trade_volume") or 0),
                    "v_krw": float(row.get("candle_acc_trade_price") or 0),
                })
            return out
    except Exception:
        pass
    return []


def fetch_krw_candles(coin: str, tf: str, count: int = 180, exchange: str = "upbit") -> List[Dict[str, Any]]:
    if exchange == "bithumb":
        return fetch_bithumb_candles(coin, tf, count)
    return fetch_upbit_candles(coin, tf, count)


def fetch_macro_mood() -> Dict[str, Any]:
    now = time.time()
    if _MACRO_CACHE["data"] and now - _MACRO_CACHE["ts"] < 55:
        return _MACRO_CACHE["data"]

    usdt_d = {"pct": None, "msg": "시장 자금 흐름 확인 중", "tone": "neu"}
    btc_d = {"pct": None, "msg": "비트 비중 확인 중", "tone": "neu"}
    try:
        r1 = requests.get("https://api.coinlore.net/api/global/", timeout=4)
        r2 = requests.get("https://api.coinlore.net/api/tickers/?start=0&limit=10", timeout=4)
        if r1.status_code == 200 and r2.status_code == 200:
            g = (r1.json() or [{}])[0]
            tot = float(g.get("total_mcap") or 0)
            tot_chg = float(g.get("mcap_change") or 0)
            bd_val = float(g.get("btc_d") or 0)
            rows = r2.json().get("data") or []
            usdt_rows = [x for x in rows if (x.get("symbol") or "").upper() == "USDT"]
            btc_rows = [x for x in rows if (x.get("symbol") or "").upper() == "BTC"]
            usdt = float(usdt_rows[0].get("market_cap_usd") or 0) if usdt_rows else 0.0
            btc_chg = float(btc_rows[0].get("percent_change_24h") or 0) if btc_rows else tot_chg

            if bd_val > 0:
                bd_rising = (btc_chg > tot_chg + 0.15)
                if btc_chg >= -0.8 and not bd_rising:
                    bd_msg = f"비트코인 횡보·완만 상승 + 비트 비중 하락({bd_val:.1f}%) → **알트코인 순환매 구간**이에요. 이더·리플·솔라나 등 알트에 유리해요."
                    bd_tone = "bull"
                elif btc_chg >= 0.8 and bd_rising:
                    bd_msg = f"비트코인 상승 + 비트 비중 상승({bd_val:.1f}%) → **비트코인 독주 구간**이에요. 알트보다 비트코인이 안전해요."
                    bd_tone = "warn"
                elif btc_chg < -0.8 and bd_rising:
                    bd_msg = f"비트코인 하락 + 비트 비중 상승({bd_val:.1f}%) → **알트 급락 주의 구간**이에요. 알트는 천천히 아래 매수존에서 기다리세요."
                    bd_tone = "bear"
                else:
                    bd_msg = f"비트코인 하락 + 비트 비중 하락({bd_val:.1f}%) → **시장 전체 쉬어가는 구간**이에요. 단타만 손절 지켜 짧게 대응하세요."
                    bd_tone = "warn"
                btc_d = {"pct": round(bd_val, 2), "msg": bd_msg, "tone": bd_tone}
            if tot > 0 and usdt > 0:
                pct = round(usdt / tot * 100.0, 2)
                wave_desc = (
                    "파동상 테더 비중이 내려오며 현금이 코인으로 풀리는 중이라"
                    if tot_chg > 0.8 else
                    ("파동상 고점(9.8% 부근)에서 멈춰서 꺾이기를 기다리는 중이라" if pct <= 9.85 else "파동상 테더 비중이 올라가며 현금을 쥐는 흐름이라")
                )
                if pct <= 9.2:
                    msg = f"테더 비중은 코인을 안 사고 현금으로 쥔 비율이에요.\n지금 {pct}%로 {wave_desc} **코인에 아주 좋은 흐름**이에요."
                    tone = "bull"
                elif pct <= 9.8:
                    msg = f"테더 비중은 코인을 안 사고 현금으로 쥔 비율이에요.\n지금 {pct}%로 {wave_desc} **아직은 조심스러운 구간**이에요. 9.2% 아래로 내려오는 파동이 나오면 **코인에 좋은 흐름**으로 바뀌어요."
                    tone = "warn"
                else:
                    msg = f"테더 비중은 코인을 안 사고 현금으로 쥔 비율이에요.\n지금 {pct}%로 {wave_desc} **당장은 코인에 불리한 흐름**이에요. 천천히 아래 매수존에서 기다리세요."
                    tone = "bear"
                usdt_d = {"pct": pct, "msg": msg, "tone": tone}
    except Exception:
        pass

    nas100 = {"val": None, "chg": None, "msg": "나스닥100 조회 중", "tone": "neu"}
    vix = {"val": None, "chg": None, "msg": "공포지수 조회 중", "tone": "neu"}
    try:
        j = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/^NDX?interval=1d&range=30d", headers=HEADERS, timeout=4).json()
        cs = [x for x in (j["chart"]["result"][0]["indicators"]["quote"][0]["close"] or []) if x is not None]
        if len(cs) >= 2:
            cur, prev = cs[-1], cs[-2]
            chg = (cur - prev) / prev * 100.0
            ma20 = sum(cs[-20:]) / min(20, len(cs))
            if cur >= ma20 and chg >= 0:
                msg, tone = "미국 대표 기술주(나스닥100)가 오르며 20일선 위에 있어 **주식 시장에 돈이 잘 들어오는 좋은 흐름**이에요.", "bull"
            elif cur >= ma20:
                msg, tone = "나스닥100이 20일선 위를 지키고 있어 **주식 시장 자금 흐름이 안정적**이에요.", "warn"
            else:
                msg, tone = "나스닥100이 20일선 아래로 내려와 **주식 시장 자금이 빠지며 조심스러운 흐름**이에요.", "bear"
            nas100 = {"val": round(cur, 2), "chg": round(chg, 2), "msg": msg, "tone": tone}
    except Exception:
        pass

    try:
        j = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/^VIX?interval=1d&range=5d", headers=HEADERS, timeout=4).json()
        cs = [x for x in (j["chart"]["result"][0]["indicators"]["quote"][0]["close"] or []) if x is not None]
        if cs:
            v = cs[-1]
            chg = ((v - cs[-2]) / cs[-2] * 100.0) if len(cs) >= 2 else 0.0
            if v < 15:
                msg, tone = "15 아래로 시장이 아주 평온해서 투자하기 좋은 안정적인 상태예요.", "bull"
            elif v < 22:
                msg, tone = "15~22 보통 구간이라 큰 공포 없이 무난한 장세예요.", "neu"
            elif v < 30:
                msg, tone = "22 이상으로 불안감이 커져서 위아래 출렁임이 심해요. 조심히 접근하세요.", "warn"
            else:
                msg, tone = "30 이상 공포 구간이에요. 급락 변동성이 매우 크니 소액 분할만 권해요.", "bear"
            vix = {"val": round(v, 2), "chg": round(chg, 2), "msg": msg, "tone": tone}
    except Exception:
        pass

    dxy = {"val": None, "chg": None, "msg": "달러인덱스 조회 중", "tone": "neu"}
    try:
        j = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?interval=1d&range=30d", headers=HEADERS, timeout=4).json()
        cs = [float(x) for x in (j["chart"]["result"][0]["indicators"]["quote"][0]["close"] or []) if x is not None]
        if len(cs) >= 20:
            cur, prev = cs[-1], cs[-2]
            chg = ((cur - prev) / prev * 100.0) if prev else 0.0
            ma20 = sum(cs[-20:]) / 20.0
            ma20_prev = (sum(cs[-25:-5]) / 20.0) if len(cs) >= 25 else ma20
            above = cur >= ma20
            ma_up = ma20 > ma20_prev * 1.0008
            ma_down = ma20 < ma20_prev * 0.9992
            if above and (ma_up or chg > 0):
                # 강달러 상승 추세: 주식에 불리/부담
                tone = "bear"
                msg = "달러 가치(달러인덱스)가 20일선 위에서 올라가고 있어요. 달러가 강해지며 돈이 달러로 모이는 중이라 **한국·미국 주식에는 부담**이에요. 아래 매수존에서 천천히 보세요."
            elif (not above) or (ma_down and chg < 0):
                # 약달러 하락 추세: 주식에 유리
                tone = "bull"
                msg = "달러 가치(달러인덱스)가 20일선 아래에서 약해지고 있어요. 달러가 약해지며 돈이 주식 쪽으로 풀리는 흐름이라 **주식에 유리**해요."
            else:
                tone = "warn"
                msg = "달러 가치(달러인덱스)가 20일선 부근에서 혼조세예요. 달러 방향을 지켜보며 **천천히 대응**하세요."
            dxy = {"val": round(cur, 2), "chg": round(chg, 2), "ma20": round(ma20, 2), "above_ma20": bool(above), "msg": msg, "tone": tone}
    except Exception:
        pass

    res = {"usdt_d": usdt_d, "btc_d": btc_d, "nas100": nas100, "vix": vix, "dxy": dxy}
    _MACRO_CACHE["ts"] = now
    _MACRO_CACHE["data"] = res
    return res


_BTC_DOWN_CACHE: Dict[str, Any] = {"ts": 0.0, "state": None}


def get_btc_down_state(force: bool = False) -> Dict[str, Any]:
    """⚠️ 비트 하락 경고 상태 — 시장 흐름 btc_d('비트코인 하락...') 또는 BTC 일봉 파동 하락(bear)이면 down=True.

    알트코인 추천 목록·알트 종목 화면 상단 경고 배지 전용(비트코인 본체·주식엔 표시 안 함).
    60초 캐시 — /api/picks·/api/analyze(코인) 응답에 btc_down={down, why} 로 실린다.
    """
    now = time.time()
    hit = _BTC_DOWN_CACHE.get("state")
    if hit is not None and not force and (now - float(_BTC_DOWN_CACHE.get("ts") or 0.0)) < 60.0:
        return hit
    why: List[str] = []
    down = False
    try:
        bd = (((_MACRO_CACHE.get("data") or {}).get("btc_d")) or {})
        if "비트코인 하락" in str(bd.get("msg") or ""):
            down = True
            why.append("비트코인 하락(시장 흐름)")
    except Exception:
        pass
    try:
        cs = fetch_krw_candles("BTC", "1d", 90, exchange="upbit")
        if len(cs) >= 20:
            w = estimate_wave(cs, 0.05)
            if str(w.get("bias") or "") == "bear":
                down = True
                why.append("비트코인 일봉 " + str(w.get("phase") or "하락 추세"))
            # 시장 흐름(btc_d) 응답이 캐시에 없어도 BTC 24시간 하락률(-0.8% 미만)로 같은 '비트코인 하락'을 판정
            prev_c = float(cs[-2].get("c") or 0)
            last_c = float(cs[-1].get("c") or 0)
            chg24 = ((last_c - prev_c) / prev_c * 100.0) if (prev_c > 0 and last_c > 0) else 0.0
            if chg24 < -0.8:
                down = True
                if "비트코인 하락(시장 흐름)" not in why:
                    why.append("비트코인 하락(시장 흐름)")
    except Exception:
        pass
    state = {"down": bool(down), "why": why}
    _BTC_DOWN_CACHE["ts"] = now
    _BTC_DOWN_CACHE["state"] = state
    return state


_OKX_COINS_CACHE: Dict[str, Any] = {"ts": 0.0, "coins": set()}


def get_okx_usdt_coins() -> set:
    now = time.time()
    if _OKX_COINS_CACHE["coins"] and now - _OKX_COINS_CACHE["ts"] < 3600:
        return _OKX_COINS_CACHE["coins"]
    try:
        r = requests.get("https://www.okx.com/api/v5/public/instruments", params={"instType": "SPOT"}, headers=HEADERS, timeout=4)
        if r.status_code == 200:
            s = {x["baseCcy"].upper() for x in r.json().get("data", []) if x.get("quoteCcy") == "USDT" and x.get("baseCcy")}
            if s:
                _OKX_COINS_CACHE["coins"] = s
                _OKX_COINS_CACHE["ts"] = now
    except Exception:
        pass
    return _OKX_COINS_CACHE["coins"]


# ── 김치코인 판별 · 저시총 위험 경고 (2026-12-26) ────────────────────────────
# 김치코인 = 업비트·빗썸 원화에만 주로 상장된 한국 중심 코인.
#   1) 대표 김치코인 정적 목록 + 2) 해외 주요 현물 거래소(OKX·바이낸스·코인베이스) 상장 여부 조합.
#   해외 상장 목록을 못 받으면 정적 목록 + 거래량(시총 대비 국내 거래대금) 기반 폴백.
KIMCHI_STATIC = {
    "AHT", "BORA", "MBX", "MEV", "XPLA", "FCT2", "TOKAMAK", "WNCG", "MVL", "MVC",
    "CBK", "MOC", "MED", "PCI", "ARDR", "HUNT", "HP", "GRND", "TDROP", "BSB",
    "BOUNTY", "QUID", "IN", "SANC", "GAME2", "META2", "MEME2", "UP2", "CASHCAT",
    "PYBOBO", "PIEVERSE", "ORDER", "SOON", "CARV", "DKA", "FOLD", "POKT", "ELF",
    "XPR", "MAPO",
}
KIMCHI_NOTE = "국내 거래소 비중이 높은 코인이라 급등락·세력 장난이 심해요"

LOW_MCAP_ULTRA_EOK = 500.0     # 시총 500억 원 미만 → 🚨 초저시총 위험
LOW_MCAP_WARN_EOK = 1000.0     # 시총 1,000억 원 미만 → ⚠️ 소형·저시총 주의
COIN_MCAP_WARN_TEXT = {
    "ultra": "시가총액이 아주 작은 코인이라 한 번에 크게 꺾이거나 상장폐지 위험이 있어요. 소액으로만 조심하세요!",
    "low": "시가총액이 1,000억 원 아래로 작은 코인이에요. 거래가 줄면 크게 출렁이고 상장폐지 위험도 있어요. 소액으로만 조심하세요!",
}
STOCK_MCAP_WARN_TEXT = {
    "ultra": "시가총액이 아주 작은 초소형주라 한 번에 크게 꺾이거나 관리종목·상장폐지 위험이 있어요. 소액으로만 조심하세요!",
    "low": "시가총액이 1,000억 원 아래인 소형주예요. 거래가 적을 때 크게 흔들리고 상장폐지 위험도 있어요. 소액으로만 조심하세요!",
}

_GLOBAL_SPOT_CACHE: Dict[str, Any] = {"ts": 0.0, "coins": set()}
_BINANCE_QUOTES = ("USDT", "USDC", "FDUSD", "BTC", "ETH", "BNB", "EUR", "TRY", "JPY", "USD1")


def _fetch_global_spot_list() -> set:
    """해외 주요 현물 거래소(OKX·바이낸스·코인베이스) 상장 코인 티커 집합."""
    out: set = set()
    try:
        out |= set(get_okx_usdt_coins() or ())
    except Exception:
        pass
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price", headers=HEADERS, timeout=4.5)
        if r.status_code == 200 and isinstance(r.json(), list):
            for it in r.json():
                s = str(it.get("symbol") or "").upper()
                for q in _BINANCE_QUOTES:
                    if s.endswith(q) and len(s) > len(q):
                        out.add(s[: -len(q)])
                        break
    except Exception:
        pass
    try:
        r = requests.get("https://api.exchange.coinbase.com/products", headers=HEADERS, timeout=4.5)
        if r.status_code == 200 and isinstance(r.json(), list):
            for it in r.json():
                if str(it.get("quote_currency") or "").upper() in ("USD", "USDT", "USDC"):
                    b = str(it.get("base_currency") or "").upper()
                    if b:
                        out.add(b)
    except Exception:
        pass
    return out


def get_global_spot_coins() -> set:
    now = time.time()
    if _GLOBAL_SPOT_CACHE["coins"] and now - _GLOBAL_SPOT_CACHE["ts"] < 3600:
        return _GLOBAL_SPOT_CACHE["coins"]
    coins = _fetch_global_spot_list()
    if len(coins) >= 50:
        _GLOBAL_SPOT_CACHE["coins"] = coins
        _GLOBAL_SPOT_CACHE["ts"] = now
        return coins
    return _GLOBAL_SPOT_CACHE["coins"]


def _kimchi_ticker_candidates(coin: str, meta: Optional[Dict[str, Any]] = None) -> List[str]:
    out: List[str] = []

    def _add(v: Any) -> None:
        t = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
        if t and t not in out:
            out.append(t)

    meta = meta or {}
    _add(coin); _add(meta.get("coin")); _add(meta.get("bithumb_coin"))
    for t in list(out):
        if re.fullmatch(r"[A-Z][A-Z0-9]*\d+", t):   # MEME2·META2·UP2 같은 중복 티커 → 원 티커도 확인
            _add(re.sub(r"\d+$", "", t))
    return out


def classify_kimchi_coin(coin: str, meta: Optional[Dict[str, Any]] = None,
                         vol_krw: Optional[float] = None, mcap_usd: Optional[float] = None,
                         usdkrw: Optional[float] = None) -> Dict[str, Any]:
    """김치코인(국내 거래소 중심 코인) 판별 → {is_kimchi, kimchi_kind, kimchi_reason}."""
    cands = _kimchi_ticker_candidates(coin, meta)
    if any(t in KIMCHI_STATIC for t in cands):
        return {"is_kimchi": True, "kimchi_kind": "static", "kimchi_reason": "대표 한국 중심 코인"}
    glob = get_global_spot_coins()
    if glob:
        if not any(t in glob for t in cands):
            return {"is_kimchi": True, "kimchi_kind": "listing",
                    "kimchi_reason": "해외 주요 거래소(바이낸스·OKX·코인베이스) 미상장"}
        return {"is_kimchi": False, "kimchi_kind": "", "kimchi_reason": ""}
    # 폴백(해외 상장 목록을 못 받았을 때): 정적 목록 + 거래량 기반
    fx = usdkrw or 1430.0
    if vol_krw and mcap_usd and mcap_usd > 0:
        try:
            if float(vol_krw) / (float(mcap_usd) * fx) >= 0.3:
                return {"is_kimchi": True, "kimchi_kind": "volume", "kimchi_reason": "국내 거래대금 비중이 높은 코인"}
        except Exception:
            pass
    return {"is_kimchi": False, "kimchi_kind": "", "kimchi_reason": ""}


def _fmt_eok_short(eok: float) -> str:
    try:
        v = float(eok)
    except Exception:
        return "?"
    if v >= 10000:
        return _fmt_krw_cap(v)
    return f"{max(1, round(v)):,}억"


def classify_mcap_level(mcap_krw_eok: Optional[float]) -> Optional[str]:
    try:
        v = float(mcap_krw_eok) if mcap_krw_eok is not None else 0.0
    except Exception:
        return None
    if v <= 0:
        return None
    if v < LOW_MCAP_ULTRA_EOK:
        return "ultra"
    if v < LOW_MCAP_WARN_EOK:
        return "low"
    return None


def build_mcap_risk(kind: str, mcap_krw_eok: Optional[float]) -> Dict[str, Any]:
    """저시총 위험 배지·경고 문구. kind: 'coin' | 'stock'."""
    level = classify_mcap_level(mcap_krw_eok)
    if not level:
        return {"mcap_level": None, "mcap_badge": "", "mcap_warn_title": "", "mcap_warn_text": ""}
    texts = COIN_MCAP_WARN_TEXT if kind == "coin" else STOCK_MCAP_WARN_TEXT
    amt = _fmt_eok_short(mcap_krw_eok)
    if level == "ultra":
        badge, title = f"🚨 초저시총 위험 (시총 약 {amt})", "🚨 초저시총 위험"
    else:
        badge, title = f"⚠️ 소형·저시총 주의 (시총 약 {amt})", "⚠️ 소형·저시총 주의"
    return {"mcap_level": level, "mcap_badge": badge, "mcap_warn_title": title, "mcap_warn_text": texts[level]}


# ── OKX 선물 심리 (펀딩비 · 미결제약정 OI 변화 · 롱/숏 계정 비율) ─────────────
_FUTURES_CACHE: Dict[str, Dict[str, Any]] = {}
_FUTURES_CACHE_TTL = 240.0        # 4분 메모리 캐시
_FUTURES_CACHE_TTL_FAIL = 60.0    # 실패·미상장 결과는 1분만 캐시해 잠시 뒤 다시 시도
_FUTURES_BUDGET_S = 3.8           # 코인 하나당 전체 시도 예산(초, 재시도 포함)
_FUTURES_REQ_TIMEOUT = 2.6        # 개별 요청 타임아웃(초)
_OKX_FUTURES_SESSION: Optional[requests.Session] = None


def _okx_futures_http() -> requests.Session:
    """OKX 요청용 keep-alive 세션. 연결을 재사용해 해외 서버(Render)에서도 TLS 핸드셰이크를 줄인다."""
    global _OKX_FUTURES_SESSION
    if _OKX_FUTURES_SESSION is None:
        s = requests.Session()
        s.headers.update(HEADERS)
        s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=6, pool_maxsize=12))
        _OKX_FUTURES_SESSION = s
    return _OKX_FUTURES_SESSION


def _okx_get_ex(path: str, params: Dict[str, str], timeout: float = _FUTURES_REQ_TIMEOUT) -> Tuple[Optional[List[Any]], bool]:
    """OKX 공개 API GET → (data, retryable). code 51001/51012(미상장)는 재시도해도 소용없음."""
    try:
        r = _okx_futures_http().get(f"https://www.okx.com/api/v5{path}", params=params, timeout=timeout)
        if r.status_code != 200:
            return None, (r.status_code == 429 or r.status_code >= 500)
        j = r.json()
        code = str(j.get("code"))
        if code != "0":
            return None, code not in ("51001", "51012")
        return j.get("data") or [], False
    except Exception:
        return None, True


def _okx_get(path: str, params: Dict[str, str], timeout: float = _FUTURES_REQ_TIMEOUT) -> Optional[List[Any]]:
    return _okx_get_ex(path, params, timeout)[0]


def _futures_symbol_candidates(coin: str, meta: Optional[Dict[str, Any]] = None) -> List[str]:
    """업비트·빗썸 티커를 OKX 선물 심볼 후보로 정규화한다.
    업비트 중복 상장 티커(UP2·MEME2·MET2 등)는 빗썸 티커(UP·MEME·MET)나 뒤 숫자를 뗀 이름도 시도한다."""
    out: List[str] = []

    def _add(s: Any) -> None:
        t = re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
        if t and t not in out:
            out.append(t)

    coin = re.sub(r"[^A-Z0-9]", "", str(coin or "").upper())
    _add(coin)
    meta = meta or {}
    _add(meta.get("coin"))
    _add(meta.get("bithumb_coin"))
    if re.fullmatch(r"[A-Z][A-Z0-9]*\d+", coin):
        _add(re.sub(r"\d+$", "", coin))
    return out


def _fmt_signed_pct(v: Optional[float], nd: int = 2) -> str:
    if v is None:
        return "—"
    if abs(v) < 0.0005:
        return "0.0%"
    s = f"{v:+.{nd}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s + "%"


def _okx_futures_one(sym: str, timeout: float = _FUTURES_REQ_TIMEOUT, deadline: Optional[float] = None) -> Optional[Dict[str, Any]]:
    inst = f"{sym}-USDT-SWAP"
    specs = {
        "fr": ("/public/funding-rate", {"instId": inst}),
        "oi": ("/rubik/stat/contracts/open-interest-volume", {"ccy": sym, "period": "1H"}),
        "ls": ("/rubik/stat/contracts/long-short-account-ratio", {"ccy": sym, "period": "1H"}),
    }
    res: Dict[str, Any] = {"fr": None, "oi": None, "ls": None}
    retryable: Dict[str, bool] = {}

    def _batch(keys: List[str], tmo: float) -> None:
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(keys)))
        try:
            fut_map = {k: ex.submit(_okx_get_ex, specs[k][0], specs[k][1], tmo) for k in keys}
            concurrent.futures.wait(list(fut_map.values()), timeout=tmo + 0.2)
            for k, f in fut_map.items():
                try:
                    if f.done() and f.exception() is None:
                        data, rtry = f.result(timeout=0)
                        res[k] = data
                        if data is None:
                            retryable[k] = bool(rtry)
                        else:
                            retryable.pop(k, None)
                    else:
                        retryable[k] = True
                except Exception:
                    retryable[k] = True
        finally:
            ex.shutdown(wait=False, cancel_futures=True)

    try:
        _batch(list(specs.keys()), timeout)
        miss = [k for k in specs if res.get(k) is None and retryable.get(k)]
        if miss and deadline is not None:
            remain = deadline - time.time()
            if remain > 0.7:
                _batch(miss, min(timeout, remain))
    except Exception:
        pass

    fr_rows = res.get("fr") or []
    oi_rows = res.get("oi") or []
    ls_rows = res.get("ls") or []
    if not fr_rows and not ls_rows:
        return None  # OKX 선물 미상장 또는 일시 실패 → 조용히 None

    funding_pct: Optional[float] = None
    try:
        if fr_rows and fr_rows[0].get("fundingRate") not in (None, ""):
            funding_pct = round(float(fr_rows[0]["fundingRate"]) * 100.0, 4)
    except Exception:
        funding_pct = None

    oi_1h: Optional[float] = None
    oi_4h: Optional[float] = None
    try:
        if len(oi_rows) >= 2:
            rows = sorted(oi_rows, key=lambda x: int(x[0]), reverse=True)
            o0, o1 = float(rows[0][1]), float(rows[1][1])
            if o1 > 0:
                oi_1h = round((o0 - o1) / o1 * 100.0, 2)
            if len(rows) >= 5:
                o4 = float(rows[4][1])
                if o4 > 0:
                    oi_4h = round((o0 - o4) / o4 * 100.0, 2)
    except Exception:
        oi_1h, oi_4h = None, None

    ratio: Optional[float] = None
    long_pct: Optional[int] = None
    try:
        if ls_rows:
            rows = sorted(ls_rows, key=lambda x: int(x[0]), reverse=True)
            r0 = float(rows[0][1])
            if r0 > 0:
                ratio = round(r0, 2)
                long_pct = int(round(r0 / (1.0 + r0) * 100.0))
    except Exception:
        ratio, long_pct = None, None

    if funding_pct is None and ratio is None and oi_1h is None:
        return None

    # 롱 과열: 펀딩비 >= +0.03% 또는 롱/숏 비율 >= 2.4 / 숏 쏠림: 펀딩비 <= -0.01% 또는 롱/숏 비율 <= 0.85
    long_hot = (funding_pct is not None and funding_pct >= 0.03) or (ratio is not None and ratio >= 2.4)
    short_squeeze = (funding_pct is not None and funding_pct <= -0.01) or (ratio is not None and ratio <= 0.85)
    if long_hot and short_squeeze:  # 신호가 엇갈리면 펀딩비 부호를 우선
        long_hot = funding_pct is not None and funding_pct >= 0.03
        short_squeeze = not long_hot

    if long_hot:
        severe = (funding_pct is not None and funding_pct >= 0.05) or (ratio is not None and ratio >= 3.0)
        state, badge, tone = "long_hot", "롱 쏠림 주의", "warn"
        tag = "⚠️ 롱 과열(휩쏘 주의)"
        plain = "선물에서 롱(상승 베팅)이 많이 몰려 있어요. 이럴 때는 위아래로 흔드는 휩쏘가 나오기 쉬우니 추격매수는 조심하세요."
        d_short, d_swing = (-6, -5) if severe else (-5, -4)
    elif short_squeeze:
        severe = (funding_pct is not None and funding_pct <= -0.03) or (ratio is not None and ratio <= 0.6)
        state, badge, tone = "short_squeeze", "숏 스퀴즈 기대", "bull"
        tag = "🔥 숏 쏠림(스퀴즈 기대)"
        plain = "선물에서 숏(하락 베팅)이 많이 몰려 있어요. 반대로 튀어 오르는 숏 스퀴즈가 나올 수 있는 자리예요."
        d_short, d_swing = (5, 4) if severe else (4, 3)
    else:
        state, badge, tone = "neutral", "균형", "neu"
        tag = "선물 중립"
        plain = "선물 시장은 한쪽으로 크게 쏠리지 않고 균형이에요. 선물 심리만으로는 방향을 바꾸지 않아요."
        d_short, d_swing = 0, 0

    fr_txt = _fmt_signed_pct(funding_pct, 3) if funding_pct is not None else "—"
    oi_txt = _fmt_signed_pct(oi_1h, 2)
    num_parts: List[str] = []
    if funding_pct is not None:
        num_parts.append(f"펀딩 {fr_txt}")
    if long_pct is not None:
        num_parts.append(f"롱 {long_pct}%")
    if oi_1h is not None:
        num_parts.append(f"OI {oi_txt}")
    return {
        "source": "OKX", "inst_id": inst,
        "funding_rate": funding_pct, "funding_rate_txt": fr_txt,
        "long_short_ratio": ratio, "long_pct": long_pct,
        "short_pct": (100 - long_pct) if long_pct is not None else None,
        "oi_change_pct": oi_1h, "oi_change_4h_pct": oi_4h, "oi_change_txt": oi_txt,
        "state": state, "badge": badge, "tone": tone, "tag": tag, "plain": plain,
        "prob_delta_short": d_short, "prob_delta_swing": d_swing,
        "numbers": " · ".join(num_parts),
    }


def fetch_okx_futures_sentiment(coin: str, meta: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """OKX 공개 선물 데이터(펀딩비·OI 변화·롱/숏 비율)를 병렬·짧은 타임아웃으로 조회한다.
    OKX 선물에 상장되지 않은 코인이나 API 실패 시 오류 없이 조용히 None을 돌려준다."""
    key = re.sub(r"[^A-Z0-9]", "", str(coin or "").upper())
    if not key:
        return None
    now = time.time()
    hit = _FUTURES_CACHE.get(key)
    if hit:
        ttl = _FUTURES_CACHE_TTL if hit.get("data") else _FUTURES_CACHE_TTL_FAIL
        if (now - hit["ts"]) < ttl:
            return hit["data"]
    data: Optional[Dict[str, Any]] = None
    try:
        if meta is None:
            meta = get_coin_universe().get(key) or {}
        t0 = time.time()
        for sym in _futures_symbol_candidates(key, meta)[:4]:
            deadline = t0 + _FUTURES_BUDGET_S
            remain = deadline - time.time()
            if remain <= 0.4:
                break
            data = _okx_futures_one(sym, timeout=min(_FUTURES_REQ_TIMEOUT, remain), deadline=deadline)
            if data:
                break
    except Exception:
        data = None
    _FUTURES_CACHE[key] = {"ts": now, "data": data}
    if len(_FUTURES_CACHE) > _MAX_FUTURES:
        _prune_ts_cache(_FUTURES_CACHE, _MAX_FUTURES, 1800.0)
    return data


# ── CoinBoss 무료 청산 히트맵 (추정 청산 자석 가격대) ─────────────────────────
_LIQ_CACHE: Dict[str, Dict[str, Any]] = {}
_LIQ_CACHE_TTL = 180.0        # 3분 메모리 캐시
_LIQ_CACHE_TTL_FAIL = 60.0    # 실패·미지원 결과는 1분만 캐시
_LIQ_BUDGET_S = 3.2
_LIQ_REQ_TIMEOUT = 2.8
_COINBOSS_SESSION: Optional[requests.Session] = None


def _coinboss_http() -> requests.Session:
    global _COINBOSS_SESSION
    if _COINBOSS_SESSION is None:
        s = requests.Session()
        s.headers.update(HEADERS)
        s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=8))
        _COINBOSS_SESSION = s
    return _COINBOSS_SESSION


def _fmt_liq_usd(v: float) -> str:
    if v >= 100:
        return f"${v:,.0f}"
    s = f"{v:,.4f}".rstrip("0").rstrip(".")
    return f"${s}"


def _coinboss_liq_one(sym: str, timeout: float = _LIQ_REQ_TIMEOUT) -> Optional[Dict[str, Any]]:
    try:
        r = _coinboss_http().get("https://www.coinboss.com/api/liq-heatmap", params={"symbol": sym, "range": "24h"}, timeout=timeout)
        if r.status_code != 200:
            return None
        j = r.json()
        cur = float(j.get("currentPrice") or 0)
        clusters = j.get("clusters") or []
        if cur <= 0 or not clusters:
            return None
        up: List[Dict[str, Any]] = []
        dn: List[Dict[str, Any]] = []
        for c in clusters:
            try:
                p = float(c.get("price"))
                if p <= 0:
                    continue
                dist = round((p - cur) / cur * 100.0, 2)
                item = {
                    "price_usd": p,
                    "strength": float(c.get("strength") or 0),
                    "usd": float(c.get("usd") or 0),
                    "dist_pct": dist,
                    "dist_txt": (f"{dist:+.2f}%" if abs(dist) < 0.1 else f"{dist:+.1f}%"),
                }
                (up if p > cur else dn).append(item)
            except Exception:
                continue

        def _strongest(lst: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            if not lst:
                return None
            return max(lst, key=lambda x: (x.get("usd") or 0.0, x.get("strength") or 0.0))

        return {
            "source": "CoinBoss", "symbol": sym, "range": "24h", "model": j.get("model"),
            "updated_at": j.get("updatedAt"), "current_price_usd": cur,
            "liq_above": _strongest(up), "liq_below": _strongest(dn),
        }
    except Exception:
        return None


def fetch_coinboss_liq_heatmap(coin: str, meta: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """CoinBoss 청산 히트맵을 짧은 타임아웃으로 조회. 미지원 코인·실패 시 조용히 None."""
    key = re.sub(r"[^A-Z0-9]", "", str(coin or "").upper())
    if not key:
        return None
    now = time.time()
    hit = _LIQ_CACHE.get(key)
    if hit:
        ttl = _LIQ_CACHE_TTL if hit.get("data") else _LIQ_CACHE_TTL_FAIL
        if (now - hit["ts"]) < ttl:
            return hit["data"]
    data: Optional[Dict[str, Any]] = None
    try:
        if meta is None:
            meta = get_coin_universe().get(key) or {}
        t0 = time.time()
        for sym in _futures_symbol_candidates(key, meta)[:4]:
            remain = _LIQ_BUDGET_S - (time.time() - t0)
            if remain <= 0.4:
                break
            data = _coinboss_liq_one(sym, timeout=min(_LIQ_REQ_TIMEOUT, remain))
            if data:
                break
    except Exception:
        data = None
    _LIQ_CACHE[key] = {"ts": now, "data": data}
    if len(_LIQ_CACHE) > _MAX_LIQ:
        _prune_ts_cache(_LIQ_CACHE, _MAX_LIQ, 1800.0)
    return data


def _with_liq_krw(liq: Optional[Dict[str, Any]], fx_krw: float) -> Optional[Dict[str, Any]]:
    """CoinBoss 달러 기준 청산 자석 가격을 코인 원화 표시 기준으로 환산해 새 객체로 돌려준다."""
    if not liq or not fx_krw or fx_krw <= 0:
        return None
    out = dict(liq)
    for side in ("liq_above", "liq_below"):
        c = liq.get(side)
        if not c:
            out[side] = None
            continue
        cc = dict(c)
        usd_p = float(c.get("price_usd") or 0)
        krw = usd_p * fx_krw
        cc["price_krw"] = round(krw) if krw >= 100 else round(krw, 4)
        cc["price_krw_txt"] = fmt_krw_str(krw)
        cc["price_usd_txt"] = _fmt_liq_usd(usd_p)
        cc["usd_txt"] = _fmt_usd_cap(float(c.get("usd") or 0)) if c.get("usd") else "—"
        out[side] = cc
    return out


def _norm_kr_name(s: str) -> str:
    return re.sub(r"[\s()\[\]·,\-\[\]]", "", s or "")


def resolve_input(raw_q: str) -> Dict[str, str]:
    q = (raw_q or "").strip()
    if not q:
        return {"kind": "coin", "coin": "BTC", "name": "비트코인", "exchange": "upbit"}
    q_clean = re.sub(r"\s+", "", q)
    q_up = q.upper()
    uni = get_coin_universe()

    def _coin_info(coin: str) -> Dict[str, str]:
        meta = uni.get(coin) or {}
        ex = meta.get("exchange", "upbit")
        nm = meta.get("name") or get_upbit_krw_names().get(coin, coin)
        return {"kind": "coin", "coin": coin, "name": nm, "exchange": ex}

    if q_clean in CRYPTO_ALIASES:
        return _coin_info(CRYPTO_ALIASES[q_clean])
    if q_clean in STOCK_ALIASES:
        s = STOCK_ALIASES[q_clean]
        cur = "KRW" if (s.endswith((".KS", ".KQ")) or s in KR_NAME_MAP) else "USD"
        nm = US_NAME_MAP.get(s, q_clean) if cur == "USD" else KR_NAME_MAP.get(s, q_clean)
        return {"kind": "stock", "symbol": s, "name": nm, "currency": cur}

    if q_up in KR_NAME_MAP:
        return {"kind": "stock", "symbol": q_up, "name": KR_NAME_MAP[q_up], "currency": "KRW"}
    if q_up in US_NAME_MAP:
        return {"kind": "stock", "symbol": q_up, "name": US_NAME_MAP[q_up], "currency": "USD"}
    if q_up.startswith("KRW-"):
        return _coin_info(q_up.replace("KRW-", ""))
    if re.fullmatch(r"\d{6}", q):
        return {"kind": "stock", "symbol": f"{q}.KS", "name": KR_NAME_MAP.get(f"{q}.KS", q), "currency": "KRW"}
    if q_up.endswith((".KS", ".KQ")):
        return {"kind": "stock", "symbol": q_up, "name": KR_NAME_MAP.get(q_up, q_up), "currency": "KRW"}

    # 업비트 + 빗썸 원화 통합 목록에서 심볼 매칭 (동시 상장이면 업비트 우선)
    if q_up in uni:
        return _coin_info(q_up)
    for c, meta in uni.items():
        if (meta.get("bithumb_coin") or "").upper() == q_up:
            return _coin_info(c)
    up_map = get_upbit_krw_names()
    if q_up in up_map:
        return _coin_info(q_up)
    if q_up not in US_NAME_MAP and q_up in get_okx_usdt_coins():
        return {"kind": "coin", "coin": q_up, "name": f"{q_up} (해외코인)", "exchange": "upbit"}

    if re.search(r"[가-힣]", q):
        qn = _norm_kr_name(q_clean)
        for sym, meta in uni.items():
            if qn == _norm_kr_name(meta.get("name")):
                return _coin_info(sym)
        for sym, meta in uni.items():
            if _norm_kr_name(meta.get("name")).startswith(qn):
                return _coin_info(sym)
        try:
            r = requests.get("https://ac.stock.naver.com/ac", params={"q": q, "target": "stock"}, headers=HEADERS, timeout=3)
            if r.status_code == 200:
                for it in r.json().get("items", []):
                    code = it.get("code", "")
                    if re.fullmatch(r"\d{6}", code):
                        suf = ".KQ" if "KOSDAQ" in (it.get("typeCode") or "").upper() else ".KS"
                        return {"kind": "stock", "symbol": f"{code}{suf}", "name": it.get("name", q), "currency": "KRW"}
        except Exception:
            pass

    return {"kind": "stock", "symbol": q_up, "name": US_NAME_MAP.get(q_up, q_up), "currency": "USD"}


def fetch_upbit_price(coin: str) -> Optional[float]:
    try:
        _upbit_throttle()
        r = requests.get(f"https://api.upbit.com/v1/ticker?markets=KRW-{coin}", timeout=4)
        if r.status_code == 200 and r.json():
            return float(r.json()[0]["trade_price"])
    except Exception:
        pass
    return None


def fetch_usdkrw() -> float:
    try:
        r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/KRW=X?interval=1d&range=2d", headers=HEADERS, timeout=4)
        closes = (r.json().get("chart", {}).get("result") or [{}])[0].get("indicators", {}).get("quote", [{}])[0].get("close") or []
        vals = [x for x in closes if x is not None]
        if vals:
            return float(vals[-1])
    except Exception:
        pass
    return 1430.0


def fetch_upbit_candles(coin: str, tf: str, count: int = 180) -> List[Dict[str, Any]]:
    base = {
        "1m": ("minutes/1", 200), "5m": ("minutes/5", 200), "15m": ("minutes/15", 200), "1h": ("minutes/60", 200),
        "1d": ("days", 200), "1w": ("weeks", 200), "1M": ("months", 60),
    }[tf]
    out: List[Dict[str, Any]] = []
    seen = set()
    to = None
    try:
        while len(out) < count:
            n = max(1, min(base[1], count - len(out)))
            params = {"market": f"KRW-{coin}", "count": n}
            if to:
                params["to"] = to
            _upbit_throttle()
            r = requests.get(f"https://api.upbit.com/v1/candles/{base[0]}", params=params, timeout=4)
            if r.status_code != 200 or not isinstance(r.json(), list) or not r.json():
                break
            rows = list(reversed(r.json()))
            chunk = []
            for row in rows:
                raw_t = str(row.get("candle_date_time_kst") or "")
                if raw_t in seen:
                    continue
                seen.add(raw_t)
                chunk.append({
                    "t": raw_t[:16].replace("T", " ") if tf in ("1m", "5m", "15m", "1h") else raw_t[:10],
                    "o": float(row["opening_price"]), "h": float(row["high_price"]),
                    "l": float(row["low_price"]), "c": float(row["trade_price"]),
                    "v": float(row["candle_acc_trade_volume"]),
                    "v_krw": float(row.get("candle_acc_trade_price") or 0),
                })
            out = chunk + out
            if not chunk or len(rows) < n:
                break
            to = str(rows[0].get("candle_date_time_kst") or "")
            if not to:
                break
    except Exception:
        pass
    return out[-count:]


def fetch_bitstamp_btc_macro() -> Dict[str, List[Dict[str, Any]]]:
    """Fetch long-term BTCUSD monthly/weekly history (Bitstamp + max monthly) for Bitcoin macro wave."""
    monthly, weekly = [], []
    try:
        j = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=1mo&range=max", headers=HEADERS, timeout=5).json()
        res = j.get("chart", {}).get("result")
        if res:
            ts = res[0].get("timestamp") or []
            q = (res[0].get("indicators", {}).get("quote") or [{}])[0]
            os_, hs, ls, cs, vs = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or [], q.get("volume") or []
            for i in range(len(ts)):
                if i < len(cs) and os_[i] is not None and hs[i] is not None and ls[i] is not None and cs[i] is not None:
                    dt = datetime.datetime.fromtimestamp(ts[i], datetime.timezone(datetime.timedelta(hours=9)))
                    monthly.append({"t": dt.strftime("%Y-%m-%d"), "o": float(os_[i]), "h": float(hs[i]), "l": float(ls_[i]), "c": float(cs[i]), "v": float(vs[i] or 0) if i < len(vs) else 0.0})
    except Exception:
        pass
    try:
        r = requests.get("https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000", headers=HEADERS, timeout=5)
        ohlc = r.json().get("data", {}).get("ohlc") or []
        if ohlc:
            # Group into ISO weeks for weekly candles
            wk_map: Dict[str, List[Dict[str, float]]] = {}
            for row in ohlc:
                dt = datetime.datetime.fromtimestamp(int(row["timestamp"]), datetime.timezone(datetime.timedelta(hours=9)))
                wk_key = dt.strftime("%Y-W%W")
                wk_map.setdefault(wk_key, []).append({
                    "t": dt.strftime("%Y-%m-%d"), "o": float(row["open"]), "h": float(row["high"]),
                    "l": float(row["low"]), "c": float(row["close"]), "v": float(row["volume"]),
                })
            for k in sorted(wk_map.keys()):
                grp = wk_map[k]
                weekly.append({
                    "t": grp[-1]["t"], "o": grp[0]["o"], "h": max(x["h"] for x in grp),
                    "l": min(x["l"] for x in grp), "c": grp[-1]["c"], "v": sum(x["v"] for x in grp),
                })
    except Exception:
        pass
    return {"1M": monthly, "1w": weekly}


def fetch_coin_candles(coin: str, tf: str, limit: int = 200, exchange: str = "upbit") -> Dict[str, Any]:
    iv_map = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d", "1w": "1w", "1M": "1M"}
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/klines", params={"symbol": f"{coin}USDT", "interval": iv_map[tf], "limit": min(1000, max(1, limit))}, timeout=4)
        if r.status_code == 200 and isinstance(r.json(), list) and r.json():
            out = []
            for row in r.json():
                dt = datetime.datetime.fromtimestamp(int(row[0]) / 1000.0, datetime.timezone(datetime.timedelta(hours=9)))
                out.append({
                    "t": dt.strftime("%Y-%m-%d %H:%M") if tf in ("1m", "5m", "15m", "1h", "4h") else dt.strftime("%Y-%m-%d"),
                    "o": float(row[1]), "h": float(row[2]), "l": float(row[3]), "c": float(row[4]), "v": float(row[5]),
                })
            return {"is_usd": True, "rows": out}
    except Exception:
        pass
    bar_map = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H", "1d": "1D", "1w": "1W", "1M": "1M"}
    for inst in (f"{coin}-USDT", f"{coin}-USDT-SWAP"):
        try:
            r = requests.get("https://www.okx.com/api/v5/market/candles", params={"instId": inst, "bar": bar_map[tf], "limit": str(min(300, max(1, limit)))}, headers=HEADERS, timeout=4)
            data = r.json().get("data") or []
            if data:
                data.reverse()
                out = []
                for row in data:
                    dt = datetime.datetime.fromtimestamp(int(row[0]) / 1000.0, datetime.timezone(datetime.timedelta(hours=9)))
                    out.append({
                        "t": dt.strftime("%Y-%m-%d %H:%M") if tf in ("1m", "5m", "15m", "1h", "4h") else dt.strftime("%Y-%m-%d"),
                        "o": float(row[1]), "h": float(row[2]), "l": float(row[3]), "c": float(row[4]), "v": float(row[5]),
                    })
                return {"is_usd": True, "rows": out}
        except Exception:
            pass
    if tf == "4h" and exchange == "bithumb":
        return {"is_usd": False, "rows": fetch_bithumb_candles(coin, "4h", min(200, limit))}
    if tf == "4h":
        return {"is_usd": False, "rows": resample_candles(fetch_upbit_candles(coin, "1h", min(1200, limit * 4)), 4)}
    return {"is_usd": False, "rows": fetch_krw_candles(coin, tf, count=min(limit, 2000), exchange=exchange)}


_KR_RANK_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}
_US_RANK_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}
_RANK_CACHE_LOCK = _th_lock.Lock()   # 스레드풀에서 동시에 갱신하지 않도록(요청 폭주 방지)
# 네이버 quantTop(거래대금 상위) 후보 캐시 — {ts, kosdaq, kospi, mcap(code→억원)}
_KR_QUANT_CACHE: Dict[str, Any] = {"ts": 0.0, "kosdaq": [], "kospi": [], "mcap": {}}
_KR_EXTRA_MCAP: Dict[str, Any] = {}


def _fmt_krw_cap(krw_eok: float) -> str:
    if krw_eok >= 10000:
        jo = int(krw_eok // 10000)
        rem = round(krw_eok % 10000)
        return f"{jo:,}조 {rem:,}억원" if rem > 0 else f"{jo:,}조원"
    return f"{round(krw_eok):,}억원"


def _fmt_usd_cap(usd_val: float) -> str:
    if usd_val >= 1e12:
        return f"${usd_val/1e12:.2f}T"
    if usd_val >= 1e9:
        return f"${usd_val/1e9:.1f}B"
    if usd_val >= 1e6:
        return f"${usd_val/1e6:.0f}M"
    return f"${usd_val:,.0f}"


def _parse_krw_cap_text(txt: Any) -> Optional[float]:
    """'1,075조 1,306억' · '3,370억' · '12조' 같은 네이버 시총 문자열 → 억원 숫자."""
    s = str(txt or "").replace(",", "").strip()
    if not s:
        return None
    jo = re.search(r"([\d.]+)\s*조", s)
    eok = re.search(r"([\d.]+)\s*억", s)
    val = 0.0
    if jo:
        val += float(jo.group(1)) * 10000.0
    if eok:
        val += float(eok.group(1))
    if not jo and not eok:
        try:
            val = float(re.sub(r"[^\d.]", "", s)) / 1e8   # 원 단위 숫자
        except Exception:
            return None
    return val if val > 0 else None


def _ensure_kr_rank_cache() -> Dict[str, Any]:
    now = time.time()
    if now - _KR_RANK_CACHE["ts"] > 1800 or not _KR_RANK_CACHE["data"]:
        with _RANK_CACHE_LOCK:
            now = time.time()
            if now - _KR_RANK_CACHE["ts"] > 1800 or not _KR_RANK_CACHE["data"]:
                mp: Dict[str, Any] = {}
                for mkt, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
                    for page in (1, 2):
                        try:
                            r = requests.get(f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={page}&pageSize=100", headers=HEADERS, timeout=3.5).json()
                            for idx, x in enumerate(r.get("stocks") or []):
                                c = x.get("itemCode")
                                if c:
                                    mp[c] = {"rank": (page - 1) * 100 + idx + 1, "mkt": label, "val": x.get("marketValue")}
                        except Exception:
                            pass
                if mp:
                    _KR_RANK_CACHE["data"] = mp
                    _KR_RANK_CACHE["ts"] = now
    return _KR_RANK_CACHE["data"]


def get_kr_stock_mcap_eok(symbol: str) -> Optional[float]:
    """한국주식 시총(억 원). 상위 200 → quantTop 시총 → 네이버 종목 정보 순으로 찾는다."""
    code = str(symbol or "").split(".")[0]
    hit = _ensure_kr_rank_cache().get(code)
    if hit and hit.get("val") is not None:
        try:
            v = float(str(hit["val"]).replace(",", ""))
            if v > 0:
                return v
        except Exception:
            pass
    qv = (_KR_QUANT_CACHE.get("mcap") or {}).get(code)
    if qv:
        try:
            if float(qv) > 0:
                return float(qv)
        except Exception:
            pass
    ent = _KR_EXTRA_MCAP.get(code)
    if ent and time.time() - float(ent.get("ts") or 0.0) < 1800:
        return ent.get("eok")
    try:
        r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/integration", headers=HEADERS, timeout=3).json()
        for it in r.get("totalInfos") or []:
            if it.get("code") == "marketValue":
                eok = _parse_krw_cap_text(it.get("value"))
                if eok:
                    _KR_EXTRA_MCAP[code] = {"ts": time.time(), "eok": eok}
                    if len(_KR_EXTRA_MCAP) > _MAX_KR_EXTRA:
                        _prune_ts_cache(_KR_EXTRA_MCAP, _MAX_KR_EXTRA, 3600.0)
                    return eok
    except Exception:
        pass
    return None


def get_kr_stock_mcap(symbol: str) -> Optional[str]:
    code = symbol.split(".")[0]
    hit = _ensure_kr_rank_cache().get(code)
    if hit and hit.get("val"):
        eok = float(str(hit["val"]).replace(",", ""))
        return f"시가총액 {_fmt_krw_cap(eok)} · {hit['mkt']} {hit['rank']}위"
    qv = (_KR_QUANT_CACHE.get("mcap") or {}).get(code)
    if qv:
        try:
            eok_q = float(qv)
            if eok_q > 0:
                mkt_lbl = "코스닥" if symbol.endswith(".KQ") else "코스피"
                return f"시가총액 {_fmt_krw_cap(eok_q)} · {mkt_lbl} 200위 밖"
        except Exception:
            pass
    eok = get_kr_stock_mcap_eok(symbol)
    if eok:
        mkt_lbl = "코스닥" if symbol.endswith(".KQ") else "코스피"
        return f"시가총액 {_fmt_krw_cap(eok)} · {mkt_lbl} 200위 밖"
    return None


def _ensure_us_rank_cache() -> Dict[str, Any]:
    now = time.time()
    if now - _US_RANK_CACHE["ts"] > 1800 or not _US_RANK_CACHE["data"]:
        with _RANK_CACHE_LOCK:
            now = time.time()
            if now - _US_RANK_CACHE["ts"] > 1800 or not _US_RANK_CACHE["data"]:
                def _one(args):
                    exch, label, page = args
                    try:
                        r = requests.get(f"https://api.stock.naver.com/stock/exchange/{exch}/marketValue?page={page}&pageSize=100", headers=HEADERS, timeout=3.5).json()
                        return exch, label, page, (r.get("stocks") or [])
                    except Exception:
                        return exch, label, page, []

                jobs = [(ex, lab, pg) for ex, lab in (("NASDAQ", "나스닥"), ("NYSE", "뉴욕증시")) for pg in range(1, 11)]
                mp: Dict[str, Any] = {}
                try:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                        for _exch, label, page, stocks in ex.map(_one, jobs):
                            for idx, x in enumerate(stocks or []):
                                sc = x.get("symbolCode")
                                if sc and sc.upper() not in mp:
                                    mp[sc.upper()] = {"rank": (page - 1) * 100 + idx + 1, "mkt": label, "val_k": x.get("marketValue")}
                except Exception:
                    pass
                if mp:
                    _US_RANK_CACHE["data"] = mp
                    _US_RANK_CACHE["ts"] = now
    return _US_RANK_CACHE["data"]


def get_us_stock_mcap_usd(symbol: str) -> Optional[float]:
    hit = _ensure_us_rank_cache().get(str(symbol or "").upper())
    if hit and hit.get("val_k") is not None:
        try:
            v = float(str(hit["val_k"]).replace(",", "")) * 1000.0
            if v > 0:
                return v
        except Exception:
            pass
    return None


def get_us_stock_mcap(symbol: str, usdkrw: float) -> Optional[str]:
    hit = _ensure_us_rank_cache().get(symbol.upper())
    if hit and hit.get("val_k"):
        usd_val = float(str(hit["val_k"]).replace(",", "")) * 1000.0
        krw_eok = (usd_val * (usdkrw or 1360.0)) / 1e8
        return f"시가총액 {_fmt_usd_cap(usd_val)} (약 {_fmt_krw_cap(krw_eok)}) · {hit['mkt']} {hit['rank']}위"
    return None


def fetch_naver_kr_basic(symbol: str) -> Optional[Dict[str, Any]]:
    if not symbol.endswith((".KS", ".KQ")):
        return None
    code = symbol.split(".")[0]
    try:
        r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=HEADERS, timeout=3).json()
        nm = r.get("stockName")
        cp = r.get("closePrice")
        fr = r.get("fluctuationsRatio")
        if nm and cp:
            price = float(str(cp).replace(",", ""))
            chg = float(str(fr).replace(",", "")) if fr is not None else 0.0
            return {"name": f"{nm} ({symbol})", "price": price, "chg_pct": chg}
    except Exception:
        pass
    return None


def fetch_yahoo_candles(symbol: str, tf: str, limit: int = 200, wide: bool = False) -> List[Dict[str, Any]]:
    tf_params = {"1m": ("1m", "2d"), "5m": ("5m", "5d"), "15m": ("15m", "1mo"), "1h": ("60m", "6mo"), "1d": ("1d", "2y"), "1w": ("1wk", "5y"), "1M": ("1mo", "10y")}
    wide_rng = {"1m": "2d", "5m": "1mo", "15m": "1mo", "1h": "1y", "1d": "5y", "1w": "10y", "1M": "max"}
    iv, rng = tf_params[tf]
    if wide:
        rng = wide_rng[tf]
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", params={"interval": iv, "range": rng}, headers=HEADERS, timeout=5)
    if r.status_code != 200:
        return []
    res = r.json().get("chart", {}).get("result")
    if not res:
        return []
    item = res[0]
    ts = item.get("timestamp") or []
    q = (item.get("indicators", {}).get("quote") or [{}])[0]
    os_, hs, ls, cs, vs = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or [], q.get("volume") or []
    out = []
    for i in range(len(ts)):
        if i >= len(cs) or os_[i] is None or hs[i] is None or ls[i] is None or cs[i] is None:
            continue
        dt = datetime.datetime.fromtimestamp(ts[i], datetime.timezone(datetime.timedelta(hours=9)))
        out.append({
            "t": dt.strftime("%Y-%m-%d %H:%M") if tf in ("1m", "5m", "15m", "1h") else dt.strftime("%Y-%m-%d"),
            "o": float(os_[i]), "h": float(hs[i]), "l": float(ls[i]), "c": float(cs[i]),
            "v": float(vs[i] or 0.0) if i < len(vs) else 0.0,
        })
    return out[-limit:]


def _gap_round(v: float, currency: str = "USD") -> float:
    """갭 가격 표시용 반올림 (원화는 정수, 달러는 소수 2자리)."""
    return round(float(v)) if currency == "KRW" else round(float(v), 2)


def detect_stock_unfilled_gaps(
    d_cs: List[Dict[str, Any]],
    cur_price: Optional[float] = None,
    lookback: int = 120,
    min_gap_pct: float = 0.5,
    min_remain_pct: float = 0.2,
    max_each_side: int = 2,
    currency: str = "USD",
) -> Dict[str, Any]:
    """주식 일봉에서 아직 완전히 메우지 못한 갭(미메움 갭)을 찾는다.

    - 위쪽 갭(저항·메우러 갈 목표 자리): 이전 봉 저가 > 다음 봉 고가로 뚫린 하락 갭.
      이후 어느 봉의 고가도 이전 봉 저가에 닿지 못했으면 미메움. 부분만 메워졌으면 남은 구간으로 축소.
    - 아래쪽 갭(지지·내려와 메울 자리): 이전 봉 고가 < 다음 봉 저가로 띄운 상승 갭.
      이후 어느 봉의 저가도 이전 봉 고가에 닿지 못했으면 미메움.
    현재가에서 가까운 위/아래 갭을 최대 max_each_side개씩 가격·퍼센트·발생일과 함께 돌려준다.
    """
    cs = list(d_cs or [])[-max(1, int(lookback)):]
    empty = {"type": "stock", "currency": currency, "above": [], "below": [],
             "checked": len(cs), "min_gap_pct": min_gap_pct}
    if len(cs) < 10:
        return empty
    try:
        cur = float(cur_price) if cur_price else float(cs[-1]["c"])
    except Exception:
        return empty
    if not cur or cur <= 0:
        return empty

    raw: List[Dict[str, Any]] = []
    for i in range(len(cs) - 1):
        p, n = cs[i], cs[i + 1]
        try:
            ph, pl, pc = float(p["h"]), float(p["l"]), float(p["c"])
            nh, nl = float(n["h"]), float(n["l"])
        except Exception:
            continue
        if pl > nh:
            gap_lo, gap_hi, is_down_gap = nh, pl, True   # 하락 갭 → 위쪽 빈칸(저항)
        elif ph < nl:
            gap_lo, gap_hi, is_down_gap = ph, nl, False  # 상승 갭 → 아래쪽 빈칸(지지)
        else:
            continue
        width = gap_hi - gap_lo
        if width <= 0 or pc <= 0:
            continue
        gap_pct = width / pc * 100.0
        if gap_pct < min_gap_pct:
            continue
        after = cs[i + 2:]
        if is_down_gap:
            highmax = max([float(x["h"]) for x in after], default=nh)
            if highmax >= gap_hi:
                continue  # 이미 전부 메워짐
            rem_lo, rem_hi = max(gap_lo, highmax), gap_hi
        else:
            lowmin = min([float(x["l"]) for x in after], default=nl)
            if lowmin <= gap_lo:
                continue  # 이미 전부 메워짐
            rem_lo, rem_hi = gap_lo, min(gap_hi, lowmin)
        rem_w = rem_hi - rem_lo
        if rem_w <= 0:
            continue
        rem_pct = rem_w / cur * 100.0
        # 거의 다 메워져 남은 조각이 너무 작으면 뺀다
        if rem_pct < min_remain_pct or rem_w < 0.25 * width:
            continue
        mid = (rem_lo + rem_hi) / 2.0
        side = "above" if mid >= cur else "below"
        dist_pct = (rem_lo - cur) / cur * 100.0 if side == "above" else (rem_hi - cur) / cur * 100.0
        raw.append({
            "side": side, "date": n.get("t"),
            "lo": _gap_round(rem_lo, currency), "hi": _gap_round(rem_hi, currency),
            "orig_lo": _gap_round(gap_lo, currency), "orig_hi": _gap_round(gap_hi, currency),
            "gap_pct": round(gap_pct, 2), "remain_pct": round(rem_pct, 2),
            "dist_pct": round(dist_pct, 2),
            "filled_pct": round(max(0.0, min(100.0, (1.0 - rem_w / width) * 100.0))),
        })

    above = sorted([g for g in raw if g["side"] == "above"], key=lambda g: g["lo"])[:max_each_side]
    below = sorted([g for g in raw if g["side"] == "below"], key=lambda g: g["hi"], reverse=True)[:max_each_side]
    return {"type": "stock", "currency": currency, "above": above, "below": below,
            "checked": len(cs), "min_gap_pct": min_gap_pct}


_BTC_CME_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def _fetch_btc_cme_daily(force: bool = False) -> Optional[Dict[str, Any]]:
    """CME 비트코인 선물(BTC=F) 일봉을 5분 캐시로 가져온다. 실패 시 직전 캐시(또는 None)."""
    now = time.time()
    hit = _BTC_CME_CACHE.get("data")
    if hit and not force and (now - float(_BTC_CME_CACHE.get("ts") or 0.0)) < 300.0:
        return hit
    try:
        r = requests.get(
            "https://query1.finance.yahoo.com/v8/finance/chart/BTC=F",
            params={"interval": "1d", "range": "6mo"}, headers=HEADERS, timeout=4.5,
        )
        if r.status_code != 200:
            raise ValueError(f"status {r.status_code}")
        res = (r.json().get("chart", {}).get("result") or [None])[0]
        if not res:
            raise ValueError("empty result")
        meta = res.get("meta") or {}
        ts = res.get("timestamp") or []
        q = (res.get("indicators", {}).get("quote") or [{}])[0]
        os_, hs, ls, cs = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or []
        rows: List[Dict[str, Any]] = []
        for i in range(len(ts)):
            if i >= len(cs) or os_[i] is None or hs[i] is None or ls[i] is None or cs[i] is None:
                continue
            dt = datetime.datetime.fromtimestamp(ts[i], datetime.timezone(datetime.timedelta(hours=9)))
            rows.append({"d": dt.date(), "t": dt.strftime("%Y-%m-%d"),
                         "o": float(os_[i]), "h": float(hs[i]), "l": float(ls[i]), "c": float(cs[i])})
        if len(rows) < 5:
            raise ValueError("too few rows")
        price = meta.get("regularMarketPrice")
        price = float(price) if price else rows[-1]["c"]
        data = {"rows": rows, "price": price, "asof": rows[-1]["t"]}
        _BTC_CME_CACHE["data"] = data
        _BTC_CME_CACHE["ts"] = now
        return data
    except Exception:
        return hit


def fetch_btc_cme_gaps(
    krw_mult: Optional[float] = None,
    cur_krw: Optional[float] = None,
    lookback_days: int = 180,
    min_gap_pct: float = 0.3,
    min_remain_pct: float = 0.2,
    max_each_side: int = 2,
) -> Optional[Dict[str, Any]]:
    """비트코인 CME 선물(BTC=F)의 주말 갭(금요일 마감 → 다음 거래일 시가) 중 아직 안 메워진 갭.

    가격은 달러(CME)와 원화(업비트 원화/달러 비율 krw_mult) 환산을 함께 돌려준다.
    BTC=F 조회가 실패하면 None을 돌려주고 메인 분석은 그대로 진행된다.
    """
    try:
        data = _fetch_btc_cme_daily()
        if not data:
            return None
        rows = data["rows"]
        price = float(data["price"])
        mult = float(krw_mult) if (krw_mult and krw_mult > 0) else 1360.0
        cur_k = float(cur_krw) if (cur_krw and cur_krw > 0) else price * mult

        raw: List[Dict[str, Any]] = []
        for i in range(1, len(rows)):
            try:
                day_gap = (rows[i]["d"] - rows[i - 1]["d"]).days
            except Exception:
                continue
            if day_gap < 2:
                continue  # 평일 세션 사이(하루 간격) 갭은 CME 주말 갭이 아니다
            p, n = rows[i - 1], rows[i]
            signed = n["o"] - p["c"]
            if abs(signed) < 1e-9 or p["c"] <= 0:
                continue
            width = abs(signed)
            gap_pct = width / p["c"] * 100.0
            if gap_pct < min_gap_pct:
                continue
            after = rows[i + 1:]
            if signed > 0:   # 상승 갭 → 아래쪽 빈칸(지지)
                zone_lo, zone_hi = p["c"], n["o"]
                lowmin = min([x["l"] for x in after] + [price])
                if lowmin <= zone_lo:
                    continue
                rem_lo, rem_hi = zone_lo, min(zone_hi, lowmin)
            else:            # 하락 갭 → 위쪽 빈칸(저항)
                zone_lo, zone_hi = n["o"], p["c"]
                highmax = max([x["h"] for x in after] + [price])
                if highmax >= zone_hi:
                    continue
                rem_lo, rem_hi = max(zone_lo, highmax), zone_hi
            rem_w = rem_hi - rem_lo
            if rem_w <= 0:
                continue
            rem_pct = rem_w / price * 100.0 if price > 0 else 0.0
            if rem_pct < min_remain_pct or rem_w < 0.25 * width:
                continue
            lo_k, hi_k = rem_lo * mult, rem_hi * mult
            side = "above" if (lo_k + hi_k) / 2.0 >= cur_k else "below"
            dist_pct = (lo_k - cur_k) / cur_k * 100.0 if side == "above" else (hi_k - cur_k) / cur_k * 100.0
            raw.append({
                "side": side, "date": n["t"],
                "lo_usd": round(rem_lo, 1), "hi_usd": round(rem_hi, 1),
                "lo_krw": round(lo_k), "hi_krw": round(hi_k),
                "orig_lo_usd": round(zone_lo, 1), "orig_hi_usd": round(zone_hi, 1),
                "gap_pct": round(gap_pct, 2), "remain_pct": round(rem_pct, 2),
                "dist_pct": round(dist_pct, 2),
                "filled_pct": round(max(0.0, min(100.0, (1.0 - rem_w / width) * 100.0))),
            })

        above = sorted([g for g in raw if g["side"] == "above"], key=lambda g: g["lo_krw"])[:max_each_side]
        below = sorted([g for g in raw if g["side"] == "below"], key=lambda g: g["hi_krw"], reverse=True)[:max_each_side]
        return {
            "type": "cme", "above": above, "below": below,
            "checked": len(rows), "min_gap_pct": min_gap_pct,
            "cme_price_usd": round(price, 1), "cme_price_krw": round(price * mult),
            "fx_krw": round(mult, 2), "cur_price_krw": round(cur_k),
            "asof": data.get("asof"),
        }
    except Exception:
        return None


def sma(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(arr), np.nan, dtype=float)
    if len(arr) < period:
        return out
    csum = np.cumsum(np.insert(arr, 0, 0.0))
    out[period - 1 :] = (csum[period:] - csum[:-period]) / period
    return out


def ema(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(arr), np.nan, dtype=float)
    if len(arr) < period:
        return out
    k = 2.0 / (period + 1.0)
    out[period - 1] = np.mean(arr[:period])
    for i in range(period, len(arr)):
        out[i] = arr[i] * k + out[i - 1] * (1.0 - k)
    return out


def calc_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.full(len(closes), np.nan)
    if len(closes) < period + 2:
        return out
    deltas = np.diff(closes)
    gains, losses = np.where(deltas > 0, deltas, 0.0), np.where(deltas < 0, -deltas, 0.0)
    ag, al = np.mean(gains[:period]), np.mean(losses[:period])
    out[period] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(period, len(deltas)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
        out[i + 1] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def calc_cci(candles: List[Dict[str, Any]], period: int = 14) -> np.ndarray:
    tp = np.array([(c["h"] + c["l"] + c["c"]) / 3.0 for c in candles], dtype=float)
    out = np.full(len(tp), np.nan)
    if len(tp) < period:
        return out
    for i in range(period - 1, len(tp)):
        win = tp[i - period + 1 : i + 1]
        m = np.mean(win)
        md = np.mean(np.abs(win - m))
        out[i] = 0.0 if md == 0 else (tp[i] - m) / (0.015 * md)
    return out


def detect_easy_power_signals(candles: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(candles)
    if n < 35:
        return {"type": "neu", "text": "아직 데이터가 조금 부족해요"}
    closes = np.array([c["c"] for c in candles], dtype=float)
    highs = np.array([c["h"] for c in candles], dtype=float)
    lows = np.array([c["l"] for c in candles], dtype=float)
    rsi = calc_rsi(closes, 14)
    cci = calc_cci(candles, 14)
    cur_p = closes[-1]
    piv_l, piv_h = [], []
    for i in range(max(17, n - 80), n - 3):
        if np.isnan(rsi[i]) or np.isnan(cci[i]):
            continue
        if lows[i] == np.min(lows[i - 3 : i + 4]):
            piv_l.append(i)
        if highs[i] == np.max(highs[i - 3 : i + 4]):
            piv_h.append(i)

    if len(piv_l) >= 2:
        i1, i2 = piv_l[-2], piv_l[-1]
    rsi_div = None
    cci_div = None
    if len(piv_l) >= 2:
        i1, i2 = piv_l[-2], piv_l[-1]
        if 8 <= (i2 - i1) <= 65 and (n - 1 - i2) <= 12:
            mid_hi = np.max(highs[i1:i2 + 1])
            swing_pct = (mid_hi - lows[i1]) / max(1e-9, lows[i1]) * 100.0
            rsi_swing = np.nanmax(rsi[i1:i2 + 1]) - min(rsi[i1], rsi[i2])
            cci_swing = np.nanmax(cci[i1:i2 + 1]) - min(cci[i1], cci[i2])
            progressed = (cur_p - lows[i2]) / max(1e-9, mid_hi - lows[i2])
            if swing_pct >= 1.0 and cur_p < mid_hi and progressed < 0.72:
                if rsi_swing >= 5.0:
                    if lows[i2] > lows[i1] and rsi[i2] <= rsi[i1] - 2.5:
                        rsi_div = ("bull_hidden", "RSI", "가격은 버티는데 매수 힘이 모이고 있어요 (상승 기대)")
                    elif lows[i2] < lows[i1] and rsi[i2] >= rsi[i1] + 3.0 and rsi[i1] <= 45:
                        rsi_div = ("bull_reg", "RSI", "바닥에서 반등 힘이 강하게 붙기 시작했어요 (매수 신호)")
                if cci_swing >= 30.0:
                    if lows[i2] > lows[i1] and cci[i2] <= cci[i1] - 20.0:
                        cci_div = ("bull_hidden", "CCI", "가격은 버티는데 추세 힘이 아래서 모이고 있어요 (상승 기대)")
                    elif lows[i2] < lows[i1] and cci[i2] >= cci[i1] + 25.0 and cci[i1] <= -40:
                        cci_div = ("bull_reg", "CCI", "바닥에서 추세 반등 힘이 강하게 붙기 시작했어요 (매수 신호)")

    if len(piv_h) >= 2:
        i1, i2 = piv_h[-2], piv_h[-1]
        if 8 <= (i2 - i1) <= 65 and (n - 1 - i2) <= 12:
            mid_lo = np.min(lows[i1:i2 + 1])
            swing_pct = (highs[i1] - mid_lo) / max(1e-9, highs[i1]) * 100.0
            rsi_swing = max(rsi[i1], rsi[i2]) - np.nanmin(rsi[i1:i2 + 1])
            cci_swing = max(cci[i1], cci[i2]) - np.nanmin(cci[i1:i2 + 1])
            progressed = (highs[i2] - cur_p) / max(1e-9, highs[i2] - mid_lo)
            if swing_pct >= 1.0 and cur_p > mid_lo and progressed < 0.72:
                if rsi_swing >= 5.0:
                    if highs[i2] < highs[i1] and rsi[i2] >= rsi[i1] + 2.5:
                        rsi_div = rsi_div or ("bear_hidden", "RSI", "반등해도 힘이 약해서 다시 눌릴 수 있어요 (조심)")
                    elif highs[i2] > highs[i1] and rsi[i2] <= rsi[i1] - 3.0 and rsi[i1] >= 55:
                        rsi_div = rsi_div or ("bear_reg", "RSI", "가격만 오르고 매수 힘이 빠져서 고점 주의 구간이에요")
                if cci_swing >= 30.0:
                    if highs[i2] < highs[i1] and cci[i2] >= cci[i1] + 20.0:
                        cci_div = cci_div or ("bear_hidden", "CCI", "반등해도 추세 힘이 약해서 다시 눌릴 수 있어요 (조심)")
                    elif highs[i2] > highs[i1] and cci[i2] <= cci[i1] - 25.0 and cci[i1] >= 40:
                        cci_div = cci_div or ("bear_reg", "CCI", "가격만 오르고 추세 힘이 빠져서 고점 주의 구간이에요")

    if rsi_div and cci_div:
        if rsi_div[0].startswith("bull") and cci_div[0].startswith("bull"):
            return {"type": "bull", "text": "RSI·CCI 두 지표 모두 매수 힘이 강하게 모이고 있어요 (강한 상승 신호)", "rsi_div": rsi_div[0], "cci_div": cci_div[0]}
        if rsi_div[0].startswith("bear") and cci_div[0].startswith("bear"):
            return {"type": "bear", "text": "RSI·CCI 두 지표 모두 힘이 빠지고 있어서 고점 조심 구간이에요", "rsi_div": rsi_div[0], "cci_div": cci_div[0]}
    if rsi_div:
        return {"type": "bull" if rsi_div[0].startswith("bull") else "bear", "text": rsi_div[2], "rsi_div": rsi_div[0], "cci_div": cci_div[0] if cci_div else None}
    if cci_div:
        return {"type": "bull" if cci_div[0].startswith("bull") else "bear", "text": cci_div[2], "rsi_div": None, "cci_div": cci_div[0]}

    r_now = rsi[-1] if not np.isnan(rsi[-1]) else 50
    r_prev = rsi[-2] if not np.isnan(rsi[-2]) else r_now
    c_now = cci[-1] if not np.isnan(cci[-1]) else 0
    if r_now <= 32 or c_now <= -110:
        return {"type": "bull", "text": f"많이 빠져서 슬슬 바닥을 다지는 구간이에요 (과매도 · RSI {r_now:.0f})"}
    if r_now >= 70 or c_now >= 110:
        return {"type": "bear", "text": f"단기간에 많이 올라서 조금 쉴 수 있어요 (과열 주의 · RSI {r_now:.0f})"}
    if (r_now <= 42 or c_now <= -60) and r_now > r_prev:
        return {"type": "bull", "text": f"눌린 자리에서 슬슬 매수 힘이 붙기 시작했어요 (RSI {r_now:.0f})"}
    if r_now >= 62 or c_now >= 70:
        return {"type": "bear", "text": f"꽤 올라서 과열 구간에 가까워지고 있어요 (익절 참고 · RSI {r_now:.0f})"}
    if r_now < 45 and c_now < 0:
        return {"type": "bear", "text": f"아직 매수 힘이 약해서 눌림 가능성이 있어요 (RSI {r_now:.0f})"}
    if r_now >= 53 and c_now > 0:
        return {"type": "bull", "text": f"매수 힘이 살아 있어서 완만하게 오르는 흐름이에요 (RSI {r_now:.0f})"}
    return {"type": "neu", "text": f"매수·매도 힘겨루기 구간이에요 (RSI {r_now:.0f} · 매수존 기준 대응)"}


def _macd_metrics(closes: np.ndarray) -> Optional[Dict[str, Any]]:
    if len(closes) < 35:
        return None
    m = ema(closes, 12) - ema(closes, 26)
    valid = ~np.isnan(m)
    s = np.full(len(closes), np.nan)
    if np.sum(valid) >= 9:
        s[valid] = ema(m[valid], 9)
    h = m - s
    if np.isnan(s[-1]) or np.isnan(s[-2]):
        return None
    spread_pct = abs(m[-1] - s[-1]) / max(1e-9, closes[-1]) * 100.0
    valid_h = np.abs(h[~np.isnan(h)])[-100:]
    if len(valid_h) >= 15:
        peak95 = float(np.percentile(valid_h, 95))
        rel_ratio = abs(h[-1]) / max(1e-9, peak95)
    else:
        rel_ratio = 1.0 if spread_pct >= 0.25 else 0.4
    crosses = 0
    recent_m = m[-14:]
    recent_s = s[-14:]
    if not np.any(np.isnan(recent_s)):
        signs = np.sign(recent_m - recent_s)
        crosses = int(np.sum((signs[1:] * signs[:-1]) < 0))
    is_choppy = crosses >= 3 and (rel_ratio < 0.50 or spread_pct < 0.15)
    is_wide = (rel_ratio >= 0.70) and (spread_pct >= 0.20)
    is_thin = (rel_ratio < 0.35) or (spread_pct < 0.08)
    return {
        "m": float(m[-1]),
        "s": float(s[-1]),
        "h": float(h[-1]),
        "h_prev": float(h[-2]),
        "spread_pct": float(spread_pct),
        "rel_ratio": float(rel_ratio),
        "crosses": crosses,
        "is_choppy": is_choppy,
        "is_wide": is_wide,
        "is_thin": is_thin,
    }


def calc_easy_trend(closes: np.ndarray) -> Dict[str, Any]:
    mc = _macd_metrics(closes)
    if mc is None:
        return {"type": "neu", "text": "흐름 파악 중"}
    if mc["is_choppy"]:
        return {"type": "warn", "text": "MACD 와리가리 횡보 중 · 잦은 교차 속임수 주의"}
    if mc["m"] > mc["s"] and mc["h"] >= mc["h_prev"]:
        if mc["m"] >= 0 and mc["is_wide"]:
            return {"type": "bull", "text": "0선 위 폭 큰 상승 신호 (강한 상승 추세 구간 · 막대 커지는 중)"}
        if mc["m"] < 0 and mc["rel_ratio"] >= 0.35:
            return {"type": "bull", "text": "0선 아래 깊은 상승 신호 (바닥 반등 시작 · 막대 커지는 중)"}
        if mc["is_thin"]:
            return {"type": "neu", "text": "0선 근처 약한 상승 신호 (횡보 · 폭이 얇아 추세 약함)"}
        return {"type": "bull", "text": "상승 신호 흐름 (보통 폭 · 막대 커지는 중)"}
    if mc["m"] > mc["s"] and mc["h"] < mc["h_prev"]:
        return {"type": "warn", "text": "상승 신호 유지 · 상승 막대 줄어드는 중 (힘 빠짐 · 추격 주의)"}
    if mc["m"] <= mc["s"] and mc["h"] > mc["h_prev"]:
        if mc["h"] < 0:
            return {"type": "warn", "text": "하락 막대가 줄어들며 상승 신호 임박 (준비 구간)"}
        return {"type": "warn", "text": "상승 신호 임박 (준비 구간)"}
    if mc["m"] < mc["s"] and mc["h"] <= mc["h_prev"]:
        return {"type": "bear", "text": "하락 신호 · 하락 막대 커지는 중 (하락 힘 강해 진입 보류)"}
    if mc["is_thin"]:
        return {"type": "warn", "text": "횡보 중 상승 힘이 빠지고 있어요 (관망)"}
    return {"type": "warn", "text": "오르긴 했는데 힘이 조금씩 줄고 있어요"}


def calc_macd_bar(closes: np.ndarray) -> Dict[str, Any]:
    """MACD 히스토그램(막대) 방향: 막대가 커지는지(힘 붙음) 줄어드는지(힘 빠짐)."""
    mc = _macd_metrics(closes)
    if mc is None:
        return {"type": "neu", "text": "MACD 막대 계산 중", "dir": "flat", "h": None, "h_prev": None}
    h, hp = float(mc["h"]), float(mc["h_prev"])
    growing = h > hp
    if h >= 0 and growing:
        return {"type": "bull", "dir": "grow", "h": round(h, 6), "h_prev": round(hp, 6),
                "text": "상승 막대 커지는 중 (힘 붙음)"}
    if h >= 0 and not growing:
        return {"type": "warn", "dir": "shrink", "h": round(h, 6), "h_prev": round(hp, 6),
                "text": "상승 막대 줄어드는 중 (힘 빠짐)"}
    if h < 0 and growing:
        return {"type": "warn", "dir": "shrink", "h": round(h, 6), "h_prev": round(hp, 6),
                "text": "하락 막대 줄어드는 중 (바닥 준비)"}
    return {"type": "bear", "dir": "grow", "h": round(h, 6), "h_prev": round(hp, 6),
            "text": "하락 막대 커지는 중 (하락 힘 강함)"}


def calc_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> Optional[float]:
    """ATR(14) — Wilder 평활. 종목·시간봉별 평소 흔들림 폭."""
    n = len(closes)
    if n < period + 2:
        return None
    tr = np.maximum(highs[1:] - lows[1:], np.maximum(np.abs(highs[1:] - closes[:-1]), np.abs(lows[1:] - closes[:-1])))
    atr = float(np.mean(tr[:period]))
    for x in tr[period:]:
        atr = (atr * (period - 1) + float(x)) / period
    if not np.isfinite(atr) or atr <= 0:
        return None
    return atr


def calc_adx_dmi(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> Dict[str, Any]:
    """ADX(14) · +DI / -DI — 추세 강도(ADX >= 20~25 살아있음, < 20 횡보)와 방향."""
    n = len(closes)
    if n < period * 2 + 2:
        return {"type": "neu", "text": "추세 힘 계산 중", "adx": None, "plus_di": None, "minus_di": None, "code": "adx_neu"}
    plus_dm = np.zeros(n)
    minus_dm = np.zeros(n)
    tr = np.zeros(n)
    for i in range(1, n):
        up = float(highs[i] - highs[i - 1])
        dn = float(lows[i - 1] - lows[i])
        plus_dm[i] = up if (up > dn and up > 0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0) else 0.0
        tr[i] = max(float(highs[i] - lows[i]), abs(float(highs[i] - closes[i - 1])), abs(float(lows[i] - closes[i - 1])))
    tr_s = float(np.sum(tr[1:period + 1]))
    pdm_s = float(np.sum(plus_dm[1:period + 1]))
    mdm_s = float(np.sum(minus_dm[1:period + 1]))
    dxs: List[float] = []
    adx = None
    adx_prev = None
    pdi = mdi = 0.0
    for i in range(period + 1, n):
        tr_s = tr_s - tr_s / period + float(tr[i])
        pdm_s = pdm_s - pdm_s / period + float(plus_dm[i])
        mdm_s = mdm_s - mdm_s / period + float(minus_dm[i])
        pdi = 100.0 * pdm_s / tr_s if tr_s > 0 else 0.0
        mdi = 100.0 * mdm_s / tr_s if tr_s > 0 else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0.0
        dxs.append(dx)
        if len(dxs) == period:
            adx = float(np.mean(dxs))
        elif len(dxs) > period:
            adx_prev = adx
            adx = (float(adx) * (period - 1) + dx) / period
    if adx is None:
        return {"type": "neu", "text": "추세 힘 계산 중", "adx": None, "plus_di": None, "minus_di": None, "code": "adx_neu"}
    adx = float(adx)
    rising = adx_prev is not None and adx >= float(adx_prev)
    up_dir = pdi >= mdi
    if adx < 20.0:
        typ, code = "warn", "adx_choppy"
        text = f"추세 힘 약한 횡보장 (힘 {adx:.0f}) · 방향이 없어 추격 금지"
    elif adx < 25.0:
        typ, code = ("bull" if up_dir else "bear"), "adx_building"
        text = f"추세 힘이 붙는 중 (힘 {adx:.0f} · {'상승' if up_dir else '하락'} 우세)"
    else:
        if up_dir:
            typ, code = "bull", "adx_strong"
            text = (f"추세 힘 탄탄한 상승 (힘 {adx:.0f} · 상승 우세)" if rising
                    else f"상승 추세지만 힘이 꺾이는 중 (힘 {adx:.0f} · 상승 우세)")
        else:
            typ, code = "bear", "adx_strong"
            text = (f"추세 힘 탄탄한 하락 (힘 {adx:.0f} · 하락 우세)" if rising
                    else f"하락 추세지만 힘이 꺾이는 중 (힘 {adx:.0f} · 하락 우세)")
    return {"type": typ, "text": text, "adx": round(adx, 1), "plus_di": round(pdi, 1), "minus_di": round(mdi, 1),
            "rising": bool(rising), "code": code}


def _fmt_flow_px(v: float, cur_label: str = "KRW") -> str:
    if cur_label == "USD":
        return f"${v:,.2f}"
    return f"{fmt_krw_str(v)}"


def _fmt_easy_px(v: float, cur_label: str = "KRW") -> str:
    """어른 눈높이 가격: 원화는 10만 원 이상이면 '6,752만 원'처럼, 달러는 $ 표기."""
    if cur_label == "USD":
        return f"${v:,.2f}"
    if v >= 100000:
        man = v / 10000.0
        if v >= 1000000:
            s = f"{round(man):,}"
        else:
            s = f"{man:,.2f}".rstrip("0").rstrip(".")
        return f"{s}만 원"
    return fmt_krw_str(v)


def _flow_supply_easy(above: Optional[bool], trend: Optional[str], div: Optional[str]) -> Dict[str, str]:
    """💧 수급 — VWAP·OBV·괴리를 어른 눈높이 한 문장으로."""
    if above is None or trend is None:
        return {"type": "neu", "text": "수급 데이터가 조금 부족해요"}
    if div == "bear":
        return {"type": "bear", "text": "가격만 오르고 거래량이 안 받쳐줘서 조심해야 해요"}
    if div == "bull":
        return {"type": "bull", "text": "가격은 더 내려갔는데 큰 손들은 버티고 있어요 (바닥 기대)"}
    if above and trend == "up":
        return {"type": "bull", "text": "돈 들어온 평균선보다 위에 있고, 큰 손들도 사 모으는 중이에요"}
    if above and trend == "flat":
        return {"type": "neu", "text": "돈 들어온 평균선 위에서 버티고 있지만, 큰 손들은 아직 지켜보는 중이에요"}
    if above and trend == "down":
        return {"type": "warn", "text": "평균선 위에 있긴 해도 큰 손들이 빠지고 있어서 조심해야 해요"}
    if trend == "up":
        return {"type": "neu", "text": "아직 돈 들어온 평균선 아래지만, 큰 손들은 슬쩍 모으고 있어요"}
    if trend == "flat":
        return {"type": "warn", "text": "아직 돈 들어온 평균선 아래라 눈치 보는 흐름이에요"}
    return {"type": "bear", "text": "돈 들어온 평균선 아래고 큰 손들도 빠지고 있어요"}


def _flow_whale_easy(whale: Optional[Dict[str, Any]], whale_pos: Optional[str], cur_label: str = "KRW") -> Optional[Dict[str, str]]:
    """🐋 큰 손 자리 — 최근 세력봉 중간값(기준선)·저가(바닥선)를 쉬운 말로."""
    if not whale:
        return None
    mid_txt = _fmt_easy_px(float(whale["mid"]), cur_label)
    low_txt = _fmt_easy_px(float(whale["low"]), cur_label)
    ago = int(whale.get("ago", 0))
    be_txt = "예요" if cur_label == "USD" else "이에요"
    if ago <= 20:
        if whale_pos == "above_mid":
            return {"type": "bull", "text": f"최근 큰 손 들어온 기준선은 {mid_txt}, 바닥은 {low_txt}{be_txt} (눌림이 와도 이 선에서 버티는지 보세요)"}
        if whale_pos == "between":
            return {"type": "warn", "text": f"최근 큰 손 들어온 기준선은 {mid_txt}, 바닥은 {low_txt}{be_txt} (지금은 바닥선 위에서 버티는 중이에요)"}
        if whale_pos == "below_low":
            return {"type": "bear", "text": f"큰 손 봉 바닥선({low_txt}) 아래로 내려왔어요 (지지가 깨져서 조심해야 해요)"}
    return {"type": "neu", "text": f"큰 손 들어온 봉은 {ago}봉 전이에요 (기준선 {mid_txt}, 바닥 {low_txt})"}


def _flow_strength_easy(adx: Optional[Dict[str, Any]], bar: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """🧭 힘 — ADX(횡보/추세 힘) + MACD 막대(커짐/줄어듦)를 어른 눈높이 한 문장으로."""
    adx = adx or {}
    bar = bar or {}
    av = adx.get("adx")
    if av is None:
        return {"type": "neu", "text": "추세 힘을 계산 중이에요"}
    pdi, mdi = adx.get("plus_di"), adx.get("minus_di")
    up = pdi is not None and mdi is not None and float(pdi) > float(mdi)
    h, hp = bar.get("h"), bar.get("h_prev")
    grow = h is not None and hp is not None and float(h) > float(hp)
    hpos = h is not None and float(h) >= 0
    if float(av) < 20:
        return {"type": "warn", "text": "추세 힘이 약한 횡보장이라 급하게 따라가면 안 돼요"}
    if up:
        if h is None:
            return {"type": "bull" if float(av) >= 25 else "warn", "text": "상승 힘이 붙고 있어요"}
        if hpos and grow:
            return {"type": "bull", "text": "상승 힘이 점점 붙고 있어요"}
        if hpos and not grow:
            return {"type": "warn", "text": "상승 추세지만 막대가 줄어들어 힘이 빠지고 있어요"}
        if (not hpos) and grow:
            return {"type": "warn", "text": "하락 막대가 줄어들며 반등 준비 중이에요"}
        return {"type": "bear", "text": "상승 방향이지만 하락 막대가 커지고 있어 조심해야 해요"}
    if h is None:
        return {"type": "bear" if float(av) >= 25 else "warn", "text": "하락 쪽 추세 힘이 이어지고 있어요"}
    if (not hpos) and (not grow):
        if adx.get("rising"):
            return {"type": "bear", "text": "하락 힘이 강해지고 있어요"}
        return {"type": "bear", "text": "하락 힘이 아직 세지만 조금씩 꺾이고 있어요"}
    if (not hpos) and grow:
        return {"type": "warn", "text": "하락 힘은 아직 있지만 조금씩 약해지고 있어요"}
    if hpos and grow:
        return {"type": "warn", "text": "하락 추세지만 반등 막대가 커지고 있어요"}
    return {"type": "warn", "text": "하락 추세에 반등 힘도 아직 약해서 조심해야 해요"}


def _calc_mfi(candles: List[Dict[str, Any]], period: int = 14) -> np.ndarray:
    """MFI(자금흐름지수, 0~100) — 거래량 가중 매수/매도 힘. 차트 맥박(chMFI)과 같은 식."""
    n = len(candles)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out
    tp = np.array([(float(c["h"]) + float(c["l"]) + float(c["c"])) / 3.0 for c in candles], dtype=float)
    vol = np.array([float(c.get("v") or 0.0) for c in candles], dtype=float)
    for i in range(period, n):
        pos = 0.0
        neg = 0.0
        for j in range(i - period + 1, i + 1):
            mf = tp[j] * vol[j]
            if tp[j] >= tp[j - 1]:
                pos += mf
            else:
                neg += mf
        out[i] = 100.0 if neg == 0 else 100.0 - 100.0 / (1.0 + pos / neg)
    return out


def _calc_flow_momentum(cs: List[Dict[str, Any]], closes: np.ndarray, highs: np.ndarray, lows: np.ndarray) -> Optional[Dict[str, Any]]:
    """💓 맥박 모멘텀 (-100~+100) — 차트 맥박(comboMom)과 같은 식: RSI(14)·CCI(20)·MFI(14)·MACD막대/ATR 평균."""
    if not cs or len(cs) < 30:
        return None
    parts: List[float] = []
    try:
        rsi = calc_rsi(closes, 14)
        if len(rsi) and not np.isnan(rsi[-1]):
            parts.append((float(rsi[-1]) - 50.0) * 2.0)
        cci = calc_cci(cs, 20)
        if len(cci) and not np.isnan(cci[-1]):
            parts.append(max(-100.0, min(100.0, float(cci[-1]) * 0.5)))
        mfi = _calc_mfi(cs, 14)
        if len(mfi) and not np.isnan(mfi[-1]):
            parts.append((float(mfi[-1]) - 50.0) * 2.0)
        mc = _macd_metrics(closes)
        atr = calc_atr(highs, lows, closes, 14)
        if mc is not None and atr and atr > 0:
            parts.append(max(-100.0, min(100.0, float(mc["h"]) / atr * 120.0)))
    except Exception:
        return None
    if not parts:
        return None
    score = max(-100.0, min(100.0, sum(parts) / float(len(parts))))
    if score >= 12:
        return {"score": round(score, 1), "type": "bull", "text": "사는 힘이 더 셈"}
    if score <= -12:
        return {"score": round(score, 1), "type": "bear", "text": "파는 힘이 더 셈"}
    return {"score": round(score, 1), "type": "neu", "text": "힘겨루기 중"}


def _calc_value_area(cs: List[Dict[str, Any]], mult: float = 1.0, lookback: int = 120, bins: int = 24, pct: float = 0.70) -> Optional[Dict[str, Any]]:
    """🟨 핵심존 (VAL~VAH · POC) — 최근 120봉 거래량 70%가 몰린 가격대 (차트 노란 박스와 같은 계산)."""
    arr = cs[-lookback:] if len(cs) > lookback else cs
    if not arr or len(arr) < 10:
        return None
    fhi = max(float(c["h"]) for c in arr)
    flo = min(float(c["l"]) for c in arr)
    span = fhi - flo
    if not (span > 0):
        return None
    vv = [0.0] * bins
    for c in arr:
        idx = int((float(c["c"]) - flo) / span * bins)
        idx = max(0, min(bins - 1, idx))
        vv[idx] += float(c.get("v") or 0.0)
    tot = sum(vv)
    if not (tot > 0):
        return None
    poc_i = max(range(bins), key=lambda i: vv[i])
    lo_i, hi_i, acc = poc_i, poc_i, vv[poc_i]
    while acc < tot * pct and (lo_i > 0 or hi_i < bins - 1):
        upv = vv[hi_i + 1] if hi_i < bins - 1 else -1.0
        dnv = vv[lo_i - 1] if lo_i > 0 else -1.0
        if upv >= dnv and hi_i < bins - 1:
            hi_i += 1
            acc += vv[hi_i]
        elif lo_i > 0:
            lo_i -= 1
            acc += vv[lo_i]
        else:
            break
    poc = flo + (poc_i + 0.5) / bins * span
    vah = flo + (hi_i + 1.0) / bins * span
    val = flo + lo_i / bins * span
    rnd = (lambda x: round(x, 4)) if mult > 10 else (lambda x: round(x, 2))
    return {"poc": rnd(poc * mult), "vah": rnd(vah * mult), "val": rnd(val * mult)}


def calc_flow_indicators(cs: List[Dict[str, Any]], mult: float = 1.0, cur_label: str = "KRW",
                         vwap_period: int = 20, spike_mult: float = 2.5, lookback: int = 60) -> Dict[str, Any]:
    """수급·거래량(2026-12-26): VWAP · OBV · 세력봉(거래량 터진 양봉) 중간값·바닥선.
    가격은 표시 통화(mult 곱) 기준. type: bull / bear / warn / neu, text 는 어른 눈높이 쉬운 말."""
    empty_adx = {"type": "neu", "text": "추세 힘 계산 중", "adx": None, "plus_di": None, "minus_di": None, "code": "adx_neu"}
    empty_bar = {"type": "neu", "text": "MACD 막대 계산 중", "dir": "flat", "h": None, "h_prev": None}
    if not cs or len(cs) < 22:
        return {
            "type": "neu", "code": "flow_neu", "text": "수급 데이터가 조금 부족해요",
            "vwap": {"value": None, "dist_pct": None, "above": None, "text": "돈 들어온 평균선 확인 중"},
            "obv": {"trend": "flat", "divergence": None, "text": "거래량 누적선 확인 중"},
            "whale": None, "whale_text": "", "whale_pos": None,
            "adx": empty_adx, "macd_bar": empty_bar,
            "atr": {"value": None, "pct": None, "text": "평소 흔들림 계산 중", "type": "neu"},
            "easy": {"supply": {"type": "neu", "text": "수급 데이터가 조금 부족해요"}, "whale": None,
                     "strength": {"type": "neu", "text": "추세 힘을 계산 중이에요"}},
            "momentum": None, "vp_area": None,
        }
    highs = np.array([float(c["h"]) for c in cs], dtype=float)
    lows = np.array([float(c["l"]) for c in cs], dtype=float)
    closes = np.array([float(c["c"]) for c in cs], dtype=float)
    opens = np.array([float(c["o"]) for c in cs], dtype=float)
    vols = np.array([float(c.get("v") or 0.0) for c in cs], dtype=float)
    n = len(closes)
    cur = closes[-1]

    # 1) VWAP (최근 vwap_period봉 거래량 가중 평균가)
    wp = min(vwap_period, n)
    tp = (highs + lows + closes) / 3.0
    vsum = float(np.sum(vols[-wp:]))
    vwap_raw = float(np.sum(tp[-wp:] * vols[-wp:]) / vsum) if vsum > 0 else float(np.mean(tp[-wp:]))
    vwap_disp = vwap_raw * mult
    dist_pct = (cur - vwap_raw) / max(1e-9, vwap_raw) * 100.0
    above = dist_pct >= 0
    vwap_txt = (f"돈 들어온 평균선 위 (+{dist_pct:.1f}%)" if above else f"돈 들어온 평균선 아래 ({dist_pct:.1f}%)")
    vwap = {"value": round(vwap_disp, 4 if vwap_disp < 100 else 2), "dist_pct": round(dist_pct, 2), "above": bool(above), "text": vwap_txt}

    # 2) OBV (거래량 누적선) 추세 · 가격-OBV 괴리
    obv = np.zeros(n)
    for i in range(1, n):
        if closes[i] > closes[i - 1]:
            obv[i] = obv[i - 1] + vols[i]
        elif closes[i] < closes[i - 1]:
            obv[i] = obv[i - 1] - vols[i]
        else:
            obv[i] = obv[i - 1]
    look = min(20, n - 1)
    avg_v = float(np.mean(vols[-look:])) if look > 0 else 0.0
    obv_slope = (obv[-1] - obv[-1 - look]) / max(1e-9, avg_v * look) if avg_v > 0 else 0.0
    if obv_slope >= 0.08:
        obv_trend = "up"
    elif obv_slope <= -0.08:
        obv_trend = "down"
    else:
        obv_trend = "flat"
    div = None
    w = min(15, n // 2)
    if w >= 5:
        now_hi, prev_hi = float(np.max(closes[-w:])), float(np.max(closes[-2 * w:-w]))
        now_lo, prev_lo = float(np.min(closes[-w:])), float(np.min(closes[-2 * w:-w]))
        obv_hi_now, obv_hi_prev = float(np.max(obv[-w:])), float(np.max(obv[-2 * w:-w]))
        obv_lo_now, obv_lo_prev = float(np.min(obv[-w:])), float(np.min(obv[-2 * w:-w]))
        if now_hi > prev_hi * 1.005 and obv_hi_now < obv_hi_prev:
            div = "bear"
        elif now_lo < prev_lo * 0.995 and obv_lo_now > obv_lo_prev:
            div = "bull"
    if div == "bear":
        obv_typ, obv_txt = "bear", "가격만 오르고 거래량 누적선은 약함 (수급 괴리 주의)"
    elif div == "bull":
        obv_typ, obv_txt = "bull", "가격은 더 빠졌는데 매수세는 버팀 (바닥 수급 기대)"
    elif obv_trend == "up":
        obv_typ, obv_txt = "bull", "큰 손 매집 우세 (거래량 누적선 우상향)"
    elif obv_trend == "down":
        obv_typ, obv_txt = "bear", "큰 손 이탈 (거래량 누적선 우하향 · 헛반등 주의)"
    else:
        obv_typ, obv_txt = "neu", "거래량 눈치 보는 중 (누적선 보합)"
    obv_info = {"trend": obv_trend, "divergence": div, "type": obv_typ, "text": obv_txt, "slope": round(obv_slope, 3)}

    # 3) 세력봉 기준선: 최근 구간에서 거래량이 뚜렷하게 터진 양봉의 중간값(중심선)·저가(바닥선)
    whale = None
    start = max(1, n - lookback)
    for i in range(n - 1, start - 1, -1):
        if i < 21:
            break
        base_v = float(np.mean(vols[i - 20:i]))
        if base_v <= 0 or vols[i] < spike_mult * base_v:
            continue
        rng = max(1e-9, highs[i] - lows[i])
        body = closes[i] - opens[i]
        if body <= 0 or body < rng * 0.30:
            continue
        whale = {
            "mid": round(((highs[i] + lows[i]) / 2.0) * mult, 4 if mult > 10 else 2),
            "low": round(lows[i] * mult, 4 if mult > 10 else 2),
            "high": round(highs[i] * mult, 4 if mult > 10 else 2),
            "ago": int(n - 1 - i),
            "t": cs[i].get("t", ""),
            "vol_ratio": round(float(vols[i] / base_v), 1),
        }
        break
    if whale:
        ago_txt = "지금 봉" if whale["ago"] == 0 else f"{whale['ago']}봉 전"
        whale_txt = (f"큰 손 들어온 봉({ago_txt} · 거래량 {whale['vol_ratio']}배) 중간값 {_fmt_flow_px(whale['mid'], cur_label)}"
                     f" · 바닥 {_fmt_flow_px(whale['low'], cur_label)}")
    else:
        whale_txt = "최근 거래량 터진 큰 손 봉 없음"
    whale_pos = None
    if whale:
        cur_disp = cur * mult
        if cur_disp >= whale["mid"]:
            whale_pos = "above_mid"
        elif cur_disp >= whale["low"]:
            whale_pos = "between"
        else:
            whale_pos = "below_low"

    # 4) ADX/DMI · MACD 막대 · ATR
    adx_info = calc_adx_dmi(highs, lows, closes, 14)
    macd_bar = calc_macd_bar(closes)
    atr_val = calc_atr(highs, lows, closes, 14)
    if atr_val is not None and cur > 0:
        atr_pct = atr_val / cur * 100.0
        atr_info = {"value": round(atr_val * mult, 4 if mult > 10 else 2), "pct": round(atr_pct, 2),
                    "type": "neu", "text": f"평소 흔들림 {atr_pct:.2f}%"}
    else:
        atr_info = {"value": None, "pct": None, "type": "neu", "text": "평소 흔들림 계산 중"}

    # 종합 톤·한 줄 요약
    score = 0
    if above:
        score += 1
    if obv_typ == "bull":
        score += 1
    elif obv_typ == "bear":
        score -= 2 if div == "bear" else 1
    if whale and whale["ago"] <= 20 and cur * mult >= whale["low"]:
        score += 0.5
    if score >= 1.5:
        f_type, f_code = "bull", "flow_bull"
    elif score >= 0.5:
        f_type, f_code = "bull", "flow_mild_bull"
    elif score <= -1.5:
        f_type, f_code = "bear", "flow_bear"
    elif score < 0:
        f_type, f_code = "warn", "flow_mild_bear"
    else:
        f_type, f_code = "neu", "flow_neu"
    parts = [vwap_txt, obv_txt]
    if whale:
        parts.append(f"큰 손 봉 중간값 {_fmt_flow_px(whale['mid'], cur_label)} · 바닥 {_fmt_flow_px(whale['low'], cur_label)}")
    # 어른 눈높이 한 문장씩 (2026-12-26): 💧 수급 · 🐋 큰 손 자리 · 🧭 힘
    easy = {
        "supply": _flow_supply_easy(above, obv_trend, div),
        "whale": _flow_whale_easy(whale, whale_pos, cur_label),
        "strength": _flow_strength_easy(adx_info, macd_bar),
    }
    # 5) 💓 맥박 모멘텀 + 🟨 핵심존(VAL~VAH) 위/아래 (종목 화면 수급 요약용 · 2026-12-28)
    momentum = _calc_flow_momentum(cs, closes, highs, lows)
    vp_area = _calc_value_area(cs, mult)
    if vp_area:
        cur_va = cur * mult
        if cur_va > vp_area["vah"]:
            vp_area["pos"] = "above"
            vp_area["text"] = "핵심존 위"
        elif cur_va < vp_area["val"]:
            vp_area["pos"] = "below"
            vp_area["text"] = "핵심존 아래"
        else:
            vp_area["pos"] = "inside"
            vp_area["text"] = "핵심존 안"
    return {
        "type": f_type, "code": f_code, "text": " · ".join(parts),
        "vwap": vwap, "obv": obv_info, "whale": whale, "whale_text": whale_txt, "whale_pos": whale_pos,
        "adx": adx_info, "macd_bar": macd_bar, "atr": atr_info, "easy": easy,
        "momentum": momentum, "vp_area": vp_area,
    }


def calc_flow_slots(flow: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """수급·힘·변동성(2026-12-26) → 0~1 점수 슬롯. 기존 지표 눈금(bull 1.0 · warn 0.48 · neu 0.45 · bear 0.0)과 동일."""
    flow = flow or {}
    slots: Dict[str, float] = {}
    flags: Dict[str, Any] = {"chop": False, "chase_block": False, "whale_broken": False, "obv_div_bear": False}
    vwap = flow.get("vwap") or {}
    obv = flow.get("obv") or {}
    above = vwap.get("above")
    trend = obv.get("trend")
    div = obv.get("divergence")
    if above is not None and trend in ("up", "down", "flat"):
        if div == "bear":
            s = 0.0
            flags["obv_div_bear"] = True
        elif above and trend == "up":
            s = 1.0
        elif above and trend == "flat":
            s = 0.65
        elif above and trend == "down":
            s = 0.35
        elif trend == "up":
            s = 0.55
        elif trend == "flat":
            s = 0.40
        else:
            s = 0.0
        if div == "bull":
            s = max(s, 0.60)
        slots["supply"] = round(s, 3)
    whale = flow.get("whale")
    if isinstance(whale, dict):
        ago = int(whale.get("ago", 99))
        wp = flow.get("whale_pos")
        if ago <= 20:
            if wp == "above_mid":
                slots["whale"] = 1.0
            elif wp == "between":
                slots["whale"] = 0.45
            elif wp == "below_low":
                slots["whale"] = 0.0
                flags["whale_broken"] = True
            else:
                slots["whale"] = 0.45
    adx = flow.get("adx") or {}
    bar = flow.get("macd_bar") or {}
    av = adx.get("adx")
    pdi, mdi = adx.get("plus_di"), adx.get("minus_di")
    up_dir = pdi is not None and mdi is not None and float(pdi) > float(mdi)
    h, hp = bar.get("h"), bar.get("h_prev")
    grow = h is not None and hp is not None and float(h) > float(hp)
    hpos = h is not None and float(h) >= 0
    if av is None:
        slots["adx"] = 0.45
    elif float(av) < 20:
        slots["adx"] = 0.5
        flags["chop"] = True
        flags["chase_block"] = True
    elif float(av) < 25:
        if up_dir and grow and hpos:
            slots["adx"] = 0.75
        elif up_dir:
            slots["adx"] = 0.55
        elif (not up_dir) and (not grow) and (not hpos):
            slots["adx"] = 0.15
        elif not up_dir:
            slots["adx"] = 0.35
        else:
            slots["adx"] = 0.45
    else:
        if up_dir:
            slots["adx"] = 1.0 if (grow and hpos) else 0.6
        elif adx.get("rising"):
            slots["adx"] = 0.1 if ((not grow) and (not hpos)) else 0.35
        else:
            slots["adx"] = 0.35
    if h is None:
        slots["macd_bar"] = 0.45
    elif hpos and grow:
        slots["macd_bar"] = 1.0
    elif hpos and not grow:
        slots["macd_bar"] = 0.35
    elif (not hpos) and grow:
        slots["macd_bar"] = 0.6
    else:
        slots["macd_bar"] = 0.0
    return {"slots": slots, "flags": flags}


def calc_tf_score(tf: Dict[str, Any]) -> Dict[str, Any]:
    """시간봉 하나의 지표 점수(0~100): 기존 rsi·stoch·macd·ma + 수급(VWAP·OBV)·세력봉·ADX·MACD 막대."""
    slots: Dict[str, float] = {}
    for k in ("rsi", "stoch", "macd", "ma"):
        node = tf.get(k)
        if isinstance(node, dict) and node.get("type") is not None:
            tp = node.get("type")
            slots[k] = 1.0 if tp == "bull" else (0.48 if tp == "warn" else (0.45 if tp == "neu" else 0.0))
    fs = calc_flow_slots(tf.get("flow") if isinstance(tf.get("flow"), dict) else None)
    slots.update(fs["slots"])
    total = len(slots)
    pts = float(sum(slots.values()))
    pct = int(round(max(0.0, min(100.0, (pts / total * 100.0) if total else 45.0))))
    typ = "bull" if pct >= 60 else ("bear" if pct < 42 else "warn")
    fl = fs["flags"]
    if (fl.get("chop") or fl.get("whale_broken") or fl.get("obv_div_bear")) and typ == "bull":
        typ = "warn"
    return {"pct": pct, "type": typ, "pts": round(pts, 2), "total": total, "slots": slots,
            "chop": bool(fl.get("chop")), "chase_block": bool(fl.get("chase_block")), "flags": fl}


def build_atr_check(stop_price: float, cur_price: float, cs: List[Dict[str, Any]], period: int = 14) -> Optional[Dict[str, Any]]:
    """현재 손절 폭(%)이 평소 흔들림(ATR%)보다 좁아 꼬리 휩쏘에 털릴 위험이 있는지."""
    if not cs or len(cs) < period + 4 or not stop_price or not cur_price or cur_price <= 0:
        return None
    highs = np.array([float(c["h"]) for c in cs], dtype=float)
    lows = np.array([float(c["l"]) for c in cs], dtype=float)
    closes = np.array([float(c["c"]) for c in cs], dtype=float)
    atr_val = calc_atr(highs, lows, closes, period)
    if atr_val is None or closes[-1] <= 0:
        return None
    atr_pct = atr_val / float(closes[-1]) * 100.0
    stop_pct = (cur_price - stop_price) / cur_price * 100.0
    if atr_pct <= 0 or stop_pct <= 0:
        return None
    ratio = stop_pct / atr_pct
    if ratio >= 1.2:
        typ = "bull"
        text = f"평소 흔들림({atr_pct:.2f}%)보다 손절 폭({stop_pct:.2f}%)이 넉넉해서 꼬리에 털릴 걱정이 적어요"
    elif ratio >= 0.8:
        typ = "warn"
        text = f"평소 흔들림({atr_pct:.2f}%)과 손절 폭({stop_pct:.2f}%)이 비슷해서 손절선 바로 아래에서 흔들리면 털릴 수 있어요"
    else:
        typ = "bear"
        text = f"평소 흔들림({atr_pct:.2f}%)보다 손절 폭({stop_pct:.2f}%)이 좁아서 흔들릴 때 털릴 수 있어요 (무리한 진입 조심)"
    return {"atr_pct": round(atr_pct, 2), "stop_pct": round(stop_pct, 2), "ratio": round(ratio, 2), "type": typ,
            "text": text, "narrow": bool(ratio < 0.8)}



def calc_easy_timing(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray) -> Dict[str, Any]:
    if len(closes) < 35:
        return {"type": "neu", "text": "타이밍 계산 중"}
    k5, d5 = _stoch_kd(highs, lows, closes, 5, 3, 3)
    k10, d10 = _stoch_kd(highs, lows, closes, 10, 6, 6)
    k20, d20 = _stoch_kd(highs, lows, closes, 20, 12, 12)
    if any(np.isnan(x[-1]) for x in (k5, d5, k10, d10, k20, d20)):
        return {"type": "neu", "text": "타이밍 계산 중"}
    up5 = k5[-1] > d5[-1]
    up10 = k10[-1] > d10[-1]
    up20 = k20[-1] > d20[-1]
    gap5 = k5[-1] - d5[-1]
    gap10 = k10[-1] - d10[-1]
    gap20 = k20[-1] - d20[-1]

    if k5[-1] >= 80 and k10[-1] >= 75 and (not up5 or k5[-1] < k5[-2]):
        return {"type": "bear", "text": "고점(80↑) 과열 · 533 꺾임 (추격 매수 금지)"}
    if up5 and up10 and up20 and k20[-1] < 80:
        if (gap5 + gap10 + gap20) / 3.0 >= 4.0:
            return {"type": "bull", "text": "3중 동시 상승 신호 + 이격 큰 상승 (최상급 풀시동)"}
        return {"type": "bull", "text": "3중(단기·중기·장기) 동시 상승 신호"}
    if up5 and up10 and not up20:
        return {"type": "bull", "text": "단기·중기 2중 상승 신호 · 큰 파동만 돌면 풀시동"}
    if up20 and up5 and not up10 and k5[-1] < 60:
        return {"type": "bull", "text": "큰 파동 버팀 + 단기 다시 상승 신호 (눌림목 재출발 정석)"}
    if up5 and not up10 and not up20 and k5[-1] < 55:
        return {"type": "warn", "text": "단기 먼저 출발 (초기 시동 · 뒤 두 개 대기 중)"}
    if k5[-1] <= 22 and k10[-1] <= 25 and k20[-1] <= 30:
        return {"type": "warn", "text": "바닥(20↓) 3중 웅크림 (한 번만 꺾이면 크게 튈 대기)"}
    return {"type": "neu", "text": "중립 구간이라 정해진 분할 가격에 맞춰 움직이세요"}


def resample_candles(cs: List[Dict[str, Any]], n: int) -> List[Dict[str, Any]]:
    out = []
    for i in range(0, len(cs), n):
        grp = cs[i : i + n]
        if not grp:
            continue
        out.append({
            "t": grp[-1]["t"], "o": grp[0]["o"],
            "h": max(x["h"] for x in grp), "l": min(x["l"] for x in grp),
            "c": grp[-1]["c"], "v": sum(x["v"] for x in grp),
        })
    return out


def calc_easy_volume(cs: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not cs or len(cs) < 22:
        return {"type": "neu", "text": "거래량 확인 중", "code": "vol_neu"}
    vols = np.array([float(c.get("v", 0.0)) for c in cs], dtype=float)
    avg_v = float(np.mean(vols[-21:-1]))
    if avg_v <= 0:
        return {"type": "neu", "text": "거래량 확인 중", "code": "vol_neu"}
    cur = cs[-1]
    cur_v = float(cur.get("v", 0.0))
    v_ratio = cur_v / avg_v
    o, c_p = float(cur["o"]), float(cur["c"])
    ret = (c_p - o) / max(1e-9, o)
    is_up = c_p > o
    is_down = c_p < o
    if is_up and v_ratio >= 1.5:
        return {"type": "bull", "text": "돈이 들어오며 오르는 중 (진짜 반등)", "code": "vol_bull"}
    if is_up and ret >= 0.004 and v_ratio < 0.75:
        return {"type": "bear", "text": "거래량 없는 반등 (속임수 주의)", "code": "vol_fake"}
    if is_down and v_ratio >= 1.5:
        return {"type": "bear", "text": "파는 힘 강함 (하락 거래량 급증)", "code": "vol_sell"}
    if not is_down and v_ratio >= 1.25:
        return {"type": "bull", "text": "거래량 붙는 중 · 매수 관심 유입", "code": "vol_up"}
    return {"type": "neu", "text": "거래량 보통 · 눈치 보는 중", "code": "vol_neu"}


def calc_easy_bollinger(cs: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not cs or len(cs) < 25:
        return {"type": "neu", "text": "밴드 확인 중", "code": "bb_neu"}
    closes = np.array([float(c["c"]) for c in cs], dtype=float)
    n = len(closes)
    mids = np.full(n, np.nan)
    stds = np.full(n, np.nan)
    for i in range(19, n):
        win = closes[i - 19:i + 1]
        mids[i] = float(np.mean(win))
        stds[i] = float(np.std(win))
    uppers = mids + 2.0 * stds
    lowers = mids - 2.0 * stds
    widths = (uppers - lowers) / np.maximum(1e-9, mids)
    valid_w = widths[max(19, n - 40):]
    valid_w = valid_w[~np.isnan(valid_w)]
    if len(valid_w) < 5 or np.isnan(uppers[-1]):
        return {"type": "neu", "text": "밴드 확인 중", "code": "bb_neu"}
    pct28 = float(np.percentile(valid_w, 28))
    cur_c = float(cs[-1]["c"])
    cur_o = float(cs[-1]["o"])
    cur_l = float(cs[-1]["l"])
    prev_c = float(cs[-2]["c"])
    if (widths[-2] <= pct28 or widths[-1] <= pct28) and cur_c > uppers[-1]:
        return {"type": "bull", "text": "힘 모으다 위로 출발 중", "code": "bb_break"}
    if cur_c > uppers[-1] * 1.003:
        return {"type": "bear", "text": "단기 과열 (잠깐 쉬어갈 수 있음)", "code": "bb_hot"}
    if (prev_c <= lowers[-2] or cur_l <= lowers[-1]) and cur_c > lowers[-1] and cur_c >= cur_o:
        return {"type": "bull", "text": "많이 빠졌다 제자리 복귀 중", "code": "bb_rebound"}
    if cur_c < lowers[-1]:
        return {"type": "warn", "text": "단기 과매도 이탈 · 반등 대기", "code": "bb_low"}
    if widths[-1] <= pct28:
        return {"type": "warn", "text": "조용히 힘 모으는 중 (곧 큰 움직임)", "code": "bb_squeeze"}
    return {"type": "neu", "text": "밴드 안 보통 흐름", "code": "bb_neu"}


def calc_easy_ma(closes: np.ndarray, use_ema: bool = False) -> Dict[str, Any]:
    """현재가와 5·20·60·120·200선 배열을 어른들이 보기 쉬운 말로 판정한다.
    분봉(1·5·15·60분)은 반응이 빠른 EMA, 스윙·장기(4시간·일·주·월봉)는 큰손 SMA 기준."""
    kind = "ema" if use_ema else "sma"
    if len(closes) < 20:
        return {"type": "neu", "text": "이평선 데이터가 조금 부족해요", "code": "ma_neu", "ma_kind": kind, "periods": []}
    periods = [5, 20, 60, 120, 200]
    vals: Dict[int, float] = {}
    for p in periods:
        if len(closes) < p:
            continue
        arr = ema(closes, p) if use_ema else sma(closes, p)
        v = float(arr[-1])
        if not np.isnan(v):
            vals[p] = v
    avail = [p for p in periods if p in vals]
    if 20 not in vals:
        return {"type": "neu", "text": "이평선 데이터가 조금 부족해요", "code": "ma_neu", "ma_kind": kind, "periods": []}
    price = float(closes[-1])

    def ge(a: float, b: float) -> bool:
        return a >= b * 0.9995

    def le(a: float, b: float) -> bool:
        return a <= b * 1.0005

    seq_txt = "·".join(str(p) for p in avail)
    ordered_bull = all(ge(vals[avail[i]], vals[avail[i + 1]]) for i in range(len(avail) - 1))
    ordered_bear = all(le(vals[avail[i]], vals[avail[i + 1]]) for i in range(len(avail) - 1))
    m5, m20, m60 = vals.get(5), vals[20], vals.get(60)
    above_20 = ge(price, m20)
    below_20 = le(price, m20)
    below_60 = m60 is not None and le(price, m60)
    above_60 = m60 is not None and ge(price, m60)

    if ge(price, m5) and ordered_bull:
        code, typ = "ma_bull", "bull"
        text = f"{seq_txt}선이 위아래 순서대로 잘 놓여 상승 힘 좋아요"
    elif le(price, m5) and ordered_bear:
        code, typ = "ma_bear", "bear"
        text = f"{seq_txt}선이 거꾸로 놓여 하락 힘이 세요 · 반등은 확인한 뒤에 타세요"
    elif ge(m5, m20) and above_20:
        if below_60:
            code, typ = "ma_reclaim", "warn"
            text = "20·60선 아래에서 5·20선이 위로 돌아서며 반등 시작 · 60선 돌파 확인 필요해요"
        elif not ge(price, m5):
            code, typ = "ma_reclaim", "warn"
            text = "5·20선 정렬은 좋지만 5선 아래로 살짝 눌림 · 20선 지켜지는지 확인하세요"
        else:
            code, typ = "ma_short_bull", "bull"
            text = "5·20선이 위로 정렬돼 단기 반등 힘이 좋아요 · 큰 이평선 위에서 버티는지 확인"
    elif below_20 and above_60:
        code, typ = "ma_mixed", "neu"
        text = "20선은 아래지만 60선 위에서 버티고 있어요 · 방향 확인이 필요해요"
    elif below_20 and (m60 is None or below_60):
        code, typ = "ma_press", "warn"
        text = "20·60선 아래에 눌려 있어 반등 확인 필요해요" if m60 is not None else "20선 아래에 눌려 있어 반등 확인 필요해요"
    elif above_20 and below_60:
        code, typ = "ma_mixed", "neu"
        text = "20선은 돌았지만 60선 아래 · 60선 안착 확인 필요해요"
    else:
        code, typ = "ma_mixed", "neu"
        text = "이평선이 서로 엉켜 있어 방향을 기다리는 구간이에요"
    return {
        "type": typ, "text": text, "code": code, "ma_kind": kind,
        "periods": avail,
        "values": {str(p): round(vals[p], 4) for p in avail},
        "price": round(price, 4),
    }


def build_tf_signals(cs: List[Dict[str, Any]], label: str, use_ema: bool = False, mult: float = 1.0, cur_label: str = "KRW") -> Dict[str, Any]:
    ma_kind = "ema" if use_ema else "sma"
    if not cs or len(cs) < 20:
        empty = {"type": "neu", "text": "데이터가 조금 부족해요"}
        ma_empty = {"type": "neu", "text": "이평선 데이터가 조금 부족해요", "code": "ma_neu", "ma_kind": ma_kind, "periods": []}
        return {"label": label, "ma_kind": ma_kind, "rsi": empty, "stoch": empty, "macd": empty, "ma": ma_empty, "vol": empty, "bb": empty,
                "flow": empty, "adx": empty, "macd_bar": empty, "atr": empty,
                "score": {"pct": 45, "type": "neu", "pts": 0.0, "total": 0, "slots": {}, "chop": False, "chase_block": False, "flags": {}}}
    c_arr = np.array([c["c"] for c in cs], dtype=float)
    h_arr = np.array([c["h"] for c in cs], dtype=float)
    l_arr = np.array([c["l"] for c in cs], dtype=float)
    flow = calc_flow_indicators(cs, mult=mult, cur_label=cur_label)
    out = {
        "label": label,
        "ma_kind": ma_kind,
        "rsi": detect_easy_power_signals(cs),
        "stoch": calc_easy_timing(h_arr, l_arr, c_arr),
        "macd": calc_easy_trend(c_arr),
        "ma": calc_easy_ma(c_arr, use_ema=use_ema),
        "vol": calc_easy_volume(cs),
        "bb": calc_easy_bollinger(cs),
        "flow": flow,
        "adx": flow.get("adx") or {"type": "neu", "text": "추세 힘 계산 중"},
        "macd_bar": flow.get("macd_bar") or {"type": "neu", "text": "MACD 막대 계산 중"},
        "atr": flow.get("atr") or {"type": "neu", "text": "평소 흔들림 계산 중"},
    }
    out["score"] = calc_tf_score(out)
    return out


def analyze_daily_candle(d_cs: Optional[List[Dict[str, Any]]], tf_label: str = "일봉") -> Dict[str, Any]:
    if not d_cs or len(d_cs) < 4:
        return {"score_delta": 0, "pct_delta": 0, "tone": "neu", "tag": "", "warn": ""}
    win = d_cs[-10:]
    hi10 = max(float(c["h"]) for c in win)
    lo10 = min(float(c["l"]) for c in win)
    span10 = max(1e-9, hi10 - lo10)

    prev = d_cs[-2]
    cur = d_cs[-1]
    prev2 = d_cs[-3]

    def _stats(c):
        o, h, l, cl = float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"])
        rng = max(1e-9, h - l)
        body = abs(cl - o)
        up_w = h - max(o, cl)
        dn_w = min(o, cl) - l
        pos = (cl - lo10) / span10
        ret = (cl - o) / max(1e-9, o)
        return o, h, l, cl, rng, body, up_w, dn_w, pos, ret

    po, ph, pl, pcl, prng, pbody, pup, pdn, ppos, pret = _stats(prev)
    co, ch, cl_p, ccl, crng, cbody, cup, cdn, cpos, cret = _stats(cur)
    _, _, _, _, p2rng, p2body, _, _, _, p2ret = _stats(prev2)

    # 1. 고점권 도지 또는 긴 윗꼬리 유성형 (전일 또는 금일 — 단, 금일 강한 양봉으로 몸통이 꽉 찬 경우는 제외)
    prev_high_doji = ppos >= 0.65 and (pbody <= prng * 0.22 or pup >= prng * 0.55)
    cur_high_doji = cpos >= 0.68 and (cup >= crng * 0.58 or (cbody <= crng * 0.18 and cpos >= 0.72))
    cur_clean_bull = (ccl > co) and (cret >= 0.018) and (cup <= crng * 0.38)
    if cur_high_doji or (prev_high_doji and not cur_clean_bull):
        return {
            "score_delta": -18,
            "pct_delta": -7,
            "tone": "bear",
            "tag": "고점 도지·위꼬리 주의",
            "warn": f"{tf_label} 고점권 도지·윗꼬리 캔들이 떠서 단기 차익실현(꺾임) 위험이 있어요.",
        }

    # 2. 오늘 봉이 어제 음봉을 무효화한 반전·강한 양봉 (장악형 / 샛별형 / 망치형 / 강한 양봉 반등)
    is_bull_engulfing = (pcl < po) and (ccl > co) and (ccl >= po) and (cbody >= prng * 0.45) and (cup <= crng * 0.45)
    is_morning_star = (p2ret <= -0.012) and (pbody <= prng * 0.28) and (ccl > co and cret >= 0.012)
    is_hammer = (cpos <= 0.45 and cdn >= crng * 0.55 and ccl >= co) or (ppos <= 0.45 and pdn >= prng * 0.55 and pcl >= po)
    is_strong_bull = (ccl > co and cret >= 0.020 and cup <= crng * 0.45)
    if is_bull_engulfing or is_morning_star or is_hammer or is_strong_bull:
        tag = (
            f"{tf_label} 양봉 장악 반등"
            if is_bull_engulfing
            else (f"{tf_label} 샛별형 반등" if is_morning_star else (f"{tf_label} 망치형 반등" if is_hammer else f"{tf_label} 양봉 반등"))
        )
        return {
            "score_delta": 14,
            "pct_delta": 5,
            "tone": "bull",
            "tag": tag,
            "warn": "",
        }

    # 3. 전일 일봉 뚜렷한 음봉 + 오늘도 아직 반등이 약할 때만 주의
    prev_bear = (pcl < po) and (pret <= -0.018 or (pbody >= prng * 0.55 and pret <= -0.008))
    cur_weak = (ccl <= co) or (cret < 0.010 and ccl < po)
    if prev_bear and cur_weak:
        return {
            "score_delta": -16,
            "pct_delta": -6,
            "tone": "bear",
            "tag": "전일 음봉 주의",
            "warn": f"전{tf_label}이 음봉으로 마감했고 지금도 뚜렷한 반등이 없어 추가 눌림 주의가 필요해요.",
        }

    return {"score_delta": 0, "pct_delta": 0, "tone": "neu", "tag": "", "warn": ""}


_SIG_PTS = {"bull": 1.0, "warn": 0.48, "neu": 0.45, "bear": 0.0}


def _tf_slot_points(t: Dict[str, Any]) -> Dict[str, float]:
    """시간봉 하나의 점수 슬롯: 기존 rsi·stoch·macd·ma + 수급(VWAP·OBV)·세력봉·ADX·MACD 막대."""
    slots: Dict[str, float] = {}
    for k in ("rsi", "stoch", "macd", "ma"):
        node = t.get(k)
        if isinstance(node, dict) and node.get("type") in _SIG_PTS:
            slots[k] = _SIG_PTS[node["type"]]
    fs = calc_flow_slots(t.get("flow") if isinstance(t.get("flow"), dict) else None)
    slots.update(fs["slots"])
    return slots


def _grp_flow_adjust(pct: float, flow: Optional[Dict[str, Any]], atr_check: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """수급·힘·변동성 → 모드 종합 확률 보정 + 플래그(횡보 추격 금지 · 손절 폭 좁음 주의).
    - ADX < 20 횡보장: 방향성 없음 → 50% 쪽으로 보수화(중립) + 추격 금지
    - ATR 대비 손절 폭이 좁음(ratio < 0.8): 50% 쪽으로 보수화 + 무리한 진입 경고"""
    out: Dict[str, Any] = {"pct": float(pct), "chop": False, "chase_block": False, "atr_caution": False,
                           "atr_ratio": None, "easy_supply": None, "easy_strength": None}
    if isinstance(flow, dict) and flow:
        adx_v = (flow.get("adx") or {}).get("adx")
        if adx_v is not None and float(adx_v) < 20.0:
            out["chop"] = True
            out["chase_block"] = True
            out["pct"] = 50.0 + (out["pct"] - 50.0) * 0.8
        easy = flow.get("easy") or {}
        out["easy_supply"] = easy.get("supply")
        out["easy_strength"] = easy.get("strength")
    if isinstance(atr_check, dict) and atr_check:
        ratio = atr_check.get("ratio")
        out["atr_ratio"] = ratio
        if ratio is not None and float(ratio) < 0.8:
            out["atr_caution"] = True
            out["pct"] = 50.0 + (out["pct"] - 50.0) * 0.85 - 1.0
    out["pct"] = round(max(12.0, min(90.0, out["pct"])))
    return out


def _flow_summary_sentence(adj: Dict[str, Any]) -> str:
    """종합 문구에 녹일에 넣을 수급·힘·변동성 한 문장."""
    bits: List[str] = []
    sup = adj.get("easy_supply") or {}
    if isinstance(sup, dict) and sup.get("text"):
        bits.append(str(sup["text"]))
    st = adj.get("easy_strength") or {}
    if isinstance(st, dict) and st.get("text"):
        s = str(st["text"])
        if adj.get("chase_block") and "(추격 금지)" not in s:
            s = s + " (추격 금지)"
        bits.append(s)
    if adj.get("atr_caution"):
        bits.append("평소 흔들림보다 손절 폭이 좁아서 흔들릴 때 털릴 수 있어요")
    if not bits:
        return ""
    return ". ".join(b.rstrip(".") for b in bits) + "."


def _mk_summary(title: str, desc: str, pct: int, typ: str, adj: Dict[str, Any]) -> Dict[str, Any]:
    desc = " ".join(str(desc or "").split())
    text = f"{title} (약 {int(pct)}%) · {desc}" if desc else f"{title} (약 {int(pct)}%)"
    return {"pct": int(pct), "type": typ, "title": title, "desc": desc, "text": text,
            "chop": bool(adj.get("chop")), "chase_block": bool(adj.get("chase_block")),
            "atr_caution": bool(adj.get("atr_caution")), "atr_ratio": adj.get("atr_ratio")}


def _liq_cluster_meta(c):
    """CoinBoss 청산 자석 클러스터 1개 → 거리·크기 요약(쓸 수 없으면 None)."""
    if not isinstance(c, dict): return None
    try:
        dist, usd = abs(float(c.get("dist_pct"))), float(c.get("usd") or 0.0)
    except Exception: return None
    return {"dist": dist, "usd": usd} if (dist > 0 and usd > 0) else None


def _futures_heat_adjust(futures):
    """선물 과열(펀딩비·롱/숏 쏠림) + 가까운 대량 청산 자석 → 뒤쪽 종합 점수 보수 보정(2026-12-26).
    화면에 어려운 용어는 쓰지 않고 쉬운 한 줄(note)만 돌려준다. futures 없으면 보정 0(fail-open)."""
    out = {"delta_short": 0, "delta_swing": 0, "downgrade_bull": False, "hot": False, "squeeze": False, "liq_below": False, "liq_above": False, "note": ""}
    if not isinstance(futures, dict) or not futures:
        return out
    state = futures.get("state")
    d_short = int(futures.get("prob_delta_short") or 0)
    d_swing = int(futures.get("prob_delta_swing") or 0)
    hot, squeeze = state == "long_hot", state == "short_squeeze"
    p_short = p_swing = 0
    below = _liq_cluster_meta(futures.get("liq_below"))
    above = _liq_cluster_meta(futures.get("liq_above"))
    if below and below["usd"] >= 3_000_000:
        if below["dist"] <= 1.5: p_short, p_swing, out["liq_below"] = 2, 1, True
        elif below["dist"] <= 3.0: p_short, out["liq_below"] = 1, True
        if out["liq_below"] and hot: p_short += 1; p_swing += 1
    if above and above["usd"] >= 3_000_000 and above["dist"] <= 2.0:
        out["liq_above"] = True
        if hot: p_short += 1
    out["hot"], out["squeeze"] = hot, squeeze
    out["delta_short"] = max(-8, min(6, d_short - p_short))
    out["delta_swing"] = max(-7, min(5, d_swing - p_swing))
    out["downgrade_bull"] = bool(hot or (out["liq_below"] and below and below["dist"] <= 1.5))
    parts = []
    if hot: parts.append("단기 매수 과열이 있어 추격 매수는 조심하세요")
    elif squeeze: parts.append("최근 하락 베팅이 많이 몰려 있어 반등이 크게 튈 수 있어요")
    if out["liq_below"]: parts.append("아래쪽에 큰 손절 물량이 몰려 있어 흔들리면 털릴 수 있어요")
    out["note"] = (". ".join(parts) + ".") if parts else ""
    return out


def _attach_liq_to_futures(futures, liq):
    """OKX 선물 심리와 CoinBoss 청산 자석(클러스터)을 하나로 합친다(둘 다 없으면 None)."""
    if not liq or not (liq.get("liq_above") or liq.get("liq_below")):
        return futures
    fs = dict(futures) if futures else {"state": "neutral", "prob_delta_short": 0, "prob_delta_swing": 0}
    fs.update({"liq_above": liq.get("liq_above"), "liq_below": liq.get("liq_below")})
    return fs


def _cached_futures_heat(coin, max_age=600.0):
    """네트워크 호출 없이 최근에 받아둔 OKX 선물 심리·CoinBoss 청산 자석을 합쳐 돌려준다(빠른 추천 스캔용)."""
    key = re.sub(r"[^A-Z0-9]", "", str(coin or "").upper())
    now = time.time()
    fh, lh = _FUTURES_CACHE.get(key), _LIQ_CACHE.get(key)
    fs = fh["data"] if fh and fh.get("data") and (now - fh["ts"]) < max_age else None
    liq = lh["data"] if lh and lh.get("data") and (now - lh["ts"]) < max_age else None
    return _attach_liq_to_futures(fs, liq)


def _candle_easy_sentence(candle_src: Optional[Dict[str, Any]]) -> str:
    """🕯️ 캔들 tag(어려운 말)를 어른들이 바로 이해하는 한 문장으로 (2026-12-28)."""
    if not isinstance(candle_src, dict):
        return ""
    tag = str(candle_src.get("tag") or "").strip()
    if not tag:
        return ""
    if "도지" in tag or "위꼬리" in tag:
        return "위꼬리가 길게 달린 망설임 캔들이 나와 단기 꺾임 주의가 필요해요."
    if "음봉" in tag:
        return "직전 봉이 음봉으로 마감하고 반등도 약해 추가 눌림을 조심해야 해요."
    base = tag[:-2].strip() if tag.endswith("반등") else tag
    return f"{base} 캔들이 나와 반등 기대가 커요."


def summarize_tf_group(
    tfs: List[Dict[str, Any]],
    label: str,
    entry_hint: Optional[str] = None,
    c1m_cs: Optional[List[Dict[str, Any]]] = None,
    daily_candle: Optional[Dict[str, Any]] = None,
    weekly_candle: Optional[Dict[str, Any]] = None,
    futures: Optional[Dict[str, Any]] = None,
    flow: Optional[Dict[str, Any]] = None,
    atr_check: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    res = _summarize_tf_group_core(
        tfs, label, entry_hint=entry_hint, c1m_cs=c1m_cs,
        daily_candle=daily_candle, weekly_candle=weekly_candle,
        flow=flow, atr_check=atr_check,
    )
    if not futures or "장기" in label:
        return res
    is_swing = "스윙" in label
    fadj = _futures_heat_adjust(futures)
    delta = int(fadj["delta_swing"] if is_swing else fadj["delta_short"])
    old_pct = int(res.get("pct") or 0)
    new_pct = old_pct if not delta else int(round(max(12.0, min(90.0, old_pct + delta))))
    out = dict(res)
    out["pct"] = new_pct
    typ = res.get("type")
    title = str(res.get("title") or "")
    desc = str(res.get("desc") or "")
    # 과열·가까운 아래쪽 청산 자석이면 상승 쪽 판정을 과신하지 않도록 '신중 진입'으로 낮춘다(보수)
    if fadj["downgrade_bull"] and typ == "bull":
        typ = "warn"
        if title.startswith("🟢"):
            title = "🟡 신중 진입"
        sig0 = out.get("signal")
        if isinstance(sig0, dict) and sig0.get("type") == "bull":
            out["signal"] = {"text": str(sig0.get("text") or "") + " (과열 주의)", "type": "warn"}
    note = str(fadj.get("note") or "").strip()
    if note and note not in desc:
        base_d = desc.rstrip()
        act = str(out.get("action") or "").strip()
        # 2026-12-28: ③ 기다릴 행동(action)은 항상 문단 맨 끝에 오도록 — 선물 주의 문장은 그 앞에 끼운다
        if act and base_d.endswith(act):
            base_d = base_d[:-len(act)].rstrip()
        if base_d and base_d[-1] not in ".!?":
            base_d += "."
        desc = (base_d + " " + note + ((" " + act) if act else "")).strip()
    out["type"] = typ
    out["title"] = title
    out["desc"] = desc
    out["text"] = (f"{title} (약 {new_pct}%) · {desc}" if desc else f"{title} (약 {new_pct}%)")
    return out


def _summarize_tf_group_core(
    tfs: List[Dict[str, Any]],
    label: str,
    entry_hint: Optional[str] = None,
    c1m_cs: Optional[List[Dict[str, Any]]] = None,
    daily_candle: Optional[Dict[str, Any]] = None,
    weekly_candle: Optional[Dict[str, Any]] = None,
    flow: Optional[Dict[str, Any]] = None,
    atr_check: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    # 일봉 캔들 신호는 스윙 종합에만 반영한다. 단타(1·5·15·60분)는 봉 신호만, 장기(주·월봉)는 주봉 캔들만 본다.
    if "장기" in label:
        candle_src = weekly_candle or {}
    elif "스윙" in label:
        candle_src = daily_candle or {}
    else:
        candle_src = {}
    cdl_delta = int(candle_src.get("pct_delta") or 0)
    cdl_tag = candle_src.get("tag") or ""
    cdl_easy = _candle_easy_sentence(candle_src)
    cdl_suffix = (" " + cdl_easy) if cdl_easy else ""

    def _desc(*parts: str) -> str:
        return " ".join(p.strip() for p in parts if p and p.strip())

    is_fast_grp = ("빠른" in label) and ("단타" in label)
    is_scalp_grp = ("초단타" in label) and not is_fast_grp
    is_short_grp = is_scalp_grp or is_fast_grp or ("단타" in label)
    if is_short_grp and len(tfs) >= (2 if (is_scalp_grp or is_fast_grp) else 4):
        if is_fast_grp:
            # ⚡ 빠른 단타: 자리(흐름)는 5·15분봉(5분 자리 + 15분 상위 추세), 진입 타이밍은 1분봉 반등 신호
            quick = tfs[:1]
            upper = tfs[1:3]
            quick_lbl = "1분봉"
        elif is_scalp_grp:
            quick = tfs[:1]
            upper = tfs[1:]
            quick_lbl = "1분봉"
        else:
            # 단타: 자리(흐름)는 15·60분봉, 진입 타이밍 신호는 1~5분봉 빠른 반등을 함께 본다
            quick = tfs[:2]
            upper = tfs[2:]
            quick_lbl = "1~5분봉"
        u_vals: List[float] = []
        for t in upper:
            u_vals.extend(_tf_slot_points(t).values())
        upper_pct = (sum(u_vals) / max(1.0, float(len(u_vals)))) * 100.0

        e_bull = sum(1 for t in quick for k in ("rsi", "stoch", "macd") if (t.get(k) or {}).get("type") == "bull")
        e_bear = sum(1 for t in quick for k in ("rsi", "stoch", "macd") if (t.get(k) or {}).get("type") == "bear")
        e_all: List[float] = []
        for t in quick:
            e_slots: Dict[str, float] = {k: _SIG_PTS.get((t.get(k) or {}).get("type"), 0.0) for k in ("rsi", "stoch", "macd")}
            e_slots.update(calc_flow_slots(t.get("flow") if isinstance(t.get("flow"), dict) else None)["slots"])
            e_all.extend(e_slots.values())
        entry_pct = (sum(e_all) / max(1.0, float(len(e_all)))) * 100.0
        base_pct = max(12.0, min(90.0, upper_pct * 0.65 + entry_pct * 0.35 + cdl_delta))

        adj = _grp_flow_adjust(base_pct, flow, atr_check)
        pct = int(adj["pct"])
        green_ok = not (adj["chop"] or adj["atr_caution"])
        flow_sentence = _flow_summary_sentence(adj)

        vol_txt = ""
        if c1m_cs and len(c1m_cs) >= 22:
            vols = [float(c.get("v") or 0.0) for c in c1m_cs[-22:]]
            avg_v = sum(vols[:-2]) / 20.0
            cur_v = sum(vols[-2:]) / 2.0
            if avg_v > 0 and cur_v >= avg_v * 1.3:
                vol_txt = " (1분봉 거래량↑)"

        tf_upper_txt = "15분 추세·5분" if is_fast_grp else ("1·5분" if is_scalp_grp else "15·60분")
        tf_all_txt = "1·5·15분" if is_fast_grp else ("1·5분" if is_scalp_grp else "1·5·15·60분")
        pos_name = "빠른 단타" if is_fast_grp else ("초단타" if is_scalp_grp else "단타")
        pos_ref = f"{pos_name} 매수할 자리({entry_hint})" if entry_hint else "초단타·단타 매수할 자리"
        entry_addr = f"타점({entry_hint})" if entry_hint else "타점"
        sig_ok = 2 if (is_scalp_grp or is_fast_grp) else 3   # 1~5분봉 묶음에서 2개 이상이면 '방금 상승 신호'

        # 지금 상태 배지(🟢 방금 상승 신호! / 🟡 곧 신호 임박 / ⏳ 아직 대기) — 색깔 동그라미는 배지에만
        def _sig(nb: int, suffix: str = "") -> Dict[str, str]:
            if nb >= sig_ok:
                return {"text": "🟢 방금 상승 신호!" + suffix, "type": ("warn" if suffix else "bull")}
            if nb >= 1:
                return {"text": f"🟡 곧 신호 임박 ({nb}개)" + suffix, "type": "warn"}
            return {"text": "⏳ 아직 대기" + suffix, "type": "wait"}

        # 2026-12-28: 결론 카드 문단 = ① 지금 흐름 → ② 힘·주의 → ③ 지금 타점·기다릴 행동(action) 순서로 조립.
        #  · 배지에 이미 뜬 '곧 신호 임박 (n개)' 상태 문장은 본문에 또 넣지 않는다(간결하게).
        def _mk(title: str, lead: str, action: str, typ: str, sig: Dict[str, str]) -> Dict[str, Any]:
            desc = _desc(lead, flow_sentence, cdl_easy, action)
            r = _mk_summary(title, desc, pct, typ, adj)
            r["signal"] = sig
            r["action"] = action
            return r

        def _guide() -> str:
            if e_bull >= sig_ok:
                return f"{entry_addr} 안이면 1차만 살짝, 타점 밖이면 아직 오지 않았으니 기다리세요."
            if e_bull >= 1:
                return f"{entry_addr} 안에서 반등 신호가 1개 더 맞물리면 좋은 자리예요."
            return f"{entry_addr}까지 내려오면 알려드릴게요. 지금은 기다리는 게 좋아요."

        if upper_pct >= 56 and e_bull >= sig_ok and cdl_delta >= 0 and green_ok:
            return _mk("🟢 지금 진입 유리", f"{tf_upper_txt} 자리 흐름에 {quick_lbl} 상승 신호 {e_bull}개가 겹쳤어요{vol_txt}.",
                       f"{entry_addr} 안이면 1차만 살짝 시도해 볼 자리예요.", "bull", _sig(e_bull))
        if upper_pct >= 56 and e_bull >= sig_ok and (cdl_delta < 0 or not green_ok):
            if cdl_delta < 0:
                return _mk("🟡 분봉은 좋지만 캔들 주의", f"{tf_all_txt} 신호는 떴어요{vol_txt}.",
                           f"{entry_addr} 부근에서 비중 줄이고 손절선 짧게 보세요.", "warn", _sig(e_bull, " (캔들 주의)"))
            return _mk("🟡 좋지만 조심", f"{tf_upper_txt} 자리 흐름에 {quick_lbl} 상승 신호 {e_bull}개가 겹쳤어요{vol_txt}.",
                       f"{entry_addr} 부근에서 짧게만 노려보세요.", "warn", _sig(e_bull, " (조심)"))
        if upper_pct >= 52 and e_bull == sig_ok - 1:
            return _mk("🟡 조금 더 기다려요", f"{tf_upper_txt} 자리 흐름은 좋고 {quick_lbl} 상승 신호가 {e_bull}개 막 떴어요{vol_txt}.",
                       f"{entry_addr} 안에서 반등 신호가 1개 더 맞물리면 좋은 자리예요.", "warn", _sig(e_bull))
        if upper_pct >= 52 and e_bull == 0:
            return _mk("🟡 자리 대기", f"{tf_upper_txt} 자리 흐름은 좋은데 {quick_lbl}이 아직 쉬는 중이에요.",
                       f"{entry_addr}까지 내려오면 알려드릴게요. 지금은 기다리는 게 좋아요.", "warn", _sig(e_bull))
        if upper_pct < 45 and e_bull >= sig_ok:
            return _mk("🟡 역추세 단타 주의", f"{quick_lbl}만 튀고 {tf_upper_txt} 자리 힘이 약해요.",
                       "위쪽 자리 흐름이 약하니 짧게만 먹고 손절선은 꼭 지키세요.", "warn", _sig(e_bull, " (역추세 주의)"))
        if pct >= 60 and e_bull >= sig_ok:
            return _mk("🟡 아직 힘은 반반이에요", f"{tf_upper_txt} 자리 흐름에 {quick_lbl} 상승 신호 {e_bull}개가 겹쳤어요{vol_txt}.",
                       f"{entry_addr} 안이면 확인해 보세요.", "warn", _sig(e_bull))
        if pct < 42 or (upper_pct < 45 and e_bear >= sig_ok):
            return _mk("🔴 진입 보류", f"{tf_all_txt} 모두 하락 힘이 강해요.",
                       f"{entry_addr}까지 기다리세요. 바닥을 다질 때까지 쉬어가는 게 좋아요.", "bear", _sig(e_bull))
        return _mk("🟡 관망", "아직 힘겨루기 구간이에요.", _guide(), "warn", _sig(e_bull))


    vals: List[float] = []
    for t in tfs:
        vals.extend(_tf_slot_points(t).values())
    base_pct = max(12.0, min(88.0, (sum(vals) / max(1.0, float(len(vals)))) * 100.0 + cdl_delta))
    adj = _grp_flow_adjust(base_pct, flow, atr_check)
    pct = int(adj["pct"])
    flow_sentence = _flow_summary_sentence(adj)

    def _mk_mode(title: str, typ: str, action: str = "") -> Dict[str, Any]:
        # ① 흐름(평균선·큰손·힘) → ② 캔들 주의 → ③ 기다릴 행동(action) 순서 (frontend 가 action 을 떼어 ③ 끝에 다시 놓는다)
        r = _mk_summary(title, _desc(flow_sentence, cdl_easy, action), pct, typ, adj)
        r["action"] = action
        return r

    if pct >= 60:
        if adj["chase_block"] or adj["atr_caution"]:
            return _mk_mode("🟡 힘은 좋지만 조심", "warn", "분할 매수존까지 기다려 보세요.")
        return _mk_mode("🟢 매수 쪽 힘이 우세해요", "bull")
    if pct >= 42:
        wait_txt = "분할 매수존까지 기다려 보세요."
        if is_scalp_grp or ("단타" in label):
            wait_txt = "단타 진입가까지 기다려 보세요."
        return _mk_mode("🟡 아직 반반이에요", "warn", wait_txt)
    return _mk_mode("🔴 아직 하락 쪽 힘이 강해요", "bear", "무리해서 사지 말고 기다리는 게 좋아요.")


def zigzag_pivots(candles: List[Dict[str, Any]], pct: float) -> List[Dict[str, Any]]:
    if len(candles) < 8:
        return []
    pivs, lt, lv, li = [], None, candles[0]["c"], 0
    for i in range(1, len(candles)):
        h, l = candles[i]["h"], candles[i]["l"]
        if lt is None:
            if h >= lv * (1 + pct):
                pivs.append({"type": "L", "price": candles[0]["l"], "i": 0})
                lt, lv, li = "H", h, i
            elif l <= lv * (1 - pct):
                pivs.append({"type": "H", "price": candles[0]["h"], "i": 0})
                lt, lv, li = "L", l, i
        elif lt == "H":
            if h > lv:
                lv, li = h, i
            elif l <= lv * (1 - pct):
                pivs.append({"type": "H", "price": lv, "i": li})
                lt, lv, li = "L", l, i
        else:
            if l < lv:
                lv, li = l, i
            elif h >= lv * (1 + pct):
                pivs.append({"type": "L", "price": lv, "i": li})
                lt, lv, li = "H", h, i
    if lt:
        pivs.append({"type": lt, "price": lv, "i": li})
    return pivs


def calc_ichimoku_cloud(candles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Ichimoku cloud (9/26/52) position at current bar (shifted 26 bars)."""
    if not candles or len(candles) < 52:
        return {"pos": "unknown", "bull_cloud": False, "note": ""}
    hs = [c["h"] for c in candles]
    ls = [c["l"] for c in candles]
    price = candles[-1]["c"]
    # Current bar's cloud comes from 26 bars ago (if enough bars, else latest span)
    idx = len(candles) - 27 if len(candles) >= 78 else len(candles) - 1
    tenkan = (max(hs[max(0, idx - 8) : idx + 1]) + min(ls[max(0, idx - 8) : idx + 1])) / 2.0
    kijun = (max(hs[max(0, idx - 25) : idx + 1]) + min(ls[max(0, idx - 25) : idx + 1])) / 2.0
    span_a = (tenkan + kijun) / 2.0
    span_b = (max(hs[max(0, idx - 51) : idx + 1]) + min(ls[max(0, idx - 51) : idx + 1])) / 2.0
    top, bot = max(span_a, span_b), min(span_a, span_b)
    bull_cloud = span_a > span_b
    if price > top:
        return {"pos": "above", "bull_cloud": bull_cloud, "note": "구름대 위 지지"}
    if price < bot:
        return {"pos": "below", "bull_cloud": bull_cloud, "note": "구름대 아래 매물벽"}
    return {"pos": "in", "bull_cloud": bull_cloud, "note": "구름대 안 탐색"}


_HARMONIC_SPECS = [
    ("gartley", "🦅", "가틀리", "A", (0.618, 0.618), (0.382, 0.886), (0.786, 0.786)),
    ("bat", "🦇", "배트", "A", (0.382, 0.50), (0.382, 0.886), (0.886, 0.886)),
    ("butterfly", "🦋", "버터플라이", "A", (0.786, 0.786), (0.382, 0.886), (1.272, 1.618)),
    ("crab", "🦀", "크랩", "A", (0.382, 0.618), (0.382, 0.886), (1.618, 1.618)),
    ("shark", "🦈", "샤크", "C", (1.13, 1.618), (0.382, 0.886), (0.886, 1.13)),
    ("cypher", "🔮", "사이퍼", "C", (0.382, 0.618), (1.13, 1.414), (0.786, 0.786)),
]


def _fmt_hp(v: float, unit: str = "") -> str:
    if unit == "$":
        return f"${v:,.2f}" if v < 1000 else f"${v:,.0f}"
    n = f"{v:,.0f}" if v >= 1000 else (f"{v:,.2f}" if v >= 1 else f"{v:.5f}")
    return n + unit


def _harmonic_from_pivs(sub, pivs, mult=1.0, unit="", tol=0.10):
    """X-A-B-C-D 하모닉 6종(가틀리·배트·버터플라이·크랩·샤크·사이퍼) — 최근 2개 구간에서 피보 비율(오차 ±10%)이 가장 잘 맞는 1개."""
    n_p = len(pivs)
    if n_p < 5:
        return []

    def _ok(v, lo, hi):
        return lo * (1 - tol) <= v <= hi * (1 + tol)

    best = None
    for j in range(n_p - 5, max(-1, n_p - 7), -1):
        X, A, B, C, D = pivs[j:j + 5]
        if X["type"] != D["type"]:
            continue
        x, a, b, c, d = (float(p["price"]) for p in (X, A, B, C, D))
        bull = D["type"] == "L"
        if bull and not (d < a and d < c and b < a and b < c):
            continue
        if (not bull) and not (d > a and d > c and b > a and b > c):
            continue
        xa, ab, bc, cd, xc = abs(a - x), abs(b - a), abs(c - b), abs(d - c), abs(c - x)
        if min(xa, ab, bc, cd, xc) <= 0:
            continue
        r_ab = ab / xa
        for key, emoji, kname, dref, ab_r, mid_r, d_r in _HARMONIC_SPECS:
            if not _ok(r_ab, *ab_r):
                continue
            mid = xc / xa if key == "cypher" else bc / ab
            if not _ok(mid, *mid_r):
                continue
            base, ref = (xa, a) if dref == "A" else (xc, c)
            r_d = abs(d - ref) / base
            if not _ok(r_d, *d_r):
                continue
            sc = abs(r_ab - (ab_r[0] + ab_r[1]) / 2) / max(1e-9, ab_r[1]) + abs(r_d - (d_r[0] + d_r[1]) / 2) / max(1e-9, d_r[1])
            if best is None or sc < best[0]:
                best = (sc, key, emoji, kname, dref, bull, r_d, base, ref, j, d_r)
    if best is None:
        return []
    _, key, emoji, kname, dref, bull, r_d, base, ref, j, d_r = best
    X, A, B, C, D = pivs[j:j + 5]
    sgn = -1.0 if bull else 1.0
    lo_r = max(d_r[0] * (1 - tol), r_d * (1 - tol))
    hi_r = min(d_r[1] * (1 + tol), r_d * (1 + tol))
    p1, p2 = ref + sgn * lo_r * base, ref + sgn * hi_r * base
    prz = sorted([round(p1 * mult, 6), round(p2 * mult, 6)])
    pts = [{"t": sub[p["i"]].get("t", ""), "p": round(float(p["price"]) * mult, 6), "lbl": lbl}
           for lbl, p in zip("XABCD", (X, A, B, C, D))]
    dir_txt = "상승" if bull else "하락"
    prz_txt = f"{_fmt_hp(prz[0], unit)}~{_fmt_hp(prz[1], unit)}"
    # 2026-12-29 어른 눈높이 설명: 현재가와 이 구간을 비교해 ① 아직 안 온 자리 / 지금 구간 안 / 이미 지나간 자리 ② 그곳에서 위로 꺾일 자리(매수 기대)인지 아래로 꺾일 자리(하락 주의)인지 함께 적는다
    try:
        cur_px = float(sub[-1]["c"]) if sub else 0.0
    except Exception:
        cur_px = 0.0
    try:
        d_idx = int(D.get("i", len(sub) - 1))
    except Exception:
        d_idx = len(sub) - 1
    since = max(0, (len(sub) - 1) - d_idx)
    lo_p, hi_p = float(prz[0]), float(prz[1])
    if bull:
        if cur_px > hi_p:
            pos_txt = "아직 안 온 자리"
            easy_txt = f"{pos_txt} — {prz_txt}까지 내려오면 다시 위로 꺾여 오를 자리 (매수 기대)"
        elif cur_px >= lo_p:
            pos_txt = "지금 구간 안"
            easy_txt = f"{pos_txt} — {prz_txt} 부근에서 위로 꺾여 오르는지 지켜보세요 (매수 기대)"
        else:
            pos_txt = "이미 지나간 자리"
            easy_txt = f"{pos_txt} — {prz_txt} 구간 아래로 내려왔어요 · 반등이 나왔는지 확인 필요"
    else:
        if cur_px < lo_p:
            pos_txt = "아직 안 온 자리"
            easy_txt = f"{pos_txt} — {prz_txt}까지 올라가면 다시 아래로 꺾여 내릴 자리 (하락 주의)"
        elif cur_px <= hi_p:
            pos_txt = "지금 구간 안"
            easy_txt = f"{pos_txt} — {prz_txt} 부근에서 아래로 꺾여 내리는지 지켜보세요 (하락 주의)"
        else:
            pos_txt = "이미 지나간 자리"
            easy_txt = f"{pos_txt} — {prz_txt} 구간 위로 올라갔어요 · 꺾였는지 확인 필요"
    # 2026-12-29: '아직 안 온 자리 / 지금 구간 안'에 'D 자리 지나온 뒤 N봉째'가 붙던 모순 수정 — 실제로 '이미 지나간 자리'일 때만 붙인다
    if pos_txt == "이미 지나간 자리" and since > 3:
        easy_txt += f" · D 자리 지나온 뒤 {since}봉째"
    return [{
        "name": f"{emoji} {kname} 모양",
        "bias": "bull" if bull else "bear",
        "desc": f"{emoji} {kname} — {easy_txt}",
        "easy": easy_txt,
        "pos_text": pos_txt,
        "zone_text": prz_txt,
        "since_d": since,
        "harmonic": key,
        "points": pts,
        "prz": prz,
    }]


def detect_harmonic_patterns(candles: List[Dict[str, Any]], pct: float = 0.03, mult: float = 1.0, unit: str = "") -> List[Dict[str, Any]]:
    """최근 100봉 지그재그 피벗에서 하모닉 6종 탐지."""
    if not candles or len(candles) < 35:
        return []
    sub = candles[-100:]
    return _harmonic_from_pivs(sub, zigzag_pivots(sub, pct), mult, unit)


def detect_chart_patterns(candles: List[Dict[str, Any]], pct: float = 0.03, mult: float = 1.0, unit: str = "") -> List[Dict[str, Any]]:
    """Detect up to 17 classic chart patterns + 6 harmonic patterns (X-A-B-C-D)."""
    if not candles or len(candles) < 35:
        return []
    sub = candles[-100:]
    n = len(sub)
    pivs = zigzag_pivots(sub, pct)
    hs = [p for p in pivs if p["type"] == "H"]
    ls = [p for p in pivs if p["type"] == "L"]
    closes = np.array([float(c["c"]) for c in sub], dtype=float)
    highs = np.array([float(c["h"]) for c in sub], dtype=float)
    lows = np.array([float(c["l"]) for c in sub], dtype=float)
    cur_c = float(closes[-1])
    out: List[Dict[str, Any]] = []

    def _add(name: str, bias: str, desc: str):
        out.append({"name": name, "bias": bias, "desc": desc})

    if len(hs) >= 2 and len(ls) >= 2:
        h1, h2 = float(hs[-2]["price"]), float(hs[-1]["price"])
        l1, l2 = float(ls[-2]["price"]), float(ls[-1]["price"])
        h_chg = (h2 - h1) / max(1e-9, h1)
        l_chg = (l2 - l1) / max(1e-9, l1)
        span1 = max(1e-9, h1 - l1)
        span2 = max(1e-9, h2 - l2)
        h_flat = abs(h_chg) <= 0.018
        l_flat = abs(l_chg) <= 0.018

        if h_flat and l_flat and 0.035 <= (max(h1, h2) - min(l1, l2)) / max(1e-9, min(l1, l2)) <= 0.22:
            _add("평행 박스권", "neu", "위아래 갇힌 박스권 횡보 (하단 매수 · 상단 매도)")
        elif h_flat and l_chg >= 0.02:
            _add("상승 삼각수렴", "bull", "윗선 계속 두드리는 상승 수렴 (상단 돌파 기대)")
        elif l_flat and h_chg <= -0.02:
            _add("하락 삼각수렴", "bear", "아랫선 계속 두드리는 하락 수렴 (이탈 주의)")
        elif h_chg <= -0.02 and l_chg >= 0.02 and span2 < span1 * 0.85:
            _add("대칭 삼각수렴", "warn", "고점 낮아지고 저점 높아지며 힘 모으는 중 (돌파 방향 크게 출발)")
        elif h_chg >= 0.015 and l_chg >= 0.025 and l_chg > h_chg * 1.15 and span2 < span1 * 0.88:
            _add("상승 쐐기 (엔딩 다이아고날)", "bear", "오르긴 하는데 폭이 좁아지는 쐐기 (끝자락 꺾임 주의)")
        elif h_chg <= -0.025 and l_chg <= -0.015 and abs(h_chg) > abs(l_chg) * 1.15 and span2 < span1 * 0.88:
            _add("하락 쐐기", "bull", "빠지다 폭이 좁아지는 하락 쐐기 (위로 반등 기대)")
        elif h_chg >= 0.02 and l_chg <= -0.02 and span2 > span1 * 1.15:
            _add("확장형 (확성기)", "warn", "위아래 흔들기가 커지는 확장형 (추격 매수 금지)")

    last_piv_type = pivs[-1]["type"] if pivs else ""
    if len(ls) >= 3 and last_piv_type == "L":
        la, lb, lc = float(ls[-3]["price"]), float(ls[-2]["price"]), float(ls[-1]["price"])
        avg_l = (la + lb + lc) / 3.0
        if max(abs(la - avg_l), abs(lb - avg_l), abs(lc - avg_l)) / max(1e-9, avg_l) <= 0.025:
            _add("삼중바닥", "bull", "바닥을 세 번 다진 삼중바닥 (강한 반등 자리)")
        elif lb < la * 0.975 and lb < lc * 0.975 and abs(la - lc) / max(1e-9, la) <= 0.045 and cur_c >= lc:
            _add("역헤드앤숄더", "bull", "가운데 깊은 바닥을 다진 역헤드앤숄더 (강한 상승 반전)")
    if len(hs) >= 3 and last_piv_type == "H":
        ha, hb, hc = float(hs[-3]["price"]), float(hs[-2]["price"]), float(hs[-1]["price"])
        avg_h = (ha + hb + hc) / 3.0
        if max(abs(ha - avg_h), abs(hb - avg_h), abs(hc - avg_h)) / max(1e-9, avg_h) <= 0.025:
            _add("삼중천정", "bear", "천정에 세 번 막힌 삼중천정 (하락 전환 주의)")
        elif hb > ha * 1.025 and hb > hc * 1.025 and abs(ha - hc) / max(1e-9, ha) <= 0.045 and cur_c <= hc:
            _add("헤드앤숄더", "bear", "가운데 고점 후 힘이 빠지는 헤드앤숄더 (하락 주의)")

    if len(ls) >= 2 and last_piv_type == "L" and not any(x["name"] in ("삼중바닥", "역헤드앤숄더") for x in out):
        l1, l2 = float(ls[-2]["price"]), float(ls[-1]["price"])
        if abs(l1 - l2) / max(1e-9, l1) <= 0.025 and cur_c >= l2 * 1.01:
            _add("쌍바닥 (W패턴)", "bull", "바닥을 두 번 다진 쌍바닥 (반등 기대)")
    if len(hs) >= 2 and last_piv_type == "H" and not any(x["name"] in ("삼중천정", "헤드앤숄더") for x in out):
        h1, h2 = float(hs[-2]["price"]), float(hs[-1]["price"])
        if abs(h1 - h2) / max(1e-9, h1) <= 0.025 and cur_c <= h2 * 0.99:
            _add("쌍봉 (M패턴)", "bear", "고점에 두 번 막힌 쌍봉 (꺾임 주의)")

    if n >= 45:
        cup_slice = closes[-min(n, 70):-10]
        handle_slice = closes[-12:]
        if len(cup_slice) >= 25:
            left_hi = float(np.max(cup_slice[:max(5, len(cup_slice)//4)]))
            mid_lo = float(np.min(cup_slice[len(cup_slice)//4:3*len(cup_slice)//4]))
            right_hi = float(np.max(cup_slice[3*len(cup_slice)//4:]))
            depth = (left_hi - mid_lo) / max(1e-9, left_hi)
            h_drop = (right_hi - float(np.min(handle_slice))) / max(1e-9, right_hi)
            if 0.07 <= depth <= 0.45 and right_hi >= left_hi * 0.92 and 0.01 <= h_drop <= 0.13 and cur_c >= float(np.min(handle_slice)):
                _add("컵앤핸들", "bull", "큰 바닥 다진 뒤 살짝 쉬어가는 컵앤핸들 (돌파 시 급등 기대)")
            elif not any(x["name"] == "컵앤핸들" for x in out):
                seg = n // 3
                m1, m2, m3 = float(np.mean(closes[:seg])), float(np.mean(closes[seg:2*seg])), float(np.mean(closes[2*seg:]))
                if m2 < m1 * 0.96 and m2 < m3 * 0.96 and cur_c >= m3 * 0.99:
                    _add("원형 바닥", "bull", "둥글게 바닥을 다지며 상승 전환 중")
                elif m2 > m1 * 1.04 and m2 > m3 * 1.04 and cur_c <= m3 * 1.01:
                    _add("원형 천정", "bear", "둥글게 힘이 빠지며 하락 전환 주의")

    if n >= 32:
        pole_lo = float(np.min(lows[-30:-10]))
        pole_hi = float(np.max(highs[-22:-8]))
        pole_gain = (pole_hi - pole_lo) / max(1e-9, pole_lo)
        tail_hi = float(np.max(highs[-10:]))
        tail_lo = float(np.min(lows[-10:]))
        tail_rng = (tail_hi - tail_lo) / max(1e-9, tail_hi)
        if pole_gain >= 0.08 and tail_lo >= pole_lo + (pole_hi - pole_lo) * 0.50 and tail_rng <= 0.09:
            if len(hs) >= 2 and len(ls) >= 2 and float(hs[-1]["price"]) < float(hs[-2]["price"]) and float(ls[-1]["price"]) > float(ls[-2]["price"]):
                _add("페넌트형", "bull", "급등 후 작은 삼각으로 힘 모으는 페넌트 (2차 상승 기대)")
            else:
                _add("상승 깃발형", "bull", "급등 후 좁게 숨 고르는 깃발형 (2차 상승 기대)")

    return (_harmonic_from_pivs(sub, pivs, mult, unit) + out)[:2]


def collect_chart_patterns(tf_list: List[tuple], mult: float = 1.0, unit: str = "") -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    seen_names = set()
    for tf_name, cs, pct in tf_list:
        for p in detect_chart_patterns(cs, pct, mult, unit):
            key = f"{tf_name}:{p['name']}"
            if key in seen_names:
                continue
            seen_names.add(key)
            found.append({"tf": tf_name, **p})
    return found[:4]


def estimate_wave(candles: List[Dict[str, Any]], pct: float, fmt_u_fn=None, use_ema: bool = False) -> Dict[str, Any]:
    # 단기(5분·15분봉) 파동 판정은 반응이 빠른 EMA, 일·주·월봉(스윙·장기)은 안정적인 SMA 기준
    if len(candles) < 12:
        return {"phase": "확인 중", "wave": "-", "bias": "neu"}
    ichi = calc_ichimoku_cloud(candles)
    sub = candles[-120:]
    pivs = zigzag_pivots(sub, pct)
    price = sub[-1]["c"]
    cs = np.array([c["c"] for c in candles], dtype=float)
    ma20 = (ema(cs, 20) if use_ema else sma(cs, 20))[-1] if len(cs) >= 20 else np.nan
    ma60 = (ema(cs, 60) if use_ema else sma(cs, 60))[-1] if len(cs) >= 60 else np.nan
    hi_all, lo_all = max(c["h"] for c in sub), min(c["l"] for c in sub)
    pos = (price - lo_all) / max(1e-9, hi_all - lo_all)
    hs = [p["price"] for p in pivs if p["type"] == "H"]
    ls = [p["price"] for p in pivs if p["type"] == "L"]
    lower_h = len(hs) >= 2 and hs[-1] < hs[-2]
    lower_l = len(ls) >= 2 and ls[-1] < ls[-2]
    higher_h = len(hs) >= 2 and hs[-1] > hs[-2]
    higher_l = len(ls) >= 2 and ls[-1] > ls[-2]
    below_ma = (not np.isnan(ma20) and price < ma20) and (np.isnan(ma60) or price < ma60)

    def _f(v):
        return fmt_u_fn(float(v)).replace("\n", "") if fmt_u_fn else None

    sup_hi = float(ls[-1]) if ls else lo_all
    sup_lo = float(ls[-2]) if len(ls) >= 2 else lo_all
    res_hi = float(hs[-1]) if hs else hi_all

    if len(pivs) >= 3 and ((lower_h and (lower_l or below_ma)) or (below_ma and pos < 0.45)):
        last = pivs[-1]
        if last["type"] == "L" and price > last["price"] * 1.015:
            s_txt = _f(last["price"])
            r_txt = _f(res_hi)
            w_desc = f"{s_txt} 안 깨면 반등 유지 · {r_txt} 넘기면 추세 전환" if (s_txt and r_txt) else "하락 흐름 속 단기 반등"
            return {"phase": "조정 중 반등", "wave": w_desc, "wave_num": "B파", "bias": "warn", "support_hi": float(last["price"]), "support_lo": sup_lo}
        wnum = "C파" if (len(ls) >= 2 and lower_l) else "A파"
        s_txt = _f(sup_hi)
        r_txt = _f(res_hi)
        w_desc = f"{s_txt} 지지 확인 · {r_txt} 넘기면 반등 · 깨면 추가 하락" if (s_txt and r_txt) else "하락 마무리 · 바닥 탐색"
        return {"phase": "조정·바닥권", "wave": w_desc, "wave_num": wnum, "bias": "warn", "support_hi": sup_hi, "support_lo": sup_lo}
    if len(pivs) >= 3:
        last, prev = pivs[-1], pivs[-2]
        if last["type"] == "H":
            if price >= last["price"] * 0.985:
                wnum = "5파" if (len(hs) >= 3 and pos > 0.85) else ("3파" if (higher_h and higher_l) else "1파")
                s_txt = _f(sup_hi)
                if ichi["pos"] == "below":
                    w_desc = f"{s_txt} 안 깨면 반등 유지 · 위 저항 주의" if s_txt else "단기 반등 중(위 저항 주의)"
                    return {"phase": "조정 중 반등", "wave": w_desc, "wave_num": wnum, "bias": "warn", "support_hi": sup_hi, "support_lo": sup_lo}
                base_desc = "상승 파동 진행 중" if (higher_h and higher_l) else "반등 시도"
                w_desc = f"{base_desc} ({s_txt} 안 깨면 상승 유지)" if s_txt else base_desc
                return {"phase": "상승 흐름", "wave": w_desc, "wave_num": wnum, "bias": "bull", "support_hi": sup_hi, "support_lo": sup_lo}
            ret = (last["price"] - price) / max(1e-9, last["price"] - prev["price"])
            if ret < 0.65:
                wnum = "4파" if len(hs) >= 2 else "2파"
                s_txt = _f(prev["price"])
                w_desc = f"상승 후 {ret*100:.0f}% 눌림 ({s_txt} 안 깨면 재상승)" if s_txt else f"상승 후 {ret*100:.0f}% 눌림"
                return {"phase": "눌림목", "wave": w_desc, "wave_num": wnum, "bias": "warn", "support_hi": float(prev["price"]), "support_lo": sup_lo}
            s_txt = _f(prev["price"])
            w_desc = f"{s_txt} 깨면 조정 심화 · { _f(last['price']) } 회복 시 안정" if s_txt else "조정 진행 중"
            return {"phase": "깊은 조정", "wave": w_desc, "wave_num": "A파", "bias": "bear", "support_hi": float(prev["price"]), "support_lo": sup_lo}
        if higher_l and not below_ma:
            support_hi = float(ls[-1]) if len(ls) >= 1 else None
            support_lo = float(ls[-2]) if len(ls) >= 2 else support_hi
            s_txt = _f(support_hi) if support_hi is not None else None
            if ichi["pos"] == "below":
                w_desc = f"{s_txt} 안 깨면 반등 유지 · 위 저항 주의" if s_txt else "저점 높이나 위 저항 주의"
                return {"phase": "조정 중 반등", "wave": w_desc, "wave_num": "1파·반등", "bias": "warn", "support_hi": support_hi, "support_lo": support_lo}
            w_desc = f"{s_txt} 안 깨면 상승 이어감" if s_txt else "저점 높이며 상승 초입"
            return {"phase": "상승 흐름", "wave": w_desc, "wave_num": "1파·3파 초입", "bias": "bull", "support_hi": support_hi, "support_lo": support_lo}
        s_txt = _f(sup_hi)
        w_desc = f"{s_txt} 지지 시 반등 기대 · 깨면 재탐색" if s_txt else "반등 확인 필요"
        return {"phase": "바닥 다지기", "wave": w_desc, "wave_num": "2파 대기", "bias": "warn", "support_hi": sup_hi, "support_lo": sup_lo}
    return {"phase": "횡보", "wave": "방향 대기", "wave_num": "횡보", "bias": "neu"}


def _align_wave_with_macro(w: Dict[str, Any], macro_down: bool, is_short: bool = False, fmt_u_fn=None) -> Dict[str, Any]:
    if not macro_down:
        return w
    wn = str(w.get("wave_num") or "")
    ph = str(w.get("phase") or "")
    is_impulse = any(k in wn for k in ("1파", "3파", "5파"))
    is_pullback = any(k in wn for k in ("2파", "4파")) or ph == "눌림목"
    if is_impulse or is_pullback:
        out = dict(w)
        if is_short:
            out["wave_num"] = "단기 반등파 (추격 금지)"
        else:
            out["phase"] = "하락 속 반등 눌림" if is_pullback else "하락 속 반등"
            shi = w.get("support_hi")
            slo = w.get("support_lo")
            if fmt_u_fn and shi is not None:
                hi_s = fmt_u_fn(shi).replace("\n", "")
                act_ok = "단기 재반등" if is_pullback else "단기 반등 유지"
                if slo is not None and slo < shi * 0.99:
                    lo_s = fmt_u_fn(slo).replace("\n", "")
                    out["wave"] = f"{hi_s} 안 깨면 {act_ok} · {lo_s} 깨면 하락 재개"
                else:
                    out["wave"] = f"{hi_s} 안 깨면 {act_ok} · 깨면 하락 재개"
            else:
                out["wave"] = "저점 높이나 큰 흐름은 조정 중 (저점 깨면 하락 재개)"
            out["wave_num"] = "반등 눌림" if is_pullback else "단기 반등파"
        if out.get("bias") == "bull":
            out["bias"] = "warn"
        return out
    return w


def _attach_breakdown_targets(w: Dict[str, Any], all_candles: List[Dict[str, Any]], fmt_u_fn=None) -> Dict[str, Any]:
    if not fmt_u_fn or not all_candles or len(all_candles) < 12:
        return w
    sup = w.get("support_hi")
    if sup is None or sup <= 0:
        return w
    if w.get("phase") not in ("조정·바닥권", "조정 중 반등", "깊은 조정", "바닥 다지기", "하락 속 반등", "하락 속 반등 눌림"):
        return w
    recent_cs = all_candles[-60:]
    lows = [float(c["l"]) for c in recent_cs if sup * 0.55 <= float(c["l"]) < sup * 0.96]
    targets: List[float] = []
    if lows:
        t1 = max(lows)
        targets.append(t1)
        deeper = [x for x in lows if sup * 0.60 <= x < t1 * 0.92]
        if deeper:
            t2 = min(deeper)
            targets.append(t2)
    else:
        # No lower historical candle in history -> use Fibonacci extension from recent swing
        pivs = zigzag_pivots(all_candles[-80:], 0.08)
        hs = [float(p["price"]) for p in pivs if p["type"] == "H"]
        if hs:
            rng = max(sup * 0.12, hs[-1] - sup)
            targets.append(max(sup * 0.55, sup - rng * 0.382))
            targets.append(max(sup * 0.45, sup - rng * 0.618))
        else:
            targets.append(sup * 0.85)
    if not targets:
        return w
    out = dict(w)
    base_wave = re.sub(r"\s*·\s*깨면 추가 하락$", "", str(out["wave"]))
    if len(targets) >= 2:
        s1 = fmt_u_fn(targets[0]).replace("\n", "")
        s2 = fmt_u_fn(targets[1]).replace("\n", "")
        out["wave"] = f"{base_wave} · 깨면 {s1} ~ {s2} 지지"
    else:
        s1 = fmt_u_fn(targets[0]).replace("\n", "")
        out["wave"] = f"{base_wave} · 깨면 {s1} 지지"
    return out


def fmt_krw_str(v: float) -> str:
    if v >= 100:
        return f"{round(v):,}원"
    return f"{v:,.2f}원"


def fmt_usd_str(v: float) -> str:
    if v >= 10:
        return f"${v:,.2f}"
    return f"${v:,.4f}"


def _fib_ref_maps(fib_ref: Any):
    """fib_ref({trend, retracement[], extension[]})에서 비율 → 원 통화 가격(price_raw) 사전을 꺼낸다."""
    if not isinstance(fib_ref, dict):
        return "", {}, {}
    fr = {round(float(x.get("ratio", 0)), 3): float(x.get("price_raw") or 0)
          for x in (fib_ref.get("retracement") or []) if isinstance(x, dict)}
    fe = {round(float(x.get("ratio", 0)), 3): float(x.get("price_raw") or 0)
          for x in (fib_ref.get("extension") or []) if isinstance(x, dict)}
    return str(fib_ref.get("trend") or ""), fr, fe


def _fib_ref_txt(raw_u: float, mult: float, fmt_fn, is_coin: bool) -> str:
    """원 통화 가격을 표시 통화 한 줄 문구로 바꾼다(코인은 원화만)."""
    try:
        v = float(raw_u) * (mult if mult and mult > 0 else 1.0)
        if is_coin:
            return fmt_krw_str(v)
        return str(fmt_fn(v)).replace("\n", " ")
    except Exception:
        return ""


# 📐 피보나치를 매수존·목표가 타점 안으로 직접 녹이기 (2026-12-25)
FIB_ZONE_TOL = 0.015  # 매수존·목표가 중심에서 피보 레벨이 ±1.5% 안이면 '겹침'으로 본다
_FIB_SUP_RATIO_NAME = {0.382: "얕은 눌림 지지", 0.5: "중간 눌림 지지", 0.618: "깊은 눌림 지지"}


def _fib_ref_levels(fib_ref: Any):
    """fib_ref의 피보 레벨을 [(kind, ratio, price_raw, role)]로 펼친다. kind: 'ret'(일반 2점 되돌림) · 'ext'(3점 추세 확장)."""
    out = []
    if not isinstance(fib_ref, dict):
        return out
    for key, kind in (("retracement", "ret"), ("extension", "ext")):
        for x in (fib_ref.get(key) or []):
            if not isinstance(x, dict):
                continue
            try:
                px = float(x.get("price_raw") or 0)
                rt = round(float(x.get("ratio") or 0), 3)
            except Exception:
                continue
            if px > 0:
                out.append((kind, rt, px, str(x.get("role") or "")))
    return out


def _fib_overlap_hits(fib_ref: Any, price_raw: float, tol: float = FIB_ZONE_TOL, side: str = "any"):
    """가격(원 통화) ±tol 안에 들어오는 피보 레벨 목록.
    side: 'buy' = 눌림 지지(일반 되돌림)·하락 3점 확장 아래 목표 / 'target' = 3점 확장 목표·반등 저항 / 'any' = 전부.
    """
    try:
        p = float(price_raw or 0)
    except Exception:
        return []
    if p <= 0:
        return []
    hits = []
    for kind, rt, px, role in _fib_ref_levels(fib_ref):
        if side == "buy":
            if not ((kind == "ret" and role == "support") or (kind == "ext" and role == "target_down")):
                continue
        elif side == "target":
            if not ((kind == "ret" and role == "resistance") or (kind == "ext" and role == "target_up")):
                continue
        if abs(px - p) / p <= tol:
            hits.append({"kind": kind, "ratio": rt, "price_raw": px, "role": role})
    return hits


def _fib_overlap_paren(fib_ref: Any, price_raw: float, tol: float = FIB_ZONE_TOL, side: str = "buy") -> str:
    """타점 이름 뒤 괄호 꼬리표. 아일비 요청(2026-12-27)으로 화면 라벨엔 붙이지 않는다(계산은 그대로 피보·지지선 사용)."""
    return ""


def _fib_ratio_txt(rt: float) -> str:
    """피보 비율을 보기 좋게: 1.0·0.5·0.618·1.272·1.618."""
    return f"{rt:.1f}" if abs(rt - round(rt)) < 1e-9 else f"{rt:g}"


def _fib_support_below(fib_ref: Any):
    """2차 매수 대기로 쓸 수 있는 피보 지지 자리(아래쪽): 상승 되돌림 지지 + 하락 3점 확장 아래 목표. 가격 높은 순."""
    out = []
    for kind, rt, px, role in _fib_ref_levels(fib_ref):
        if kind == "ret" and role == "support":
            out.append({"kind": kind, "ratio": rt, "price_raw": px,
                        "name": _FIB_SUP_RATIO_NAME.get(rt, f"{rt:g} 되돌림 지지")})
        elif kind == "ext" and role == "target_down":
            out.append({"kind": kind, "ratio": rt, "price_raw": px, "name": f"3점 확장 {_fib_ratio_txt(rt)}배 자리"})
    out.sort(key=lambda x: x["price_raw"], reverse=True)
    return out


# 🔗 핵심 지지·저항(천장1~6 / 바닥1~6) ↔ 타점(매수존·손절·익절) 연동 (2026-12-27)
#    차트 탭 chCompute()의 keyZones와 같은 기준: 피보 되돌림·확산·추세기반 피보 + 매물대(VPVR 65%↑)
#    + 파동 고저(±4 프랙탈) + 전고/전저·시가·VWAP·라운드(겹칠 때만 힘 보탬) + (코인만) 청산 자석
#    → 0.65% 안 병합 → 겹침 2개↑ 또는 무게 1.5↑ → 현재가 위 천장1~6 · 아래 바닥1~6 (가까운 순)
_KZ_PAD = 0.0025
_KZ_MERGE = 0.0065
_KZ_LIQ_W = 2.2        # 코인 청산 자석 참고 무게(파동 고저와 같은 급)
_KZ_SNAP_TOL = 0.015   # 기존 타점 ±1.5% 안의 ★/★★ 바닥으로 타점을 끌어당김


def _key_zones_raw(cs, is_coin=False, liq_prices=None, mult=1.0):
    """차트 keyZones와 같은 계산(가격은 원 통화 그대로). cs = 오래된→최신 [{o,h,l,c,v}]. mult = 표시 통화 배율(라운드 넘버용)."""
    n = len(cs)
    out = {"zones": [], "vp": None, "fib_tb": None, "price": 0.0}
    if n < 20:
        return out
    try:
        hs = [float(c["h"]) for c in cs]; ls = [float(c["l"]) for c in cs]
        cl = [float(c["c"]) for c in cs]; op = [float(c["o"]) for c in cs]
        vol = [float(c.get("v") or 0.0) for c in cs]
    except Exception:
        return out
    last = cl[-1]
    if last <= 0 or not math.isfinite(last):
        return out
    fs = max(0, n - 120); fhi = max(hs[fs:]); flo = min(ls[fs:]); frng = max(fhi - flo, 1e-9)
    C = []

    def A(p, w, t):
        if p > 0 and math.isfinite(p):
            C.append({"p": p, "w": w, "tag": t})

    for r in (0.236, 0.382, 0.5, 0.618, 0.786):
        A(fhi - frng * r, 3.0 if r in (0.5, 0.618) else 2.0, "피보 %g" % r)
    for r, w in ((1.272, 2.0), (1.618, 2.6)):
        A(fhi + frng * (r - 1), w, "확산 %g" % r)
        A(flo - frng * (r - 1), w, "확산 %g" % r)
    # 추세기반 피보(A→B→C 교대 피벗) + 파동 고저(±4 프랙탈 마지막 4개씩)
    pivs = []; sh = []; sl = []
    for i in range(max(4, n - 140), n - 4):
        hi = all(hs[j] < hs[i] for j in range(i - 4, i + 5) if j != i)
        lo = all(ls[j] > ls[i] for j in range(i - 4, i + 5) if j != i)
        if hi:
            sh.append(hs[i])
        if lo:
            sl.append(ls[i])
        if hi:
            if pivs and pivs[-1][2] == "H":
                if hs[i] > pivs[-1][1]: pivs[-1] = [i, hs[i], "H"]
            else:
                pivs.append([i, hs[i], "H"])
        elif lo:
            if pivs and pivs[-1][2] == "L":
                if ls[i] < pivs[-1][1]: pivs[-1] = [i, ls[i], "L"]
            else:
                pivs.append([i, ls[i], "L"])
    fib_tb = None
    if len(pivs) >= 3:
        (_, a, ta), (_, b, tb), (_, c, tc) = pivs[-3], pivs[-2], pivs[-1]
        wave = abs(b - a)
        d = 1 if (ta, tb, tc) == ("L", "H", "L") else (-1 if (ta, tb, tc) == ("H", "L", "H") else 0)
        if wave > 0 and d:
            lv = []
            for r in (0.618, 1.0, 1.272, 1.618, 2.618):
                p = c + d * wave * r
                if p > 0:
                    lv.append({"r": r, "p": p})
                    if r in (1.0, 1.272, 1.618):
                        A(p, 3.0 if r == 1.618 else 2.4, "추세 %g" % r)
            fib_tb = {"dir": d, "levels": lv}
    for p in sh[-4:]:
        A(p, 2.2, "파동고")
    for p in sl[-4:]:
        A(p, 2.2, "파동저")
    # 매물대(VPVR) — 최근 120봉 종가 분포 20칸 + POC/VAH/VAL
    B = 20; bv = [0.0] * B
    for i in range(max(0, n - 120), n):
        bv[min(B - 1, max(0, int((cl[i] - flo) / frng * B)))] += vol[i]
    mx = max(bv) or 1.0; tot = sum(bv) or 1.0
    pc = bv.index(mx); vlo = vhi = pc; acc = bv[pc]
    while acc < tot * 0.7 and (vlo > 0 or vhi < B - 1):
        up = bv[vhi + 1] if vhi < B - 1 else -1.0
        dn = bv[vlo - 1] if vlo > 0 else -1.0
        if up >= dn and vhi < B - 1:
            vhi += 1; acc += bv[vhi]
        elif vlo > 0:
            vlo -= 1; acc += bv[vlo]
        else:
            break
    vp = {"poc": flo + (pc + 0.5) / B * (fhi - flo), "vah": flo + (vhi + 1.0) / B * (fhi - flo), "val": flo + vlo / B * (fhi - flo)}
    for i in range(B):
        if bv[i] >= mx * 0.65:
            A(flo + (i + 0.5) / B * (fhi - flo), 2.5, "매물")
    # 전고/전저(최근 96봉, 직전 봉 제외) · 시가(24봉 전) · VWAP · 라운드
    a0 = min(n, 96)
    A(max(hs[n - a0:n - 1]), 0.9, "전고"); A(min(ls[n - a0:n - 1]), 0.9, "전저")
    A(op[n - min(n, 24)], 0.7, "시가")
    vv = sum(vol)
    A((sum((hs[i] + ls[i] + cl[i]) / 3 * vol[i] for i in range(n)) / vv) if vv > 0 else cl[-1], 0.9, "VWAP")
    _m = mult if (mult and mult > 0) else 1.0
    _d0 = last * _m
    mag = 10.0 ** (3 if _d0 >= 10000 else (2 if _d0 >= 1000 else (1 if _d0 >= 100 else (0 if _d0 >= 10 else (-1 if _d0 >= 1 else -2)))))
    r0 = math.floor(_d0 / mag) * mag / _m
    A(r0, 0.7, "라운드"); A(r0 + mag / _m, 0.7, "라운드")
    # 코인만: 청산 자석(큰 돈이 강제청산당하기 쉬운 자리 — 가격이 쓸렸다 반등·슈팅 나오는 참고 자리)
    if is_coin and liq_prices:
        for lp in liq_prices:
            try:
                A(float(lp), _KZ_LIQ_W, "청산")
            except Exception:
                pass
    C.sort(key=lambda z: z["p"])
    mg = []
    for z in C:
        q = mg[-1] if mg else None
        if q and abs(z["p"] - q["p"]) / last < _KZ_MERGE:
            tw = q["w"] + z["w"]
            q["p"] = (q["p"] * q["w"] + z["p"] * z["w"]) / tw
            q["pMin"] = min(q["pMin"], z["p"]); q["pMax"] = max(q["pMax"], z["p"]); q["w"] = tw
            if z["tag"] not in q["tags"]:
                q["tags"].append(z["tag"])
        else:
            pad = z["p"] * _KZ_PAD
            mg.append({"p": z["p"], "pMin": z["p"] - pad, "pMax": z["p"] + pad, "w": z["w"], "tags": [z["tag"]]})
    mains = [z for z in mg if len(z["tags"]) >= 2 or z["w"] >= 1.5]

    def Z(q, lb, sd):
        h = len(q["tags"])
        return {"label": lb, "side": sd, "p": q["p"], "pMin": q["pMin"], "pMax": q["pMax"], "w": round(float(q["w"]), 2),
                "hits": h, "stars": "★★" if h >= 3 else ("★" if h == 2 else ""), "tags": list(q["tags"])}

    rs = sorted([z for z in mains if z["p"] > last * 1.0015], key=lambda z: z["p"])[:6]
    ss = sorted([z for z in mains if z["p"] < last * 0.9985], key=lambda z: -z["p"])[:6]
    out["zones"] = [Z(z, "천장%d" % (i + 1), "R") for i, z in enumerate(rs)] + [Z(z, "바닥%d" % (i + 1), "S") for i, z in enumerate(ss)]
    out["vp"] = vp; out["fib_tb"] = fib_tb; out["price"] = last
    return out


def _kz_disp(kz, mult):
    """원 통화 존 목록 → 표시 통화(mult) 사본."""
    m = mult if (mult and mult > 0) else 1.0
    f = lambda v: round(float(v) * m, 4 if abs(float(v) * m) < 1000 else 2)
    return [dict(z, p=f(z["p"]), pMin=f(z["pMin"]), pMax=f(z["pMax"])) for z in ((kz or {}).get("zones") or [])]


def calc_key_zones(cs, is_coin=False, liq_prices=None, mult=1.0):
    """차트 탭 keyZones(천장1~6 / 바닥1~6)와 같은 계산을 돌려준다(가격 = mult 적용 표시 통화).
    코인이면 liq_prices(위·아래 청산 자석, 원 통화)도 참고 요인에 넣는다."""
    m = mult if (mult and mult > 0) else 1.0
    kz = _key_zones_raw(cs, is_coin, liq_prices, m)
    f = lambda v: round(float(v) * m, 4 if abs(float(v) * m) < 1000 else 2)
    return {"zones": _kz_disp(kz, m), "vp": ({k: f(v) for k, v in kz["vp"].items()} if kz.get("vp") else None),
            "price": f(kz.get("price") or 0)}


def _kz_atr(cs):
    """해당 봉의 ATR(14) — 손절을 지지 경계(벽) 바로 너머로 밀어 둘 여백."""
    if not cs or len(cs) < 17:
        return None
    try:
        return calc_atr(np.array([float(c["h"]) for c in cs]), np.array([float(c["l"]) for c in cs]),
                        np.array([float(c["c"]) for c in cs]), 14)
    except Exception:
        return None


def _kz_pick_support(zones, near_p, tol=_KZ_SNAP_TOL, below_p=None, hits_min=2):
    """near_p ±tol 안의 바닥(S) 중 ★/★★(겹침 2개↑)를 겹침 수 → 가까운 순으로. below_p보다 낮은 것만."""
    best = None; bk = None
    try: near_p = float(near_p)
    except Exception: return None
    if near_p <= 0: return None
    for z in zones or []:
        p = float(z.get("p") or 0); h = int(z.get("hits") or 0)
        if z.get("side") != "S" or p <= 0 or h < hits_min or abs(p - near_p) / near_p > tol or (below_p is not None and p >= below_p):
            continue
        k = (h, -abs(p - near_p) / near_p)
        if bk is None or k > bk: bk = k; best = z
    return best


def _kz_wall_stop(zone, atr_u, atr_k=0.25):
    """바닥 존의 아래쪽 경계(pMin) 바로 너머 + ATR 여백."""
    return float(zone.get("pMin") or (float(zone.get("p") or 0) * (1.0 - _KZ_PAD))) - max(0.0, float(atr_u or 0.0)) * atr_k


def _kz_clamp(v, lo, hi):
    return min(hi, max(lo, v))


def _kz_res_cands(zones, fib_ref=None, liq_up_u=None, is_coin=False, min_p=0.0):
    """목표가 후보: 천장(저항) 존 + 추세기반 피보·피보 확산(1.0·1.272·1.618) + (코인) 위 청산 자석."""
    out = []
    for z in zones or []:
        if z.get("side") == "R" and float(z.get("p") or 0) > min_p:
            out.append({"p": float(z["p"]), "name": str(z.get("stars") or "") + str(z.get("label") or "천장"), "tags": list(z.get("tags") or [])})
    if isinstance(fib_ref, dict):
        for key, role, pre in (("extension", "target_up", "피보 확장 "), ("retracement", "resistance", "피보 되돌림 ")):
            for x in (fib_ref.get(key) or []):
                rt = round(float(x.get("ratio") or 0), 3); px = float(x.get("price_raw") or 0)
                if str(x.get("role") or "") == role and px > min_p and rt in (0.382, 0.5, 0.618, 1.0, 1.272, 1.618):
                    out.append({"p": px, "name": pre + ("%g" % rt)})
    if is_coin and liq_up_u and float(liq_up_u) > min_p:
        out.append({"p": float(liq_up_u), "name": "위 청산 자석", "tags": ["청산"]})
    out.sort(key=lambda x: x["p"])
    return out


def _kz_aim_target(tv, cands, lo, hi, tol=0.06):
    """목표가 tv 근처(±tol, lo~hi 안)의 저항·피보·청산 자석 후보 중 가장 가까운 것으로 맞춘다."""
    pool = [c for c in cands if lo <= c["p"] <= hi]
    if not pool:
        return tv, None
    best = min(pool, key=lambda c: abs(c["p"] - tv))
    return (float(best["p"]), best) if abs(best["p"] - tv) / max(tv, 1e-9) <= tol else (tv, None)


def _kz_lnode(node, mult):
    if not node:
        return None
    nm = str(node.get("name") or node.get("label") or "")
    st = str(node.get("stars") or "") or ("★★" if nm.startswith("★★") else ("★" if nm.startswith("★") else ""))
    v = float(node.get("p") or 0) * (mult or 1)
    return {"label": nm.replace("★", ""), "stars": st, "p": round(v, 4 if abs(v) < 1000 else 2), "tags": list(node.get("tags") or [])}


def _kz_link(zctx, mult, **kw):
    d = {"tf": (zctx or {}).get("tf")}
    for k, v in kw.items():
        d[k] = _kz_lnode(v, mult)
    return d


def _kz_znode(pairs):
    """[(존, '1차'), ...] → ' · ★★바닥1 바닥에 1차 맞춤' 근거 문구."""
    return "".join(" · " + str(z.get("stars") or "") + str(z["label"]) + " 바닥에 " + nm + " 맞춤" for z, nm in pairs if z is not None)


def _kz_tnote(zs):
    return "".join(" · 목표%d = %s" % (i + 1, str(z.get("name") or "")) for i, z in enumerate(zs) if z is not None)


def _kz_ctx(cs, is_coin, liq_list, tf, liq_up=None, liq_dn=None, mult=1.0):
    return {"kz": _key_zones_raw(cs, is_coin, liq_list, mult), "atr": _kz_atr(cs), "liq_up": liq_up, "liq_dn": liq_dn, "tf": tf}


def _kz_attach(plan, zctx, mult, link):
    """모드 응답에 key_zones(표시 통화)·zone_link(어느 바닥/천장에 맞췄는지) 기록."""
    zs = _kz_disp((zctx or {}).get("kz"), mult)
    if zs:
        plan["key_zones"] = zs
    plan["zone_link"] = link
    return plan


def _kz_star_count(kzs, price, tol=0.015):
    """핵심 지지(key_zones · side 'S') 중 가격 근처(±tol) 바닥 별표(★/★★) 최대 개수."""
    try:
        p0 = float(price or 0)
    except Exception:
        return 0
    if p0 <= 0:
        return 0
    best = 0
    for kz in (kzs or []):
        if not isinstance(kz, dict) or kz.get("side") != "S":
            continue
        try:
            p = float(kz.get("p") or 0)
        except Exception:
            continue
        if p <= 0:
            continue
        if abs(p - p0) / p0 <= tol:
            best = max(best, str(kz.get("stars") or "").count("★"))
    return best


def _attach_star_recs(modes, easy_signals, cur_price):
    """⭐ 추천 배지(2026-12-27) — 🎯 매수존·목표가 카드에서 매수존·손절가·익절 목표가 중 가장 알맞은 한 곳씩.
    - 매수존: 추세 강하고 1차 유효 → 1차 타점 / 현재가가 1차 아래거나 하락압력·바닥 별표가 2차에 더 강하면 2차 타점
    - 손절가: 분할 매수(2차 존재)에는 꼬리 털림 방어용 분할 손절 / 1차 단독이면 1차 손절
    - 목표가: 추세 힘·상승확률 높으면(강세·60%↑) 2차 목표가 / 보통이거나 저항이 가까우면 1차 목표가
    """
    es = easy_signals or {}
    sum_map = {"day": es.get("summary_short"), "day_fast": es.get("summary_fast_day"), "swing": es.get("summary_swing"), "long": es.get("summary_long")}
    seen = set()
    for mk in ("day", "day_fast", "swing", "long"):
        m = (modes or {}).get(mk)
        if not isinstance(m, dict) or id(m) in seen:
            continue
        seen.add(id(m))
        z = m.get("zones") or {}
        summ = sum_map.get(mk) or {}
        try:
            pct = float(summ.get("pct")) if summ.get("pct") is not None else None
        except Exception:
            pct = None
        stype = str(summ.get("type") or "")
        chop = bool(summ.get("chop"))
        chase = bool(summ.get("chase_block"))
        split = bool(m.get("split"))
        try:
            cur = float(cur_price or 0)
        except Exception:
            cur = 0.0
        try:
            buy1 = float(z.get("buy1" if split else "entry") or 0) or None
            buy2 = float(z.get("buy2") or 0) or None
        except Exception:
            buy1 = buy2 = None
        kzs = m.get("key_zones") or []
        star1 = _kz_star_count(kzs, buy1) if buy1 else 0
        star2 = _kz_star_count(kzs, buy2) if buy2 else 0
        strong = (stype == "bull") and (pct is None or pct >= 60) and (not chop) and (not chase)

        # 1) 매수존
        if buy1 is None and buy2:
            rec_buy, buy_why = "buy2", "1차 타점이 없어 2차가 첫 자리예요"
        elif buy2 is None:
            rec_buy, buy_why = "buy1", "1차 타점 하나로 충분한 자리예요"
        elif cur and buy1 and cur < buy1 * 0.998:
            rec_buy, buy_why = "buy2", "지금 가격이 이미 1차 타점 아래라 2차가 현실적인 자리예요"
        elif star2 > star1 and star2 >= 1:
            rec_buy, buy_why = "buy2", "2차 자리에 바닥 별표(%s)가 더 강하게 겹쳐요" % ("★" * star2)
        elif strong:
            rec_buy = "buy1"
            buy_why = ("추세가 강해요(상승확률 %d%%) · 1차 타점이 바로 유효한 자리예요" % int(round(pct))) if pct is not None else "추세가 강해요 · 1차 타점이 바로 유효한 자리예요"
        elif stype == "bear" or chop or (pct is not None and pct < 50):
            rec_buy, buy_why = "buy2", "하락 압력·횡보라 2차까지 나눠 모으는 자리예요"
        else:
            rec_buy, buy_why = "buy1", "1차 타점이 가장 가까운 유효 자리예요"

        # 2) 손절가
        if split:
            if buy2 is not None and z.get("stop") is not None:
                rec_stop, stop_why = "stop2", "2차까지 나눠 살 때는 꼬리 털림을 막아 주는 나눠 샀을 때 손절가가 안전해요"
            elif z.get("stop1") is not None:
                rec_stop, stop_why = "stop1", "1차만 샀다면 1차 손절가에서 짧게 정리해요"
            else:
                rec_stop, stop_why = "stop", "손절 기준 하나만 있어요"
        else:
            if buy2 is not None and z.get("stop2") is not None:
                rec_stop, stop_why = "stop2", "2차까지 나눠 산 기준 · 꼬리에 털리지 않는 분할 손절가예요"
            elif z.get("stop1") is not None:
                rec_stop, stop_why = "stop1", "1차 타점 하나만 산 기준 손절가예요"
            else:
                rec_stop, stop_why = "stop", "손절가 하나만 있어요"

        # 3) 익절 목표가
        try:
            tp1 = float(z.get("sc1") or z.get("tp1") or z.get("tp") or 0) or None
            tp2 = float(z.get("sc2") or z.get("tp2") or 0) or None
        except Exception:
            tp1 = tp2 = None
        near_res = None
        if cur and tp1:
            for kz in kzs:
                if not isinstance(kz, dict) or kz.get("side") != "R" or not kz.get("stars"):
                    continue
                try:
                    kp = float(kz.get("p") or 0)
                except Exception:
                    continue
                if cur < kp <= tp1 * 1.03:
                    near_res = kz
                    break
        strong_tp = (stype == "bull") and (pct is not None) and (pct >= 60) and (not chop)
        if tp2 is not None and strong_tp and near_res is None:
            rec_tp, tp_why = "tp2", "추세 힘·상승확률(%d%%)이 높아 2차 목표가까지 노려볼 만해요" % int(round(pct))
        elif tp1 is not None:
            if near_res is not None:
                rec_tp, tp_why = "tp1", "가까운 저항(%s ★)이 먼저 막아서 1차 목표가부터 챙기는 게 좋아요" % str(near_res.get("label") or "저항")
            elif not strong_tp:
                rec_tp, tp_why = "tp1", "보통 흐름이라 1차 목표가부터 차근차근 챙기는 게 좋아요"
            else:
                rec_tp, tp_why = "tp1", "1차 목표가가 가까운 목표예요"
        else:
            rec_tp, tp_why = ("tp2", "") if tp2 is not None else ("tp1", "")
        m["rec"] = {"buy": rec_buy, "buy_why": buy_why, "stop": rec_stop, "stop_why": stop_why,
                   "tp": rec_tp, "tp_why": tp_why, "pct": int(round(pct)) if pct is not None else None}
    return modes


def build_tight_short_plan(
    trend_cs: List[Dict[str, Any]],
    entry_cs: List[Dict[str, Any]],
    c1h: List[Dict[str, Any]],
    c4h: List[Dict[str, Any]],
    mult: float,
    cur_price: float,
    fmt_fn,
    is_down: bool,
    is_scalp: bool,
    usdt_tone: str = "neu",
    is_coin: bool = False,
    dxy_tone: str = "neu",
    max_entry_u: float = 0.0,
    fib_ref: Optional[Dict[str, Any]] = None,
    zctx: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    # 1) Moving average trend vs counter-trend filter
    # 초단타(5분봉)·단타(15분봉)는 반응이 빠른 EMA, 스윙·장기(일·주·월봉)는 SMA(sma) 사용
    ref_cs = entry_cs if (is_scalp and len(entry_cs) >= 60) else (trend_cs if len(trend_cs) >= 60 else c1h)
    closes_ref = np.array([c["c"] for c in ref_cs], dtype=float)
    ma20_arr = ema(closes_ref, 20)
    ma60_arr = ema(closes_ref, 60)
    ma20 = float(ma20_arr[-1]) if len(ma20_arr) > 0 and not np.isnan(ma20_arr[-1]) else None
    ma60 = float(ma60_arr[-1]) if len(ma60_arr) > 0 and not np.isnan(ma60_arr[-1]) else None
    is_uptrend_ma = (ma20 is not None and ma60 is not None and cur_price >= ma20 and ma20 >= ma60)
    is_counter_ma = (ma20 is not None and ma60 is not None and cur_price < ma60)

    # 2) Wave Fibonacci retracement (0.382 / 0.5 / 0.618) on 5m (scalp) or 15m (short)
    wave_src = entry_cs[-48:] if (is_scalp and len(entry_cs) >= 30) else trend_cs[-48:]
    if len(wave_src) < 12:
        wave_src = ref_cs[-30:]
    hi_u = max(c["h"] for c in wave_src)
    lo_u = min(c["l"] for c in wave_src)
    if hi_u <= lo_u:
        hi_u = cur_price * 1.01
        lo_u = cur_price * 0.99
    span = hi_u - lo_u
    fib382 = hi_u - span * 0.382
    fib500 = hi_u - span * 0.500
    fib618 = hi_u - span * 0.618
    fib786 = hi_u - span * 0.786

    # Pick Fib support based on trend + USDT.D(코인) / DXY 달러인덱스(주식) filter
    need_deep = is_counter_ma or (is_coin and usdt_tone == "bear") or ((not is_coin) and dxy_tone == "bear")
    if not need_deep and cur_price >= fib382:
        entry_u = fib382
        fib_lbl = "얕은 눌림 지지"
    elif not need_deep and cur_price >= fib500:
        entry_u = fib500
        fib_lbl = "중간 눌림 지지"
    else:
        entry_u = min(fib618, cur_price * 0.995) if cur_price > fib618 else fib618
        fib_lbl = "깊은 눌림 지지"

    # Keep entry realistic (not above current price)
    if entry_u >= cur_price:
        entry_u = fib500 if fib500 < cur_price else (fib618 if fib618 < cur_price else cur_price * 0.995)
        fib_lbl = "중간 눌림 지지" if entry_u == fib500 else "깊은 눌림 지지"

    # Cap day entry so its upper bound never exceeds scalp's upper bound
    entry_buf = 0.0035 if is_scalp else 0.006
    if not is_scalp and max_entry_u > 0 and entry_u * (1.0 + entry_buf) > max_entry_u:
        entry_u = max_entry_u / (1.0 + entry_buf)

    # 🔗 핵심 지지·저항 연동: 기존 타점 ±1.5% 안에 ★/★★ 바닥(바닥1~6)이 있으면 그 벽으로 타점을 끌어당긴다
    #    (코인은 아래 청산 자석이 근접하면 한 번 쓸고 반등하는 자리로 참고)
    zc = zctx or {}
    zzones = (zc.get("kz") or {}).get("zones") or []
    zone_entry = None
    zone_entry_liq = False
    if zzones:
        _zk = _kz_pick_support(zzones, entry_u, tol=_KZ_SNAP_TOL, below_p=cur_price * 0.9985)
        if _zk is not None:
            entry_u = float(_zk["p"]); zone_entry = _zk
    if zone_entry is None and is_coin and zc.get("liq_dn"):
        _ld = float(zc["liq_dn"])
        if _ld > 0 and abs(_ld - entry_u) / entry_u <= _KZ_SNAP_TOL and _ld < cur_price * 0.9985:
            entry_u = _ld; zone_entry_liq = True

    # Enforce realistic stop distance for spot (coin vs stock, scalp vs day)
    if is_coin:
        min_sl, max_sl = (0.008, 0.015) if is_scalp else (0.018, 0.030)
        rr = 1.4 if is_scalp else 2.3
    else:
        min_sl, max_sl = (0.010, 0.015) if is_scalp else (0.025, 0.040)
        rr = 1.5 if is_scalp else 2.2

    if zone_entry is not None or zone_entry_liq:
        # 바닥 존 아래쪽 경계(pMin) 바로 너머(+ATR 여백)로 잡되, 모드별 안전 손절 상·하한 안으로 클램프
        # (아래 청산 자석에 쓸고 반등한 자리라면 자석 바로 아래 + ATR 여백)
        _wall = _kz_wall_stop(zone_entry, zc.get("atr")) if zone_entry is not None else (float(zc["liq_dn"]) - max(0.0, float(zc.get("atr") or 0.0)) * 0.30)
        stop_u = _kz_clamp(_wall, entry_u * (1.0 - max_sl), entry_u * (1.0 - min_sl))
        sl_dist = entry_u - stop_u
    else:
        stop_u = min(fib786, entry_u * (1.0 - min_sl))
        stop_u = max(stop_u, entry_u * (1.0 - max_sl))
        sl_dist = max(entry_u * min_sl, entry_u - stop_u)
        stop_u = entry_u - sl_dist

    # Target: RR-based target capped/guided by Fib resistance or swing high
    rr_tp = entry_u + sl_dist * rr
    if is_counter_ma:
        fib_res = fib382 if fib382 > entry_u * 1.008 else hi_u
        tp_u = min(rr_tp, fib_res) if fib_res > entry_u + sl_dist * 1.1 else rr_tp
    else:
        tp_u = max(rr_tp, min(hi_u, entry_u + sl_dist * (rr + 0.3)))

    # 3점 추세 기반 확장 피보나치 참고
    #  - 상승 추세: 1.272배 확장 목표가 현실적인 범위(손절폭×(rr+1.5), 현재가 +18% 이내)면 목표가를 거기까지 열어준다
    #  - 하락 추세: 일반 되돌림 0.382/0.5 반등 저항이 바로 위에서 가로막으면 그 선을 목표가 상한으로 삼는다
    fib_bits: List[str] = []
    ftr_s, fr_s, fe_s = _fib_ref_maps(fib_ref)
    if ftr_s == "up" and fe_s.get(1.272, 0) > 0:
        e10_s, e1272_s = fe_s.get(1.0, 0), fe_s.get(1.272, 0)
        cap_u = min(entry_u + sl_dist * (rr + 1.5), cur_price * 1.18)
        if e1272_s > tp_u and cap_u > tp_u:
            cand_u = min(e1272_s, cap_u)
            if cand_u > tp_u * 1.03:
                tp_u = cand_u
        tgt_bits = [f"{n_i}차 {_fib_ref_txt(v_f, mult, fmt_fn, is_coin)}" for n_i, v_f in ((1, e10_s), (2, e1272_s)) if v_f > 0]
        if tgt_bits:
            fib_bits.append("추가 상승 목표 " + " · ".join(tgt_bits))
    elif ftr_s == "down":
        res_cands = sorted(v for r_s, v in fr_s.items() if r_s in (0.382, 0.5) and v > entry_u * 1.004)
        if res_cands:
            rn_s = res_cands[0]
            if rn_s > entry_u + sl_dist * 1.1 and tp_u > rn_s:
                tp_u = rn_s
            fib_bits.append(f"1차 반등 저항 {_fib_ref_txt(rn_s, mult, fmt_fn, is_coin)}")
        if fe_s.get(1.0, 0) > 0:
            fib_bits.append(f"아래 목표 {_fib_ref_txt(fe_s[1.0], mult, fmt_fn, is_coin)}")

    # 🔗 목표가 = 다음 저항(천장1~6) + 추세기반 피보 + 피보 확산 + (코인) 위 청산 자석 중 가까운 자리에 맞춤
    zone_tp = None
    if zzones or (is_coin and zc.get("liq_up")):
        _rc = _kz_res_cands(zzones, fib_ref, zc.get("liq_up"), is_coin, min_p=entry_u * 1.001)
        _lo = entry_u + sl_dist * (1.0 if is_counter_ma else max(1.1, rr * 0.8))
        _hi = (max(tp_u * 1.06, entry_u + sl_dist * 1.2) if is_counter_ma
               else min(entry_u + sl_dist * (rr + 1.8), cur_price * 1.20))
        tp_u, zone_tp = _kz_aim_target(tp_u, _rc, _lo, _hi, tol=0.06)
    actual_stop_pct = (stop_u - entry_u) / entry_u * 100.0
    actual_tp_pct = (tp_u - entry_u) / entry_u * 100.0
    if zone_entry is not None:
        fib_bits.append("타점 = " + str(zone_entry.get("stars") or "") + str(zone_entry["label"]) + " 바닥 지지")
    elif zone_entry_liq:
        fib_bits.append("타점 = 아래 청산 자석(한 번 쓸고 반등하는 자리)")
    if zone_tp is not None:
        fib_bits.append("목표 = " + str(zone_tp.get("name") or ""))

    # 3) 5m / 15m / 1H / 4H RSI divergence & MACD cross summary
    tf_notes = []
    for lbl, cs in (("5m", entry_cs), ("15m", trend_cs), ("1H", c1h), ("4H", c4h)):
        if len(cs) < 35:
            continue
        r_det = detect_easy_power_signals(cs)
        m_det = calc_easy_trend(np.array([c["c"] for c in cs], dtype=float))
        pts = []
        if r_det.get("type") == "bull":
            pts.append("RSI↑")
        elif r_det.get("type") == "bear":
            pts.append("RSI↓")
        if m_det.get("type") == "bull":
            pts.append("MACD↑")
        elif m_det.get("type") == "bear":
            pts.append("MACD↓")
        if pts:
            tf_notes.append(f"{lbl}({'·'.join(pts)})")

    ma_txt = "빠른 이평선 정배열(추세)" if is_uptrend_ma else ("빠른 이평선 역배열(역추세 주의)" if is_counter_ma else "빠른 이평선 혼조")
    tone_txt = ""
    if is_coin:
        tone_txt = " · 테더↓(유리)" if usdt_tone == "bull" else (" · 테더↑(보수적 0.618)" if usdt_tone == "bear" else " · 테더 중립")
    else:
        tone_txt = " · 달러↓(유리)" if dxy_tone == "bull" else (" · 달러↑(보수적 0.618)" if dxy_tone == "bear" else " · 달러 중립")

    sig_txt = " ".join(tf_notes[:3]) if tf_notes else "5m·15m·1H·4H 대기"
    basis_str = f"{ma_txt}{tone_txt} | {sig_txt}"
    if fib_bits:
        basis_str = basis_str + " | " + " · ".join(fib_bits)

    def _p(u: float) -> str:
        if is_coin and mult > 0:
            return f"{fmt_krw_str(u * mult)}\n({fmt_usd_str(u)})"
        return fmt_fn(u * mult)

    mode_note = (
        "5분봉 기준 · 보통 30분~4시간 안에 끝내세요! (주식은 오늘 장 끝나기 전 꼭 정리 · 손절가 오면 바로 자르기)"
        if is_scalp else
        "15분봉 기준 · 보통 반나절~3일 안에 끝내세요! (일주일 넘기면 정리 권장 · 손절가만 꼭 지키기)"
    )

    entry_buf = 0.0035 if is_scalp else 0.006
    entry_lo = entry_u * (1.0 - entry_buf)
    entry_hi = entry_u * (1.0 + entry_buf)
    tp_buf = 0.008 if is_scalp else 0.015
    min_tp_lo = entry_hi * (1.003 if is_scalp else 1.006)
    tp_lo = max(tp_u * (1 - tp_buf), min_tp_lo)
    tp_hi = max(tp_u * (1 + tp_buf), tp_lo * (1.008 if is_scalp else 1.015))

    # 📐 피보나치를 타점 안으로: 1차 진입가·목표가가 일반 되돌림/3점 확장 피보와 겹치는지 표시
    entry_fib_tag = _fib_overlap_paren(fib_ref, entry_u)
    # 1차 진입 아래·손절선 위에 의미 있는 지지(피보·15분봉 저점·15분 이평선)가 있고
    # 1차↔2차 중심가 간격이 0.7% 이상 벌어질 때만 1차(50%)·2차(50%) 분할 타점으로 나눈다.
    # (0.7% 미만으로 붙어 있으면 억지로 쪼개지 않고 1차 한 번으로 깔끔하게 표시)
    buy2_u = None
    buy2_lbl = None
    b2_cands = [c["price_raw"] for c in _fib_support_below(fib_ref)]
    if not is_scalp:
        try:
            for pv in zigzag_pivots(trend_cs[-90:], 0.015):
                if pv.get("type") == "L":
                    b2_cands.append(float(pv.get("price") or 0))
            if trend_cs:
                b2_cands.append(min(float(c["l"]) for c in trend_cs[-20:]))
        except Exception:
            pass
        for v in (ma20, ma60):
            if v:
                b2_cands.append(float(v))
    b2_ok = []
    for px in b2_cands:
        if not (stop_u * 1.0015 < px <= entry_u * (1.0 - 0.007)):
            continue
        if any(abs(px - p0) / max(px, 1e-9) < 0.003 for p0 in b2_ok):
            continue
        b2_ok.append(px)
    zone_b2 = None
    if b2_ok:
        b2_ok.sort(reverse=True)
        buy2_u = b2_ok[0]
        buy2_lbl = "2차 타점(50%)"
        # 🔗 기존 2차 타점 ±1.5% 안에 ★/★★ 바닥이 있으면 그 벽을 향해 끌어당긴다
        if zzones:
            _zb2 = _kz_pick_support(zzones, buy2_u, tol=_KZ_SNAP_TOL, below_p=entry_u * 0.993)
            if _zb2 is not None:
                buy2_u = float(_zb2["p"]); zone_b2 = _zb2
    out_plan = {
        "split": False,
        "mode_note": mode_note,
        "basis": basis_str,
        "entry": _fmt_range(entry_lo, entry_hi, mult, fmt_fn, is_coin),
        "entry_lbl": "1차 타점",
        "stop": f"{_p(stop_u)}\n(약 {actual_stop_pct:.1f}% · 고정)",
        "target": f"{_fmt_range(tp_lo, tp_hi, mult, fmt_fn, is_coin)}\n(+{actual_tp_pct:.1f}%)",
        "warn": None,
        "zones": {
            "entry": entry_u * mult,
            "entry_min": entry_lo * mult,
            "entry_max": entry_hi * mult,
            "stop": stop_u * mult,
            "tp": tp_u * mult,
        },
    }
    if buy2_u:
        # 🛡️ 1차만 샀을 때는 고정 손절가에서 짧게 자르고, 1·2차 나눠 샀을 때는 2차 지지 아래 최종 손절선
        b2_lo = max(buy2_u * (1.0 - entry_buf), stop_u * 1.002)
        b2_hi = min(buy2_u * (1.0 + entry_buf), entry_lo * 0.999)
        stop2_u = buy2_u * (1.0 - min_sl)
        if zone_b2 is not None and zc.get("atr"):
            # 2차 타점이 바닥에 걸쳤으면 그 벽 바로 너머로 손절(안전 상·하한 안)
            stop2_u = _kz_clamp(_kz_wall_stop(zone_b2, zc.get("atr")), buy2_u * (1.0 - max_sl), buy2_u * (1.0 - min_sl))
        stop2_pct = (stop2_u - entry_u) / entry_u * 100.0
        _kz_attach(out_plan, zc, mult, _kz_link(zc, mult, entry=zone_entry, buy2=zone_b2, stop=zone_entry, tp=zone_tp))
        out_plan["entry_lbl"] = "1차 타점(50%)"
        out_plan["buy2"] = _fmt_range(b2_lo, b2_hi, mult, fmt_fn, is_coin)
        out_plan["buy2_lbl"] = buy2_lbl
        out_plan["zones"]["buy2"] = buy2_u * mult
        out_plan["zones"]["stop1"] = stop_u * mult
        out_plan["zones"]["stop2"] = stop2_u * mult
        out_plan["stop1"] = f"{_p(stop_u)}\n(약 {actual_stop_pct:.1f}% · 1차 타점 이탈 시)"
        out_plan["stop2"] = f"{_p(stop2_u)}\n(약 {stop2_pct:.1f}% · 2차 지지 이탈 시 · 1차 대비)"
    if "zone_link" not in out_plan:
        _kz_attach(out_plan, zc, mult, _kz_link(zc, mult, entry=zone_entry, buy2=None, stop=zone_entry, tp=zone_tp))
    return out_plan


def _log_or_lin_fib(hi: float, lo: float, ratio: float, up: bool, use_log: bool) -> float:
    if use_log and lo > 0 and hi > lo:
        l_hi, l_lo = math.log(hi), math.log(lo)
        val = (l_hi - (l_hi - l_lo) * ratio) if up else (l_lo + (l_hi - l_lo) * ratio)
        return math.exp(val)
    span = max(1e-9, hi - lo)
    return (hi - span * ratio) if up else (lo + span * ratio)


def _fmt_range(lo_u: float, hi_u: float, mult: float, fmt_fn, is_coin: bool) -> str:
    if is_coin and mult > 0:
        return f"{fmt_krw_str(lo_u * mult)} ~ {fmt_krw_str(hi_u * mult)}\n({fmt_usd_str(lo_u)} ~ {fmt_usd_str(hi_u)})"
    return f"{fmt_fn(lo_u * mult)} ~ {fmt_fn(hi_u * mult)}"


def build_swing_plan(d_cs: List[Dict[str, Any]], c4h: List[Dict[str, Any]], mult: float, cur_price: float, fmt_fn, wave_d: Dict[str, Any], is_coin: bool = True, dxy_tone: str = "neu", fib_ref: Optional[Dict[str, Any]] = None, zctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """1~4주 스윙 전용 타점 (일봉·4시간봉 파동 + 피보나치 기준)."""
    sub = d_cs[-90:] if len(d_cs) >= 30 else (c4h[-120:] if len(c4h) >= 30 else d_cs)
    hi = max(float(c["h"]) for c in sub)
    lo = min(float(c["l"]) for c in sub)
    use_log = (lo > 0 and (hi / lo) >= 1.5)
    closes = [float(c["c"]) for c in d_cs]
    mas = [float(np.mean(closes[-n:])) for n in (20, 60) if len(closes) >= n]

    def _ma_tag(val: float) -> str:
        for m in mas:
            if abs(val - m) / max(1e-9, val) <= 0.03:
                return " · 이평선 겹침"
        return ""

    fib_name_map = {0.382: "일봉 얕은 조정 자리", 0.500: "일봉 중간 조정 자리", 0.618: "일봉 황금비율 자리", 0.786: "일봉 깊은 눌림 자리"}
    fibs = [
        (fib_name_map[r], _log_or_lin_fib(hi, lo, r, True, use_log))
        for r in (0.382, 0.500, 0.618, 0.786)
    ]
    below = sorted([(l, v) for l, v in fibs if v < cur_price * 0.99], key=lambda x: x[1], reverse=True)
    picked = []
    for l, v in below:
        # 1차(얕은·가까운 지지) → 2차(깊은·강한 지지): 3% 이상 떨어지면 다음 차수로 나눈다
        if not picked or v < picked[-1][1] * 0.97:
            picked.append((l + _ma_tag(v), v))
    if not picked:
        picked = [
            (f"1차 스윙 눌림 (-4%){_ma_tag(cur_price*0.96)}", cur_price * 0.96),
            (f"2차 스윙 눌림 (-9%){_ma_tag(cur_price*0.91)}", cur_price * 0.91),
        ]
    elif len(picked) == 1:
        # 피보 지지가 하나뿐이면 더 깊은 피보 지지(평소 3~12% 아래)를 2차 자리로 나눠 잡는다
        cur_b1 = picked[0][1]
        deep2 = None
        for c_f in _fib_support_below(fib_ref):
            if cur_b1 * 0.88 <= c_f["price_raw"] < cur_b1 * 0.97:
                deep2 = (f"2차 피보 지지 · {c_f['name']}", c_f["price_raw"])
                break
        if deep2:
            picked.append((deep2[0] + _ma_tag(deep2[1]), deep2[1]))
        else:
            v2 = picked[0][1] * 0.93
            picked.append((f"2차 스윙 지지 (-7%){_ma_tag(v2)}", v2))

    # 강달러(DXY bear): 주식 스윙 매수존을 한 단계 깊은 지지로 내려 잡는다 (코인의 테더↑ 보수적 0.618과 같은 취지)
    conservative = (not is_coin and dxy_tone == "bear")
    if conservative:
        if len(picked) >= 2:
            picked = picked[1:]
        while len(picked) < 2:
            vn = picked[-1][1] * 0.93
            picked.append((f"추가 스윙 지지 (-7%){_ma_tag(vn)}", vn))
        tidy = []
        for i, (l, v) in enumerate(picked):
            if i == 0:
                l = l.replace("1차 스윙 눌림", "스윙 눌림").replace("2차 스윙 지지", "깊은 스윙 지지")
            else:
                l = l.replace("2차 스윙 지지", "추가 스윙 지지")
            tidy.append((l, v))
        picked = tidy

    # 🔗 핵심 지지·저항 연동: 기존 1·2차 타점 ±1.5% 안에 ★/★★ 바닥(바닥1~6)이 있으면 그 벽으로 끌어당긴다
    zc = zctx or {}
    zzones = (zc.get("kz") or {}).get("zones") or []
    zone_b1 = zone_b2 = None
    if zzones:
        _pl = list(picked)
        _z1 = _kz_pick_support(zzones, _pl[0][1], tol=_KZ_SNAP_TOL, below_p=cur_price * 0.9985)
        if _z1 is not None:
            zone_b1 = _z1
            _pl[0] = (str(_pl[0][0]) + " · " + str(_z1.get("stars") or "") + str(_z1["label"]) + " 지지", float(_z1["p"]))
        _z2 = _kz_pick_support(zzones, _pl[1][1], tol=_KZ_SNAP_TOL, below_p=float(_pl[0][1]) * 0.985)
        if _z2 is not None:
            zone_b2 = _z2
            _pl[1] = (str(_pl[1][0]) + " · " + str(_z2.get("stars") or "") + str(_z2["label"]) + " 지지", float(_z2["p"]))
        picked = _pl
    b1_lbl, b1_v = picked[0]
    b2_lbl, b2_v = picked[1]
    st_v = b2_v * 0.94
    if zone_b2 is not None:
        # 마지막(2차) 바닥 벽 바로 너머 + ATR 여백 — 안전 범위(2차 매수존 -1.5% ~ -12%) 안
        st_v = _kz_clamp(_kz_wall_stop(zone_b2, zc.get("atr")), b2_v * 0.88, b2_v * 0.985)
    st_pct = (st_v - b1_v) / max(1e-9, b1_v) * 100.0
    rebound_mid = _log_or_lin_fib(hi, b2_v, 0.382, False, use_log)
    tg1 = max(b1_v * 1.10, rebound_mid)
    tg2 = max(tg1 * 1.12, hi * 0.97)
    tg1_src = ""
    tg2_src = ""
    # 3점 추세 기반 확장 피보나치 참고 — 상승 추세면 1.0/1.272배 확장 목표까지 1·2차 목표가를 열어준다(과도한 배율은 캡)
    fib_note = ""
    ftr_sw, fr_sw, fe_sw = _fib_ref_maps(fib_ref)
    if ftr_sw == "up":
        e10_sw, e1272_sw = fe_sw.get(1.0, 0), fe_sw.get(1.272, 0)
        if e10_sw > tg1 and e10_sw < tg2 * 0.95 and e10_sw <= cur_price * 1.35:
            tg1 = e10_sw
            tg1_src = "추가 반등 목표 자리"
        if e1272_sw > tg2:
            tg2 = max(tg2, min(e1272_sw, cur_price * 1.85))
            tg2_src = "한 단계 더 위 목표 자리"
        tg2 = max(tg2, tg1 * 1.12)
        fib_note = "추가 상승 목표 " + " · ".join(
            f"{n_i}차 {_fib_ref_txt(v_f, mult, fmt_fn, is_coin)}"
            for n_i, v_f in ((1, e10_sw), (2, e1272_sw)) if v_f > 0)
    elif ftr_sw == "down":
        r382_sw, r5_sw = fr_sw.get(0.382, 0), fr_sw.get(0.5, 0)
        fib_note = "반등 저항 " + " · ".join(
            f"{n_i}차 {_fib_ref_txt(v_f, mult, fmt_fn, is_coin)}"
            for n_i, v_f in ((1, r382_sw), (2, r5_sw)) if v_f > 0)
        if fe_sw.get(1.0, 0) > 0:
            fib_note += f" · 아래 목표 {_fib_ref_txt(fe_sw[1.0], mult, fmt_fn, is_coin)}"
    elif ftr_sw in ("up_leg", "down_leg"):
        fib_note = ("눌림 지지 " if ftr_sw == "up_leg" else "반등 저항 ") + " · ".join(
            f"{n_i}차 {_fib_ref_txt(fr_sw.get(k_f, 0), mult, fmt_fn, is_coin)}"
            for n_i, k_f in ((1, 0.382), (2, 0.618)) if fr_sw.get(k_f, 0) > 0)
    # 🔗 목표가 = 다음 천장(저항) + 추세기반 피보 + 피보 확산 + (코인) 위 청산 자석 중 가까운 자리
    zone_tp1 = zone_tp2 = None
    if zzones or (is_coin and zc.get("liq_up")):
        _rc = _kz_res_cands(zzones, fib_ref, zc.get("liq_up"), is_coin, min_p=b1_v * 1.02)
        tg1, zone_tp1 = _kz_aim_target(tg1, _rc, max(b1_v * 1.08, tg1 * 0.80), min(tg1 * 1.08, cur_price * 1.35), tol=0.08)
        tg2 = max(tg2, tg1 * 1.12)
        tg2, zone_tp2 = _kz_aim_target(tg2, _rc, max(tg1 * 1.10, tg2 * 0.82), max(tg2 * 1.08, cur_price * 1.85), tol=0.08)
        tg2 = max(tg2, tg1 * 1.12)
    p1 = (tg1 - b1_v) / max(1e-9, b1_v) * 100.0
    p2 = (tg2 - b1_v) / max(1e-9, b1_v) * 100.0
    # 📐 피보나치를 타점 안으로: 매수존·목표가가 일반 되돌림/3점 확장 피보와 겹치면 라벨에 표시
    b1_fib_tag = _fib_overlap_paren(fib_ref, b1_v)
    b2_fib_tag = _fib_overlap_paren(fib_ref, b2_v)
    # 🛡️ 1차 전용 손절가: 1차만 샀을 때 짧게 자르는 선 (1차 매수존 하단 아래 · 2차 매수존 위쪽 · 1차 기준 -2~3%)
    stop1_v = None
    if b2_v * 1.015 < b1_v * 0.985:
        stop1_v = max(b1_v * 0.97, b2_v * 1.015 * 1.005)
        if stop1_v >= b1_v * 0.985:
            stop1_v = None
    if stop1_v is not None and zone_b1 is not None:
        # 1차 바닥 벽 바로 너머 + ATR 여백 (기존 안전 범위: 1차 -3% ~ -1.5% 안)
        _w1 = _kz_wall_stop(zone_b1, zc.get("atr"))
        stop1_v = _kz_clamp(_w1, stop1_v, b1_v * 0.9849) if stop1_v < b1_v * 0.9849 else stop1_v
    stop1_pct = ((stop1_v - b1_v) / max(1e-9, b1_v) * 100.0) if stop1_v else 0.0
    sw_warn = "일봉 추세가 아직 조정 중이라 1~2차 분할과 손절선을 꼭 지켜 주세요." if wave_d.get("bias") != "bull" else None
    if conservative:
        cw = "달러가 강세라 매수존을 한 단계 깊은 지지로 낮춰 잡았어요. 서두르지 말고 나눠서 접근하세요."
        sw_warn = (cw + (" " + sw_warn if sw_warn else "")).strip()
    znote = _kz_znode([(zone_b1, "1차"), (zone_b2, "2차")]) + _kz_tnote([zone_tp1, zone_tp2])
    _sw_out = {
        "split": True,
        "basis": "일봉·4시간봉 흐름 + 피보나치 자리 (보통 1~4주 보유)" + (" · 💵 달러 강세 반영(매수존 한 단계 아래)" if conservative else "") + (" · " + fib_note if fib_note else "") + znote,
        "buy1": _fmt_range(b1_v * 0.985, b1_v * 1.015, mult, fmt_fn, is_coin),
        "buy1_lbl": "1차 타점",
        "buy2": _fmt_range(b2_v * 0.985, b2_v * 1.015, mult, fmt_fn, is_coin),
        "buy2_lbl": "2차 타점",
        "buy3": None, "buy3_lbl": None,
        "stop": f"{fmt_fn(st_v * mult)}\n(약 {st_pct:.1f}% · 일봉 핵심 지지 이탈 시)",
        "stop1": (f"{fmt_fn(stop1_v * mult)}\n(약 {stop1_pct:.1f}% · 1차 매수존 이탈 시)") if stop1_v else None,
        "target1": _fmt_range(tg1 * 0.985, tg1 * 1.015, mult, fmt_fn, is_coin),
        "target2": _fmt_range(tg2 * 0.985, tg2 * 1.015, mult, fmt_fn, is_coin),
        "two_way": True,
        "sc1": f"{fmt_fn(tg1 * mult)}\n(약 +{p1:.0f}%)",
        "sc2": f"{fmt_fn(tg2 * mult)}\n(약 +{p2:.0f}%)",
        "warn": sw_warn,
        "zones": {
            "buy1": b1_v * mult, "buy2": b2_v * mult, "buy3": None,
            "stop": st_v * mult, "stop1": (stop1_v * mult if stop1_v else None),
            "sc1": tg1 * mult, "sc2": tg2 * mult,
            "tp1": tg1 * mult, "tp2": tg2 * mult,
        },
    }
    return _kz_attach(_sw_out, zc, mult, _kz_link(zc, mult, entry=zone_b1, buy2=zone_b2, stop=zone_b2, tp=zone_tp1, tp2=zone_tp2))


def build_fib_swing_long(macro_cs: List[Dict[str, Any]], d_cs: List[Dict[str, Any]], mult: float, cur_price: float, fmt_fn, wave_w: Dict[str, Any], is_btc: bool = False, is_coin: bool = True, dxy_tone: str = "neu", fib_ref: Optional[Dict[str, Any]] = None, zctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    # 3점 추세 기반 확장 피보나치 참고 메모 (상승 추세 확장 목표 · 하락 추세 반등 저항/아래 바닥 대기)
    zc = zctx or {}
    zzones = (zc.get("kz") or {}).get("zones") or []
    fib_note = ""
    ftr_lg, fr_lg, fe_lg = _fib_ref_maps(fib_ref)
    if ftr_lg == "up":
        fib_note = "추가 상승 목표 " + " · ".join(
            f"{n_i}차 {_fib_ref_txt(fe_lg.get(k_f, 0), mult, fmt_fn, is_coin)}"
            for n_i, k_f in ((1, 1.0), (2, 1.272), (3, 1.618)) if fe_lg.get(k_f, 0) > 0)
    elif ftr_lg == "down":
        fib_note = "반등 저항 " + " · ".join(
            f"{n_i}차 {_fib_ref_txt(fr_lg.get(k_f, 0), mult, fmt_fn, is_coin)}"
            for n_i, k_f in ((1, 0.382), (2, 0.5)) if fr_lg.get(k_f, 0) > 0)
        if fe_lg.get(1.0, 0) > 0:
            fib_note += f" · 아래 목표 {_fib_ref_txt(fe_lg[1.0], mult, fmt_fn, is_coin)}"
    elif ftr_lg in ("up_leg", "down_leg"):
        fib_note = ("눌림 지지 " if ftr_lg == "up_leg" else "반등 저항 ") + " · ".join(
            f"{n_i}차 {_fib_ref_txt(fr_lg.get(k_f, 0), mult, fmt_fn, is_coin)}"
            for n_i, k_f in ((1, 0.382), (2, 0.618)) if fr_lg.get(k_f, 0) > 0)
    if is_btc:
        b1_u, b1_hi = 37338.0, 38500.0
        b2_u, b2_hi = 32000.0, 35000.0
        b3_u, b3_hi = 24000.0, 28000.0
        st_u = 15500.0
        sc1_lo, sc1_hi = 55000.0, 69000.0
        sc2_u = 126272.0
        b1_mid = (b1_u + b1_hi) / 2.0
        b2_mid = (b2_u + b2_hi) / 2.0
        b3_mid = (b3_u + b3_hi) / 2.0
        # 🔗 주봉 핵심 바닥(★/★★)이 ±1.5% 안이면 그 가격으로 타점을 끌어당긴다 (구간 폭은 유지)
        zone_b1 = zone_b2 = zone_b3 = None
        if zzones:
            _zb = _kz_pick_support(zzones, b1_mid, tol=_KZ_SNAP_TOL, below_p=cur_price * 0.9985)
            if _zb is not None:
                _d = float(_zb["p"]) - b1_mid; b1_u += _d; b1_hi += _d; b1_mid = float(_zb["p"]); zone_b1 = _zb
            _zb = _kz_pick_support(zzones, b2_mid, tol=_KZ_SNAP_TOL, below_p=(b1_u if zone_b1 is not None else b1_mid) * 0.985)
            if _zb is not None:
                _d = float(_zb["p"]) - b2_mid; b2_u += _d; b2_hi += _d; b2_mid = float(_zb["p"]); zone_b2 = _zb
            _zb = _kz_pick_support(zzones, b3_mid, tol=_KZ_SNAP_TOL, below_p=(b2_u if zone_b2 is not None else b2_mid) * 0.985)
            if _zb is not None:
                _d = float(_zb["p"]) - b3_mid; b3_u += _d; b3_hi += _d; b3_mid = float(_zb["p"]); zone_b3 = _zb
        # 🔗 목표가 = 주봉 천장(저항) + 추세기반 피보 + 피보 확산 + (코인) 위 청산 자석
        sc1_mid = (sc1_lo + sc1_hi) / 2.0
        zone_tp1 = zone_tp2 = None
        if zzones or (is_coin and zc.get("liq_up")):
            _rc = _kz_res_cands(zzones, fib_ref, zc.get("liq_up"), is_coin, min_p=cur_price * 1.01)
            _sc1n, zone_tp1 = _kz_aim_target(sc1_mid, _rc, max(cur_price * 1.03, sc1_mid * 0.85), sc1_mid * 1.12, tol=0.10)
            if zone_tp1 is not None:
                _d = _sc1n - sc1_mid; sc1_lo += _d; sc1_hi += _d; sc1_mid = _sc1n
            _sc2n, zone_tp2 = _kz_aim_target(sc2_u, _rc, max(sc1_mid * 1.15, sc2_u * 0.85), sc2_u * 1.15, tol=0.10)
            if zone_tp2 is not None:
                sc2_u = _sc2n
        p1 = (sc1_mid - b2_mid) / b2_mid * 100.0
        p2 = (sc2_u - b2_mid) / b2_mid * 100.0
        btc_stop1_u = max(b1_mid * 0.97, b2_hi * 1.015 * 1.005)
        btc_stop1_pct = (btc_stop1_u - b1_mid) / b1_mid * 100.0
        _btc_znote = _kz_znode([(zone_b1, "1차"), (zone_b2, "2차"), (zone_b3, "3차")]) + _kz_tnote([zone_tp1, zone_tp2])
        _btc_out = {
            "split": True,
            "basis": "월봉 큰 흐름(피보나치) + 장기 이평선·매물대" + (" · " + fib_note if fib_note else "") + _btc_znote,
            "buy1": _fmt_range(b1_u, b1_hi, mult, fmt_fn, True),
            "buy1_lbl": "1차 타점",
            "buy2": _fmt_range(b2_u, b2_hi, mult, fmt_fn, True),
            "buy2_lbl": "2차 타점",
            "buy3": _fmt_range(b3_u, b3_hi, mult, fmt_fn, True),
            "buy3_lbl": "3차 타점",
            "stop": f"{fmt_krw_str(st_u * mult)} 이탈 시\n({fmt_usd_str(st_u)} · 대세 2파 무효)",
            "stop1": f"{fmt_krw_str(btc_stop1_u * mult)}\n({fmt_usd_str(btc_stop1_u)} · 약 {btc_stop1_pct:.1f}% · 1차 매수존 이탈 시)",
            "target1": _fmt_range(sc1_lo, sc1_hi, mult, fmt_fn, True),
            "target2": _fmt_range(sc2_u * 0.985, sc2_u * 1.015, mult, fmt_fn, True),
            "two_way": True,
            "sc1": f"{fmt_krw_str(sc1_lo * mult)} ~ {fmt_krw_str(sc1_hi * mult)}\n({fmt_usd_str(sc1_lo)} ~ {fmt_usd_str(sc1_hi)})\n(약 +{p1:.0f}%)",
            "sc2": f"{fmt_krw_str(sc2_u * mult)}+\n({fmt_usd_str(sc2_u)}+)\n(약 +{p2:.0f}%)",
            "warn": None,
            "zones": {
                "buy1": b1_mid * mult, "buy2": b2_mid * mult, "buy3": b3_mid * mult,
                "stop": st_u * mult, "stop1": btc_stop1_u * mult,
                "sc1": sc1_mid * mult, "sc2": sc2_u * mult,
                "tp1": sc1_mid * mult, "tp2": sc2_u * mult,
            },
        }
        return _kz_attach(_btc_out, zc, mult, _kz_link(zc, mult, entry=zone_b1, buy2=zone_b2, buy3=zone_b3, stop=None, tp=zone_tp1, tp2=zone_tp2))

    # General coins & stocks: Monthly/Weekly macro wave + Log Fibonacci + Volume Profile + Spike filter
    sub = macro_cs[-60:] if len(macro_cs) >= 18 else d_cs[-180:]
    if len(sub) >= 12:
        rest_hi = max(float(c["h"]) for c in sub[2:])
        if float(sub[0]["h"]) > rest_hi * 1.65 or float(sub[1]["h"]) > rest_hi * 1.65:
            sub = sub[2:]
    hi_i, lo_i = int(np.argmax([c["h"] for c in sub])), int(np.argmin([c["l"] for c in sub]))
    hi, lo = float(sub[hi_i]["h"]), float(sub[lo_i]["l"])
    hi_12m = max(float(c["h"]) for c in sub[-min(len(sub), 12):])
    use_log = (lo > 0 and (hi / lo) >= 1.8)
    up = lo_i < hi_i

    closes = [c["c"] for c in d_cs]
    mas = [float(np.mean(closes[-n:])) for n in (20, 60, 120, 200) if len(closes) >= n]

    def _ma_tag(val: float) -> str:
        for m in mas:
            if abs(val - m) / max(1e-9, val) <= 0.04:
                return " · 이평선 겹침"
        return ""

    if is_coin:
        fib_ratios = [0.382, 0.500, 0.618, 0.786, 0.886]
        ratio_desc = {0.382: "얕은 조정 자리", 0.500: "중간 조정 자리", 0.618: "황금비율 자리", 0.786: "깊은 눌림 자리", 0.886: "신저갱 대비 자리"}
    else:
        fib_ratios = [0.236, 0.382, 0.500, 0.618] if wave_w.get("bias") == "bull" else [0.382, 0.500, 0.618]
        ratio_desc = {0.236: "강세장 짧은 눌림 자리", 0.382: "얕은 조정 자리", 0.500: "중간 조정 자리", 0.618: "황금비율 자리"}
    fib_prefix = "로그 피보나치" if use_log else "피보나치"
    # Retracement support from high: 0.382 (shallowest/highest) -> 0.5 -> 0.618 -> 0.786 -> 0.886
    fibs = [
        (f"{fib_prefix} {ratio_desc[r]}", _log_or_lin_fib(hi, lo, r, True, use_log))
        for r in fib_ratios
    ]

    below = sorted([(l, v) for l, v in fibs if v < cur_price * 0.99], key=lambda x: x[1], reverse=True)
    picked = []
    for l, v in below:
        if not picked or v < picked[-1][1] * 0.92:
            picked.append((l + _ma_tag(v), v))
    if is_coin:
        # Ensure 1st scout near current pullback (not breaking low) + 2nd/3rd down to historical monthly lows if breakdown occurs
        hist_lows = sorted({float(c["l"]) for c in sub if lo * 0.98 <= float(c["l"]) < cur_price * 0.90}, reverse=True)
        if not picked:
            picked.append((f"1차 정찰 · 단기 눌림 (-6%){_ma_tag(cur_price*0.94)}", cur_price * 0.94))
        elif picked[0][1] < cur_price * 0.86:
            picked.insert(0, (f"1차 정찰 · 단기 눌림 (-6%){_ma_tag(cur_price*0.94)}", cur_price * 0.94))
        for hl in hist_lows:
            if len(picked) >= 3:
                break
            if hl < picked[-1][1] * 0.90:
                picked.append((f"월봉 과거 지지 · 신저갱 대비{_ma_tag(hl)}", hl))
        while len(picked) < 3:
            nxt = picked[-1][1] * 0.84
            picked.append((f"예비 매수존 · 추가 하락 대비{_ma_tag(nxt)}", nxt))
    else:
        if not picked:
            picked = [(f"단기 눌림 (-6%){_ma_tag(cur_price*0.94)}", cur_price * 0.94), (f"깊은 눌림 (-14%){_ma_tag(cur_price*0.86)}", cur_price * 0.86)]
        elif len(picked) == 1:
            cur_b1 = picked[0][1]
            deep2 = None
            for c_f in _fib_support_below(fib_ref):
                if cur_b1 * 0.84 <= c_f["price_raw"] < cur_b1 * 0.92:
                    deep2 = (f"2차 피보 지지 · {c_f['name']}", c_f["price_raw"])
                    break
            if deep2:
                picked.append((deep2[0] + _ma_tag(deep2[1]), deep2[1]))
            else:
                v2 = picked[0][1] * 0.88
                picked.append((f"2차 눌림 (-12%){_ma_tag(v2)}", v2))

    # 강달러(DXY bear): 주식 장기 매수존도 한 단계 깊은 지지로 내려 잡는다
    conservative_long = (not is_coin and dxy_tone == "bear")
    if conservative_long:
        if len(picked) >= 2:
            picked = picked[1:]
        while len(picked) < 2:
            vn = picked[-1][1] * 0.88
            picked.append((f"추가 깊은 눌림 (-12%){_ma_tag(vn)}", vn))

    # 🔗 핵심 지지·저항 연동: 기존 1·2·3차 타점 ±1.5% 안에 ★/★★ 바닥(바닥1~6)이 있으면 그 벽으로 끌어당긴다
    zone_b1 = zone_b2 = zone_b3 = None
    if zzones and len(picked) >= 2:
        _pl = list(picked)
        for _i in range(min(3, len(_pl))):
            _up = cur_price * 0.9985 if _i == 0 else float(_pl[_i - 1][1]) * 0.985
            _z = _kz_pick_support(zzones, _pl[_i][1], tol=_KZ_SNAP_TOL, below_p=_up)
            if _z is not None:
                _pl[_i] = (str(_pl[_i][0]) + " · " + str(_z.get("stars") or "") + str(_z["label"]) + " 지지", float(_z["p"]))
                if _i == 0: zone_b1 = _z
                elif _i == 1: zone_b2 = _z
                else: zone_b3 = _z
        picked = _pl

    b1_lbl, b1_v = picked[0]
    b2_lbl, b2_v = picked[1]
    b3_lbl, b3_v = picked[2] if len(picked) >= 3 else (None, None)

    deepest = b3_v if b3_v is not None else b2_v
    st_v = deepest * 0.93
    _zd = zone_b3 if zone_b3 is not None else (zone_b2 if b3_v is None else None)
    if _zd is not None:
        # 마지막 바닥 벽 바로 너머 + ATR 여백 — 안전 범위(마지막 매수존 -1.5% ~ -12%) 안
        st_v = _kz_clamp(_kz_wall_stop(_zd, zc.get("atr")), deepest * 0.88, deepest * 0.985)
    st_pct = (st_v - b1_v) / b1_v * 100.0

    # Realistic 1·2·3·4차 목표가 (Volume Profile 매물대 + 피보나치 되돌림/확장, 상장 빔 제외)
    is_bull_breakout = (wave_w.get("bias") == "bull") or (cur_price >= hi * 0.88)
    span_u = max(1e-9, hi - lo)
    ext_1272 = math.exp(math.log(lo) + (math.log(hi) - math.log(lo)) * 1.272) if (use_log and lo > 0) else (lo + span_u * 1.272)
    ext_1618 = math.exp(math.log(lo) + (math.log(hi) - math.log(lo)) * 1.618) if (use_log and lo > 0) else (lo + span_u * 1.618)
    ext_2618 = math.exp(math.log(lo) + (math.log(hi) - math.log(lo)) * 2.618) if (use_log and lo > 0) else (lo + span_u * 2.618)
    ext_3618 = math.exp(math.log(lo) + (math.log(hi) - math.log(lo)) * 3.618) if (use_log and lo > 0) else (lo + span_u * 3.618)

    # Volume profile resistance clusters from daily + macro candles
    vp_bins: Dict[int, float] = {}
    for c_src in (d_cs[-180:] + sub):
        tp_v = (float(c_src["h"]) + float(c_src["l"]) + float(c_src["c"])) / 3.0
        vol_v = float(c_src.get("v", 0.0)) * tp_v
        if tp_v > cur_price * 1.08 and vol_v > 0:
            b_idx = int(math.log(tp_v) * 18.0) if tp_v > 0 else 0
            vp_bins[b_idx] = vp_bins.get(b_idx, 0.0) + vol_v
    vp_levels = [math.exp((k + 0.5) / 18.0) for k, _ in sorted(vp_bins.items(), key=lambda x: x[1], reverse=True)[:4]]

    if is_bull_breakout:
        raw_tgs = [
            (max(cur_price * 1.12, hi), "전고점 돌파 · 1차 분할 익절"),
            (max(cur_price * 1.28, ext_1272), "한 단계 위 확장 목표 · 2차 익절"),
            (max(cur_price * 1.50, ext_1618), "대세 상승 확장 목표 · 3차 익절"),
        ]
        if is_coin:
            t4_val = max(raw_tgs[-1][0] * 1.35, ext_2618)
            if cur_price >= t4_val * 0.90:
                raw_tgs.append((max(cur_price * 1.25, ext_3618), "많이 위 확장 목표 · 일봉 5일선 깨질 때까지 트레일링"))
            else:
                raw_tgs.append((t4_val, "한참 위 확장 목표 · 넘으면 일봉 5일선 트레일링"))
    else:
        fib_up_name = {0.236: "얕은 반등 자리", 0.382: "1차 반등 저항 자리", 0.500: "중간 반등 저항 자리", 0.618: "높은 반등 저항 자리", 0.786: "꼭대기 반등 저항 자리"}
        fib_r_up = [
            (_log_or_lin_fib(hi, deepest, r, False, use_log), fib_up_name[r])
            for r in (0.236, 0.382, 0.500, 0.618, 0.786)
        ]
        cand_tgs = []
        if hi_12m > b1_v * 1.12:
            cand_tgs.append((hi_12m, "최근 1년 매물대·전고점"))
        for vpl in vp_levels:
            if vpl > b1_v * 1.12 and vpl <= hi * 1.02:
                cand_tgs.append((vpl, "거래량 매물대 저항"))
        for fv, fl in fib_r_up:
            if fv > b1_v * 1.12:
                cand_tgs.append((fv, fl))
        if hi > b1_v * 1.15:
            cand_tgs.append((hi, "장기 전고점 (상장 빔 제외)"))
        cand_tgs.sort(key=lambda x: x[0])
        raw_tgs = []
        for tv, tl in cand_tgs:
            if not raw_tgs or tv >= raw_tgs[-1][0] * 1.24:
                raw_tgs.append((tv, tl))
        if not raw_tgs:
            raw_tgs = [(b1_v * 1.15, "1차 반등 목표"), (b1_v * 1.40, "2차 반등 목표")]
        elif len(raw_tgs) == 1:
            raw_tgs.append((raw_tgs[0][0] * 1.28, "2차 반등 목표"))
        raw_tgs = raw_tgs[:4]

    tg1, tg1_note = raw_tgs[0]
    tg2, tg2_note = raw_tgs[1]
    tg3, tg3_note = raw_tgs[2] if len(raw_tgs) >= 3 else (None, None)
    tg4, tg4_note = raw_tgs[3] if len(raw_tgs) >= 4 else (None, None)

    # 🔗 목표가 = 천장(저항) + 추세기반 피보 + 피보 확산 + (코인) 위 청산 자석 중 가까운 자리
    zone_tgs: List[Optional[Dict[str, Any]]] = [None, None, None, None]
    if zzones or (is_coin and zc.get("liq_up")):
        _rc = _kz_res_cands(zzones, fib_ref, zc.get("liq_up"), is_coin, min_p=cur_price * 1.01)
        _arr = [tg1, tg2, tg3, tg4]
        _prev = cur_price * 1.01
        for _i in range(4):
            _tv = _arr[_i]
            if _tv is None:
                continue
            _lo = max(_prev * 1.04, _tv * 0.91)
            _hi = _tv * 1.10
            _nv, _zn = _kz_aim_target(_tv, _rc, _lo, _hi, tol=0.09)
            _arr[_i] = _nv; zone_tgs[_i] = _zn; _prev = _nv
        tg1, tg2, tg3, tg4 = _arr

    def _fmt_tg(tv, note=None):
        p = (tv - b1_v) / max(1e-9, b1_v) * 100.0
        return f"{_fmt_range(tv * 0.985, tv * 1.015, mult, fmt_fn, is_coin)}\n(약 +{p:.0f}%)"

    two_way = (wave_w.get("phase") in ("조정 중 반등", "눌림목", "바닥 다지기"))
    t1_str = _fmt_tg(tg1, tg1_note)
    t2_str = _fmt_tg(tg2, tg2_note)
    t3_str = _fmt_tg(tg3, tg3_note) if tg3 is not None else None
    t4_str = _fmt_tg(tg4, tg4_note) if tg4 is not None else None

    long_warn = None
    if conservative_long:
        long_warn = "달러가 강세라 장기 매수존을 한 단계 깊은 지지로 낮춰 잡았어요. 1차부터 천천히 나눠서 모으세요."
    # 📐 피보나치를 타점 안으로: 매수존 라벨에 겹침 표시 + 🛡️ 1차만 샀을 때 짧게 자르는 1차 전용 손절가
    b1_fib_tag = _fib_overlap_paren(fib_ref, b1_v)
    b2_fib_tag = _fib_overlap_paren(fib_ref, b2_v)
    b3_fib_tag = _fib_overlap_paren(fib_ref, b3_v) if b3_v is not None else ""
    stop1_v = None
    if b2_v * 1.015 < b1_v * 0.985:
        stop1_v = max(b1_v * 0.97, b2_v * 1.015 * 1.005)
        if stop1_v >= b1_v * 0.985:
            stop1_v = None
    if stop1_v is not None and zone_b1 is not None:
        # 1차 바닥 벽 바로 너머 + ATR 여백 (기존 안전 범위: 1차 -3% ~ -1.5% 안)
        _w1 = _kz_wall_stop(zone_b1, zc.get("atr"))
        stop1_v = _kz_clamp(_w1, stop1_v, b1_v * 0.9849) if stop1_v < b1_v * 0.9849 else stop1_v
    stop1_pct = ((stop1_v - b1_v) / max(1e-9, b1_v) * 100.0) if stop1_v else 0.0
    znote = _kz_znode([(zone_b1, "1차"), (zone_b2, "2차"), (zone_b3, "3차")]) + _kz_tnote(zone_tgs)
    _lg_out = {
        "split": True,
        "basis": f"월봉·주봉 큰 흐름 + {'로그 ' if use_log else ''}피보나치 자리 · 매물대 · 이평선" + (" · 💵 달러 강세 반영(매수존 한 단계 아래)" if conservative_long else "") + (" · " + fib_note if fib_note else "") + znote,
        "buy1": _fmt_range(b1_v * 0.985, b1_v * 1.015, mult, fmt_fn, is_coin), "buy1_lbl": "1차 타점",
        "buy2": _fmt_range(b2_v * 0.985, b2_v * 1.015, mult, fmt_fn, is_coin), "buy2_lbl": "2차 타점",
        "buy3": _fmt_range(b3_v * 0.985, b3_v * 1.015, mult, fmt_fn, is_coin) if b3_v is not None else None,
        "buy3_lbl": "3차 타점" if b3_lbl else None,
        "stop": f"{fmt_fn(st_v * mult)} (약 {st_pct:.1f}% · 마지막 매수존 이탈 시)",
        "stop1": (f"{fmt_fn(stop1_v * mult)}\n(약 {stop1_pct:.1f}% · 1차 매수존 이탈 시)") if stop1_v else None,
        "target1": t1_str, "target2": t2_str, "target3": t3_str, "target4": t4_str,
        "two_way": two_way,
        "sc1": t1_str if two_way else None, "sc2": t2_str if two_way else None,
        "sc3": t3_str if two_way else None, "sc4": t4_str if two_way else None,
        "warn": long_warn,
        "zones": {
            "buy1": b1_v * mult, "buy2": b2_v * mult,
            "buy3": b3_v * mult if b3_v is not None else None,
            "stop": st_v * mult, "stop1": (stop1_v * mult if stop1_v else None),
            "tp1": tg1 * mult, "tp2": tg2 * mult,
            "tp3": tg3 * mult if tg3 is not None else None,
            "tp4": tg4 * mult if tg4 is not None else None,
            "sc1": tg1 * mult if two_way else None, "sc2": tg2 * mult if two_way else None,
            "sc3": tg3 * mult if (two_way and tg3 is not None) else None,
            "sc4": tg4 * mult if (two_way and tg4 is not None) else None,
        },
    }
    return _kz_attach(_lg_out, zc, mult, _kz_link(zc, mult, entry=zone_b1, buy2=zone_b2, buy3=zone_b3, stop=_zd,
                                                 tp=zone_tgs[0], tp2=zone_tgs[1], tp3=zone_tgs[2], tp4=zone_tgs[3]))


def _trail_swing_low(candles: List[Dict[str, Any]], lookback: int, wing: int, cur: float, buffer_pct: float):
    """최근 캔들의 직전 눌림 저점(스윙 로우) 중 현재가 아래(버퍼 이상)에 있는 가장 최근 저점."""
    if not candles or len(candles) < wing * 2 + 3:
        return None
    seg = candles[-lookback:] if lookback > 0 else candles
    n = len(seg)
    lows = [float(c.get("l", 0.0) or 0.0) for c in seg]
    for i in range(n - 1 - wing, wing - 1, -1):
        lv = lows[i]
        if lv <= 0:
            continue
        left = lows[i - wing:i]
        right = lows[i + 1:i + 1 + wing]
        if all(lv <= x for x in left) and all(lv <= x for x in right) and (cur <= 0 or lv <= cur * (1 - buffer_pct)):
            return lv
    # 뚜렷한 스윙 저점이 없으면 최근 완성봉(마지막 진행봉 제외) 최저가로 대체
    if n >= 3 and cur > 0:
        recent = lows[max(0, n - 1 - 20): n - 1]
        if recent:
            lv = min(recent)
            if lv > 0 and lv <= cur * (1 - buffer_pct):
                return lv
    return None


def _trail_ma(candles: List[Dict[str, Any]], period: int, use_ema: bool = False):
    if not candles or len(candles) < period:
        return None
    closes = np.array([float(c["c"]) for c in candles], dtype=float)
    arr = ema(closes, period) if use_ema else sma(closes, period)
    v = arr[-1]
    return float(v) if not np.isnan(v) else None


def _build_trailing_levels(cands: List[tuple], cur: float, buffer_pct: float = 0.004) -> List[Dict[str, Any]]:
    """(원 지지선, 라벨) 목록 → 현재가 아래·버퍼 이상 떨어진 유효 지지선을 가까운(높은) 순으로."""
    out: List[Dict[str, Any]] = []
    if cur <= 0:
        return out
    for raw, label in cands:
        try:
            lv = float(raw)
        except Exception:
            continue
        if lv <= 0 or lv > cur * (1 - buffer_pct):
            continue
        stop = lv * (1 - buffer_pct)
        if stop >= cur:
            continue
        out.append({"line": lv, "price": stop, "label": label, "gap_pct": round((cur - stop) / cur * 100.0, 2)})
    out.sort(key=lambda x: x["price"], reverse=True)
    dedup: List[Dict[str, Any]] = []
    for x in out:
        if dedup and abs(x["price"] - dedup[-1]["price"]) / max(1e-9, dedup[-1]["price"]) < 0.0005:
            continue
        dedup.append(x)
    return dedup


def calc_trailing_stop_levels(
    c5m: List[Dict[str, Any]],
    c15: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c1w: List[Dict[str, Any]],
    cur: float,
    mult: float = 1.0,
    buffer_pct: float = 0.004,
) -> Dict[str, Any]:
    """모드별(초단타·단타·스윙·장기) 현재 유효한 차트 지지선(수익 보호선 상향 후보).
    캔들 원 통화 기준 cur를 받아 mult(코인 KRW 환산 배수)로 표시 통화로 바꿔 돌려준다.
    """
    specs: List[tuple] = [
        ("scalp", [
            (_trail_swing_low(c5m, 60, 2, cur, buffer_pct), "5분봉 눌림 지지선"),
            (_trail_ma(c5m, 20, use_ema=True), "5분봉 20선 지지선"),
        ]),
        ("day", [
            (_trail_swing_low(c15, 60, 2, cur, buffer_pct), "15분봉 눌림 지지선"),
            (_trail_ma(c15, 20, use_ema=True), "15분봉 20선 지지선"),
        ]),
        ("swing", [
            (_trail_swing_low(c1d, 90, 3, cur, buffer_pct), "일봉 눌림 지지선"),
            (_trail_ma(c1d, 5), "일봉 5일선 지지선"),
            (_trail_ma(c1d, 20), "일봉 20일선 지지선"),
        ]),
        ("long", [
            (_trail_swing_low(c1d, 120, 3, cur, buffer_pct), "일봉 눌림 지지선"),
            (_trail_swing_low(c1w, 60, 2, cur, buffer_pct), "주봉 눌림 지지선"),
            (_trail_ma(c1d, 20), "일봉 20일선 지지선"),
        ]),
    ]

    def _disp(v: float) -> float:
        x = float(v) * mult
        if x >= 100:
            return float(round(x))
        if x >= 1:
            return round(x, 2)
        return round(x, 4)

    result: Dict[str, Any] = {}
    for mode, cands in specs:
        valid = _build_trailing_levels(cands, cur, buffer_pct)
        if not valid:
            result[mode] = {"price": None, "label": "", "gap_pct": None, "candidates": []}
            continue
        top = valid[0]
        result[mode] = {
            "price": _disp(top["price"]),
            "label": top["label"],
            "gap_pct": top["gap_pct"],
            "candidates": [
                {"price": _disp(x["price"]), "label": x["label"], "gap_pct": x["gap_pct"]}
                for x in valid
            ],
        }
    return result


def _trendline_pair(pivs_same_type: List[Dict[str, Any]], higher: bool):
    """최근 의미 있는 두 피벗(앞, 뒤)을 고른다. higher=True면 뒤 > 앞(상승 추세선), False면 뒤 < 앞(하락 추세선).
    가장 최근 피벗과 그 직전 피벗이 조건을 만족하지 않으면 하나 더 전 피벗과 비교한다."""
    if len(pivs_same_type) < 2:
        return None
    p2 = pivs_same_type[-1]
    for k in (2, 3):
        if len(pivs_same_type) >= k:
            p1 = pivs_same_type[-k]
            if int(p1.get("i", 0)) >= int(p2.get("i", 0)):
                continue
            if higher and float(p2["price"]) > float(p1["price"]):
                return p1, p2
            if (not higher) and float(p2["price"]) < float(p1["price"]):
                return p1, p2
    return None


def calc_trendlines(
    c5m: List[Dict[str, Any]],
    c15: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c1w: List[Dict[str, Any]],
    cur: float,
    mult: float = 1.0,
    disp_cur: str = "KRW",
) -> Dict[str, Any]:
    """모드별(초단타 5분 · 단타 15분 · 스윙 일봉 · 장기 주봉) 상승 추세선(지지)·하락 추세선(저항).
    기존 피벗 고점(hs)·저점(ls) 2개 이상을 직선으로 이어 현재 봉까지 연장한 가격을 계산한다.
    - 상승 추세선(지지): 최근 저점 2개 이상이 높아질 때(l2 > l1) — 선 위 'holding'(위에서 버팀/눌렸다가 지지 확인),
      최근 1~5봉 안에 잠깐 이탈했다가 다시 위로 회복하면 state 'recovered', 선 아래면 'broken'(이탈 주의)
    - 하락 추세선(저항): 최근 고점 2개 이상이 낮아질 때(h2 < h1) — 최근 1~5봉 안에 돌파 후 위에서 버티거나
      눌림 지지를 확인하면 state 'breakout_hold'(돌파 후 지지 안착), 최근 1~5봉 안에 꼬리·종가로 뚫었다가 다시 선 아래로
      내려오면 state 'fakeout'(가짜 돌파 · 추격 주의), 선 아래면 state 'near'(돌파 도전) 또는 'below'(아직 못 뚫음)
    - status 필드는 기존 호환 값(상승: holding/broken, 하락: broken/below)을 그대로 유지하고, 세분화 상태는 state에 담는다.
    가격은 표시 통화 기준(코인은 KRW 환산 mult 적용). cur는 캔들 원 통화 기준 현재가.
    """
    specs: List[tuple] = [
        ("day_fast", c5m, 0.012, "5분봉"),
        ("day", c15, 0.015, "15분봉"),
        ("swing", c1d, 0.04, "일봉"),
        ("long", c1w, 0.07, "주봉"),
    ]

    def _disp(v: float) -> float:
        x = float(v) * mult
        if x >= 100:
            return float(round(x))
        if x >= 1:
            return round(x, 2)
        return round(x, 4)

    def _price_text(v_disp: float) -> str:
        if str(disp_cur).upper() == "USD":
            return fmt_usd_str(v_disp)
        return fmt_krw_str(v_disp)

    def _empty_line(kind: str) -> Dict[str, Any]:
        return {
            "kind": kind, "valid": False, "price": None, "price_text": "", "status": "", "state": "", "status_text": "",
            "gap_pct": None, "just_broken": False, "bars_since_break": None, "label": "", "desc": "",
            "breakout": False, "fakeout": False, "support_broken": False, "recovered": False, "retested": False,
        }

    result: Dict[str, Any] = {}
    for mode, cs, pct, tf_label in specs:
        node = {"tf": tf_label, "up": _empty_line("up"), "down": _empty_line("down"), "summary": ""}
        if not cs or len(cs) < 12:
            node["summary"] = "추세선을 그릴 봉이 부족해요"
            result[mode] = node
            continue
        sub = cs[-90:]
        n = len(sub)
        price = float(sub[-1]["c"])
        pivs = zigzag_pivots(sub, pct)
        hs = [p for p in pivs if p["type"] == "H"]
        ls = [p for p in pivs if p["type"] == "L"]
        up = _empty_line("up")
        down = _empty_line("down")

        # ── 상승 추세선 (지지): 뒤 저점 > 앞 저점 ──
        pair = _trendline_pair(ls, True)
        if pair and price > 0:
            p1, p2 = pair
            i1, i2 = int(p1["i"]), int(p2["i"])
            span = max(1, i2 - i1)
            slope = (float(p2["price"]) - float(p1["price"])) / span
            line = float(p2["price"]) + slope * max(1, n - 1 - i2)
            if line > 0 and slope > 0:
                below = price < line
                look = min(6, n - 1)  # 최근 6봉(현재 봉 포함)의 선 대비 위치
                ln_at = [float(p2["price"]) + slope * max(1, (n - 1 - b) - i2) for b in range(look)]
                c_at = [float(sub[n - 1 - b]["c"]) for b in range(look)]
                l_at = [float(sub[n - 1 - b]["l"]) for b in range(look)]
                # 선 아래로 연속 종가 마감한 봉 수 (0 = 현재 종가가 선 위)
                consec_below = 0
                for b in range(look):
                    if c_at[b] < ln_at[b]:
                        consec_below += 1
                    else:
                        break
                bars_since = (consec_below - 1) if below else None
                disp = _disp(line)
                # 최근 1~5봉 안에 선 아래로 내려갔다가 다시 위로 회복 (종가 기준)
                recent_dip = any(c_at[b] < ln_at[b] for b in range(1, min(6, look)))
                # 현재·직전 봉 저가가 선 부근(위 0.6% 이내)까지 눌렸다가 종가가 위에서 마감(지지 확인)
                retested = bool((not below) and any(l_at[b] <= ln_at[b] * 1.006 for b in range(0, min(2, look))))
                if below:
                    st, state = "broken", "broken"
                    just = bool(consec_below > 0 and (consec_below - 1) <= 3)
                    status_text = "이탈 직후 주의" if just else "이탈 주의"
                    desc_tail = "지금은 이 선 아래라 이탈 주의"
                elif recent_dip:
                    st, state = "holding", "recovered"
                    just = False
                    status_text = "잠깐 이탈했다가 다시 회복"
                    desc_tail = "최근에 잠깐 선 아래로 내려갔다가 다시 위로 회복했어요"
                elif retested:
                    st, state = "holding", "holding"
                    just = False
                    status_text = "눌렸다가 지지 확인"
                    desc_tail = "선 부근까지 눌렸다가 다시 위에서 지지를 받았어요"
                else:
                    st, state = "holding", "holding"
                    just = False
                    status_text = "위에서 버팀"
                    desc_tail = "지금은 이 선 위에서 버팀"
                up.update({
                    "valid": True,
                    "price": disp,
                    "pts": {"b1": i1 - (n - 1), "b2": i2 - (n - 1), "p1": _disp(float(p1["price"])), "p2": _disp(float(p2["price"]))},
                    "price_text": _price_text(disp),
                    "status": st,
                    "state": state,
                    "status_text": status_text,
                    "support_broken": bool(below),
                    "recovered": bool(state == "recovered"),
                    "retested": bool(retested),
                    "gap_pct": round((price - line) / line * 100.0, 2),
                    "just_broken": just,
                    "bars_since_break": bars_since,
                    "label": f"{tf_label} 상승 추세선",
                    "desc": (f"{tf_label} 저점 2개 이상이 높아지며 올라온 지지선 {_price_text(disp)} · " + desc_tail),
                })

        # ── 하락 추세선 (저항): 뒤 고점 < 앞 고점 ──
        pair_h = _trendline_pair(hs, False)
        if pair_h and price > 0:
            p1, p2 = pair_h
            i1, i2 = int(p1["i"]), int(p2["i"])
            span = max(1, i2 - i1)
            slope = (float(p2["price"]) - float(p1["price"])) / span
            line = float(p2["price"]) + slope * max(1, n - 1 - i2)
            if line > 0 and slope < 0:
                above = price > line
                look = min(6, n - 1)  # 최근 6봉(현재 봉 포함)
                ln_at = [float(p2["price"]) + slope * max(1, (n - 1 - b) - i2) for b in range(look)]
                c_at = [float(sub[n - 1 - b]["c"]) for b in range(look)]
                h_at = [float(sub[n - 1 - b]["h"]) for b in range(look)]
                l_at = [float(sub[n - 1 - b]["l"]) for b in range(look)]
                # 선 위 종가로 연속 마감한 봉 수 (0 = 현재 종가가 선 아래)
                consec_above = 0
                for b in range(look):
                    if c_at[b] > ln_at[b]:
                        consec_above += 1
                    else:
                        break
                bars_since_up = (consec_above - 1) if above else None
                disp = _disp(line)
                gap_to_line = ((line - price) / price * 100.0) if price > 0 else None
                # 최근 1~5봉 안에 고가 꼬리 또는 종가로 선을 뚫으려 한 흔적
                recent_attempt = any(h_at[b] > ln_at[b] or c_at[b] > ln_at[b] for b in range(0, min(5, look)))
                # 현재·직전 봉 저가가 선 부근까지 눌렸다가 종가가 위에서 마감(리테스트 지지)
                retested = bool(above and any(l_at[b] <= ln_at[b] * 1.006 for b in range(0, min(2, look))))
                if above:
                    st = "broken"
                    # 최근 1~5봉 안에 종가로 돌파(연속 5봉 이하)했거나, 눌림 지지를 확인 = 돌파 후 지지 안착
                    if consec_above <= 5 or retested:
                        state = "breakout_hold"
                        status_text = "돌파 후 지지 안착"
                        desc_tail = "최근에 이 선을 뚫고 올라간 뒤 그 위에서 지지를 받고 있어요"
                    else:
                        state = "broken"
                        status_text = "돌파 후 위에서 유지"
                        desc_tail = "이미 이 선 위로 올라가 위에서 유지 중이에요"
                    just = bool(consec_above > 0 and (consec_above - 1) <= 3)
                elif recent_attempt:
                    st, state = "below", "fakeout"
                    status_text = "가짜 돌파 (다시 밀림 · 추격 주의)"
                    desc_tail = "최근에 잠깐 뚫는 듯했지만 다시 선 아래로 밀렸어요 (추격 주의)"
                    just = False
                elif gap_to_line is not None and gap_to_line <= 1.0:
                    st, state = "below", "near"
                    status_text = "돌파 도전 중 (뚫으면 상승 전환)"
                    desc_tail = "아직 이 선 아래지만 바로 아래까지 올라와 뚫을지 지켜보는 중"
                    just = False
                else:
                    st, state = "below", "below"
                    status_text = "아직 못 뚫음 (뚫으면 상승 전환)"
                    desc_tail = "아직 못 뚫고 아래 저항으로 막는 중 (뚫으면 상승 전환)"
                    just = False
                down.update({
                    "valid": True,
                    "price": disp,
                    "pts": {"b1": i1 - (n - 1), "b2": i2 - (n - 1), "p1": _disp(float(p1["price"])), "p2": _disp(float(p2["price"]))},
                    "price_text": _price_text(disp),
                    "status": st,
                    "state": state,
                    "status_text": status_text,
                    "breakout": bool(above),
                    "fakeout": bool(state == "fakeout"),
                    "retested": bool(retested),
                    "gap_pct": round(gap_to_line, 2) if gap_to_line is not None else None,
                    "just_broken": just,
                    "bars_since_break": bars_since_up,
                    "label": f"{tf_label} 하락 추세선",
                    "desc": (f"{tf_label} 고점 2개 이상이 낮아지며 내려온 저항선 {_price_text(disp)} · " + desc_tail),
                })

        bits = []
        if up["valid"]:
            bits.append(f"상승 추세선 지지 {up['price_text']} ({up['status_text']})")
        if down["valid"]:
            bits.append(f"하락 추세선 저항 {down['price_text']} ({down['status_text']})")
        node["up"], node["down"] = up, down
        node["summary"] = " · ".join(bits) if bits else "뚜렷한 추세선 없음"
        result[mode] = node
    return result


FIB_RET_RATIOS = (0.382, 0.5, 0.618)
FIB_EXT_RATIOS = (0.618, 1.0, 1.272, 1.618)
_FIB_RATIO_LABEL = {0.382: "0.382", 0.5: "0.5", 0.618: "0.618", 1.0: "1.0", 1.272: "1.272", 1.618: "1.618"}


def calc_fib_extension(
    c5m: List[Dict[str, Any]],
    c15: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c1w: List[Dict[str, Any]],
    cur: float,
    mult: float = 1.0,
    disp_cur: str = "KRW",
) -> Dict[str, Any]:
    """모드별(초단타 5분 · 단타 15분 · 스윙 일봉 · 장기 주봉) 피보나치 레벨.
    - 일반 피보나치 되돌림(2점): 최근 스윙 저점→고점(상승 레그)이면 눌림 지지, 고점→저점(하락 레그)이면 반등 저항
      0.382 · 0.5 · 0.618
    - 추세 기반 3점 확장(피벗 L→H→L / H→L→H): 0.618 · 1.0 · 1.272 · 1.618
      · 상승 추세(L→H→L, c > a): 위쪽 확장 목표 = C + (B − A) × 배율
      · 하락 추세(H→L→H, c < a): 아래쪽 추가 하락 목표 = C − (A − B) × 배율
    가격은 표시 통화 기준(코인은 KRW 환산 mult 적용)이고 price_raw 는 캔들 원 통화 기준이다.
    """
    specs: List[tuple] = [
        ("day_fast", c5m, 0.012, "5분봉"),
        ("day", c15, 0.015, "15분봉"),
        ("swing", c1d, 0.04, "일봉"),
        ("long", c1w, 0.07, "주봉"),
    ]

    def _disp(v: float) -> float:
        x = float(v) * mult
        if x >= 100:
            return float(round(x))
        if x >= 1:
            return round(x, 2)
        return round(x, 4)

    def _price_text(v_disp: float) -> str:
        if str(disp_cur).upper() == "USD":
            return fmt_usd_str(v_disp)
        return fmt_krw_str(v_disp)

    def _lvl(ratio: float, raw: float, role: str, role_text: str) -> Dict[str, Any]:
        disp = _disp(raw)
        lbl = _FIB_RATIO_LABEL.get(round(ratio, 3), f"{ratio:g}")
        return {"ratio": ratio, "label": lbl, "price": disp, "price_raw": round(float(raw), 8),
                "price_text": _price_text(disp), "role": role, "role_text": role_text}

    result: Dict[str, Any] = {}
    for mode, cs, pct, tf_label in specs:
        node: Dict[str, Any] = {
            "tf": tf_label, "trend": "", "trend_text": "", "points": None,
            "retracement": [], "extension": [], "summary": "", "desc": "",
        }
        if not cs or len(cs) < 12:
            node["summary"] = "피보나치를 그릴 봉이 부족해요"
            result[mode] = node
            continue
        sub = cs[-90:]
        price = float(sub[-1]["c"])
        pivs = zigzag_pivots(sub, pct)
        trend, pts = "", None
        if len(pivs) >= 3:
            a, b, c = pivs[-3], pivs[-2], pivs[-1]
            if (a["type"] == "L" and b["type"] == "H" and c["type"] == "L"
                    and float(b["price"]) > float(a["price"]) and float(c["price"]) > float(a["price"])):
                trend, pts = "up", (a, b, c)
            elif (a["type"] == "H" and b["type"] == "L" and c["type"] == "H"
                    and float(b["price"]) < float(a["price"]) and float(c["price"]) < float(a["price"])):
                trend, pts = "down", (a, b, c)
        ret: List[Dict[str, Any]] = []
        ext: List[Dict[str, Any]] = []
        if trend == "up":
            a, b, c = pts
            pa, pb, pc = float(a["price"]), float(b["price"]), float(c["price"])
            span = pb - pa
            node["trend_text"] = "상승 추세 (저점 → 고점 → 눌림)"
            node["points"] = {"a": _disp(pa), "b": _disp(pb), "c": _disp(pc)}
            for r in FIB_RET_RATIOS:
                ret.append(_lvl(r, pb - span * r, "support", "눌림 지지"))
            for r in FIB_EXT_RATIOS:
                ext.append(_lvl(r, pc + span * r, "target_up", "3점 확장 목표"))
        elif trend == "down":
            a, b, c = pts
            pa, pb, pc = float(a["price"]), float(b["price"]), float(c["price"])
            span = pa - pb
            node["trend_text"] = "하락 추세 (고점 → 저점 → 반등)"
            node["points"] = {"a": _disp(pa), "b": _disp(pb), "c": _disp(pc)}
            for r in FIB_RET_RATIOS:
                ret.append(_lvl(r, pb + span * r, "resistance", "반등 저항"))
            for r in FIB_EXT_RATIOS:
                ext.append(_lvl(r, pc - span * r, "target_down", "아래 추가 하락 목표"))
        else:
            # 3점 추세가 안 잡히면 최근 스윙(2점)만으로 일반 되돌림을 계산한다
            hi_i = int(np.argmax([c_["h"] for c_ in sub]))
            lo_i = int(np.argmin([c_["l"] for c_ in sub]))
            hi_v, lo_v = float(sub[hi_i]["h"]), float(sub[lo_i]["l"])
            span = hi_v - lo_v
            if span > 0:
                if lo_i < hi_i:
                    trend = "up_leg"
                    node["trend_text"] = "상승 레그 되돌림"
                    for r in FIB_RET_RATIOS:
                        ret.append(_lvl(r, hi_v - span * r, "support", "눌림 지지"))
                else:
                    trend = "down_leg"
                    node["trend_text"] = "하락 레그 반등"
                    for r in FIB_RET_RATIOS:
                        ret.append(_lvl(r, lo_v + span * r, "resistance", "반등 저항"))
        node["trend"] = trend
        node["retracement"] = ret
        node["extension"] = ext
        rets = {round(x["ratio"], 3): x for x in ret}
        exts = {round(x["ratio"], 3): x for x in ext}
        if trend == "up":
            bits = [f"{_FIB_RATIO_LABEL[r]}배 {exts[r]['price_text']}" for r in (1.0, 1.272, 1.618) if r in exts]
            sup_bits = [f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in FIB_RET_RATIOS if r in rets]
            node["summary"] = "상승 추세 · 3점 확장 목표 " + " · ".join(bits) + (" · 눌림 지지 " + " / ".join(sup_bits) if sup_bits else "")
            node["desc"] = (
                f"저점 {_price_text(_disp(float(pts[0]['price'])))} → 고점 {_price_text(_disp(float(pts[1]['price'])))}"
                f" → 눌림 {_price_text(_disp(float(pts[2]['price'])))} 기준이에요. "
                f"3점 확장 목표: " + " · ".join(f"{_FIB_RATIO_LABEL[r]}배 {exts[r]['price_text']}" for r in FIB_EXT_RATIOS if r in exts)
                + ". 일반 되돌림 지지: " + " · ".join(f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in FIB_RET_RATIOS if r in rets) + "."
            )
        elif trend == "down":
            res_bits = [f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in (0.382, 0.5) if r in rets]
            down_bits = [f"{_FIB_RATIO_LABEL[r]}배 {exts[r]['price_text']}" for r in (0.618, 1.0, 1.272, 1.618) if r in exts]
            node["summary"] = ("하락 추세 · 반등 저항 " + " / ".join(res_bits) + " · 아래 바닥 목표 " + " · ".join(down_bits))
            node["desc"] = (
                f"고점 {_price_text(_disp(float(pts[0]['price'])))} → 저점 {_price_text(_disp(float(pts[1]['price'])))}"
                f" → 반등 {_price_text(_disp(float(pts[2]['price'])))} 기준이에요. "
                f"반등 저항(일반 되돌림): " + " · ".join(f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in FIB_RET_RATIOS if r in rets)
                + ". 아래 추가 하락 목표(3점 확장): " + " · ".join(f"{_FIB_RATIO_LABEL[r]}배 {exts[r]['price_text']}" for r in FIB_EXT_RATIOS if r in exts) + "."
            )
        elif trend in ("up_leg", "down_leg"):
            role_txt = "눌림 지지" if trend == "up_leg" else "반등 저항"
            node["summary"] = (f"{node['trend_text']} · 일반 되돌림 {role_txt} "
                               + " / ".join(f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in FIB_RET_RATIOS if r in rets))
            node["desc"] = (f"최근 스윙 기준 일반 되돌림 {role_txt}: "
                            + " · ".join(f"{_FIB_RATIO_LABEL[r]} {rets[r]['price_text']}" for r in FIB_RET_RATIOS if r in rets)
                            + ". 3점 추세(고점·저점 3개)가 잡히면 확장 목표도 같이 보여드려요.")
        else:
            node["summary"] = "피보나치 레벨을 그릴 스윙이 부족해요"
        node["current"] = _disp(price)
        result[mode] = node
    return result


# ── 🕯️ 타점 안 반등 캔들 감지 (2026-12-28) ────────────────────────────────────
#   해당 모드 기준 봉(단타 15분/5분 · 스윙 일봉/4시간 · 장기 주봉)의 직전 마감 봉이
#   ① 타점 구간(1차/2차 매수존 내부 또는 ±1% 이내) 안에서 생겼고,
#   ② 반등 캔들 모양(긴 아래꼬리 · 상승 장악형 · 도지 후 지지 반등 · 2봉 연속 지지 버팀)이며,
#   ③ 거래량이 직전 20봉 평균 이상(≥ 1.0배) 실렸을 때만 '반등(바닥 확인) 캔들'로 인정한다(속임수 반등 방지).
#   (우선순위: 긴 아래꼬리/상승 장악형 → 도지 후 지지 반등 → 2봉 연속 지지 버팀)
#   화면 표시 이름(kind_txt, 어른들이 이해하기 쉬운 말):
#     hammer → '아래로 밀렸다 다시 올라옴 (긴 아래꼬리)' · engulfing → '앞 봉을 덮고 올라섬 (강한 양봉)'
#     doji → '힘겨루기 후 올라섬' · support2 → '안 빠지고 2번 연속 버팀'
_REB_TF_MIN = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240}
_REB_TF_LABEL = {"5m": "5분봉", "15m": "15분봉", "1d": "일봉", "4h": "4시간봉", "1w": "주봉"}
_KST = datetime.timezone(datetime.timedelta(hours=9))


def _reb_parse_ts(t: Any) -> Optional[datetime.datetime]:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", str(t or "").strip())
    if not m:
        return None
    try:
        return datetime.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                                 int(m.group(4) or 0), int(m.group(5) or 0), tzinfo=_KST)
    except Exception:
        return None


def _reb_last_closed_idx(cs: List[Dict[str, Any]], tf: str = "15m", now: Optional[datetime.datetime] = None,
                         day_close_h: float = 24.0) -> int:
    """cs에서 '직전 마감 봉'의 인덱스. 시각을 못 읽는 단순 데이터는 마지막 봉을 마감 봉으로 본다."""
    n = len(cs or [])
    if n == 0:
        return -1
    now_dt = now or datetime.datetime.now(_KST)
    if isinstance(now_dt, (int, float)):
        now_dt = datetime.datetime.fromtimestamp(now_dt, _KST)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=_KST)
    else:
        now_dt = now_dt.astimezone(_KST)
    if _reb_parse_ts(cs[-1].get("t")) is None:
        return n - 1
    tf = str(tf or "15m")
    today = now_dt.date()
    if tf in ("1d", "1w", "1M"):
        for i in range(n - 1, -1, -1):
            dt = _reb_parse_ts(cs[i].get("t"))
            if dt is None:
                return n - 1
            d = dt.date()
            if tf == "1d":
                close_dt = datetime.datetime(d.year, d.month, d.day, tzinfo=_KST) + datetime.timedelta(hours=day_close_h)
                closed = close_dt <= now_dt
            elif tf == "1w":
                ws = d - datetime.timedelta(days=d.weekday())
                cws = today - datetime.timedelta(days=today.weekday())
                closed = ws < cws
            else:
                closed = (d.year, d.month) < (today.year, today.month)
            if closed:
                return i
        return -1
    dur = _REB_TF_MIN.get(tf)
    if not dur:
        return n - 1
    for i in range(n - 1, -1, -1):
        dt = _reb_parse_ts(cs[i].get("t"))
        if dt is None:
            return n - 1
        if dt + datetime.timedelta(minutes=dur) <= now_dt:
            return i
    return -1


def _rebound_zone_list(zones: Optional[Dict[str, Any]], split: bool, mult: float = 1.0) -> List[Dict[str, Any]]:
    """모드 zones(화면 통화)를 캔들 단위로 환산한 1차/2차(3차) 타점 목록으로."""
    z = zones or {}
    m = (mult if (mult and mult > 0) else 1.0)
    out: List[Dict[str, Any]] = []

    def push(label: str, price: Any, lo: Any = None, hi: Any = None):
        try:
            p = float(price or 0) / m
        except Exception:
            p = 0.0
        if not (p > 0):
            return
        try:
            a = float(lo or 0) / m
        except Exception:
            a = 0.0
        try:
            b = float(hi or 0) / m
        except Exception:
            b = 0.0
        if not (a > 0):
            a = p
        if not (b > 0):
            b = p
        out.append({"label": label, "price": p, "lo": min(a, b), "hi": max(a, b)})

    if split:
        push("1차 타점", z.get("buy1"))
        push("2차 타점", z.get("buy2"))
        push("3차 타점", z.get("buy3"))
    else:
        push("1차 타점", z.get("entry"), z.get("entry_min"), z.get("entry_max"))
        push("2차 타점", z.get("buy2"))
    return out


def detect_rebound_candle(cs: Optional[List[Dict[str, Any]]], zones: Optional[List[Dict[str, Any]]],
                          tf: str = "15m", tf_label: str = "", idx: Optional[int] = None,
                          now: Optional[datetime.datetime] = None, day_close_h: float = 24.0) -> Dict[str, Any]:
    """직전 마감 봉이 타점 구간 안에서 거래량 실린 반등 캔들인지 검사한다."""
    try:
        if not cs or len(cs) < 21:
            return {"hit": False}
        if idx is None:
            idx = _reb_last_closed_idx(cs, tf, now=now, day_close_h=day_close_h)
        if idx is None or idx < 20 or idx >= len(cs):
            return {"hit": False}
        c = cs[idx]
        p = cs[idx - 1]
        o, h, l, cl = float(c.get("o") or 0), float(c.get("h") or 0), float(c.get("l") or 0), float(c.get("c") or 0)
        po, ph, pl, pc = float(p.get("o") or 0), float(p.get("h") or 0), float(p.get("l") or 0), float(p.get("c") or 0)
        if not (h > 0 and l > 0 and o > 0 and cl > 0):
            return {"hit": False}
        rng = max(0.0, h - l)
        body = abs(cl - o)
        lower = min(o, cl) - l
        eps = max(rng * 1e-6, o * 1e-9)
        # ② (a) 긴 아래꼬리 반등 캔들: 아래꼬리 ≥ 몸통의 2배 · 종가가 시가 근처 이상(양봉 포함)
        near_open_or_bull = cl >= o - max(rng * 0.05, o * 0.0005)
        hammer = (rng > 0 and lower >= 2.0 * body - eps and lower >= rng * 0.5
                  and near_open_or_bull and (cl - l) >= rng * 0.5)
        # ② (b) 상승 장악형 양봉: 직전 음봉 몸통을 덮는 강한 양봉
        prev_bear = pc < po - eps
        engulf = (prev_bear and cl > o + eps and o <= pc + max(po * 0.0005, eps)
                  and cl >= po - max(po * 0.0005, eps) and (cl - o) >= (po - pc) * 0.8 - eps)
        beauty = hammer or engulf
        # ② (c) 도지(십자) 후 지지 반등 캔들: 전 봉이 작은 몸통 도지(몸통 ≤ 전체 길이 22% · 힘겨루기)이고,
        #    마감 봉이 양봉으로 전 봉 몸통 위쪽(c.c > max(p.o, p.c)) 마감
        prev_doji = (ph > pl and abs(pc - po) <= max(1e-9, ph - pl) * 0.22)
        doji_bounce = (prev_doji and cl > o and cl > max(po, pc))
        # ② (d) 2봉 연속 지지 버팀 캔들: 전 봉 저점을 깨지 않고(c.l ≥ p.l × 0.998) 양봉으로 전 봉 종가 이상 마감
        two_support = (pl > 0 and cl > o and l >= pl * 0.998 and cl >= pc)
        if not (beauty or doji_bounce or two_support):
            return {"hit": False}
        # ③ 거래량: 직전 20봉 평균 거래량 이상(≥ 1.0배)
        vs = [float(cs[j].get("v") or 0) for j in range(idx - 20, idx)]
        avg_v = sum(vs) / 20.0
        cv = float(c.get("v") or 0)
        if not (avg_v > 0 and cv >= avg_v):
            return {"hit": False}
        # ① 타점 구간(매수존 내부 또는 ±1% 이내)에서 발생 — 반등 캔들이 밴드에 닿고 밴드 아래로 마감하지 않음
        #    (도지 후 반등 · 2봉 연속 버팀은 전 봉(p)도 같은 ±1% 구간과 겹치거나 근접해야 한다)
        best = None
        best_d = None
        best_sup = None
        best_sup_d = None
        for z in (zones or []):
            try:
                zlo = float(z.get("lo") or z.get("price") or 0)
                zhi = float(z.get("hi") or z.get("price") or 0)
            except Exception:
                continue
            if not (zlo > 0 and zhi > 0):
                continue
            lo_ext = min(zlo, zhi) * 0.99
            hi_ext = max(zlo, zhi) * 1.01
            c_ok = l <= hi_ext and cl >= lo_ext
            p_ok = pl > 0 and pl <= hi_ext and pc >= lo_ext
            zp = float(z.get("price") or ((zlo + zhi) / 2.0))
            dist = abs(cl - zp)
            if c_ok and (best is None or dist < best_d):
                best = z
                best_d = dist
            if c_ok and p_ok and (best_sup is None or dist < best_sup_d):
                best_sup = z
                best_sup_d = dist
        if beauty:
            if best is None:
                return {"hit": False}
            kind = "engulfing" if (engulf and not hammer) else ("hammer" if (hammer and not engulf) else "hammer+engulfing")
        elif doji_bounce:
            if best_sup is None:
                return {"hit": False}
            best = best_sup
            kind = "doji"
        else:
            if best_sup is None:
                return {"hit": False}
            best = best_sup
            kind = "support2"
        kind_txt = ("앞 봉을 덮고 올라섬 (강한 양봉)" if kind == "engulfing"
                    else ("아래로 밀렸다 다시 올라옴 (긴 아래꼬리)" if kind == "hammer"
                          else ("아래로 밀렸다 다시 올라옴 + 앞 봉을 덮고 올라섬" if kind == "hammer+engulfing"
                                else ("힘겨루기 후 올라섬" if kind == "doji" else "안 빠지고 2번 연속 버팀"))))
        return {
            "hit": True,
            "kind": kind,
            "kind_txt": kind_txt,
            "label": str(best.get("label") or "1차 타점"),
            "zone_price": float(best.get("price") or 0),
            "zone_lo": float(best.get("lo") or 0),
            "zone_hi": float(best.get("hi") or 0),
            "t": str(c.get("t") or ""),
            "tf": str(tf_label or _REB_TF_LABEL.get(tf, tf)),
            "close": cl,
            "low": l,
            "vol_ratio": round(cv / avg_v, 2),
            "idx": int(idx),
        }
    except Exception:
        return {"hit": False}


def attach_mode_rebounds(modes: Dict[str, Any], sources: Dict[str, List[tuple]], mult: float = 1.0,
                         day_close_h: float = 24.0) -> None:
    """모드별(day·swing·long)로 기준 봉의 직전 마감 반등 캔들을 감지해 modes[mk]['rebound']에 붙인다."""
    m_mul = (mult if (mult and mult > 0) else 1.0)
    for mk in ("day", "day_fast", "swing", "long"):
        m = modes.get(mk) or {}
        zones = _rebound_zone_list(m.get("zones"), bool(m.get("split")), m_mul)
        out: Dict[str, Any] = {"hit": False}
        if zones:
            for tf, cs in (sources.get(mk) or []):
                r = detect_rebound_candle(cs, zones, tf=tf, tf_label=_REB_TF_LABEL.get(tf, tf), day_close_h=day_close_h)
                if r.get("hit"):
                    out = r
                    break
        if out.get("hit"):
            for k in ("zone_price", "zone_lo", "zone_hi", "close", "low"):
                try:
                    out[k] = round(float(out.get(k) or 0) * m_mul, 6)
                except Exception:
                    pass
        m["rebound"] = out


# ── 🟨 핵심존(VAH 안착) + 💓 맥박선 봉 마감 신호 (2026-12-28) ─────────────────
#   해당 모드 기준 봉의 직전 마감 봉이 ① VAH(노란 박스 윗선) 위에 몸통 안착하고
#   ② 💓 맥박선이 초록(상승, 차트 맥박선 tDir=+1)이면 '매수 돌파 확정(confirmed)',
#   아직 VAH 직전(±1% 안)이면 '돌파 임박(imminent)'만 화면에 띄운다.
#   알림은 confirmed 확정일 때만 발화한다.
_COREZONE_NEAR_PCT = 0.01
_COREZONE_TF_LABEL = {"5m": "5분봉", "15m": "15분봉", "1d": "일봉", "1w": "주봉"}


def _pulse_supertrend_dir(cs: List[Dict[str, Any]], period: int = 10, mult: float = 3.0) -> List[int]:
    """차트 chSupertrend(cs, 10, 3.0)와 같은 슈퍼트렌드 방향(+1/-1/0) 시리즈."""
    n = len(cs or [])
    out = [0] * n
    if n < period + 1:
        return out
    h = np.array([float(c["h"]) for c in cs], dtype=float)
    l = np.array([float(c["l"]) for c in cs], dtype=float)
    cl = np.array([float(c["c"]) for c in cs], dtype=float)
    tr = np.zeros(n, dtype=float)
    tr[0] = h[0] - l[0]
    for i in range(1, n):
        tr[i] = max(float(h[i] - l[i]), abs(float(h[i] - cl[i - 1])), abs(float(l[i] - cl[i - 1])))
    atr: List[Optional[float]] = [None] * n
    atr[period - 1] = float(np.sum(tr[:period])) / period
    for i in range(period, n):
        atr[i] = (float(atr[i - 1]) * (period - 1) + float(tr[i])) / period
    val: List[Optional[float]] = [None] * n
    up = dn = 0.0
    d = 1
    for i in range(n):
        a = atr[i]
        if a is None:
            continue
        hl2 = (float(h[i]) + float(l[i])) / 2.0
        bu = hl2 + mult * a
        bd = hl2 - mult * a
        if i == 0 or val[i - 1] is None:
            up, dn, d = bu, bd, 1
            val[i] = dn
            out[i] = 1
            continue
        pc = float(cl[i - 1])
        if bu < up or pc > up:
            up = bu
        if bd > dn or pc < dn:
            dn = bd
        if d == 1 and float(cl[i]) < dn:
            d = -1
        elif d == -1 and float(cl[i]) > up:
            d = 1
        out[i] = d
        val[i] = dn if d == 1 else up
    return out


def _pulse_adx_series(cs: List[Dict[str, Any]], period: int = 14) -> List[Optional[float]]:
    """차트 chADX(cs, 14)와 같은 ADX 시리즈(횡보 < 18 → 맥박선 회색 처리용)."""
    n = len(cs or [])
    out: List[Optional[float]] = [None] * n
    if n <= period * 2:
        return out
    h = np.array([float(c["h"]) for c in cs], dtype=float)
    l = np.array([float(c["l"]) for c in cs], dtype=float)
    cl = np.array([float(c["c"]) for c in cs], dtype=float)
    tr = [0.0] * n
    pdm = [0.0] * n
    mdm = [0.0] * n
    for i in range(1, n):
        up = float(h[i] - h[i - 1])
        dn = float(l[i - 1] - l[i])
        pdm[i] = up if (up > dn and up > 0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0) else 0.0
        tr[i] = max(float(h[i] - l[i]), abs(float(h[i] - cl[i - 1])), abs(float(l[i] - cl[i - 1])))
    str_ = sum(tr[1:period + 1])
    sp = sum(pdm[1:period + 1])
    sm = sum(mdm[1:period + 1])
    dx: List[Optional[float]] = [None] * n
    for i in range(period, n):
        if i > period:
            str_ = str_ - str_ / period + tr[i]
            sp = sp - sp / period + pdm[i]
            sm = sm - sm / period + mdm[i]
        pi = 100.0 * sp / str_ if str_ > 0 else 0.0
        mi = 100.0 * sm / str_ if str_ > 0 else 0.0
        dx[i] = 100.0 * abs(pi - mi) / (pi + mi) if (pi + mi) > 0 else 0.0
    sdx = 0.0
    cnt = 0
    for i in range(period, period * 2):
        if dx[i] is not None:
            sdx += float(dx[i])
            cnt += 1
    if cnt > 0:
        out[period * 2 - 1] = sdx / cnt
        for i in range(period * 2, n):
            out[i] = (float(out[i - 1]) * (period - 1) + float(dx[i] or 0.0)) / period
    return out


def _calc_pulse_dir(cs: List[Dict[str, Any]], tf: str = "15m") -> List[int]:
    """💓 맥박선 방향 시리즈 — 차트 chCompute()의 tMid·tDir와 같은 식(+1 초록 · -1 빨강 · 0 회색)."""
    n = len(cs or [])
    out = [0] * n
    if n < 22:
        return out
    cl = np.array([float(c["c"]) for c in cs], dtype=float)
    vol = np.array([float(c.get("v") or 0.0) for c in cs], dtype=float)
    h = np.array([float(c["h"]) for c in cs], dtype=float)
    l = np.array([float(c["l"]) for c in cs], dtype=float)
    tp = (h + l + cl) / 3.0
    pv = np.cumsum(tp * vol)
    vv = np.cumsum(vol)
    vwap = np.where(vv > 0, pv / np.where(vv > 0, vv, 1.0), cl)
    ma = {p: sma(cl, p) for p in (5, 10, 20, 60, 120, 200)}
    em = {p: ema(cl, p) for p in (20, 60, 200)}
    parts = [(ma[5], 0.4), (ma[10], 0.6), (ma[20], 1.8), (ma[60], 1.6), (ma[120], 0.8), (ma[200], 0.8),
             (em[20], 1.8), (em[60], 1.6), (em[200], 0.8), (vwap, 1.8)]
    wsum = np.zeros(n, dtype=float)
    tsum = np.zeros(n, dtype=float)
    for arr, w in parts:
        ok = np.isfinite(arr)
        tsum = np.where(ok, tsum + np.where(ok, arr, 0.0) * w, tsum)
        wsum = np.where(ok, wsum + w, wsum)
    tmid: List[Optional[float]] = [float(tsum[i] / wsum[i]) if wsum[i] > 0 else None for i in range(n)]
    vol_sma = sma(vol, 20)
    vol_strong = [(bool(np.isfinite(vol_sma[i]) and vol_sma[i] > 0 and vol[i] >= vol_sma[i] * 1.15)) for i in range(n)]
    st_dir = _pulse_supertrend_dir(cs, 10, 3.0)
    adx = _pulse_adx_series(cs, 14)
    slope_gate = str(tf) in ("4h", "1d", "1w", "1M")
    prev_dir = 0
    for i in range(n):
        if adx[i] is not None and float(adx[i]) < 18.0:
            out[i] = 0
            continue
        s = 0
        if st_dir[i] == 1:
            s += 2
        elif st_dir[i] == -1:
            s -= 2
        if np.isfinite(ma[20][i]) and np.isfinite(ma[60][i]):
            s += 1 if ma[20][i] > ma[60][i] else -1
        if np.isfinite(ma[60][i]) and np.isfinite(ma[120][i]):
            s += 1 if ma[60][i] > ma[120][i] else -1
        if np.isfinite(em[20][i]) and np.isfinite(em[60][i]):
            s += 1 if em[20][i] > em[60][i] else -1
        if np.isfinite(em[60][i]) and np.isfinite(em[200][i]):
            s += 1 if em[60][i] > em[200][i] else -1
        raw = 1 if s > 0 else (-1 if s < 0 else 0)
        if raw == 0:
            out[i] = 0
            continue
        if prev_dir == 0 or raw == prev_dir:
            prev_dir = raw
            out[i] = raw
            continue
        ok = vol_strong[i]
        if ok and slope_gate:
            tb = tmid[i - 3] if i >= 3 else None
            ok = (tb is not None and tmid[i] is not None and (tmid[i] > tb if raw == 1 else tmid[i] < tb))
        if not ok:
            out[i] = prev_dir
            continue
        prev_dir = raw
        out[i] = raw
    return out


def detect_corezone_signal(cs: Optional[List[Dict[str, Any]]], tf: str = "15m", tf_label: str = "",
                           now: Optional[datetime.datetime] = None, day_close_h: float = 24.0,
                           mult: float = 1.0) -> Dict[str, Any]:
    """🟨 핵심존(VAH) + 💓 맥박선 봉 마감 신호.
    state: confirmed(직전 마감 봉이 VAH 위 몸통 안착 + 맥박선 초록) / imminent(VAH ±1% 안 · 마감 전) / none."""
    try:
        out: Dict[str, Any] = {"state": "none", "hit": False}
        if not cs or len(cs) < 12:
            return out
        va = _calc_value_area(cs)
        if not va:
            return out
        vah = float(va.get("vah") or 0.0)
        val = float(va.get("val") or 0.0)
        poc = float(va.get("poc") or 0.0)
        if not (vah > 0 and val > 0):
            return out
        idx = _reb_last_closed_idx(cs, tf, now=now, day_close_h=day_close_h)
        if idx is None or idx < 0 or idx >= len(cs):
            idx = len(cs) - 1
        c = cs[idx]
        o, h, l, cl = float(c.get("o") or 0), float(c.get("h") or 0), float(c.get("l") or 0), float(c.get("c") or 0)
        if not (o > 0 and h > 0 and l > 0 and cl > 0):
            return out
        tdir = _calc_pulse_dir(cs, tf)
        p_dir = int(tdir[idx]) if idx < len(tdir) else 0
        cur = float(cs[-1].get("c") or cl)
        body_lo = min(o, cl)
        body_above = bool(body_lo >= vah * (1.0 - 1e-9) and cl > vah)
        confirmed = bool(body_above and p_dir == 1)
        dist_pct = (vah - cur) / vah * 100.0
        near = abs(cur - vah) / vah <= _COREZONE_NEAR_PCT
        state = "confirmed" if confirmed else ("imminent" if near else "none")
        m = (mult if (mult and mult > 0) else 1.0)
        rnd = (lambda x: round(x, 4)) if m > 10 else (lambda x: round(x, 2))
        lbl = _COREZONE_TF_LABEL.get(str(tf), str(tf_label or tf or ""))
        return {
            "state": state,
            "hit": confirmed,
            "tf": lbl,
            "vah": rnd(vah * m),
            "val": rnd(val * m),
            "poc": rnd(poc * m),
            "open": rnd(o * m),
            "high": rnd(h * m),
            "low": rnd(l * m),
            "close": rnd(cl * m),
            "cur": rnd(cur * m),
            "t": str(c.get("t") or ""),
            "pulse": p_dir,
            "body_above": body_above,
            "dist_pct": round(dist_pct, 2),
        }
    except Exception:
        return {"state": "none", "hit": False}


def attach_mode_corezones(modes: Dict[str, Any], sources: Dict[str, Any], mult: float = 1.0,
                         day_close_h: float = 24.0) -> None:
    """모드별 기준 봉(단타 15분 · 빠른 단타 5분 · 스윙 일봉 · 장기 주봉)으로 핵심존+맥박선 신호를 붙인다."""
    m_mul = (mult if (mult and mult > 0) else 1.0)
    for mk in ("day", "day_fast", "swing", "long"):
        m = modes.get(mk)
        if m is None:
            m = {}
            modes[mk] = m
        src = sources.get(mk) or ("", [])
        tf, cs = (src[0], src[1]) if isinstance(src, (tuple, list)) and len(src) >= 2 else (str(src), [])
        try:
            m["corezone"] = detect_corezone_signal(cs, tf=tf, tf_label=_COREZONE_TF_LABEL.get(str(tf), ""),
                                                   day_close_h=day_close_h, mult=m_mul)
        except Exception:
            m["corezone"] = {"state": "none", "hit": False}


def analyze_for_parents(raw_q: str) -> Dict[str, Any]:
    info = resolve_input(raw_q)
    macro = fetch_macro_mood()

    if info["kind"] == "coin":
        coin = info["coin"]
        exchange = info.get("exchange", "upbit")
        coin_meta = get_coin_universe().get(coin) or {}
        upbit_krw = fetch_coin_krw_price(coin, exchange)
        usdkrw = fetch_usdkrw()
        mcap_detail = get_coin_mcap_detail(coin)
        mcap_usd = mcap_detail.get("mcap_usd")
        mcap_rank = mcap_detail.get("rank")
        mcap_krw_eok = (float(mcap_usd) * (usdkrw or 1360.0)) / 1e8 if mcap_usd else None
        kimchi = classify_kimchi_coin(coin, coin_meta, mcap_usd=mcap_usd, usdkrw=usdkrw)
        mcap_risk = build_mcap_risk("coin", mcap_krw_eok)
        small_cap_warn = None
        if (mcap_usd is not None and mcap_usd < 500_000_000) or (mcap_usd is None and coin not in UPBIT_NAME_MAP):
            small_cap_warn = "시가총액이 작은 소형 코인이에요. 세력 수급에 따라 위아래 변동폭이 매우 크니 단타든 스윙이든 소액으로만 천천히 접근하세요."

        tfs = ["1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M"]
        tf_data = {}
        futures_sentiment = None
        liq_raw = None
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=10)
        try:
            fs_fut = ex.submit(fetch_okx_futures_sentiment, coin, coin_meta)
            liq_fut = ex.submit(fetch_coinboss_liq_heatmap, coin, coin_meta)
            for tf, res in ex.map(lambda t: (t, fetch_coin_candles(coin, t, exchange=exchange)), tfs):
                tf_data[tf] = res
            try:
                futures_sentiment = fs_fut.result(timeout=3.9)
            except Exception:
                futures_sentiment = None
            try:
                liq_raw = liq_fut.result(timeout=3.4)
            except Exception:
                liq_raw = None
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        d_pack = tf_data.get("1d") or {"is_usd": True, "rows": []}
        d_cs = d_pack["rows"]
        if not d_cs:
            raise ValueError(f"'{raw_q}' 시세를 찾지 못했어요.")

        is_usd_src = d_pack["is_usd"]
        ref_last = d_cs[-1]["c"]
        prev_last = d_cs[-2]["c"] if len(d_cs) >= 2 else ref_last
        chg_pct = (ref_last - prev_last) / prev_last * 100.0 if prev_last else 0.0

        if is_usd_src:
            if upbit_krw and ref_last > 0:
                fair = ref_last * usdkrw
                kimp_pct = round((upbit_krw - fair) / fair * 100.0, 2)
                mult = upbit_krw / ref_last
                display_krw = upbit_krw
            else:
                kimp_pct = None
                mult = usdkrw
                display_krw = ref_last * usdkrw
        else:
            kimp_pct = None
            mult = 1.0
            display_krw = upbit_krw or ref_last

        # 비트코인은 CME 선물 주말 갭도 계산 (달러 + 업비트 원화 환산, 실패해도 메인 분석은 그대로)
        cme_gaps = None
        if coin == "BTC":
            try:
                fx_k = mult if (is_usd_src and mult and mult > 0) else (usdkrw or 1360.0)
                cme_gaps = fetch_btc_cme_gaps(krw_mult=fx_k, cur_krw=display_krw)
            except Exception:
                cme_gaps = None

        # CoinBoss 청산 자석(USD 기준)을 코인 원화 표시 기준으로 환산해 선물 심리에 붙임
        fx_krw = mult if (is_usd_src and mult > 0) else (usdkrw or 1360.0)
        liq_heatmap = _with_liq_krw(liq_raw, fx_krw)
        if liq_heatmap and (liq_heatmap.get("liq_above") or liq_heatmap.get("liq_below")):
            futures_sentiment = dict(futures_sentiment) if futures_sentiment else {
                "source": "OKX", "futures_unavailable": True,
                "state": "neutral", "badge": "균형", "tone": "neu", "tag": "",
                "plain": "OKX 선물 심리 데이터는 지금 불러오지 못했어요. 청산 자석은 CoinBoss 추정치예요.",
                "prob_delta_short": 0, "prob_delta_swing": 0, "numbers": "",
            }
            futures_sentiment.update({
                "liq_above": liq_heatmap.get("liq_above"),
                "liq_below": liq_heatmap.get("liq_below"),
                "liq_source": "CoinBoss", "liq_model": liq_heatmap.get("model"),
                "liq_range": liq_heatmap.get("range"),
                "liq_current_usd": liq_heatmap.get("current_price_usd"),
                "liq_updated_at": liq_heatmap.get("updated_at"),
            })

        c1m = tf_data.get("1m", {}).get("rows") or d_cs
        c5m = tf_data.get("5m", {}).get("rows") or c1m
        c15 = tf_data.get("15m", {}).get("rows") or d_cs
        c1h = tf_data.get("1h", {}).get("rows") or d_cs
        c4h_raw = tf_data.get("4h", {}).get("rows") or []
        c1w = tf_data.get("1w", {}).get("rows") or d_cs
        c1M = tf_data.get("1M", {}).get("rows") or c1w
        if coin == "BTC":
            bs = fetch_bitstamp_btc_macro()
            if bs.get("1M"):
                c1M = bs["1M"]
            if bs.get("1w"):
                c1w = bs["1w"]

        fmt_coin = lambda krw_v: f"{fmt_krw_str(krw_v)}\n({fmt_usd_str(krw_v / mult)})" if mult > 0 else fmt_krw_str(krw_v)
        fmt_u_coin = lambda u_v: fmt_coin(u_v * mult) if mult > 0 else fmt_krw_str(u_v)

        wave_M = _attach_breakdown_targets(estimate_wave(c1M, 0.12, fmt_u_fn=fmt_u_coin), c1M, fmt_u_fn=fmt_u_coin)
        wave_w = _attach_breakdown_targets(estimate_wave(c1w, 0.08, fmt_u_fn=fmt_u_coin), c1w, fmt_u_fn=fmt_u_coin)
        wave_d = estimate_wave(d_cs, 0.05, fmt_u_fn=fmt_u_coin)
        wave_15 = estimate_wave(c15, 0.015, fmt_u_fn=fmt_u_coin, use_ema=True)
        macro_down = (
            wave_w["bias"] == "bear" or wave_M["bias"] == "bear"
            or wave_w["phase"] in ("조정·바닥권", "조정 중 반등", "깊은 조정")
            or wave_M["phase"] in ("조정·바닥권", "조정 중 반등", "깊은 조정")
        )
        wave_d = _align_wave_with_macro(wave_d, macro_down, is_short=False, fmt_u_fn=fmt_u_coin)
        is_down = macro_down or wave_d["bias"] == "bear"

        macro_cs = c1M if len(c1M) >= 18 else c1w
        c4h = c4h_raw if len(c4h_raw) >= 40 else resample_candles(c1h, 4)
        macro_mood = fetch_macro_mood()
        usdt_tone = (macro_mood.get("usdt_d") or {}).get("tone", "neu")
        try:
            fib_levels = calc_fib_extension(c5m, c15, d_cs, c1w, ref_last, mult, "KRW")
        except Exception:
            fib_levels = {}
        # 🔗 핵심 지지·저항(천장1~6 / 바닥1~6) — 모드별 봉(단타 15분 · 스윙 일봉 · 장기 주봉)으로 계산해 타점과 연동
        _liq_up_raw = _liq_dn_raw = None
        _liq_list: List[float] = []
        _fs_l = futures_sentiment or {}
        if mult and mult > 0:
            for _lk in ("liq_above", "liq_below"):
                try:
                    _lv = float((_fs_l.get(_lk) or {}).get("price_krw"))
                except Exception:
                    _lv = None
                if _lv and _lv > 0:
                    _liq_list.append(_lv / mult)
                    if _lk == "liq_above":
                        _liq_up_raw = _lv / mult
                    else:
                        _liq_dn_raw = _lv / mult
        _zc_day = _kz_ctx(c15, True, _liq_list, "15m", _liq_up_raw, _liq_dn_raw, mult)
        _zc_day_fast = _kz_ctx(c5m, True, _liq_list, "5m", _liq_up_raw, _liq_dn_raw, mult)
        _zc_swing = _kz_ctx(d_cs, True, _liq_list, "1d", _liq_up_raw, _liq_dn_raw, mult)
        _zc_long = _kz_ctx(c1w, True, _liq_list, "1w", _liq_up_raw, _liq_dn_raw, mult)
        day_plan = build_tight_short_plan(c15, c5m, c1h, c4h, mult, c15[-1]["c"], fmt_coin, is_down, False, usdt_tone=usdt_tone, is_coin=True, fib_ref=fib_levels.get("day"), zctx=_zc_day)
        # ⚡ 빠른 단타(5분·1분): 5분봉 타점/피보/바닥/추세선 + 15분 상위 추세 + 1분 진입 신호
        day_fast_plan = build_tight_short_plan(c15, c5m, c1h, c4h, mult, c5m[-1]["c"], fmt_coin, is_down, True, usdt_tone=usdt_tone, is_coin=True, fib_ref=fib_levels.get("day_fast"), zctx=_zc_day_fast)
        swing_plan = build_swing_plan(d_cs, c4h, mult, ref_last, fmt_coin, wave_d, is_coin=True, fib_ref=fib_levels.get("swing"), zctx=_zc_swing)
        long_plan = build_fib_swing_long(macro_cs, d_cs, mult, ref_last, fmt_coin, wave_w, is_btc=(coin == "BTC"), is_coin=True, fib_ref=fib_levels.get("long"), zctx=_zc_long)
        modes = {
            "scalp": day_plan,
            "day": day_plan,
            "day_fast": day_fast_plan,
            "swing": swing_plan,
            "long": long_plan,
            "swing_long": long_plan,
        }

        rule_note = "비트코인은 비트스탬프 월봉·주봉 대파동과 피보나치 기준으로 1·2·3차 매수존을 잡았어요." if coin == "BTC" else "스윙·장기는 월·주·일봉 큰 파동 + 피보나치 기준으로 1·2·3차 매수존과 손절을 잡았어요."

        pwr_d = detect_easy_power_signals(d_cs)
        cdl_d = analyze_daily_candle(d_cs)
        cdl_w = analyze_daily_candle(c1w, "주봉")
        if cdl_d["warn"]:
            for mk in ("day", "day_fast"):
                w_prev = modes[mk].get("warn") or ""
                modes[mk]["warn"] = (cdl_d["warn"] + (" " + w_prev if w_prev else "")).strip()
        pwr_h = detect_easy_power_signals(c1h)
        trend_d = calc_easy_trend(np.array([c["c"] for c in d_cs]))
        timing_d = calc_easy_timing(np.array([c["h"] for c in d_cs]), np.array([c["l"] for c in d_cs]), np.array([c["c"] for c in d_cs]))
        short_src = c15 if len(c15) >= 40 else c1h
        trend_short = calc_easy_trend(np.array([c["c"] for c in short_src]))
        timing_short = calc_easy_timing(np.array([c["h"] for c in short_src]), np.array([c["l"] for c in short_src]), np.array([c["c"] for c in short_src]))

        if pwr_d["type"] == "bull":
            verdict = ("매수 힘 모이는 중 · 분할·단타 대응", "bull", "가격은 버티고 매수 힘이 모이는 신호가 떴어요. 단타는 손절 지켜서, 스윙은 아래 매수존에서 나눠 보세요.")
        elif wave_w["bias"] == "bear" and wave_d["bias"] == "bear":
            verdict = ("하락 힘 강함 · 짧은 손절선·매수존 엄수", "bear", "주봉·일봉 모두 하락 흐름이에요. 단타는 손절가를 꼭 지키고, 스윙은 아래 매수존까지 천천히 기다리세요.")
        elif is_down:
            verdict = ("큰 흐름은 조정 중 · 짧은 단타만 손절 지켜서 대응", "warn", "큰 파동이 조정·바닥을 다지는 중이에요. 단타는 손절가를 꼭 지키고, 스윙은 아래 매수존을 기다리세요.")
        elif wave_w["bias"] == "bull":
            verdict = ("큰 흐름 상승 중 · 분할·단타 모두 유리", "bull", "큰 파동이 상승 쪽이에요. 아래 단타 자리나 스윙 매수존에서 편하게 대응하세요.")
        else:
            verdict = ("큰 흐름 탐색 중 · 정해진 자리만 대응", "warn", "방향을 잡아가는 구간이에요. 추격하지 말고 아래 타점이나 1·2차 매수존 올 때만 들어가세요.")

        def _r(v): return round(v * mult) if v * mult >= 100 else round(v * mult, 2)
        chart_krw = [{"t": c["t"], "o": _r(c["o"]), "h": _r(c["h"]), "l": _r(c["l"]), "c": _r(c["c"]), "v": float(c.get("v") or 0)} for c in d_cs[-60:]]
        try:
            trailing_stop_levels = calc_trailing_stop_levels(c5m, c15, d_cs, c1w, ref_last, mult)
        except Exception:
            trailing_stop_levels = {}
        try:
            trendlines = calc_trendlines(c5m, c15, d_cs, c1w, ref_last, mult, "KRW")
        except Exception:
            trendlines = {}

        # 수급·힘·변동성 지표(2026-12-26): 모드별(빠른 단타 5분 · 단타 15분 · 스윙 일봉 · 장기 주봉)
        flow_map = {
            "day": calc_flow_indicators(c15, mult, "KRW"),
            "day_fast": calc_flow_indicators(c5m, mult, "KRW"),
            "swing": calc_flow_indicators(d_cs, mult, "KRW"),
            "long": calc_flow_indicators(c1w, mult, "KRW"),
        }
        _cur_disp = ref_last * mult
        for _mk, _cs_src in (("day", c15), ("day_fast", c5m), ("swing", d_cs), ("long", c1w)):
            try:
                _atr_chk = build_atr_check(float((modes[_mk].get("zones") or {}).get("stop") or 0), _cur_disp, _cs_src)
            except Exception:
                _atr_chk = None
            if _atr_chk:
                modes[_mk]["atr_check"] = _atr_chk
        c4h = c4h_raw if len(c4h_raw) >= 40 else resample_candles(c1h, 4)
        # 🕯️ 타점 안 반등 캔들 감지 (빠른 단타 5분 / 단타 15분·5분 / 스윙 일봉·4시간 / 장기 주봉)
        try:
            attach_mode_rebounds(modes, {"day": [("15m", c15), ("5m", c5m)],
                                         "day_fast": [("5m", c5m)],
                                         "swing": [("1d", d_cs), ("4h", c4h)],
                                         "long": [("1w", c1w)]},
                                 mult, day_close_h=(33.0 if is_usd_src else 24.0))
        except Exception:
            for _mk in ("day", "day_fast", "swing", "long"):
                modes[_mk].setdefault("rebound", {"hit": False})
        # 🟨 핵심존(VAH 안착) + 💓 맥박선 봉 마감 신호 (기준 봉: 단타 15분 · 빠른 단타 5분 · 스윙 일봉 · 장기 주봉)
        try:
            attach_mode_corezones(modes, {"day": ("15m", c15), "day_fast": ("5m", c5m),
                                          "swing": ("1d", d_cs), "long": ("1w", c1w)},
                                  mult, day_close_h=(33.0 if is_usd_src else 24.0))
        except Exception:
            for _mk in ("day", "day_fast", "swing", "long"):
                modes[_mk].setdefault("corezone", {"state": "none", "hit": False})
        c3d = resample_candles(d_cs, 3)
        s_tfs = [
            build_tf_signals(c1m, "1분봉 (진입봉)", use_ema=True, mult=mult, cur_label="KRW"),
            build_tf_signals(c5m, "5분봉", use_ema=True, mult=mult, cur_label="KRW"),
            build_tf_signals(c15, "15분봉", use_ema=True, mult=mult, cur_label="KRW"),
            build_tf_signals(c1h, "1시간봉", use_ema=True, mult=mult, cur_label="KRW"),
        ]
        swing_tfs = [
            build_tf_signals(c4h, "4시간봉", mult=mult, cur_label="KRW"),
            build_tf_signals(d_cs, "일봉", mult=mult, cur_label="KRW"),
            build_tf_signals(c3d, "3일봉", mult=mult, cur_label="KRW"),
        ]
        l_tfs = [
            build_tf_signals(c1w, "주봉", mult=mult, cur_label="KRW"),
            build_tf_signals(c1M, "월봉", mult=mult, cur_label="KRW"),
        ]
        mcap_info = None
        if mcap_usd and mcap_usd > 0:
            rk = mcap_rank if mcap_rank else (_MCAP_CACHE.get("rank") or {}).get(coin)
            krw_eok = (float(mcap_usd) * (usdkrw or 1360.0)) / 1e8
            mcap_info = f"시가총액 약 {_fmt_krw_cap(krw_eok)} ({_fmt_usd_cap(float(mcap_usd))})" + (f" · 코인 시총 {rk}위" if rk else "")

        easy_signals = {
            "power_daily": pwr_d, "power_hourly": pwr_h,
            "trend": trend_d, "timing": timing_d,
            "trend_short": trend_short, "timing_short": timing_short,
            "overlap_scalp": score_pick_signals(c15, "단타", daily_cs=None, futures=futures_sentiment),
            "overlap_swing": score_pick_signals(d_cs, "스윙", daily_cs=d_cs, futures=futures_sentiment),
            "overlap_long": score_pick_signals(c1w, "장기", daily_cs=None),
            "short_tfs": s_tfs, "swing_tfs": swing_tfs, "long_tfs": l_tfs,
            "daily_candle": cdl_d,
            "summary_fast_day": summarize_tf_group(s_tfs[:3], "빠른 단타", entry_hint=modes["day_fast"]["entry"].split("\n")[0], c1m_cs=c1m, futures=futures_sentiment, flow=flow_map["day_fast"], atr_check=modes["day_fast"].get("atr_check")),
            "summary_short": summarize_tf_group(s_tfs, "단타", entry_hint=modes["day"]["entry"].split("\n")[0], c1m_cs=c1m, futures=futures_sentiment, flow=flow_map["day"], atr_check=modes["day"].get("atr_check")),
            "summary_swing": summarize_tf_group(swing_tfs, "스윙", daily_candle=cdl_d, futures=futures_sentiment, flow=flow_map["swing"], atr_check=modes["swing"].get("atr_check")),
            "summary_long": summarize_tf_group(l_tfs, "장기", weekly_candle=cdl_w, flow=flow_map["long"], atr_check=modes["long"].get("atr_check")),
            **({"futures_sentiment": futures_sentiment} if futures_sentiment else {}),
        }
        try:
            _attach_star_recs(modes, easy_signals, display_krw)
        except Exception:
            pass

        return {
            "kind": "coin", "name": info["name"], "price_display": display_krw,
            "exchange": exchange, "exchange_label": ("빗썸" if exchange == "bithumb" else "업비트"),
            "exchange_badge": coin_listing_badge(coin_meta),
            "listed_both": bool(coin_meta.get("listed_both")), "exclusive_exchange": coin_meta.get("exclusive_exchange"),
            "market_warning": bool(coin_meta.get("warning")),
            "market_warning_reasons": list(coin_meta.get("reasons") or []),
            "price_usd": round(ref_last, 4) if is_usd_src else (round(display_krw / usdkrw, 4) if usdkrw else None),
            "kimp_pct": kimp_pct, "chg_pct": round(chg_pct, 2), "currency": "KRW",
            "mult": mult,
            "fx_usdkrw": round(float(usdkrw), 2) if usdkrw else None,
            "mcap_info": mcap_info,
            "small_cap_warn": small_cap_warn,
            "is_kimchi": bool(kimchi["is_kimchi"]), "kimchi_kind": kimchi["kimchi_kind"],
            "kimchi_reason": kimchi["kimchi_reason"],
            "kimchi_note": KIMCHI_NOTE if kimchi["is_kimchi"] else "",
            "mcap_usd": round(float(mcap_usd), 2) if mcap_usd else None,
            "mcap_krw_eok": round(float(mcap_krw_eok), 1) if mcap_krw_eok else None,
            "mcap_level": mcap_risk["mcap_level"], "mcap_badge": mcap_risk["mcap_badge"],
            "mcap_warn_title": mcap_risk["mcap_warn_title"], "mcap_warn_text": mcap_risk["mcap_warn_text"],
            "macro": {"usdt_d": macro["usdt_d"], "btc_d": macro["btc_d"], "vix": macro["vix"]},
            "btc_down": get_btc_down_state(),
            "verdict": {"title": verdict[0], "tone": verdict[1], "desc": verdict[2]},
            "rule_note": rule_note, "modes": modes, "is_down": is_down,
            "waves": {"monthly": wave_M, "weekly": wave_w, "daily": wave_d, "m15": wave_15},
            "patterns": collect_chart_patterns([("일봉", d_cs, 0.04), ("4시간봉", c4h, 0.025), ("15분봉", c15, 0.012)], mult, "원"),
            "easy_signals": easy_signals,
            "chart": chart_krw,
            "trailing_stop_levels": trailing_stop_levels,
            "trendlines": trendlines,
            "fib_levels": fib_levels,
            "flow": flow_map,
            "gaps": cme_gaps,
        }

    # STOCK
    sym = info["symbol"]
    cur = info.get("currency", "USD")
    fmt_s = (lambda x: fmt_krw_str(x)) if cur == "KRW" else (lambda x: f"${x:,.2f}")
    tfs = ["1m", "5m", "15m", "1h", "1d", "1w", "1M"]
    tf_data = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as ex:
        for tf, rows in ex.map(lambda t: (t, fetch_yahoo_candles(sym, t)), tfs):
            tf_data[tf] = rows
    d_cs = tf_data.get("1d") or []
    if not d_cs:
        raise ValueError(f"'{raw_q}' 주식 시세를 찾지 못했어요.")
    price = d_cs[-1]["c"]
    prev = d_cs[-2]["c"] if len(d_cs) >= 2 else price
    chg_pct = (price - prev) / prev * 100.0 if prev else 0.0
    disp_name = info["name"]
    nv = fetch_naver_kr_basic(sym)
    if nv:
        disp_name = nv["name"]
        price = nv["price"]
        chg_pct = nv["chg_pct"]
    elif disp_name == sym:
        try:
            ym = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=5d", headers=HEADERS, timeout=3).json()["chart"]["result"][0]["meta"]
            if ym.get("shortName"):
                disp_name = f"{ym['shortName']} ({sym})"
        except Exception:
            pass

    # Check small-cap stock via average daily dollar/KRW volume & blue-chip set
    avg_val = sum(c["c"] * c["v"] for c in d_cs[-10:]) / max(1, len(d_cs[-10:]))
    is_bluechip = (sym in KR_NAME_MAP and sym not in ("126640.KQ",)) or (sym in US_NAME_MAP)
    small_cap_warn = None
    if not is_bluechip and ((cur == "KRW" and avg_val < 15_000_000_000) or (cur == "USD" and avg_val < 30_000_000)):
        small_cap_warn = "시가총액이나 거래대금이 작은 소형주예요. 위아래 변동폭이 매우 클 수 있으니 소액 분할로만 접근하세요."

    # 주식 안 메워진 일봉 갭 (실패해도 메인 분석은 그대로)
    gap_info = None
    try:
        gap_info = detect_stock_unfilled_gaps(d_cs, cur_price=price, lookback=120, min_gap_pct=0.5,
                                              max_each_side=2, currency=cur)
    except Exception:
        gap_info = None

    c5m = tf_data.get("5m") or d_cs
    c1m = tf_data.get("1m") or c5m
    c15 = tf_data.get("15m") or d_cs
    c1h = tf_data.get("1h") or d_cs
    c1w = tf_data.get("1w") or d_cs
    c1M = tf_data.get("1M") or c1w

    wave_M = _attach_breakdown_targets(estimate_wave(c1M, 0.10, fmt_u_fn=fmt_s), c1M, fmt_u_fn=fmt_s)
    wave_w = _attach_breakdown_targets(estimate_wave(c1w, 0.07, fmt_u_fn=fmt_s), c1w, fmt_u_fn=fmt_s)
    wave_d = estimate_wave(d_cs, 0.04, fmt_u_fn=fmt_s)
    wave_15 = estimate_wave(c15, 0.012, fmt_u_fn=fmt_s, use_ema=True)
    macro_down = (
        wave_w["bias"] == "bear" or wave_M["bias"] == "bear"
        or wave_w["phase"] in ("조정·바닥권", "조정 중 반등", "깊은 조정")
        or wave_M["phase"] in ("조정·바닥권", "조정 중 반등", "깊은 조정")
    )
    wave_d = _align_wave_with_macro(wave_d, macro_down, is_short=False, fmt_u_fn=fmt_s)
    is_down = macro_down or wave_d["bias"] == "bear"

    c4h = resample_candles(c1h, 4)
    dxy_tone = ((macro.get("dxy") or {}).get("tone")) or "neu"
    try:
        fib_levels = calc_fib_extension(c5m, c15, d_cs, c1w, price, 1.0, cur)
    except Exception:
        fib_levels = {}
    # 🔗 핵심 지지·저항(천장1~6 / 바닥1~6) — 모드별 봉(단타 15분 · 스윙 일봉 · 장기 주봉)으로 계산해 타점과 연동 (주식은 청산 자석 없음)
    _zc_day = _kz_ctx(c15, False, None, "15m")
    _zc_day_fast = _kz_ctx(c5m, False, None, "5m")
    _zc_swing = _kz_ctx(d_cs, False, None, "1d")
    _zc_long = _kz_ctx(c1w, False, None, "1w")
    day_plan = build_tight_short_plan(c15, c5m, c1h, c4h, 1.0, c15[-1]["c"], fmt_s, is_down, False, usdt_tone="neu", is_coin=False, dxy_tone=dxy_tone, fib_ref=fib_levels.get("day"), zctx=_zc_day)
    # ⚡ 빠른 단타(5분·1분): 5분봉 타점/피보/바닥/추세선 + 15분 상위 추세 + 1분 진입 신호
    day_fast_plan = build_tight_short_plan(c15, c5m, c1h, c4h, 1.0, c5m[-1]["c"], fmt_s, is_down, True, usdt_tone="neu", is_coin=False, dxy_tone=dxy_tone, fib_ref=fib_levels.get("day_fast"), zctx=_zc_day_fast)
    swing_plan = build_swing_plan(d_cs, c1h, 1.0, price, fmt_s, wave_d, is_coin=False, dxy_tone=dxy_tone, fib_ref=fib_levels.get("swing"), zctx=_zc_swing)
    long_plan = build_fib_swing_long(c1M if len(c1M) >= 18 else c1w, d_cs, 1.0, price, fmt_s, wave_w, is_btc=False, is_coin=False, dxy_tone=dxy_tone, fib_ref=fib_levels.get("long"), zctx=_zc_long)
    modes = {
        "scalp": day_plan,
        "day": day_plan,
        "day_fast": day_fast_plan,
        "swing": swing_plan,
        "long": long_plan,
        "swing_long": long_plan,
    }

    pwr_d = detect_easy_power_signals(d_cs)
    cdl_d = analyze_daily_candle(d_cs)
    cdl_w = analyze_daily_candle(c1w, "주봉")
    if cdl_d["warn"]:
        for mk in ("day", "day_fast"):
            w_prev = modes[mk].get("warn") or ""
            modes[mk]["warn"] = (cdl_d["warn"] + (" " + w_prev if w_prev else "")).strip()
    pwr_h = detect_easy_power_signals(c1h)
    trend_d = calc_easy_trend(np.array([c["c"] for c in d_cs]))
    timing_d = calc_easy_timing(np.array([c["h"] for c in d_cs]), np.array([c["l"] for c in d_cs]), np.array([c["c"] for c in d_cs]))
    short_src = c15 if len(c15) >= 40 else (c1h if len(c1h) >= 40 else d_cs)
    trend_short = calc_easy_trend(np.array([c["c"] for c in short_src]))
    timing_short = calc_easy_timing(np.array([c["h"] for c in short_src]), np.array([c["l"] for c in short_src]), np.array([c["c"] for c in short_src]))

    if wave_w["bias"] == "bear" and wave_d["bias"] == "bear":
        verdict = ("하락 힘 강함 · 짧은 손절선·매수존 엄수", "bear", "주봉·일봉 모두 하락 흐름이에요. 단타는 손절가를 꼭 지키고, 스윙은 아래 매수존까지 천천히 기다리세요.")
    elif is_down:
        verdict = ("큰 흐름은 조정 중 · 짧은 단타만 손절 지켜서 대응", "warn", "큰 파동이 조정·바닥을 다지는 중이에요. 단타는 손절가를 꼭 지키고, 스윙은 아래 매수존을 기다리세요.")
    elif wave_w["bias"] == "bull":
        verdict = ("큰 흐름 상승 중 · 분할·단타 모두 유리", "bull", "큰 파동이 상승 추세예요. 아래 단타 자리나 1·2차 매수존에서 편하게 대응하세요.")
    else:
        verdict = ("큰 흐름 탐색 중 · 정해진 자리만 대응", "warn", "방향이 정해지는 자리예요. 추격하지 말고 정해진 타점이나 매수존에서만 들어가세요.")

    c4h = resample_candles(c1h, 4)
    c3d = resample_candles(d_cs, 3)
    s_tfs = [
        build_tf_signals(c1m, "1분봉 (진입봉)", use_ema=True, cur_label=cur),
        build_tf_signals(c5m, "5분봉", use_ema=True, cur_label=cur),
        build_tf_signals(c15, "15분봉", use_ema=True, cur_label=cur),
        build_tf_signals(c1h, "1시간봉", use_ema=True, cur_label=cur),
    ]
    swing_tfs = [
        build_tf_signals(c4h, "4시간봉", cur_label=cur),
        build_tf_signals(d_cs, "일봉", cur_label=cur),
        build_tf_signals(c3d, "3일봉", cur_label=cur),
    ]
    l_tfs = [
        build_tf_signals(c1w, "주봉", cur_label=cur),
        build_tf_signals(c1M, "월봉", cur_label=cur),
    ]
    _usdkrw_s = fetch_usdkrw() or 1360.0
    mcap_info = get_kr_stock_mcap(sym) if cur == "KRW" else get_us_stock_mcap(sym, _usdkrw_s)
    _usd_mc = None
    try:
        if cur == "KRW":
            _mcap_eok = get_kr_stock_mcap_eok(sym)
        else:
            _usd_mc = get_us_stock_mcap_usd(sym)
            _mcap_eok = (_usd_mc * _usdkrw_s / 1e8) if _usd_mc else None
    except Exception:
        _mcap_eok = None
    _mcap_risk = build_mcap_risk("stock", _mcap_eok)
    try:
        trailing_stop_levels = calc_trailing_stop_levels(c5m, c15, d_cs, c1w, price, 1.0)
    except Exception:
        trailing_stop_levels = {}
    try:
        trendlines = calc_trendlines(c5m, c15, d_cs, c1w, price, 1.0, cur)
    except Exception:
        trendlines = {}

    # 수급·힘·변동성 지표(2026-12-26): 모드별(빠른 단타 5분 · 단타 15분 · 스윙 일봉 · 장기 주봉)
    flow_map = {
        "day": calc_flow_indicators(c15, 1.0, cur),
        "day_fast": calc_flow_indicators(c5m, 1.0, cur),
        "swing": calc_flow_indicators(d_cs, 1.0, cur),
        "long": calc_flow_indicators(c1w, 1.0, cur),
    }
    for _mk, _cs_src in (("day", c15), ("day_fast", c5m), ("swing", d_cs), ("long", c1w)):
        try:
            _atr_chk = build_atr_check(float((modes[_mk].get("zones") or {}).get("stop") or 0), price, _cs_src)
        except Exception:
            _atr_chk = None
        if _atr_chk:
            modes[_mk]["atr_check"] = _atr_chk

    # 🕯️ 타점 안 반등 캔들 감지 (빠른 단타 5분 / 단타 15분·5분 / 스윙 일봉·4시간 / 장기 주봉)
    try:
        attach_mode_rebounds(modes, {"day": [("15m", c15), ("5m", c5m)],
                                     "day_fast": [("5m", c5m)],
                                     "swing": [("1d", d_cs), ("4h", c4h)],
                                     "long": [("1w", c1w)]},
                             1.0, day_close_h=(15.5 if cur == "KRW" else 30.0))
    except Exception:
        for _mk in ("day", "day_fast", "swing", "long"):
            modes[_mk].setdefault("rebound", {"hit": False})
    # 🟨 핵심존(VAH 안착) + 💓 맥박선 봉 마감 신호 (기준 봉: 단타 15분 · 빠른 단타 5분 · 스윙 일봉 · 장기 주봉)
    try:
        attach_mode_corezones(modes, {"day": ("15m", c15), "day_fast": ("5m", c5m),
                                      "swing": ("1d", d_cs), "long": ("1w", c1w)},
                              1.0, day_close_h=(15.5 if cur == "KRW" else 30.0))
    except Exception:
        for _mk in ("day", "day_fast", "swing", "long"):
            modes[_mk].setdefault("corezone", {"state": "none", "hit": False})

    easy_signals = {
        "power_daily": pwr_d, "power_hourly": pwr_h,
        "trend": trend_d, "timing": timing_d,
        "trend_short": trend_short, "timing_short": timing_short,
        "overlap_scalp": score_pick_signals(c15 if len(c15) >= 40 else d_cs, "단타", daily_cs=None),
        "overlap_swing": score_pick_signals(d_cs, "스윙", daily_cs=d_cs),
        "overlap_long": score_pick_signals(c1w, "장기", daily_cs=None),
        "short_tfs": s_tfs, "swing_tfs": swing_tfs, "long_tfs": l_tfs,
        "daily_candle": cdl_d,
        "summary_fast_day": summarize_tf_group(s_tfs[:3], "빠른 단타", entry_hint=modes["day_fast"]["entry"].split("\n")[0], c1m_cs=c1m, flow=flow_map["day_fast"], atr_check=modes["day_fast"].get("atr_check")),
        "summary_short": summarize_tf_group(s_tfs, "단타", entry_hint=modes["day"]["entry"].split("\n")[0], c1m_cs=c1m, flow=flow_map["day"], atr_check=modes["day"].get("atr_check")),
        "summary_swing": summarize_tf_group(swing_tfs, "스윙", daily_candle=cdl_d, flow=flow_map["swing"], atr_check=modes["swing"].get("atr_check")),
        "summary_long": summarize_tf_group(l_tfs, "장기", weekly_candle=cdl_w, flow=flow_map["long"], atr_check=modes["long"].get("atr_check")),
    }
    try:
        _attach_star_recs(modes, easy_signals, price)
    except Exception:
        pass

    return {
        "kind": "stock", "name": disp_name, "price_display": round(price, 2),
        "chg_pct": round(chg_pct, 2), "currency": cur,
        "mult": 1.0,
        "fx_usdkrw": round(float(_usdkrw_s), 2),
        "mcap_info": mcap_info,
        "small_cap_warn": small_cap_warn,
        "is_kimchi": False, "kimchi_kind": "", "kimchi_reason": "", "kimchi_note": "",
        "mcap_usd": round(float(_usd_mc), 2) if _usd_mc else None,
        "mcap_krw_eok": round(float(_mcap_eok), 1) if _mcap_eok else None,
        "mcap_level": _mcap_risk["mcap_level"], "mcap_badge": _mcap_risk["mcap_badge"],
        "mcap_warn_title": _mcap_risk["mcap_warn_title"], "mcap_warn_text": _mcap_risk["mcap_warn_text"],
        "macro": {"nas100": macro["nas100"], "vix": macro["vix"], "dxy": macro.get("dxy") or {"val": None, "chg": None, "msg": "달러인덱스 조회 중", "tone": "neu"}},
        "verdict": {"title": verdict[0], "tone": verdict[1], "desc": verdict[2]},
        "rule_note": "큰 파동 기준, 1·2·3차로 나눠서 천천히 모아가는 자리예요.",
        "modes": modes, "is_down": is_down,
        "waves": {"monthly": wave_M, "weekly": wave_w, "daily": wave_d, "m15": wave_15},
        "patterns": collect_chart_patterns([("일봉", d_cs, 0.035), ("1시간봉", c1h, 0.02), ("15분봉", c15, 0.012)], 1.0, "원" if cur == "KRW" else "$"),
        "easy_signals": easy_signals,
        "chart": d_cs[-60:],
        "trailing_stop_levels": trailing_stop_levels,
        "trendlines": trendlines,
        "fib_levels": fib_levels,
        "flow": flow_map,
        "gaps": gap_info,
    }


_SEARCH_CACHE: Dict[str, tuple] = {}
_SYMBOLS_CACHE: tuple = (0.0, [])


@app.get("/api/symbols")
def api_symbols():
    global _SYMBOLS_CACHE
    now = time.time()
    if _SYMBOLS_CACHE[1] and (now - _SYMBOLS_CACHE[0]) < 3600:
        return jsonify(items=_SYMBOLS_CACHE[1])
    items: List[Dict[str, str]] = []
    for sym, meta in get_coin_universe().items():
        suffix = ""
        lb = coin_listing_badge(meta)
        if lb:
            suffix += f" {lb}"
        if meta.get("warning"):
            suffix += " 🚨유의"
        items.append({"query": sym, "label": f"{meta.get('name', sym)} ({sym}){suffix}", "tag": "코인"})
    for sym, nm in US_NAME_MAP.items():
        items.append({"query": sym, "label": nm, "tag": "미국주식"})
    for sym, nm in KR_NAME_MAP.items():
        items.append({"query": sym, "label": f"{nm} ({sym.split('.')[0]})", "tag": "한국주식"})
    _SYMBOLS_CACHE = (now, items)
    return jsonify(items=items)


@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify(items=[])
    q_clean = re.sub(r"\s+", "", q)
    q_up = q.upper()
    now = time.time()
    cached = _SEARCH_CACHE.get(q_up)
    if cached and (now - cached[0]) < 300:
        return jsonify(items=cached[1])
    out = []

    up_list = get_coin_universe()
    starts, contains = [], []
    for sym, meta in up_list.items():
        nm_c = re.sub(r"\s+", "", meta.get("name") or "")
        c_up = sym.upper()
        b_up = (meta.get("bithumb_coin") or "").upper()
        if not (nm_c.startswith(q_clean) or c_up.startswith(q_up)) and not (q_clean in nm_c or q_up in c_up or (b_up and b_up.startswith(q_up))):
            continue
        suffix = ""
        lb = coin_listing_badge(meta)
        if lb:
            suffix += f" {lb}"
        if meta.get("warning"):
            suffix += " 🚨유의"
        item = {"query": sym, "label": f"{meta.get('name', sym)} ({sym}){suffix}", "tag": "코인"}
        if meta.get("warning"):
            item["warning"] = True
        if nm_c.startswith(q_clean) or c_up.startswith(q_up):
            starts.append(item)
        else:
            contains.append(item)
    out.extend(starts[:6] + contains[:3])

    up_coins = {sym.upper() for sym in up_list.keys()}
    if len(q_up) >= 2:
        okx_hits = sorted([c for c in get_okx_usdt_coins() if c not in up_coins and c.startswith(q_up)])
        for c in okx_hits[:3]:
            out.append({"query": c, "label": f"{c} (해외코인)", "tag": "코인"})

    for sym, nm in US_NAME_MAP.items():
        if sym.startswith(q_up) or q_clean in nm.replace(" ", ""):
            out.append({"query": sym, "label": nm, "tag": "미국주식"})

    try:
        r = requests.get("https://ac.stock.naver.com/ac", params={"q": q, "target": "stock"}, headers=HEADERS, timeout=1.2)
        if r.status_code == 200:
            for it in r.json().get("items", []):
                code = it.get("code", "")
                tc = (it.get("typeCode") or "").upper()
                if re.fullmatch(r"\d{6}", code) and ("KOSPI" in tc or "KOSDAQ" in tc):
                    suf = ".KQ" if "KOSDAQ" in tc else ".KS"
                    out.append({"query": f"{code}{suf}", "label": f"{it.get('name', code)} ({code})", "tag": "한국주식"})
                if len(out) >= 12:
                    break
    except Exception:
        pass

    res = out[:12]
    _SEARCH_CACHE[q_up] = (now, res)
    if len(_SEARCH_CACHE) > 200:
        _SEARCH_CACHE.clear()
    return jsonify(items=res)


def _stoch_kd(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, kp: int, sp: int, dp: int):
    n = len(closes)
    raw = np.full(n, np.nan)
    for i in range(kp - 1, n):
        hi, lo = np.max(highs[i - kp + 1 : i + 1]), np.min(lows[i - kp + 1 : i + 1])
        raw[i] = 50.0 if hi == lo else (closes[i] - lo) / (hi - lo) * 100.0
    k_arr = np.full(n, np.nan)
    for i in range(kp - 1 + sp - 1, n):
        k_arr[i] = np.nanmean(raw[i - sp + 1 : i + 1])
    d_arr = np.full(n, np.nan)
    for i in range(kp - 1 + sp - 1 + dp - 1, n):
        d_arr[i] = np.nanmean(k_arr[i - dp + 1 : i + 1])
    return k_arr, d_arr


def score_pick_signals(cs: List[Dict[str, Any]], tf_label: str, daily_cs: Optional[List[Dict[str, Any]]] = None,
                       futures: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Score candidate by Wave + all 4 MACD + all 7 Stoch Triple + all 5 RSI states + 수급·힘·변동성·선물 과열."""
    if not cs or len(cs) < 40:
        return {"score": -99, "prob": 45, "tags": ["데이터 부족"], "count": 0}
    closes = np.array([c["c"] for c in cs], dtype=float)
    highs = np.array([c["h"] for c in cs], dtype=float)
    lows = np.array([c["l"] for c in cs], dtype=float)
    wave = estimate_wave(cs, 0.04 if tf_label == "단타" else 0.07, use_ema=(tf_label == "단타"))
    score = 0
    tags: List[str] = []

    # 1. Wave
    if wave["bias"] == "bull":
        score += 28
        tags.append("상승파동")
    elif wave["phase"] in ("조정·바닥권", "바닥 다지기", "눌림목"):
        score += 18
        tags.append("바닥·출발직전")
    elif wave["bias"] == "bear":
        score -= 10

    # 2. MACD (relative width + choppy filter)
    mc = _macd_metrics(closes)
    if mc is not None:
        if mc["is_choppy"]:
            score -= 8
            tags.append("MACD 와리가리 횡보")
        elif mc["m"] > mc["s"] and mc["h"] >= mc["h_prev"]:
            if mc["m"] >= 0 and mc["is_wide"]:
                score += 28
                tags.append("MACD 0선위 큰 상승 신호")
            elif mc["m"] < 0 and mc["rel_ratio"] >= 0.35:
                score += 24
                tags.append("MACD 바닥 깊은 상승 신호")
            elif mc["is_thin"]:
                score += 8
                tags.append("MACD 약한 상승 신호(횡보)")
            else:
                score += 18
                tags.append("MACD 상승 신호")
        elif mc["m"] <= mc["s"] and mc["h"] > mc["h_prev"]:
            score += 14
            tags.append("MACD 상승 신호 임박")
        elif mc["m"] < mc["s"] and mc["h"] <= mc["h_prev"]:
            score -= 15
        else:
            score += 6

    # 3. Stoch Triple (all 7 states)
    k5, d5 = _stoch_kd(highs, lows, closes, 5, 3, 3)
    k10, d10 = _stoch_kd(highs, lows, closes, 10, 6, 6)
    k20, d20 = _stoch_kd(highs, lows, closes, 20, 12, 12)
    if not any(np.isnan(x[-1]) for x in (k5, d5, k10, d10, k20, d20)):
        up5, up10, up20 = k5[-1] > d5[-1], k10[-1] > d10[-1], k20[-1] > d20[-1]
        avg_gap = ((k5[-1] - d5[-1]) + (k10[-1] - d10[-1]) + (k20[-1] - d20[-1])) / 3.0
        if k5[-1] >= 80 and k10[-1] >= 75 and (not up5 or k5[-1] < k5[-2]):
            score -= 25
            tags.append("고점과열·533꺾임")
        elif up5 and up10 and up20 and k20[-1] < 80:
            score += 34 if avg_gap >= 4.0 else 28
            tags.append("스토 3중 동시·이격 큰 상승 신호" if avg_gap >= 4.0 else "스토 3중 동시 상승 신호")
        elif up5 and up10 and not up20:
            score += 22
            tags.append("스토 단기·중기 2중 상승 신호(장기 대기)")
        elif up20 and up5 and not up10 and k5[-1] < 60:
            score += 24
            tags.append("스토 장기 버팀+단기 다시 상승")
        elif up5 and not up10 and not up20 and k5[-1] < 55:
            score += 16
            tags.append("스토 단기 먼저 출발")
        elif k5[-1] <= 22 and k10[-1] <= 25 and k20[-1] <= 30:
            score += 18
            tags.append("바닥 3중 웅크림")

    # 4. RSI & CCI (일반·히든 상승/하락 4종 모두)
    sig = detect_easy_power_signals(cs)
    rsis = calc_rsi(closes, 14)
    recent_lo = float(np.min(lows[-20:]))
    not_launched = (closes[-1] - recent_lo) / max(1e-9, recent_lo) <= 0.09
    r_d = sig.get("rsi_div")
    c_d = sig.get("cci_div")
    if r_d == "bull_hidden":
        score += 28 if not_launched else 22
        tags.append("RSI 히든상승 누적" if not_launched else "RSI 히든상승")
    elif r_d == "bull_reg":
        score += 25
        tags.append("RSI 일반상승 바닥반전")
    elif r_d in ("bear_hidden", "bear_reg"):
        score -= 25
        tags.append("RSI 하락다이버 주의")
    if c_d == "bull_hidden":
        score += 22 if not_launched else 18
        tags.append("CCI 히든상승")
    elif c_d == "bull_reg":
        score += 20
        tags.append("CCI 일반상승")
    elif c_d in ("bear_hidden", "bear_reg"):
        score -= 20
        tags.append("CCI 하락다이버 주의")
    if not r_d and not c_d:
        if sig["type"] == "bull":
            score += 18
            tags.append("RSI·CCI 과매도 바닥")
        elif sig["type"] == "bear":
            score -= 18
            tags.append("과열 주의")
        elif not np.isnan(rsis[-1]) and not np.isnan(rsis[-2]) and rsis[-1] < 48 and rsis[-1] > rsis[-2] and not_launched:
            score += 15
            tags.append("RSI 상승누적·출발전")

    # 5. Ichimoku Cloud trend filter (internal score/trend only, no jargon in UI)
    ichi = calc_ichimoku_cloud(cs)
    if ichi["pos"] == "above":
        score += 14 if ichi["bull_cloud"] else 10
    elif ichi["pos"] == "in":
        score += 5
    elif ichi["pos"] == "below":
        score -= 10

    # 5.5 Volume & Bollinger Bands filter
    vol_s = calc_easy_volume(cs)
    if vol_s.get("code") == "vol_bull":
        score += 10
        tags.append("거래량 실린 반등")
    elif vol_s.get("code") == "vol_fake":
        score -= 12
        tags.append("거래량 없는 반등 주의")
    elif vol_s.get("code") == "vol_sell":
        score -= 10
    bb_s = calc_easy_bollinger(cs)
    if bb_s.get("code") == "bb_break":
        score += 10
        tags.append("변동성 돌파 출발")
    elif bb_s.get("code") == "bb_rebound":
        score += 8
    elif bb_s.get("code") == "bb_hot":
        score -= 8

    # 5.7 Moving average alignment (분봉·단타는 빠른 EMA, 스윙·장기는 큰손 SMA)
    ma_s = calc_easy_ma(closes, use_ema=(tf_label == "단타"))
    ma_code = ma_s.get("code")
    if ma_code == "ma_bull":
        score += 20
        tags.append("이평선 정배열")
    elif ma_code == "ma_short_bull":
        score += 14
        tags.append("단기 이평선 정배열")
    elif ma_code == "ma_reclaim":
        score += 8
        tags.append("이평선 회복")
    elif ma_code == "ma_press":
        score -= 8
        tags.append("이평선 아래 눌림 주의")
    elif ma_code == "ma_bear":
        score -= 16
        tags.append("이평선 역배열 주의")

    # 5.8 Chart shape patterns filter
    pats = detect_chart_patterns(cs, 0.03 if tf_label == "단타" else 0.05)
    for pt in pats[:2]:
        if pt["bias"] == "bull":
            score += 10
            tags.append(pt["name"])
        elif pt["bias"] == "bear":
            score -= 10
            tags.append(f"{pt['name']} 주의")
        elif pt["name"] == "확장형 (확성기)":
            score -= 8

    # 6. Daily candle pattern filter (bearish prev day / high doji penalty, reversal boost)
    cdl_src = daily_cs if daily_cs is not None else (cs if tf_label == "스윙" else None)
    if cdl_src:
        cdl = analyze_daily_candle(cdl_src)
        score += cdl["score_delta"]
        if cdl["tag"]:
            tags.append(cdl["tag"])

    # 7. 수급·힘·변동성 (2026-12-26): VWAP·OBV·세력봉 + ADX/DMI·MACD 막대 + ATR (이미 가진 캔들로만 가볍게 계산)
    flow = calc_flow_indicators(cs, 1.0, "KRW")
    fsl = calc_flow_slots(flow)
    f_slots, f_flags = fsl["slots"], fsl["flags"]
    sup = f_slots.get("supply")
    if sup is not None:
        if sup >= 0.85: score += 12; tags.append("수급 좋음(평균선 위)")
        elif sup >= 0.6: score += 6; tags.append("수급 양호")
        elif sup <= 0.35: score -= 12; tags.append("거래량 괴리 주의" if f_flags.get("obv_div_bear") else "수급 약함 주의")
    wh = f_slots.get("whale")
    if wh is not None:
        if wh >= 0.9: score += 8; tags.append("큰 손 봉 지지")
        elif wh <= 0.1: score -= 10; tags.append("큰 손 봉 이탈 주의")
    if f_flags.get("chop"): score -= 12; tags.append("횡보장 주의(추격 금지)")
    elif f_slots.get("adx") is not None:
        if f_slots["adx"] >= 0.95: score += 10; tags.append("추세 힘 강함")
        elif f_slots["adx"] >= 0.7: score += 6; tags.append("추세 힘 붙는 중")
        elif f_slots["adx"] <= 0.2: score -= 8; tags.append("하락 추세 힘 주의")
    bar = flow.get("macd_bar") or {}
    if bar.get("h") is not None and bar.get("h_prev") is not None:
        h_now, h_prev = float(bar["h"]), float(bar["h_prev"])
        if h_now >= 0 and h_now > h_prev: score += 8; tags.append("MACD 막대 힘 붙음")
        elif h_now >= 0: score -= 4; tags.append("MACD 막대 힘 빠짐 주의")
        elif h_now > h_prev: score += 3; tags.append("반등 막대 커지는 중")
        else: score -= 8; tags.append("하락 막대 커지는 중 주의")
    atr_pct = (flow.get("atr") or {}).get("pct")
    if atr_pct is not None:
        wide_lim, calm_lim = {"단타": (1.2, 0.15), "스윙": (9.0, 2.5), "장기": (18.0, 6.0)}.get(tf_label, (5.0, 1.0))
        if float(atr_pct) >= wide_lim: score -= 6; tags.append("평소 흔들림 큼 주의")
        elif float(atr_pct) <= calm_lim: score += 3; tags.append("변동성 눌림")

    # 8. 선물 과열·가까운 청산 자석(코인만, 데이터 없으면 그대로 통과) — 뒤쪽 점수에만 보수 반영
    f_hot = False
    if futures:
        fadj = _futures_heat_adjust(futures)
        f_delta = int(fadj["delta_swing"] if tf_label == "스윙" else fadj["delta_short"])
        if f_delta: score += f_delta
        f_hot = bool(fadj.get("hot"))
        if fadj.get("hot"): tags.append("단기 과열 주의")
        elif fadj.get("squeeze"): tags.append("반등 탄력 기대")
        if fadj.get("liq_below"): tags.append("아래 흔들림 주의")

    cnt = len([t for t in tags if "주의" not in t and "꺾임" not in t])
    if not tags:
        tags.append("거래량 상위")
    prob = min(89, max(48, 45 + int(score * 0.45)))
    if f_flags.get("chop"):
        prob = min(prob, 60)   # 횡보장은 상승확률 보수화
    if f_hot:
        prob = min(prob, 60)   # 단기 과열이면 과신 억제
    return {"score": score, "prob": prob, "tags": tags, "count": cnt}


_PICKS_SUB_CACHE: Dict[str, Dict[str, Any]] = {}
# 추천 목록에서 뺄 스테이블코인(달러·유로·엔 고정) + 래핑 BTC·ETH 계열
_PICKS_EXCLUDE_STABLE = {
    "USDT", "USDC", "USDS", "USDE", "USDD", "USDP", "USD1", "USDG", "DAI", "TUSD", "FDUSD", "PYUSD",
    "BUSD", "GUSD", "FRAX", "CRVUSD", "LUSD", "SUSD", "RLUSD", "EURC", "JPYC",
    "WBTC", "WETH", "WBETH", "STETH",
}


def _normalize_venue_ticker(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "trade_price": float(row.get("trade_price") or 0),
        "opening_price": float(row.get("opening_price") or 0),
        "high_price": float(row.get("high_price") or 0),
        "low_price": float(row.get("low_price") or 0),
        "prev_closing_price": float(row.get("prev_closing_price") or 0),
        "signed_change_rate": float(row.get("signed_change_rate") or 0),
        "acc_trade_price": float(row.get("acc_trade_price") or 0),
        "acc_trade_price_24h": float(row.get("acc_trade_price_24h") or 0),
        "acc_trade_volume_24h": float(row.get("acc_trade_volume_24h") or 0),
    }


def fetch_merged_coin_tickers(max_age: float = 15.0) -> Dict[str, Dict[str, Any]]:
    """업비트 + 빗썸 원화 통합 시세.
    coin -> {coin, name, exchange, on_upbit, on_bithumb, warning, reasons, upbit, bithumb}"""
    now = time.time()
    if _MERGED_TICKER_CACHE["map"] and (now - _MERGED_TICKER_CACHE["ts"]) < max_age:
        return _MERGED_TICKER_CACHE["map"]
    uni = get_coin_universe()
    up_keys = [f"KRW-{c}" for c, m in uni.items() if m.get("on_upbit")]
    bt_pairs = [(m.get("bithumb_coin") or c, c) for c, m in uni.items() if m.get("on_bithumb")]
    bt_sym_to_coin = {bs: c for bs, c in bt_pairs}
    bt_keys = [f"KRW-{bs}" for bs, _ in bt_pairs]

    def _get(url: str, keys: List[str], throttle: bool = False) -> List[Dict[str, Any]]:
        chunks = [keys[i : i + 100] for i in range(0, len(keys), 100)]

        def one(part: List[str]):
            try:
                if throttle:
                    _upbit_throttle(0.06)
                r = requests.get(url, params={"markets": ",".join(part)}, headers=HEADERS, timeout=5)
                if r.status_code == 200 and isinstance(r.json(), list):
                    return r.json()
            except Exception:
                pass
            return []

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as e2:
            res = list(e2.map(one, chunks))
        return [x for sub in res for x in sub]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        fu = ex.submit(_get, "https://api.upbit.com/v1/ticker", up_keys, True)
        fb = ex.submit(_get, "https://api.bithumb.com/v1/ticker", bt_keys, False)
        up_rows = fu.result()
        bt_rows = fb.result()
    up_map = {str(r.get("market", ""))[4:]: _normalize_venue_ticker(r) for r in up_rows if str(r.get("market", "")).startswith("KRW-")}
    bt_raw = {str(r.get("market", ""))[4:]: _normalize_venue_ticker(r) for r in bt_rows if str(r.get("market", "")).startswith("KRW-")}
    bt_map = {bt_sym_to_coin[s]: row for s, row in bt_raw.items() if s in bt_sym_to_coin}
    mp: Dict[str, Dict[str, Any]] = {}
    for c, meta in uni.items():
        u = up_map.get(c)
        b = bt_map.get(c)
        if not u and not b:
            continue
        mp[c] = {
            "coin": c, "name": meta.get("name", c), "exchange": meta.get("exchange", "upbit"),
            "on_upbit": bool(meta.get("on_upbit")), "on_bithumb": bool(meta.get("on_bithumb")),
            "warning": bool(meta.get("warning")), "reasons": list(meta.get("reasons") or []),
            "listed_both": bool(meta.get("listed_both")), "exclusive_exchange": meta.get("exclusive_exchange"),
            "upbit": u, "bithumb": b,
        }
    if mp:
        _MERGED_TICKER_CACHE["ts"] = now
        _MERGED_TICKER_CACHE["map"] = mp
    return _MERGED_TICKER_CACHE["map"] or mp


def _pick_primary_venue(meta: Dict[str, Any]) -> str:
    u, b = meta.get("upbit"), meta.get("bithumb")
    if u and b:
        uv = float(u.get("acc_trade_price_24h") or 0)
        bv = float(b.get("acc_trade_price_24h") or 0)
        return "bithumb" if bv > uv * 1.2 else "upbit"
    return "bithumb" if b else "upbit"


def _is_common_stock_item(x: Dict[str, Any]) -> bool:
    """quantTop 항목 중 ETF·ETN·스팩·리츠·레버리지·인버스·우선주를 걸러낸다."""
    if str(x.get("stockEndType") or "stock").lower() != "stock":
        return False
    nm = str(x.get("stockName") or "").strip()
    if not nm:
        return False
    if any(k in nm for k in ("스팩", "리츠", "ETF", "ETN", "레버리지", "인버스", "선물")):
        return False
    if re.search(r"(우B?|[0-9]우B?)$", nm):   # 우선주(삼성전자우 등)
        return False
    return True


def get_kr_quant_top_candidates(limit: int = 10) -> List[tuple]:
    """네이버 증권 quantTop(코스닥·코스피 거래량·거래대금 상위) 보통주 후보.
    짧은 타임아웃(2.5초) + 5분 캐시로 추천 스캔 지연을 막는다. (코스닥 2 : 코스피 1 비율로 섞음)"""
    now = time.time()
    if (not _KR_QUANT_CACHE["kosdaq"] and not _KR_QUANT_CACHE["kospi"]) or now - _KR_QUANT_CACHE["ts"] > 300:
        def _get(mkt: str, size: int):
            try:
                r = requests.get(f"https://m.stock.naver.com/api/stocks/quantTop/{mkt}?page=1&pageSize={size}", headers=HEADERS, timeout=2.5)
                if r.status_code == 200:
                    return mkt, (r.json().get("stocks") or [])
            except Exception:
                pass
            return mkt, []

        res: Dict[str, Any] = {}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                for mkt, rows in ex.map(lambda a: _get(*a), (("KOSDAQ", 40), ("KOSPI", 60))):
                    res[mkt] = rows
        except Exception:
            res = {}
        kos: List[tuple] = []
        kosp: List[tuple] = []
        mcap: Dict[str, float] = {}
        for mkt, suf, dst in (("KOSDAQ", ".KQ", kos), ("KOSPI", ".KS", kosp)):
            for x in res.get(mkt) or []:
                if not _is_common_stock_item(x):
                    continue
                code = str(x.get("itemCode") or "").strip().upper()
                if not re.fullmatch(r"[0-9A-Z]{6}", code):
                    continue
                nm = str(x.get("stockName") or code).strip()
                dst.append((f"{code}{suf}", nm, "KRW"))
                try:
                    mv = float(str(x.get("marketValue") or "").replace(",", ""))
                    if mv > 0:
                        mcap[code] = mv   # 억원
                except Exception:
                    pass
        if kos or kosp:
            _KR_QUANT_CACHE.update({"ts": now, "kosdaq": kos, "kospi": kosp, "mcap": mcap})
    kos = [x for x in _KR_QUANT_CACHE["kosdaq"] if x[0] not in ("005930.KS", "000660.KS")]
    kosp = [x for x in _KR_QUANT_CACHE["kospi"] if x[0] not in ("005930.KS", "000660.KS")]
    out: List[tuple] = []
    i = j = 0
    while len(out) < limit and (i < len(kos) or j < len(kosp)):
        for _ in range(2):
            if i < len(kos) and len(out) < limit:
                out.append(kos[i]); i += 1
        if j < len(kosp) and len(out) < limit:
            out.append(kosp[j]); j += 1
    return out


def _risk_pick_adjust(sc: Dict[str, Any], is_kimchi: bool, mcap_level: Optional[str], tf_label: str) -> Dict[str, Any]:
    """김치코인·저시총 종목은 추천 점수를 보수화하고 주의 태그·상승확률 상한을 붙인다.
    (스윙 추천은 안정성 위주라 감점을 더 크게, 단타는 배지·상한 정도만)"""
    out = dict(sc)
    tags = list(out.get("tags") or [])
    score = float(out.get("score") or 0)
    prob = int(out.get("prob") or 0)
    is_swing = tf_label == "스윙"
    if is_kimchi:
        if is_swing:
            score -= 10
        tags.append("🌶️ 김치코인 주의")
    if mcap_level == "ultra":
        score -= 18 if is_swing else 5
        prob = min(prob, 60 if is_swing else 72)
        tags.append("🚨 초저시총 위험")
    elif mcap_level == "low":
        score -= 8 if is_swing else 0
        prob = min(prob, 68 if is_swing else 82)
        tags.append("⚠️ 소형·저시총 주의")
    out["score"] = score
    out["prob"] = prob
    out["tags"] = tags
    return out


def _pick_risk_fields(kind: str, is_kimchi: bool, kimchi_reason: str, mcap_krw_eok: Optional[float]) -> Dict[str, Any]:
    risk = build_mcap_risk(kind, mcap_krw_eok)
    return {
        "is_kimchi": bool(is_kimchi),
        "kimchi_badge": "🌶️ 김치" if is_kimchi else "",
        "kimchi_note": KIMCHI_NOTE if is_kimchi else "",
        "kimchi_reason": kimchi_reason or "",
        "mcap_krw_eok": round(float(mcap_krw_eok), 1) if mcap_krw_eok else None,
        "mcap_level": risk["mcap_level"],
        "mcap_badge": risk["mcap_badge"],
        "mcap_warn_title": risk["mcap_warn_title"],
        "mcap_warn_text": risk["mcap_warn_text"],
    }


_PICKS_ITEM_STORE: Dict[str, Dict[str, Any]] = {}
_PICKS_ITEM_TTL = 720.0   # 최근 12분 안에 끝난 후보까지 합산


def _merge_pick_store(sub: str, pairs: List[tuple]) -> Dict[str, Any]:
    """이번 스캔에서 끝난 후보 + 최근에 끝난 후보를 합쳐 상위 5개씩 돌려준다.
    Render처럼 외부 API가 느려 일부 후보만 시간 안에 끝나도, 스캔할 때마다 후보가 쌓여
    대형주·코스닥·중형 알트가 고루 섞인 목록이 된다."""
    now = time.time()
    st = _PICKS_ITEM_STORE.setdefault(sub, {"items": {}})
    items = st["items"]
    for sc_i, sw_i in pairs or []:
        q = str(sc_i.get("query") or "").upper()
        if not q:
            continue
        items[q] = {"ts": now, "scalp": sc_i, "swing": sw_i}
    for st_ in _PICKS_ITEM_STORE.values():
        _prune_ts_cache(st_["items"], _MAX_PICK_ITEMS, _PICKS_ITEM_TTL)
    vals = list(items.values())
    if sub == "coins":
        key_fn = lambda x: (x["score"], x.get("vol_krw") or 0)
    else:
        key_fn = lambda x: x["score"]
    return {
        "scalp": sorted([v["scalp"] for v in vals], key=key_fn, reverse=True)[:5],
        "swing": sorted([v["swing"] for v in vals], key=key_fn, reverse=True)[:5],
    }


def _interleave(a: List[Any], b: List[Any]) -> List[Any]:
    """두 후보 목록을 번갈아 섞는다(대형주·중소형주가 스레드풀 첫 배치에 고루 들어가게)."""
    out: List[Any] = []
    for i in range(max(len(a), len(b))):
        if i < len(a):
            out.append(a[i])
        if i < len(b):
            out.append(b[i])
    return out


def _scan_picks_sub(sub: str, deep: bool = False) -> Dict[str, Any]:
    if sub == "coins":
        tickers = fetch_merged_coin_tickers(max_age=15.0)
        krw_coins = {f"KRW-{c}": meta["name"] for c, meta in tickers.items()}
        filtered = []
        for c, meta in tickers.items():
            if meta.get("warning"):
                continue  # 거래유의·상폐주의 코인은 추천에서 제외
            if str(c).upper() in _PICKS_EXCLUDE_STABLE:
                continue
            exchange = _pick_primary_venue(meta)
            row = meta.get(exchange) or meta.get("upbit") or meta.get("bithumb")
            if not row:
                continue
            vol_krw = float(row.get("acc_trade_price_24h") or 0)
            cur = float(row.get("trade_price") or 0)
            if vol_krw > 0 and cur > 0:
                filtered.append((vol_krw, {
                    "market": f"KRW-{c}", "coin": c, "name": meta["name"], "exchange": exchange,
                    "listed_both": bool(meta.get("listed_both")), "exclusive_exchange": meta.get("exclusive_exchange"),
                    "on_upbit": bool(meta.get("on_upbit")), "on_bithumb": bool(meta.get("on_bithumb")),
                    "trade_price": cur, "signed_change_rate": row.get("signed_change_rate", 0),
                    "acc_trade_price_24h": vol_krw,
                }))
        ranked = sorted(filtered, key=lambda x: x[0], reverse=True)
        # 거래대금 최상위 메이저만 보지 않고 중형 알트까지 섞는다:
        #   무료 서버(Render)에서도 제한 시간 안에 끝나도록 적정 수로 조절:
        #   빠른 스캔 = 상위 6 + 7~40위 중 4개 순환 · deep = 상위 8 + 9~50위 중 6개 순환
        #   (끝난 후보는 _merge_pick_store에 12분간 쌓여 다음 스캔과 합쳐진다)
        lim_top, rot_n, pool_hi = (8, 6, 50) if deep else (6, 4, 40)
        top_only = [x[1] for x in ranked[:lim_top]]
        pool_items = [x[1] for x in ranked[lim_top:pool_hi]]
        rot: List[Dict[str, Any]] = []
        if pool_items and rot_n > 0:
            bucket = int(time.time() // 300)   # 5분마다 순환 지점이 바뀐다(같은 5분 안에서는 동일)
            start = (bucket * rot_n) % len(pool_items)
            seen_c = {t["coin"] for t in top_only}
            for t in (pool_items + pool_items)[start:start + rot_n]:
                if t["coin"] not in seen_c:
                    rot.append(t); seen_c.add(t["coin"])
        # 메이저(거래대금 상위)와 중형 알트를 번갈아 배치 → 스레드풀 첫 배치부터 골고루 스캔
        top_coins = _interleave(top_only, rot)
        # 후보 코인들의 시총·거래량을 CoinGecko에서 한 번에(최대 50개 1회 요청) 미리 받아 둔다
        usdkrw_p = fetch_usdkrw() or 1360.0
        try:
            if not _MCAP_CACHE.get("map") or time.time() - float(_MCAP_CACHE.get("ts") or 0) > 600:
                get_coin_mcap_map()
        except Exception:
            pass
        try:
            get_coingecko_symbols([t["coin"] for t in top_coins])
        except Exception:
            pass
        univ_c = get_coin_universe()

        def _calc_pick_entry(c15_cs, c1d_cs, cur_p, fmt_fn):
            try:
                src = c15_cs if len(c15_cs) >= 30 else c1d_cs
                plan = build_tight_short_plan(src, src, src, c1d_cs, 1.0, cur_p, fmt_fn, False, False, "neu", is_coin=False)
                z = plan.get("zones") or {}
                e_min = float(z.get("entry_min") or 0)
                e_max = float(z.get("entry_max") or 0)
                if e_min <= 0 or e_max <= 0 or cur_p <= 0:
                    return {"status_code": "", "status_txt": "", "score_adj": 0}
                e_range = f"{fmt_fn(e_min)} ~ {fmt_fn(e_max)}"
                if e_min * 0.995 <= cur_p <= e_max * 1.003:
                    return {"status_code": "now", "status_txt": f"🟢 지금 타점 구간 ({e_range})", "score_adj": 15}
                if cur_p > e_max * 1.003:
                    gap = (cur_p - e_max) / cur_p * 100.0
                    if gap <= 2.2:
                        return {"status_code": "wait", "status_txt": f"🟡 {e_range} 대기 (-{gap:.1f}%)", "score_adj": 0}
                    return {"status_code": "late", "status_txt": f"🔴 이미 출발 (+{gap:.1f}% 위 · 추격금지)", "score_adj": -35}
                return {"status_code": "low", "status_txt": f"🟡 타점 아래 · {e_range} 확인", "score_adj": 5}
            except Exception:
                return {"status_code": "", "status_txt": "", "score_adj": 0}

        def _calc_swing_entry(c1d_cs, cur_p, fmt_fn, is_coin=False, is_btc=False, mult=1.0):
            try:
                if len(c1d_cs) < 20 or cur_p <= 0:
                    return {"status_code": "", "status_txt": "", "score_adj": 0}
                wave_d = calc_easy_trend(np.array([c["c"] for c in c1d_cs], dtype=float))
                plan = build_fib_swing_long(c1d_cs, c1d_cs, mult, cur_p, fmt_fn, wave_d, is_btc=is_btc, is_coin=is_coin)
                b1 = float((plan.get("zones") or {}).get("buy1") or 0)
                if b1 <= 0:
                    return {"status_code": "", "status_txt": "", "score_adj": 0}
                b1_lo, b1_hi = b1 * 0.985, b1 * 1.015
                b1_range = f"{fmt_fn(b1_lo)} ~ {fmt_fn(b1_hi)}"
                if b1_lo * 0.99 <= cur_p <= b1_hi * 1.015:
                    return {"status_code": "now", "status_txt": f"🟢 1차 매수존 구간 ({b1_range})", "score_adj": 12}
                if cur_p > b1_hi * 1.015:
                    gap = (cur_p - b1_hi) / cur_p * 100.0
                    if gap <= 5.0:
                        return {"status_code": "wait", "status_txt": f"🟡 1차 매수존({b1_range}) 대기 (-{gap:.1f}%)", "score_adj": 0}
                    return {"status_code": "late", "status_txt": f"🔴 이미 크게 오름 (+{gap:.1f}% 위 · 눌림 대기)", "score_adj": -20}
                return {"status_code": "low", "status_txt": f"🟡 1차 매수존 아래 · {b1_range} 확인", "score_adj": 5}
            except Exception:
                return {"status_code": "", "status_txt": "", "score_adj": 0}

        def _scan_coin(t):
            try:
                m = t["market"]
                sym = m.replace("KRW-", "")
                ex_name = t.get("exchange", "upbit")
                ex_in = None
                fut_futs = []
                if deep:
                    # 백그라운드 deep 스캔만 선물 과열(OKX)·청산 자석(CoinBoss)을 캔들과 동시에 새로 받아 짧게 기다린다
                    ex_in = concurrent.futures.ThreadPoolExecutor(max_workers=2)
                    fut_futs = [ex_in.submit(fetch_okx_futures_sentiment, sym), ex_in.submit(fetch_coinboss_liq_heatmap, sym)]
                try:
                    c15 = fetch_krw_candles(sym, "15m", 100, exchange=ex_name)
                    c1d = fetch_krw_candles(sym, "1d", 100, exchange=ex_name)
                    if deep: concurrent.futures.wait(fut_futs, timeout=2.0)
                finally:
                    if ex_in is not None: ex_in.shutdown(wait=False, cancel_futures=True)
                if deep:
                    fut_okx = fut_futs[0].result(timeout=0) if (fut_futs[0].done() and not fut_futs[0].exception()) else None
                    fut_liq = fut_futs[1].result(timeout=0) if (fut_futs[1].done() and not fut_futs[1].exception()) else None
                    fut_heat = _attach_liq_to_futures(fut_okx, fut_liq)
                else:
                    fut_heat = _cached_futures_heat(sym)  # 빠른 스캔은 캐시된 선물 데이터만(없으면 그대로 통과)
                sc_s = score_pick_signals(c15, "단타", daily_cs=c1d, futures=fut_heat)
                sc_w = score_pick_signals(c1d, "스윙", daily_cs=c1d, futures=fut_heat)
                cur_p = float(t["trade_price"])
                ei = _calc_pick_entry(c15, c1d, cur_p, fmt_krw_str)
                mult = usdkrw_p if sym == "BTC" else 1.0
                wi = _calc_swing_entry(c1d, cur_p, fmt_krw_str, is_coin=True, is_btc=(sym == "BTC"), mult=mult)
                del c15, c1d   # 종목 처리 끝 → 캔들 목록 즉시 해제
                listing_badge = coin_listing_badge(t)
                # 김치코인 · 저시총 위험 배지 + 스윙 감점·상승확률 상한
                mdet = _lookup_coin_mcap_cached(sym)
                mcap_usd_c = mdet.get("mcap_usd")
                mcap_eok_c = (float(mcap_usd_c) * usdkrw_p / 1e8) if mcap_usd_c else None
                km = classify_kimchi_coin(sym, univ_c.get(sym) or t, vol_krw=float(t.get("acc_trade_price_24h") or 0),
                                          mcap_usd=mcap_usd_c, usdkrw=usdkrw_p)
                is_kimchi_c = bool(km.get("is_kimchi"))
                risk_fields = _pick_risk_fields("coin", is_kimchi_c, km.get("kimchi_reason") or "", mcap_eok_c)
                sc_s = _risk_pick_adjust(sc_s, is_kimchi_c, risk_fields["mcap_level"], "단타")
                sc_w = _risk_pick_adjust(sc_w, is_kimchi_c, risk_fields["mcap_level"], "스윙")
                base = {
                    "query": sym, "name": krw_coins.get(m, sym),
                    "exchange": ex_name, "badge": listing_badge, "exchange_badge": listing_badge,
                    "listed_both": bool(t.get("listed_both")), "exclusive_exchange": t.get("exclusive_exchange"),
                    "price_txt": fmt_krw_str(cur_p),
                    "chg_pct": round(float(t.get("signed_change_rate", 0)) * 100.0, 2),
                    "vol_krw": float(t.get("acc_trade_price_24h", 0)),
                    **risk_fields,
                }
                return (
                    {**base, "score": sc_s["score"] + ei["score_adj"], "prob": sc_s["prob"], "status_code": ei["status_code"], "status_txt": ei["status_txt"], "meta": f"[{sc_s['count']}개 겹침] " + " · ".join(sc_s["tags"])},
                    {**base, "score": sc_w["score"] + wi["score_adj"], "prob": sc_w["prob"], "status_code": wi["status_code"], "status_txt": wi["status_txt"], "meta": f"[{sc_w['count']}개 겹침] " + " · ".join(sc_w["tags"])},
                )
            except Exception:
                return None

        ex = concurrent.futures.ThreadPoolExecutor(max_workers=8 if not deep else 6)
        try:
            futs = [ex.submit(_scan_coin, t) for t in top_coins]
            concurrent.futures.wait(futs, timeout=32.0 if deep else 9.5)
            c_res = [f.result() for f in futs if f.done() and not f.exception() and f.result() is not None]
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        out = _merge_pick_store("coins", c_res)
        del futs, c_res, top_coins, top_only, pool_items, ranked, filtered
        gc.collect()
        return out

    if sub == "kr_stocks":
        # 대형 우량주 6개 + 코스닥·코스피 거래대금 상위 중소형주(quantTop)를 평소 스캔에도 섞는다
        blue = [
            ("005930.KS", "삼성전자", "KRW"), ("000660.KS", "SK하이닉스", "KRW"),
            ("005380.KS", "현대차", "KRW"), ("035420.KS", "NAVER", "KRW"),
            ("068270.KS", "셀트리온", "KRW"), ("000270.KS", "기아", "KRW"),
        ]
        try:
            quant = get_kr_quant_top_candidates(limit=14 if deep else 10)
        except Exception:
            quant = []
        seen_kr = {x[0].split(".")[0] for x in blue}
        quant = [q_it for q_it in quant if q_it[0].split(".")[0] not in seen_kr]
        # 대형주와 코스닥·코스피 중소형주를 번갈아 배치
        cands = _interleave(blue, quant)
    else:
        # 대형주 8개 + AI·양자·우주·크립토·반도체 중소형 주도주 8개를 기본 풀에 포함
        large = [
            ("NVDA", "NVDA (엔비디아)", "USD"), ("TSLA", "TSLA (테슬라)", "USD"),
            ("PLTR", "PLTR (팔란티어)", "USD"), ("MSTR", "MSTR (마이크로스트래티지)", "USD"),
            ("COIN", "COIN (코인베이스)", "USD"), ("AMD", "AMD", "USD"),
            ("AAPL", "AAPL (애플)", "USD"), ("MSFT", "MSFT (마이크로소프트)", "USD"),
        ]
        small = [
            ("IONQ", "IONQ (아이온큐)", "USD"), ("RKLB", "RKLB (로켓랩)", "USD"),
            ("SMCI", "SMCI (슈퍼마이크로)", "USD"), ("MARA", "MARA (마라홀딩스)", "USD"),
            ("RIOT", "RIOT (라이엇)", "USD"), ("SOUN", "SOUN (사운드하운드)", "USD"),
            ("ARM", "ARM", "USD"), ("TQQQ", "TQQQ (나스닥 3배)", "USD"),
        ]
        # 대형주와 중소형 성장주를 번갈아 배치
        cands = _interleave(large, small)
        if deep:
            cands.extend([
                ("META", "META (메타)", "USD"), ("SOXL", "SOXL (반도체 3배)", "USD"),
                ("HOOD", "HOOD (로빈후드)", "USD"), ("MU", "MU (마이크론)", "USD"),
            ])

    try:
        dxy_tone = ((fetch_macro_mood().get("dxy") or {}).get("tone")) or "neu"
    except Exception:
        dxy_tone = "neu"
    try:
        usdkrw_s = fetch_usdkrw() or 1360.0
    except Exception:
        usdkrw_s = 1360.0

    def _st(it):
        sym, nm, cur = it
        try:
            c15 = fetch_yahoo_candles(sym, "15m")
            c1d = fetch_yahoo_candles(sym, "1d")
            if len(c1d) < 40:
                return None
            sc_s = score_pick_signals(c15 if len(c15) >= 40 else c1d, "단타", daily_cs=c1d)
            sc_w = score_pick_signals(c1d, "스윙", daily_cs=c1d)
            last, prev = c1d[-1]["c"], c1d[-2]["c"]
            chg = round((last - prev) / prev * 100.0, 2)
            fmt_fn = fmt_krw_str if cur == "KRW" else (lambda v: f"${v:,.2f}")
            ei = {"status_code": "", "status_txt": "", "score_adj": 0}
            try:
                src = c15 if len(c15) >= 30 else c1d
                plan = build_tight_short_plan(src, src, src, c1d, 1.0, last, fmt_fn, False, False, "neu", is_coin=False, dxy_tone=dxy_tone)
                z = plan.get("zones") or {}
                e_min, e_max = float(z.get("entry_min") or 0), float(z.get("entry_max") or 0)
                if e_min > 0 and e_max > 0 and last > 0:
                    e_range = f"{fmt_fn(e_min)} ~ {fmt_fn(e_max)}"
                    if e_min * 0.995 <= last <= e_max * 1.003:
                        ei = {"status_code": "now", "status_txt": f"🟢 지금 타점 구간 ({e_range})", "score_adj": 15}
                    elif last > e_max * 1.003:
                        gap = (last - e_max) / last * 100.0
                        if gap <= 2.2:
                            ei = {"status_code": "wait", "status_txt": f"🟡 {e_range} 대기 (-{gap:.1f}%)", "score_adj": 0}
                        else:
                            ei = {"status_code": "late", "status_txt": f"🔴 이미 출발 (+{gap:.1f}% 위 · 추격금지)", "score_adj": -35}
                    else:
                        ei = {"status_code": "low", "status_txt": f"🟡 타점 아래 · {e_range} 확인", "score_adj": 5}
            except Exception:
                pass
            wi = {"status_code": "", "status_txt": "", "score_adj": 0}
            try:
                wave_d = calc_easy_trend(np.array([c["c"] for c in c1d], dtype=float))
                w_plan = build_fib_swing_long(c1d, c1d, 1.0, last, fmt_fn, wave_d, is_btc=False, is_coin=False, dxy_tone=dxy_tone)
                b1 = float((w_plan.get("zones") or {}).get("buy1") or 0)
                if b1 > 0 and last > 0:
                    b1_lo, b1_hi = b1 * 0.985, b1 * 1.015
                    b1_range = f"{fmt_fn(b1_lo)} ~ {fmt_fn(b1_hi)}"
                    if b1_lo * 0.99 <= last <= b1_hi * 1.015:
                        wi = {"status_code": "now", "status_txt": f"🟢 1차 매수존 구간 ({b1_range})", "score_adj": 12}
                    elif last > b1_hi * 1.015:
                        gap = (last - b1_hi) / last * 100.0
                        if gap <= 5.0:
                            wi = {"status_code": "wait", "status_txt": f"🟡 1차 매수존({b1_range}) 대기 (-{gap:.1f}%)", "score_adj": 0}
                        else:
                            wi = {"status_code": "late", "status_txt": f"🔴 이미 크게 오름 (+{gap:.1f}% 위 · 눌림 대기)", "score_adj": -20}
                    else:
                        wi = {"status_code": "low", "status_txt": f"🟡 1차 매수존 아래 · {b1_range} 확인", "score_adj": 5}
            except Exception:
                pass
            del c15, c1d   # 종목 처리 끝 → 캔들 목록 즉시 해제
            base = {
                "query": sym, "name": nm,
                "price_txt": fmt_fn(last),
                "chg_pct": chg,
            }
            # 저시총(초소형주) 위험 배지 + 스윙 감점·상승확률 상한
            try:
                if cur == "KRW":
                    _eok_s = get_kr_stock_mcap_eok(sym)
                else:
                    _usd_s = get_us_stock_mcap_usd(sym)
                    _eok_s = (_usd_s * usdkrw_s / 1e8) if _usd_s else None
            except Exception:
                _eok_s = None
            risk_fields = _pick_risk_fields("stock", False, "", _eok_s)
            sc_s = _risk_pick_adjust(sc_s, False, risk_fields["mcap_level"], "단타")
            sc_w = _risk_pick_adjust(sc_w, False, risk_fields["mcap_level"], "스윙")
            base.update(risk_fields)
            return (
                {**base, "score": sc_s["score"] + ei["score_adj"], "prob": sc_s["prob"], "status_code": ei["status_code"], "status_txt": ei["status_txt"], "meta": f"[{sc_s['count']}개 겹침] " + " · ".join(sc_s["tags"])},
                {**base, "score": sc_w["score"] + wi["score_adj"], "prob": sc_w["prob"], "status_code": wi["status_code"], "status_txt": wi["status_txt"], "meta": f"[{sc_w['count']}개 겹침] " + " · ".join(sc_w["tags"])},
            )
        except Exception:
            return None

    # 평소 스캔에도 중소형주·중형 알트가 함께 나오도록 후보 전체를 스레드풀로 처리
    # (시총 캐시는 스레드풀 밖에서 미리 한 번만 채워 요청이 몰리지 않게 한다)
    try:
        if sub == "kr_stocks":
            _ensure_kr_rank_cache()
        else:
            _ensure_us_rank_cache()
    except Exception:
        pass
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    try:
        futs = [ex.submit(_st, it) for it in cands]
        concurrent.futures.wait(futs, timeout=28.0 if deep else 13.0)
        rows = [f.result() for f in futs if f.done() and not f.exception() and f.result() is not None]
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    out = _merge_pick_store(sub, rows)
    del futs, rows, cands
    gc.collect()
    return out


# ---------------------------------------------------------------------------
# 🏦 장기 추천 (kind=long) — 우량주·메이저 코인만 · 주봉·월봉 큰 바닥/상승 전환 +
#    장기 핵심 지지선·1·2차 매수존 근처 (이격 과열·추격 자리는 제외)
# ---------------------------------------------------------------------------
_LONG_PICKS_CACHE: Dict[str, Dict[str, Any]] = {}
_LONG_BOTTOM_PHASES = ("조정·바닥권", "바닥 다지기", "눌림목", "조정 중 반등")
# 김치코인·초소형 잡코인 제외 — 시총·거래대금 상위 메이저 위주
_LONG_COIN_MAJORS = (
    "BTC", "ETH", "XRP", "SOL", "ADA", "LINK", "AVAX", "SUI", "DOGE", "TRX", "DOT", "LTC",
    "BCH", "ATOM", "NEAR", "APT", "ARB", "OP", "UNI", "AAVE", "ETC", "XLM", "HBAR", "FIL", "TON", "SHIB",
)
_LONG_KR_BLUE = [
    ("005930.KS", "삼성전자", "KRW"), ("000660.KS", "SK하이닉스", "KRW"), ("373220.KS", "LG에너지솔루션", "KRW"),
    ("207940.KS", "삼성바이오로직스", "KRW"), ("005380.KS", "현대차", "KRW"), ("000270.KS", "기아", "KRW"),
    ("068270.KS", "셀트리온", "KRW"), ("105560.KS", "KB금융", "KRW"), ("035420.KS", "NAVER", "KRW"),
    ("005490.KS", "POSCO홀딩스", "KRW"), ("051910.KS", "LG화학", "KRW"), ("012330.KS", "현대모비스", "KRW"),
]
_LONG_US_BLUE = [
    ("AAPL", "AAPL (애플)", "USD"), ("MSFT", "MSFT (마이크로소프트)", "USD"), ("NVDA", "NVDA (엔비디아)", "USD"),
    ("GOOGL", "GOOGL (구글)", "USD"), ("AMZN", "AMZN (아마존)", "USD"), ("META", "META (메타)", "USD"),
    ("AVGO", "AVGO (브로드컴)", "USD"), ("TSLA", "TSLA (테슬라)", "USD"), ("JPM", "JPM (JP모건)", "USD"),
    ("V", "V (비자)", "USD"), ("COST", "COST (코스트코)", "USD"), ("WMT", "WMT (월마트)", "USD"),
]


def _long_ma(closes: np.ndarray, n: int) -> Optional[float]:
    if len(closes) < n or n <= 0:
        return None
    return float(np.mean(closes[-n:]))


def _long_pick_assess(c1w: List[Dict[str, Any]], c1M: List[Dict[str, Any]], cur: float,
                      wave_w: Dict[str, Any], plan: Optional[Dict[str, Any]] = None,
                      wave_M: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """장기 추천 점수 — 주봉·월봉 큰 바닥/상승 전환 + 장기 지지선·1·2차 매수존 근접.
    이격 과열(추격 금지)·월봉/주봉 과열은 None으로 제외한다."""
    if not c1w or len(c1w) < 30 or not (cur > 0):
        return None
    if not c1M or len(c1M) < 12:
        c1M = c1w[-60:]
    zones = (plan or {}).get("zones") or {}
    try:
        b1 = float(zones.get("buy1") or 0)
        b2 = float(zones.get("buy2") or 0)
    except Exception:
        b1, b2 = 0.0, 0.0
    if b1 <= 0:
        return None
    if wave_M is None:
        wave_M = estimate_wave(c1M, 0.12, use_ema=False)
    closes_w = np.array([c["c"] for c in c1w], dtype=float)
    closes_M = np.array([c["c"] for c in c1M], dtype=float)
    sub_w, sub_M = c1w[-120:], c1M[-120:]
    hi_w, lo_w = max(float(c["h"]) for c in sub_w), min(float(c["l"]) for c in sub_w)
    hi_M, lo_M = max(float(c["h"]) for c in sub_M), min(float(c["l"]) for c in sub_M)
    pos_w = (cur - lo_w) / max(1e-9, hi_w - lo_w)
    pos_M = (cur - lo_M) / max(1e-9, hi_M - lo_M)
    rsi_w = float(calc_rsi(closes_w, 14)[-1])
    rsi_M = float(calc_rsi(closes_M, 14)[-1])
    if np.isnan(rsi_w):
        rsi_w = 50.0
    if np.isnan(rsi_M):
        rsi_M = 50.0

    gap_b1 = (cur - b1) / max(1e-9, b1) * 100.0   # +면 현재가가 1차 매수존 위, -면 아래
    # ── 이격 과열·추격 금지 제외 (바닥·상승 전환 자리는 남기고 고점 추격만 뺀다) ──
    if rsi_M >= 72 and pos_M >= 0.78:
        return None
    if rsi_w >= 75 and pos_w >= 0.85:
        return None
    if pos_w >= 0.88 and pos_M >= 0.88:
        return None
    if gap_b1 > 40.0 and pos_w > 0.55:
        return None
    if gap_b1 > 16.0 and pos_M >= 0.90:
        return None

    ph_w, bi_w = str(wave_w.get("phase") or ""), str(wave_w.get("bias") or "")
    ph_M, bi_M = str(wave_M.get("phase") or ""), str(wave_M.get("bias") or "")
    bottom_or_up = (bi_w == "bull" or ph_w in _LONG_BOTTOM_PHASES
                    or bi_M == "bull" or ph_M in _LONG_BOTTOM_PHASES)
    deep_bear = (bi_w == "bear" and bi_M == "bear")
    try:
        sup_w = float(wave_w.get("support_hi") or 0)
    except Exception:
        sup_w = 0.0
    near_sup = (sup_w > 0 and abs(cur - sup_w) / sup_w <= 0.06)
    near_b1 = (-3.0 <= gap_b1 <= 7.0)
    near_b2 = (b2 > 0 and abs(cur - b2) / b2 <= 0.04)
    if deep_bear and not (near_b1 or near_b2):
        return None
    if not (bottom_or_up or near_b1 or near_b2 or near_sup):
        return None

    score = 0.0
    tags: List[str] = []

    def _wave_pts(w: Dict[str, Any], label: str, bull_pts: float, bottom_pts: float, bear_pen: float) -> None:
        nonlocal score
        ph, bi = str(w.get("phase") or ""), str(w.get("bias") or "")
        if bi == "bull":
            score += bull_pts; tags.append(f"{label} 상승 흐름")
        elif ph == "바닥 다지기":
            score += bottom_pts; tags.append(f"{label} 바닥 다지기")
        elif ph == "눌림목":
            score += bottom_pts - 2; tags.append(f"{label} 눌림목")
        elif ph in ("조정·바닥권", "조정 중 반등"):
            score += bottom_pts - 4; tags.append(f"{label} {ph}")
        elif bi == "bear" or ph == "깊은 조정":
            score -= bear_pen

    _wave_pts(wave_w, "주봉", 22, 20, 10)
    _wave_pts(wave_M, "월봉", 20, 18, 8)

    if pos_w <= 0.25:
        score += 16; tags.append("주봉 큰 바닥권")
    elif pos_w <= 0.45:
        score += 10; tags.append("주봉 바닥권")
    elif pos_w <= 0.65:
        score += 4
    elif pos_w > 0.85:
        score -= 8
    if pos_M <= 0.30:
        score += 16; tags.append("월봉 큰 바닥권")
    elif pos_M <= 0.50:
        score += 8; tags.append("월봉 바닥권")
    elif pos_M <= 0.70:
        score += 2
    elif pos_M > 0.85:
        score -= 10

    if rsi_w <= 35:
        score += 12; tags.append("주봉 RSI 바닥")
    elif rsi_w <= 50:
        score += 6
    elif rsi_w >= 70:
        score -= 10
    if rsi_M <= 40:
        score += 10; tags.append("월봉 RSI 바닥")
    elif rsi_M <= 55:
        score += 4
    elif rsi_M >= 70:
        score -= 8

    if -3.0 <= gap_b1 <= 1.5:
        score += 20; status_code = "now"; status_txt = "🟢 장기 1차 매수존 구간"
    elif gap_b1 < -3.0:
        if near_b2:
            score += 14; status_code = "now"; status_txt = "🟢 장기 2차 매수존 구간"
        else:
            score += 4; status_code = "wait"; status_txt = "🟡 2차 매수존 아래 · 확인 대기"
    elif gap_b1 <= 5.0:
        score += 14; status_code = "wait"; status_txt = f"🟡 1차 매수존 대기 (-{gap_b1:.1f}%)"
    elif gap_b1 <= 10.0:
        score += 6; status_code = "wait"; status_txt = f"🟡 1차 매수존까지 -{gap_b1:.1f}%"
    else:
        status_code = "wait"
        status_txt = ("🟡 바닥 다지기 · 지지선 확인 대기" if gap_b1 > 30.0
                      else f"🟡 눌림 대기 (1차 매수존까지 -{gap_b1:.1f}%)")
    if -3.0 <= gap_b1 <= 5.0:
        tags.append("1차 매수존 근처")

    if sup_w > 0:
        d_sup = abs(cur - sup_w) / sup_w * 100.0
        if d_sup <= 4.0:
            score += 10; tags.append("주봉 지지선 근처")
        elif d_sup <= 8.0:
            score += 5; tags.append("주봉 지지선 부근")

    ma_long = _long_ma(closes_w, 200) if len(closes_w) >= 200 else _long_ma(closes_w, 60)
    if ma_long is not None:
        if cur >= ma_long:
            score += 6; tags.append("장기 이평선 위")
        else:
            score -= 6

    mcw = _macd_metrics(closes_w)
    if mcw is not None:
        if mcw["m"] > mcw["s"] and mcw["h"] >= mcw["h_prev"]:
            score += 10; tags.append("주봉 MACD 상승 전환")
        elif mcw["m"] > mcw["s"]:
            score += 4
        elif mcw["h"] < mcw["h_prev"]:
            score -= 6
    mcm = _macd_metrics(closes_M)
    if mcm is not None:
        if mcm["m"] > mcm["s"]:
            score += 8; tags.append("월봉 MACD 상승")
        elif mcm["h"] > mcm["h_prev"]:
            score += 3

    cnt = len([t for t in tags if "주의" not in t and "꺾임" not in t])
    prob = min(89, max(48, 45 + int(score * 0.45)))
    return {"score": round(score, 1), "prob": prob, "tags": tags, "count": cnt,
            "status_code": status_code, "status_txt": status_txt,
            "gap_b1": round(gap_b1, 1), "pos_w": round(pos_w, 2), "pos_m": round(pos_M, 2)}


def _long_coin_candidates(limit: int = 12) -> List[Dict[str, Any]]:
    """장기 추천 코인 후보 — 김치코인·스테이블·초저/저시총 제외, 시총 10억 달러↑ 또는 메이저 목록."""
    tickers = fetch_merged_coin_tickers(max_age=15.0)
    try:
        if not _MCAP_CACHE.get("map") or time.time() - float(_MCAP_CACHE.get("ts") or 0) > 600:
            get_coin_mcap_map()
    except Exception:
        pass
    try:
        usdkrw = fetch_usdkrw() or 1360.0
    except Exception:
        usdkrw = 1360.0
    univ = get_coin_universe()
    rows: List[Dict[str, Any]] = []
    for c, meta in (tickers or {}).items():
        C = str(c).upper()
        if meta.get("warning") or C in _PICKS_EXCLUDE_STABLE:
            continue
        ex = _pick_primary_venue(meta)
        row = meta.get(ex) or meta.get("upbit") or meta.get("bithumb")
        if not row:
            continue
        cur = float(row.get("trade_price") or 0)
        vol = float(row.get("acc_trade_price_24h") or 0)
        if cur <= 0 or vol <= 0:
            continue
        mdet = _lookup_coin_mcap_cached(C)
        mcap_usd = float(mdet.get("mcap_usd") or 0)
        try:
            km = classify_kimchi_coin(C, univ.get(C) or meta, vol_krw=vol, mcap_usd=(mcap_usd or None), usdkrw=usdkrw)
        except Exception:
            km = {"is_kimchi": C in KIMCHI_STATIC}
        if km.get("is_kimchi"):
            continue   # 🌶️ 김치코인 제외
        mcap_eok = (mcap_usd * usdkrw / 1e8) if mcap_usd > 0 else None
        if classify_mcap_level(mcap_eok):
            continue   # 🚨 초저시총 · ⚠️ 저시총 제외
        is_major = C in _LONG_COIN_MAJORS
        if not (is_major or mcap_usd >= 1_000_000_000):
            continue   # 초소형 잡코인 제외
        rows.append({
            "market": f"KRW-{C}", "coin": C, "name": meta.get("name", C), "exchange": ex,
            "listed_both": bool(meta.get("listed_both")), "exclusive_exchange": meta.get("exclusive_exchange"),
            "trade_price": cur, "signed_change_rate": row.get("signed_change_rate", 0),
            "acc_trade_price_24h": vol, "mcap_usd": mcap_usd, "is_major": is_major,
        })
    if any(r["mcap_usd"] > 0 for r in rows):
        rows.sort(key=lambda x: (x["mcap_usd"], 1 if x["is_major"] else 0, x["acc_trade_price_24h"]), reverse=True)
    else:
        rows.sort(key=lambda x: (1 if x["is_major"] else 0, x["acc_trade_price_24h"]), reverse=True)
    return rows[:limit]


def _scan_long_picks_sub(sub: str, deep: bool = False) -> List[Dict[str, Any]]:
    """🏦 장기 추천 — 우량주·메이저 코인 중 주봉·월봉 바닥/상승 전환 + 장기 매수존 근처만 점수순."""
    if sub == "coins":
        try:
            cands = _long_coin_candidates(limit=12)
        except Exception:
            cands = []

        def _one_coin(t: Dict[str, Any]):
            try:
                sym, ex = t["coin"], t["exchange"]
                c1w = fetch_krw_candles(sym, "1w", 200, exchange=ex)
                c1M = fetch_krw_candles(sym, "1M", 60, exchange=ex)
                if len(c1w) < 30:
                    return None
                cur = float(t["trade_price"])
                wave_w = estimate_wave(c1w, 0.08, use_ema=False)
                macro_cs = c1M if len(c1M) >= 18 else c1w
                plan = build_fib_swing_long(macro_cs, c1w, 1.0, cur, fmt_krw_str, wave_w, is_btc=False, is_coin=True)
                sc = _long_pick_assess(c1w, c1M, cur, wave_w, plan)
                del c1w, c1M, plan
                if not sc:
                    return None
                listing_badge = coin_listing_badge(t)
                return {
                    "query": sym, "name": t.get("name", sym), "exchange": ex,
                    "badge": listing_badge, "exchange_badge": listing_badge,
                    "listed_both": bool(t.get("listed_both")), "exclusive_exchange": t.get("exclusive_exchange"),
                    "price_txt": fmt_krw_str(cur),
                    "chg_pct": round(float(t.get("signed_change_rate", 0)) * 100.0, 2),
                    "vol_krw": float(t.get("acc_trade_price_24h", 0)),
                    "is_kimchi": False, "kimchi_badge": "", "kimchi_note": "", "kimchi_reason": "",
                    "mcap_krw_eok": round(float(t.get("mcap_usd") or 0) * usdkrw_c / 1e8, 1) if t.get("mcap_usd") else None,
                    "mcap_level": None, "mcap_badge": "", "mcap_warn_title": "", "mcap_warn_text": "",
                    "score": sc["score"], "prob": sc["prob"],
                    "status_code": sc["status_code"], "status_txt": sc["status_txt"],
                    "meta": f"[{sc['count']}개 신호] " + " · ".join(sc["tags"]),
                }
            except Exception:
                return None

        try:
            usdkrw_c = fetch_usdkrw() or 1360.0
        except Exception:
            usdkrw_c = 1360.0
        ex_pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
        try:
            futs = [ex_pool.submit(_one_coin, t) for t in cands]
            concurrent.futures.wait(futs, timeout=14.0)
            rows_c = [f.result() for f in futs if f.done() and not f.exception() and f.result() is not None]
        finally:
            ex_pool.shutdown(wait=False, cancel_futures=True)
        rows_c.sort(key=lambda x: (x["score"], x.get("vol_krw") or 0), reverse=True)
        out_c = rows_c[:5]
        del futs, rows_c, cands
        gc.collect()
        return out_c

    # 한국주식 · 미국주식 — 대형 우량주만
    if sub == "kr_stocks":
        cands_s = list(_LONG_KR_BLUE)
    else:
        cands_s = list(_LONG_US_BLUE)

    def _one_stock(it):
        sym, nm, cur_code = it
        try:
            c1w = fetch_yahoo_candles(sym, "1w")
            c1M = fetch_yahoo_candles(sym, "1M")
            if len(c1w) < 30:
                return None
            c1d = fetch_yahoo_candles(sym, "1d")
            if not c1d or len(c1d) < 2:
                return None
            last, prev = float(c1d[-1]["c"]), float(c1d[-2]["c"])
            chg = round((last - prev) / prev * 100.0, 2) if prev else 0.0
            fmt_fn = fmt_krw_str if cur_code == "KRW" else (lambda v: f"${v:,.2f}")
            wave_w = estimate_wave(c1w, 0.07, use_ema=False)
            macro_cs = c1M if len(c1M) >= 18 else c1w
            plan = build_fib_swing_long(macro_cs, c1w, 1.0, last, fmt_fn, wave_w, is_btc=False, is_coin=False)
            sc = _long_pick_assess(c1w, c1M, last, wave_w, plan)
            del c1w, c1M, c1d, plan
            if not sc:
                return None
            return {
                "query": sym, "name": nm, "price_txt": fmt_fn(last), "chg_pct": chg,
                "is_kimchi": False, "kimchi_badge": "", "kimchi_note": "", "kimchi_reason": "",
                "mcap_krw_eok": None, "mcap_level": None, "mcap_badge": "", "mcap_warn_title": "", "mcap_warn_text": "",
                "score": sc["score"], "prob": sc["prob"],
                "status_code": sc["status_code"], "status_txt": sc["status_txt"],
                "meta": f"[{sc['count']}개 신호] " + " · ".join(sc["tags"]),
            }
        except Exception:
            return None

    ex_pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
    try:
        futs = [ex_pool.submit(_one_stock, it) for it in cands_s]
        concurrent.futures.wait(futs, timeout=16.0)
        rows_s = [f.result() for f in futs if f.done() and not f.exception() and f.result() is not None]
    finally:
        ex_pool.shutdown(wait=False, cancel_futures=True)
    rows_s.sort(key=lambda x: x["score"], reverse=True)
    out_s = rows_s[:5]
    del futs, rows_s, cands_s
    gc.collect()
    return out_s


@app.get("/api/picks")
def api_picks():
    sub = request.args.get("sub")
    fresh = request.args.get("fresh") == "1"
    kind = (request.args.get("kind") or "").strip().lower()
    try:
        now = time.time()
        bd_state = get_btc_down_state() if sub in (None, "coins") else None
        if kind == "long":
            # 🏦 장기 추천 — 우량주·메이저 코인만 · 주봉·월봉 바닥/상승 전환 + 장기 매수존 근처
            if sub in ("coins", "kr_stocks", "us_stocks"):
                ent = _LONG_PICKS_CACHE.get(sub)
                if not fresh and ent and (now - ent["ts"]) < 360 and ent["data"]:
                    d_long = ent["data"]
                else:
                    d_long = _scan_long_picks_sub(sub, deep=False)
                    if d_long:
                        _LONG_PICKS_CACHE[sub] = {"ts": now, "data": d_long}
                return jsonify(ok=True, sub=sub, kind="long", long={sub: d_long}, btc_down=bd_state)
            out_long = {}
            for k in ("coins", "kr_stocks", "us_stocks"):
                ent = _LONG_PICKS_CACHE.get(k)
                if not fresh and ent and (now - ent["ts"]) < 360 and ent["data"]:
                    d_long = ent["data"]
                else:
                    d_long = _scan_long_picks_sub(k, deep=False)
                    if d_long:
                        _LONG_PICKS_CACHE[k] = {"ts": now, "data": d_long}
                out_long[k] = d_long
            return jsonify(ok=True, kind="long", long=out_long, btc_down=bd_state)
        if sub in ("coins", "kr_stocks", "us_stocks"):
            ent = _PICKS_SUB_CACHE.get(sub)
            if not fresh and ent and (now - ent["ts"]) < 360 and ent["data"]["swing"]:
                d = ent["data"]
            else:
                d = _scan_picks_sub(sub, deep=False)
                if d["swing"]:
                    _PICKS_SUB_CACHE[sub] = {"ts": now, "data": d}
            return jsonify(ok=True, sub=sub, scalp={sub: d["scalp"]}, swing={sub: d["swing"]}, btc_down=bd_state)

        out_scalp, out_swing = {}, {}
        for k in ("coins", "kr_stocks", "us_stocks"):
            ent = _PICKS_SUB_CACHE.get(k)
            if not fresh and ent and (now - ent["ts"]) < 360 and ent["data"]["swing"]:
                d = ent["data"]
            else:
                d = _scan_picks_sub(k, deep=False)
                if d["swing"]:
                    _PICKS_SUB_CACHE[k] = {"ts": now, "data": d}
            out_scalp[k] = d["scalp"]
            out_swing[k] = d["swing"]
        return jsonify(ok=True, scalp=out_scalp, swing=out_swing, btc_down=bd_state)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 400


def _warm_picks_bg():
    time.sleep(25)
    while True:
        # 김치코인 판별용 해외 상장 목록 · 시총 맵을 미리 데워 둔다(추천·분석 응답 지연 방지)
        for _warm in (get_coin_mcap_map, get_global_spot_coins):
            try:
                _warm()
            except Exception:
                pass
        for k in ("coins", "kr_stocks", "us_stocks"):
            try:
                d = _scan_picks_sub(k, deep=True)
                if d["swing"]:
                    _PICKS_SUB_CACHE[k] = {"ts": time.time(), "data": d}
            except Exception:
                pass
            time.sleep(1.5)
        for k in ("coins", "kr_stocks", "us_stocks"):
            try:
                d_long = _scan_long_picks_sub(k)
                if d_long:
                    _LONG_PICKS_CACHE[k] = {"ts": time.time(), "data": d_long}
            except Exception:
                pass
            time.sleep(1.0)
        for st_ in _PICKS_ITEM_STORE.values():
            _prune_ts_cache(st_["items"], _MAX_PICK_ITEMS, _PICKS_ITEM_TTL)
        gc.collect()   # 딥 스캔 한 사이클 끝 → 임시 객체 정리
        time.sleep(180)


import threading as _threading
import os as _os
if not _os.environ.get("HYODO_NO_WARM"):
    _threading.Thread(target=_warm_picks_bg, daemon=True).start()


# ---------------------------------------------------------------------------
# 📊 차트 탭 (캔들 + 한국주식 외국인·기관·개인 수급)
# ---------------------------------------------------------------------------
_CHART_CACHE: Dict[str, Dict[str, Any]] = {}
_MAX_CHART = 48
_KR_FLOW_CACHE: Dict[str, Dict[str, Any]] = {}
_MAX_KR_FLOW = 60
_CHART_TFS = ("5m", "15m", "1h", "4h", "1d", "1w", "1M")
_CHART_ROWS = 500   # 차트 봉 수 — 받아올 수 있는 한 많이(아일비 요청 2026-12-27)
_CHART_NAME_CACHE: Dict[str, Any] = {}


def _clean_chart_name(nm: str, sym: str) -> str:
    """'화신 (010690.KS)' → '화신', 'AAPL (애플)' → '애플' — 차트 헤더에서 이름과 코드를 따로 보여주기 위해 코드 괄호를 뗀다."""
    s = str(nm or "").strip()
    q = str(sym or "").strip()
    if not s:
        return q
    base = q.split(".")[0] if q.endswith((".KS", ".KQ")) else q
    if s == q or s == base:
        return s
    if q and s.endswith(" (" + q + ")"):
        return s[: -(len(q) + 3)].strip() or q
    if q and s.startswith(q + " (") and s.endswith(")"):
        return s[len(q) + 2 : -1].strip() or q
    if base and s.endswith(" (" + base + ")"):
        return s[: -(len(base) + 3)].strip() or q
    if base and s.startswith(base + " (") and s.endswith(")"):
        return s[len(base) + 2 : -1].strip() or q
    return s


def _chart_symbol_name(sym: str, cur: str, fallback: str = "") -> str:
    """차트 헤더용 종목명 — 한국주식은 네이버 종목명(캐시), 미국주식은 맵·야후 이름, 실패 시 코드 폴백."""
    sym = str(sym or "").upper()
    now = time.time()
    ent = _CHART_NAME_CACHE.get(sym)
    if ent and (now - ent.get("ts", 0)) < 1800 and ent.get("name"):
        return ent["name"]
    nm = ""
    if cur == "KRW":
        if sym.endswith((".KS", ".KQ")):
            try:
                code = sym.split(".")[0]
                r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=HEADERS, timeout=2.5)
                if r.status_code == 200:
                    nm = str(r.json().get("stockName") or "").strip()
            except Exception:
                nm = ""
        if not nm:
            nm = KR_NAME_MAP.get(sym, "") or _clean_chart_name(fallback, sym)
    else:
        nm = _clean_chart_name(US_NAME_MAP.get(sym, ""), sym) if US_NAME_MAP.get(sym) else ""
        if not nm or nm == sym:
            try:
                r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=5d", headers=HEADERS, timeout=2.5)
                ym = ((r.json().get("chart") or {}).get("result") or [{}])[0].get("meta", {})
                nm = str(ym.get("shortName") or ym.get("longName") or "").strip()
            except Exception:
                nm = ""
        if not nm:
            nm = _clean_chart_name(fallback, sym)
    if not nm:
        nm = sym
    if nm and nm != sym:
        _CHART_NAME_CACHE[sym] = {"ts": now, "name": nm}
    return nm


@app.get("/api/chart")
def api_chart():
    q = (request.args.get("q") or "BTC").strip()
    tf = (request.args.get("tf") or "15m").strip()
    if tf not in _CHART_TFS:
        tf = "15m"
    key = f"{q.upper()}|{tf}"
    now = time.time()
    ent = _CHART_CACHE.get(key)
    if ent and (now - ent["ts"]) < 15:
        return jsonify(ok=True, data=ent["data"])
    try:
        info = resolve_input(q)
        mult = 1.0
        if info["kind"] == "coin":
            coin = info["coin"]
            exchange = info.get("exchange", "upbit")
            pack = fetch_coin_candles(coin, tf, limit=_CHART_ROWS, exchange=exchange)
            rows = pack.get("rows") or []
            cur = "KRW"
            if rows and pack.get("is_usd"):
                upbit_krw = fetch_coin_krw_price(coin, exchange)
                usdkrw = fetch_usdkrw()
                last = float(rows[-1]["c"])
                mult = (upbit_krw / last) if (upbit_krw and last > 0) else (usdkrw or 1360.0)
            name = info.get("name") or coin
        else:
            sym = info["symbol"]
            cur = info.get("currency", "USD")
            if tf == "4h":
                rows = resample_candles(fetch_yahoo_candles(sym, "1h", limit=_CHART_ROWS * 4, wide=True), 4)
            else:
                rows = fetch_yahoo_candles(sym, tf, limit=_CHART_ROWS, wide=True)
            name = _chart_symbol_name(sym, cur, info.get("name") or "")
        if not rows:
            raise ValueError(f"'{q}' 차트 데이터를 찾지 못했어요.")
        rows = rows[-_CHART_ROWS:]
        out_rows = [[str(r.get("t") or ""), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r.get("v") or 0.0)] for r in rows]
        data = {"q": q, "tf": tf, "kind": info["kind"], "name": name, "cur": cur, "mult": mult, "rows": out_rows}
        _CHART_CACHE[key] = {"ts": now, "data": data}
        _prune_ts_cache(_CHART_CACHE, _MAX_CHART, 60.0)
        return jsonify(ok=True, data=data)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 400


def _parse_kr_int(s: Any) -> int:
    try:
        return int(str(s).replace(",", "").replace("+", "").strip())
    except Exception:
        return 0


def fetch_kr_stock_flow(symbol: str) -> Optional[Dict[str, Any]]:
    """네이버 모바일 증권 API에서 외국인·기관·개인 순매수 수급(일별)을 가져온다."""
    su = str(symbol or "").upper()
    hdr = {**HEADERS, "Referer": "https://m.stock.naver.com/"}
    if su in ("^KS11", "^KQ11"):
        idx_code = "KOSPI" if su == "^KS11" else "KOSDAQ"
        try:
            r = requests.get(f"https://m.stock.naver.com/api/index/{idx_code}/trend", headers=hdr, timeout=5)
            d = r.json() if r.status_code == 200 else None
            if isinstance(d, dict) and d.get("bizdate"):
                return {"type": "index", "unit": "억원", "rows": [{
                    "date": str(d.get("bizdate") or ""),
                    "foreign": _parse_kr_int(d.get("foreignValue")),
                    "organ": _parse_kr_int(d.get("institutionalValue")),
                    "individual": _parse_kr_int(d.get("personalValue")),
                    "hold_ratio": None, "close": None,
                }]}
        except Exception:
            return None
        return None
    if su.endswith((".KS", ".KQ")):
        code = su.split(".")[0]
        if not code.isdigit():
            return None
        try:
            r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/trend", headers=hdr, timeout=5)
            arr = r.json() if r.status_code == 200 else None
            if isinstance(arr, list) and arr:
                rows = [{
                    "date": str(it.get("bizdate") or ""),
                    "foreign": _parse_kr_int(it.get("foreignerPureBuyQuant")),
                    "organ": _parse_kr_int(it.get("organPureBuyQuant")),
                    "individual": _parse_kr_int(it.get("individualPureBuyQuant")),
                    "hold_ratio": str(it.get("foreignerHoldRatio") or ""),
                    "close": str(it.get("closePrice") or ""),
                } for it in arr[:10]]
                return {"type": "stock", "unit": "주", "rows": rows}
        except Exception:
            return None
    return None


@app.get("/api/kr_flow")
def api_kr_flow():
    q = (request.args.get("q") or "").strip()
    try:
        info = resolve_input(q)
        sym = info.get("symbol", "") if info.get("kind") == "stock" else ""
        if not (sym.endswith((".KS", ".KQ")) or sym in ("^KS11", "^KQ11")):
            return jsonify(ok=True, data=None)
        now = time.time()
        ent = _KR_FLOW_CACHE.get(sym)
        if ent and (now - ent["ts"]) < 60:
            return jsonify(ok=True, data=ent["data"])
        data = fetch_kr_stock_flow(sym)
        _KR_FLOW_CACHE[sym] = {"ts": now, "data": data}
        _prune_ts_cache(_KR_FLOW_CACHE, _MAX_KR_FLOW, 300.0)
        return jsonify(ok=True, data=data)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 400



MACRO_EVENTS_KST = [
    {"date": "2026-12-23", "time": "밤 10:30", "title": "🇺🇸 미국 3분기 GDP · 11월 PCE 물가 발표", "impact": "high", "desc": "연준이 가장 중요하게 보는 물가 지표예요. 물가가 높게 나오면 코인·미국주식은 물론 다음 날 아침 9시 한국 주식 개장 때도 출렁일 수 있어요."},
    {"date": "2026-12-29", "time": "오전 09:00", "title": "🇰🇷 한국 증시 연말 배당락일", "impact": "mid", "desc": "12월 말 배당 기준일 종목을 28일까지 샀으면 배당을 받고, 오늘 시초가엔 배당금만큼 주가가 빠져 보일 수 있어요."},
    {"date": "2026-12-30", "time": "오후 03:30", "title": "🇰🇷 2026년 한국 증시 마지막 거래일 (폐장)", "impact": "mid", "desc": "오늘 장 마감 후 12월 31일은 휴장이고, 새해 첫 개장은 1월 4일 오전 10시예요."},
    {"date": "2026-12-31", "time": "새벽 04:00", "title": "🇺🇸 미국 FOMC 의사록 공개", "impact": "mid", "desc": "연준 위원들이 금리 인하 속도를 어떻게 보는지 내용이 나와서 새벽 코인·미국장 변동성이 생길 수 있어요."},
    {"date": "2027-01-01", "time": "오전 09:00", "title": "🇰🇷 한국 12월 수출입동향 발표", "impact": "mid", "desc": "새해 첫 장(1/4) 열리기 전 반도체·자동차 수출 증감률이 나와서 국내 대형주 흐름에 영향을 줘요."},
    {"date": "2027-01-04", "time": "오전 10:00", "title": "🇰🇷 2027년 한국 증시 첫 개장 (10시 개장)", "impact": "mid", "desc": "새해 첫 거래일이라 평소보다 1시간 늦은 오전 10시에 열리고, 1월 초 삼성전자 잠정실적 시즌도 시작돼요."},
    {"date": "2027-01-08", "time": "밤 10:30", "title": "🇺🇸 미국 12월 비농업 고용보고서 (NFP)", "impact": "high", "desc": "미국 일자리 수 발표예요. 금리 전망이 바뀌면서 코인·미국주식이 흔들리고 다음 날 한국 장에도 바로 반영돼요."},
    {"date": "2027-01-13", "time": "밤 10:30", "title": "🇺🇸 미국 12월 소비자물가지수 (CPI)", "impact": "high", "desc": "주식·코인이 가장 민감하게 반응하는 물가 발표예요. 다음 날 아침 한국 주식까지 출렁이니 추격 매수는 조심하세요."},
    {"date": "2027-01-14", "time": "오전 10:00", "title": "🇰🇷 한국은행 금통위 (새해 첫 기준금리 결정)", "impact": "high", "desc": "한국 기준금리 결정과 한은 총재 발언에 코스피·코스닥·원/달러 환율이 크게 움직여요."},
    {"date": "2027-01-14", "time": "밤 10:30", "title": "🇺🇸 미국 12월 생산자물가지수 (PPI)", "impact": "mid", "desc": "기업 도매 물가 발표로, 전날 CPI와 함께 물가 흐름을 확인하는 날이에요."},
    {"date": "2027-01-28", "time": "새벽 04:00", "title": "🇺🇸 미국 FOMC 금리 결정 발표", "impact": "high", "desc": "미국 기준금리가 결정되는 가장 큰 날이에요. 새벽 4시~4시반 급등락이 크고 오전 9시 한국 장 개장에도 바로 반영돼요."},
    {"date": "2027-01-28", "time": "밤 10:30", "title": "🇺🇸 미국 4분기 GDP · 12월 PCE 물가 발표", "impact": "high", "desc": "FOMC 다음 날 이어지는 성장률·물가 발표라 미국주식·코인·국내주식 변동성이 이어질 수 있어요."},
    {"date": "2027-02-01", "time": "오전 09:00", "title": "🇰🇷 한국 1월 수출입동향 발표", "impact": "mid", "desc": "매월 1일 나오는 수출 지표로, 반도체·자동차 등 국내 수출주가 민감하게 반응해요."},
    {"date": "2027-02-05", "time": "밤 10:30", "title": "🇺🇸 미국 1월 비농업 고용보고서", "impact": "high", "desc": "새해 첫 고용 지표 발표일이에요. 다음 날 한국 장 외국인 수급에도 영향을 줘요."},
    {"date": "2027-02-11", "time": "밤 10:30", "title": "🇺🇸 미국 1월 소비자물가지수 (CPI)", "impact": "high", "desc": "새해 첫 소비자물가 발표라 코인·미국장·국내장 방향이 크게 갈릴 수 있어요."},
    {"date": "2027-02-25", "time": "오전 10:00", "title": "🇰🇷 한국은행 금통위 (기준금리 결정)", "impact": "high", "desc": "한국 기준금리 결정일이라 국내 주식·환율 변동성이 커져요."},
    {"date": "2027-03-10", "time": "밤 10:30", "title": "🇺🇸 미국 2월 소비자물가지수 (CPI)", "impact": "high", "desc": "3월 FOMC 직전 물가 지표예요. 다음 날 한국 증시 개장에도 바로 영향이 와요."},
    {"date": "2027-03-11", "time": "오후 03:20", "title": "🇰🇷 네 마녀의 날 (선물·옵션 동시 만기일)", "impact": "high", "desc": "3·6·9·12월 둘째 주 목요일! 특히 장 마감(3시 20분~30분) 때 프로그램 매매가 쏟아져 주가가 출렁일 수 있어요."},
    {"date": "2027-03-18", "time": "새벽 03:00", "title": "🇺🇸 미국 FOMC 금리 결정 · 점도표 공개", "impact": "high", "desc": "올해 금리 전망표(점도표)까지 같이 나오는 분기 최대 이벤트라 한국·미국·코인 전부 크게 움직여요."},
    {"date": "2027-04-09", "time": "오전 10:00", "title": "🇰🇷 한국은행 금통위 (기준금리 결정)", "impact": "high", "desc": "4월 한국 기준금리 결정일이에요."},
]


def get_upcoming_events():
    from datetime import datetime, timedelta, timezone
    kst = timezone(timedelta(hours=9))
    today = datetime.now(kst).date()
    out = []
    for ev in MACRO_EVENTS_KST:
        d = datetime.strptime(ev["date"], "%Y-%m-%d").date()
        diff = (d - today).days
        if diff < 0:
            continue
        dday = "오늘" if diff == 0 else (f"내일 (D-1)" if diff == 1 else f"D-{diff}")
        out.append({**ev, "days_left": diff, "dday": dday})
    return out


@app.get("/")
def index():
    return send_from_directory(".", "index.html")


@app.get("/sw.js")
def service_worker():
    js = "self.addEventListener('install',()=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.openWindow('/'));});"
    return app.response_class(js, mimetype="application/javascript")


@app.get("/api/load")
def load():
    evs = get_upcoming_events()
    soon = [e for e in evs if e["days_left"] <= 1]
    return jsonify(categories=CATEGORY_PRESETS, default_query="BTC", upcoming_alert=(soon[0] if soon else None))


@app.get("/api/events")
def api_events():
    return jsonify(ok=True, events=get_upcoming_events())


_ANALYZE_CACHE: Dict[str, Dict[str, Any]] = {}


@app.get("/api/analyze")
def api_analyze():
    q = (request.args.get("q") or "BTC").strip()
    try:
        key = q.upper()
        now = time.time()
        ent = _ANALYZE_CACHE.get(key)
        if ent and (now - ent["ts"]) < 180:
            return jsonify(ok=True, data=ent["data"])
        data = analyze_for_parents(q)
        _ANALYZE_CACHE[key] = {"ts": now, "data": data}
        _prune_ts_cache(_ANALYZE_CACHE, _MAX_ANALYZE, 180.0)
        return jsonify(ok=True, data=data)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 400


@app.get("/api/price")
def api_price():
    q = (request.args.get("q") or "BTC").strip()
    try:
        info = resolve_input(q)
        if info["kind"] == "coin":
            c = info["coin"]
            p = fetch_coin_krw_price(c, info.get("exchange", "upbit"))
            if p is not None and p > 0:
                return jsonify(ok=True, price=p, currency="KRW")
            r = requests.get("https://www.okx.com/api/v5/market/ticker", params={"instId": f"{c}-USDT"}, headers=HEADERS, timeout=3)
            if r.status_code == 200:
                rows = r.json().get("data") or []
                if rows:
                    usd = float(rows[0]["last"])
                    fx = fetch_usdkrw() or 1360.0
                    return jsonify(ok=True, price=usd * fx, currency="KRW")
        else:
            sym = info["symbol"]
            cur = info.get("currency", "USD")
            if sym.endswith((".KS", ".KQ")) and not sym.startswith("^"):
                code = sym.split(".")[0]
                r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=HEADERS, timeout=3)
                if r.status_code == 200:
                    cp = str(r.json().get("closePrice") or "").replace(",", "")
                    if cp:
                        return jsonify(ok=True, price=float(cp), currency="KRW")
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params={"interval": "1d", "range": "2d"}, headers=HEADERS, timeout=4)
            if r.status_code == 200:
                meta = (r.json().get("chart", {}).get("result") or [{}])[0].get("meta", {})
                mp = meta.get("regularMarketPrice")
                if mp is not None:
                    return jsonify(ok=True, price=round(float(mp), 2), currency=cur)
        return jsonify(ok=False), 404
    except Exception:
        return jsonify(ok=False), 400


# ---------------------------------------------------------------------------
# ⚙️ 자동매매 · 전략 설정 (auto_trade_config.json) · 📒 하루 매매일지 (trade_journal.json)
#  - 웹(Render): 앱 폴더(Render)의 파일에 저장 → paper_trade.py 가 GET /api/auto-settings 로 읽어간다.
#  - 피클 미니앱: DATA_DIR(백엔드 데이터 폴더) → 없으면 모듈 폴더 → 없으면 메모리 + 페이지 localStorage(STATE_FILE) fallback
# ---------------------------------------------------------------------------
KST_TZ = datetime.timezone(datetime.timedelta(hours=9))
AUTO_TRADE_MODES = ("scalp", "day", "swing", "long")
AUTO_TP_RULES = ("split", "tp1_all", "hold_trail")
AUTO_SL_RULES = ("wave", "pct", "breakeven", "fixed", "near_tp")
DEFAULT_AUTO_SETTINGS = {
    "version": 1,
    "modes": {
        "scalp": {"enabled": False, "tp": "tp1_all", "sl": "near_tp"},
        "day": {"enabled": True, "tp": "tp1_all", "sl": "near_tp"},
        "swing": {"enabled": True, "tp": "split", "sl": "wave"},
        "long": {"enabled": False, "tp": "split", "sl": "wave"},
    },
    "entry": {"min_prob": 68, "dxy_strong_prob": 72, "min_signal_count": 3, "min_rr": 1.2, "no_chase": True},
    "filters": {
        "short_term_trend_for_day_only": True,
        "block_countertrend_wave": True,
        "check_wave_price": True,
        "block_bear_pattern": True,
        "check_trendline": True,
        "check_orderbook": True,
        "check_stock_liquidity_vix_gap": True,
        "check_adx_trend": True,
        "check_volume_flow": True,
        "check_atr_stop": True,
    },
}
_MEM_AUTO_SETTINGS: Optional[Dict[str, Any]] = None
_MEM_TRADE_JOURNAL: Optional[Dict[str, Any]] = None
_AUTO_STORE_LOCK = _th_lock.Lock()
JOURNAL_MAX_ENTRIES = 1000


def _auto_store_env_dirs() -> List[str]:
    """환경변수로 지정된 저장 폴더(미니앱 DATA_DIR · 테스트용 AUTO_TRADE_CONFIG_DIR)."""
    dirs: List[str] = []
    for env in ("AUTO_TRADE_CONFIG_DIR", "DATA_DIR"):
        v = os.environ.get(env)
        if v and v not in dirs:
            dirs.append(v)
    return dirs


def _auto_store_dirs() -> List[str]:
    """설정·일지 파일을 둔 디렉터리 후보(먼저 쓰기가 되는 곳에 저장)."""
    dirs = _auto_store_env_dirs()
    for d in (os.path.dirname(os.path.abspath(__file__)), os.getcwd(), "/tmp"):
        if d and d not in dirs:
            dirs.append(d)
    return dirs


def _read_json_file(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _read_state_file() -> Dict[str, Any]:
    """피클 미니앱: 페이지의 localStorage 저장값(STATE_FILE)을 읽는다(있으면)."""
    p = os.environ.get("STATE_FILE")
    if not p or not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            js = json.load(f)
        return js if isinstance(js, dict) else {}
    except Exception:
        return {}


def _parse_json_maybe(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return None
    return v


def _write_store_file(filename: str, data: Dict[str, Any]):
    """쓰기 가능한 첫 디렉터리에 원자적으로 저장. 반환: (저장 경로 또는 None, 오류 요약 또는 None)."""
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    errors: List[str] = []
    for d in _auto_store_dirs():
        try:
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, filename)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, path)
            return path, None
        except Exception as ex:
            errors.append(f"{d}: {type(ex).__name__}: {ex}")
            continue
    return None, " | ".join(errors)


def _auto_int(v: Any, lo: int, hi: int, default: int) -> int:
    try:
        x = int(round(float(v)))
        return max(lo, min(hi, x))
    except Exception:
        return default


def _auto_float(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
        if not math.isfinite(x):
            return default
        return round(max(lo, min(hi, x)), 2)
    except Exception:
        return default


def _clean_auto_settings(raw: Any) -> Dict[str, Any]:
    """auto_trade_config.json / 요청 본문을 기본값과 합쳐 안전한 형태로 만든다."""
    base = copy.deepcopy(DEFAULT_AUTO_SETTINGS)
    if not isinstance(raw, dict):
        return base
    modes = raw.get("modes") if isinstance(raw.get("modes"), dict) else {}
    for m in AUTO_TRADE_MODES:
        src = modes.get(m) if isinstance(modes.get(m), dict) else {}
        dst = base["modes"][m]
        if "enabled" in src:
            dst["enabled"] = bool(src["enabled"])
        if src.get("tp") in AUTO_TP_RULES:
            dst["tp"] = src["tp"]
        if src.get("sl") in AUTO_SL_RULES:
            dst["sl"] = src["sl"]
    ent = raw.get("entry") if isinstance(raw.get("entry"), dict) else {}
    base["entry"]["min_prob"] = _auto_int(ent.get("min_prob", base["entry"]["min_prob"]), 30, 99, 68)
    base["entry"]["dxy_strong_prob"] = _auto_int(ent.get("dxy_strong_prob", base["entry"]["dxy_strong_prob"]), 30, 99, 72)
    base["entry"]["min_signal_count"] = _auto_int(ent.get("min_signal_count", base["entry"]["min_signal_count"]), 1, 12, 3)
    base["entry"]["min_rr"] = _auto_float(ent.get("min_rr", base["entry"]["min_rr"]), 0.5, 5.0, 1.2)
    if "no_chase" in ent:
        base["entry"]["no_chase"] = bool(ent["no_chase"])
    flt = raw.get("filters") if isinstance(raw.get("filters"), dict) else {}
    for k in list(base["filters"].keys()):
        if k in flt:
            base["filters"][k] = bool(flt[k])
    if isinstance(raw.get("updated_at"), str):
        base["updated_at"] = raw["updated_at"][:40]
    return base


def _load_auto_settings():
    """반환: (data, source) — source: file | state | memory | default
    읽기 순서: DATA_DIR(저장된 파일) → 페이지 localStorage(STATE_FILE) → 메모리 → 앱에 들어 있는 기본 파일 → 기본값"""
    for d in _auto_store_env_dirs():
        p = os.path.join(d, "auto_trade_config.json")
        if os.path.exists(p):
            raw = _read_json_file(p)
            if isinstance(raw, dict):
                return _clean_auto_settings(raw), "file"
    st = _read_state_file()
    raw = _parse_json_maybe(st.get("hyodo_auto_settings_v1"))
    if isinstance(raw, dict):
        return _clean_auto_settings(raw), "state"
    if isinstance(_MEM_AUTO_SETTINGS, dict):
        return _clean_auto_settings(_MEM_AUTO_SETTINGS), "memory"
    for d in _auto_store_dirs():
        p = os.path.join(d, "auto_trade_config.json")
        if os.path.exists(p):
            raw = _read_json_file(p)
            if isinstance(raw, dict):
                return _clean_auto_settings(raw), "file"
    return copy.deepcopy(DEFAULT_AUTO_SETTINGS), "default"


@app.get("/api/auto-settings")
def api_auto_settings_get():
    data, source = _load_auto_settings()
    return jsonify(ok=True, data=data, source=source)


@app.post("/api/auto-settings")
def api_auto_settings_post():
    global _MEM_AUTO_SETTINGS
    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
        raw = raw["data"]
    data = _clean_auto_settings(raw)
    data["updated_at"] = datetime.datetime.now(KST_TZ).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    with _AUTO_STORE_LOCK:
        saved_path, saved_err = _write_store_file("auto_trade_config.json", data)
        _MEM_AUTO_SETTINGS = data
    return jsonify(ok=True, data=data, source="file" if saved_path else "memory", saved=saved_path, saved_error=saved_err)


def _clean_journal_entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:80]
    if not name:
        name = str(raw.get("query") or "").strip()[:80]
    if not name:
        return None

    def _f(v: Any, default: float = 0.0) -> float:
        try:
            x = float(v)
            return x if math.isfinite(x) else default
        except Exception:
            return default

    tag = str(raw.get("tag") or "manual").strip().lower()
    if tag not in ("auto", "semi", "manual"):
        tag = "manual"
    date = str(raw.get("date") or "").strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        date = datetime.datetime.now(KST_TZ).strftime("%Y-%m-%d")
    ts = int(_f(raw.get("ts"), 0)) or int(time.time() * 1000)
    qty = _f(raw.get("qty"), 0.0)
    return {
        "id": str(raw.get("id") or f"j_{ts}")[:80],
        "date": date, "ts": ts, "tag": tag,
        "name": name[:80], "query": str(raw.get("query") or "")[:30],
        "kind": str(raw.get("kind") or "")[:20],
        "mode": str(raw.get("mode") or "")[:20],
        "modeLabel": str(raw.get("modeLabel") or "")[:30],
        "entry": _f(raw.get("entry")), "exit": _f(raw.get("exit")),
        "currency": str(raw.get("currency") or "KRW")[:8],
        "retPct": round(_f(raw.get("retPct")), 2),
        "pnl": int(round(_f(raw.get("pnl")))),
        "alloc": int(round(_f(raw.get("alloc")))) ,
        "qty": qty if qty > 0 else None,
        "memo": str(raw.get("memo") or "")[:300],
        "entryTime": str(raw.get("entryTime") or "")[:30],
        "exitTime": str(raw.get("exitTime") or "")[:30],
        "entryReason": str(raw.get("entryReason") or "")[:120],
        "exitReason": str(raw.get("exitReason") or "")[:120],
        "source": str(raw.get("source") or "")[:20],
        "srcKey": str(raw.get("srcKey") or "")[:100],
    }


def _clean_journal(raw: Any) -> Dict[str, Any]:
    out = {"version": 1, "entries": []}
    src = raw if isinstance(raw, dict) else {}
    entries = src.get("entries") if isinstance(src.get("entries"), list) else []
    seen = set()
    cleaned: List[Dict[str, Any]] = []
    for e in entries:
        c = _clean_journal_entry(e)
        if not c:
            continue
        key = c.get("srcKey") or c.get("id")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        cleaned.append(c)
    cleaned.sort(key=lambda x: int(x.get("ts") or 0), reverse=True)
    out["entries"] = cleaned[:JOURNAL_MAX_ENTRIES]
    if isinstance(src.get("updated_at"), str):
        out["updated_at"] = src["updated_at"][:40]
    return out


def _load_trade_journal():
    for d in _auto_store_env_dirs():
        p = os.path.join(d, "trade_journal.json")
        if os.path.exists(p):
            raw = _read_json_file(p)
            if isinstance(raw, dict):
                return _clean_journal(raw), "file"
    st = _read_state_file()
    raw = _parse_json_maybe(st.get("hyodo_trade_journal_v1"))
    if isinstance(raw, dict):
        return _clean_journal(raw), "state"
    if isinstance(_MEM_TRADE_JOURNAL, dict):
        return _clean_journal(_MEM_TRADE_JOURNAL), "memory"
    for d in _auto_store_dirs():
        p = os.path.join(d, "trade_journal.json")
        if os.path.exists(p):
            raw = _read_json_file(p)
            if isinstance(raw, dict):
                return _clean_journal(raw), "file"
    return {"version": 1, "entries": []}, "default"


@app.get("/api/trade-journal")
def api_trade_journal_get():
    data, source = _load_trade_journal()
    return jsonify(ok=True, data=data, source=source, count=len(data.get("entries") or []))


@app.post("/api/trade-journal")
def api_trade_journal_post():
    global _MEM_TRADE_JOURNAL
    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
        raw = raw["data"]
    if not isinstance(raw, dict):
        return jsonify(ok=False, error="invalid body"), 400
    with _AUTO_STORE_LOCK:
        if raw.get("entries") is not None and isinstance(raw.get("entries"), list):
            data = _clean_journal({"entries": raw["entries"]})
        else:
            cur, _ = _load_trade_journal()
            entries = list(cur.get("entries") or [])
            entry = raw.get("entry") if isinstance(raw.get("entry"), dict) else None
            if entry is not None:
                c = _clean_journal_entry(entry)
                if not c:
                    return jsonify(ok=False, error="invalid entry"), 400
                key = c.get("srcKey") or c.get("id")
                entries = [x for x in entries if (x.get("srcKey") or x.get("id")) != key]
                entries.insert(0, c)
            del_id = raw.get("delete_id")
            if isinstance(del_id, str) and del_id:
                entries = [x for x in entries if x.get("id") != del_id and x.get("srcKey") != del_id]
            data = _clean_journal({"entries": entries})
        data["updated_at"] = datetime.datetime.now(KST_TZ).strftime("%Y-%m-%dT%H:%M:%S+09:00")
        saved_path, saved_err = _write_store_file("trade_journal.json", data)
        _MEM_TRADE_JOURNAL = data
    return jsonify(ok=True, data=data, source="file" if saved_path else "memory",
                   saved=saved_path, saved_error=saved_err, count=len(data.get("entries") or []))


if __name__ == "__main__":
    import os
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
