"""外部真實資料擷取與磁碟優先不可變快取（寫入 data/raw/）。"""

import json
import math
import random
import time
from io import StringIO
from typing import Any

import pandas as pd
import pybaseball as pb
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.etl.config import (
    DATA_RAW_DIR,
    HTTP_HEADERS,
    INFERENCE_SEASON,
    MLB_TEAMS,
    PAYROLL_SEASONS,
    STATS_SEASONS,
)


def build_retry_session() -> requests.Session:
    """建立含指數退避重試之 HTTP Session（使用既有 requests / urllib3）。"""
    session = requests.Session()
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(HTTP_HEADERS)
    return session


def _extract_next_data_queries(html_text: str) -> list[dict[str, Any]]:
    """從 Next.js HTML 解析 dehydratedState.queries 節點清單。"""
    soup = BeautifulSoup(html_text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if tag is None or not tag.string:
        raise ValueError("找不到 __NEXT_DATA__ 節點")
    payload = json.loads(tag.string)
    return payload["props"]["pageProps"]["dehydratedState"]["queries"]


def extract_fg_breakdowns(
    session: requests.Session,
    seasons: tuple[int, ...] = PAYROLL_SEASONS,
    refresh: bool = False,
) -> dict[int, list[dict[str, Any]]]:
    """擷取 2020–2026 每年 30 隊 FanGraphs 薪資彙總（API 失敗時自動回退 HTML）。"""
    out_dir = DATA_RAW_DIR / "fg_breakdowns"
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[int, list[dict[str, Any]]] = {}

    for yr in seasons:
        cache_path = out_dir / f"{yr}.json"
        if cache_path.exists() and not refresh:
            results[yr] = json.loads(cache_path.read_text(encoding="utf-8"))
            continue

        data: list[dict[str, Any]] | None = None
        api_url = f"https://www.fangraphs.com/api/roster-resource/breakdowns/payroll/data?season={yr}"
        resp = session.get(api_url, timeout=25)
        if resp.status_code == 200:
            try:
                parsed = resp.json()
                if isinstance(parsed, list) and len(parsed) == 30:
                    data = parsed
            except ValueError:
                data = None

        if data is None:
            html_url = f"https://www.fangraphs.com/roster-resource/breakdowns/payroll?season={yr}"
            html_resp = session.get(html_url, timeout=25)
            html_resp.raise_for_status()
            for q in _extract_next_data_queries(html_resp.text):
                cand = q.get("state", {}).get("data")
                if isinstance(cand, list) and len(cand) == 30 and "EstLuxuryTaxPayroll" in cand[0]:
                    data = cand
                    break

        if not data or len(data) != 30:
            raise RuntimeError(f"FanGraphs breakdowns {yr} 未取得完整 30 隊資料")

        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        results[yr] = data
        time.sleep(random.uniform(0.25, 0.45))

    return results


def extract_fg_payroll_pages(
    session: requests.Session,
    seasons: tuple[int, ...] = PAYROLL_SEASONS,
    refresh: bool = False,
) -> dict[tuple[int, str], dict[str, Any]]:
    """擷取 2020–2026 × 30 隊 FanGraphs RosterResource 薪資與合約 JSON。"""
    results: dict[tuple[int, str], dict[str, Any]] = {}

    for yr in seasons:
        yr_dir = DATA_RAW_DIR / "fg_payroll" / str(yr)
        yr_dir.mkdir(parents=True, exist_ok=True)
        for team in MLB_TEAMS:
            cache_path = yr_dir / f"{team.fg_slug}.json"
            if cache_path.exists() and not refresh:
                results[(yr, team.fg_slug)] = json.loads(cache_path.read_text(encoding="utf-8"))
                continue

            matched: dict[str, Any] | None = None
            candidate_urls = (
                f"https://www.fangraphs.com/roster-resource/payroll/{team.fg_slug}?season={yr}",
                f"https://www.fangraphs.com/roster-resource/payroll/{team.fg_slug}/{yr}",
            )
            for url in candidate_urls:
                resp = session.get(url, timeout=30)
                resp.raise_for_status()
                for q in _extract_next_data_queries(resp.text):
                    cand = q.get("state", {}).get("data")
                    if isinstance(cand, dict) and "dataContract" in cand and "dataOverall" in cand:
                        matched = cand
                        break
                if matched is not None:
                    break
            if matched is None:
                raise RuntimeError(f"找不到 {team.fg_slug} {yr} 之 dataContract/dataOverall 節點")

            cache_path.write_text(json.dumps(matched, ensure_ascii=False), encoding="utf-8")
            results[(yr, team.fg_slug)] = matched
            time.sleep(random.uniform(0.25, 0.55))

    return results


def extract_fg_leaders(
    session: requests.Session,
    seasons: tuple[int, ...] = STATS_SEASONS,
    refresh: bool = False,
) -> dict[tuple[int, str], pd.DataFrame]:
    """擷取 FanGraphs Leaders API（qual=0, pageitems=200 分頁），硬鎖上限 2025。"""
    if max(seasons) >= INFERENCE_SEASON:
        raise ValueError(f"嚴禁將 {INFERENCE_SEASON}+ 賽季表現資料載入特徵管線")

    out_dir = DATA_RAW_DIR / "fg_leaders"
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[tuple[int, str], pd.DataFrame] = {}

    for yr in seasons:
        for stats_type in ("bat", "pit"):
            cache_path = out_dir / f"{yr}_{stats_type}.parquet"
            if cache_path.exists() and not refresh:
                results[(yr, stats_type)] = pd.read_parquet(cache_path)
                continue

            all_rows: list[dict[str, Any]] = []
            total_count: int | None = None
            page = 1
            while True:
                url = (
                    "https://www.fangraphs.com/api/leaders/major-league/data"
                    f"?pos=all&stats={stats_type}&lg=all&qual=0&type=8"
                    f"&season={yr}&month=0&season1={yr}&ind=1&pageitems=200&pagenum={page}"
                )
                resp = session.get(url, timeout=30)
                resp.raise_for_status()
                payload = resp.json()
                if total_count is None:
                    total_count = int(payload.get("totalCount", 0))
                batch = payload.get("data", [])
                if not batch:
                    break
                all_rows.extend(batch)
                if len(all_rows) >= total_count or page >= math.ceil(total_count / 200) + 1:
                    break
                page += 1
                time.sleep(random.uniform(0.2, 0.4))

            if total_count is None or len(all_rows) != total_count:
                raise RuntimeError(
                    f"FG Leaders {yr} {stats_type} 筆數不符："
                    f"預期 {total_count} 實得 {len(all_rows)}"
                )

            df = pd.DataFrame(all_rows)
            df.to_parquet(cache_path, index=False)
            results[(yr, stats_type)] = df
            time.sleep(random.uniform(0.25, 0.45))

    return results


def _call_with_retry(fn: Any, attempts: int = 3) -> pd.DataFrame:
    """對 pybaseball Savant 呼叫加上外層重試保護。"""
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            df = fn()
            if isinstance(df, pd.DataFrame) and "player_id" in df.columns:
                return df
            raise ValueError("Savant 回傳空物件或缺少 player_id")
        except Exception as exc:
            last_exc = exc
            time.sleep(1.5 * (idx + 1))
    raise RuntimeError(f"Savant 請求重試 {attempts} 次失敗: {last_exc}") from last_exc


def extract_savant_metrics(
    seasons: tuple[int, ...] = STATS_SEASONS,
    refresh: bool = False,
) -> dict[tuple[int, str], pd.DataFrame]:
    """擷取 Baseball Savant 2017–2025 進階擊球／投球／守備／跑速指標。"""
    if max(seasons) >= INFERENCE_SEASON:
        raise ValueError(f"嚴禁將 {INFERENCE_SEASON}+ Savant 表現資料載入特徵管線")

    pb.cache.enable()
    out_dir = DATA_RAW_DIR / "savant"
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[tuple[int, str], pd.DataFrame] = {}

    fetchers = {
        "bat_xstats": lambda y: pb.statcast_batter_expected_stats(y, minPA=1),
        "bat_ev": lambda y: pb.statcast_batter_exitvelo_barrels(y, minBBE=1),
        "pit_xstats": lambda y: pb.statcast_pitcher_expected_stats(y, minPA=1),
        "oaa": lambda y: pb.statcast_outs_above_average(y, pos="all", min_att=1),
        "sprint": lambda y: pb.statcast_sprint_speed(y, min_opp=1),
    }

    for yr in seasons:
        for metric_name, fn in fetchers.items():
            cache_path = out_dir / f"{yr}_{metric_name}.parquet"
            if cache_path.exists() and not refresh:
                results[(yr, metric_name)] = pd.read_parquet(cache_path)
                continue

            df = _call_with_retry(lambda f=fn, y=yr: f(y))
            df.to_parquet(cache_path, index=False)
            results[(yr, metric_name)] = df
            time.sleep(random.uniform(0.2, 0.4))

    return results


def extract_chadwick(refresh: bool = False) -> pd.DataFrame:
    """擷取 Chadwick Register 跨系統球員 ID 對照表。"""
    DATA_RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = DATA_RAW_DIR / "chadwick_register.parquet"
    if cache_path.exists() and not refresh:
        return pd.read_parquet(cache_path)

    pb.cache.enable()
    df = pb.chadwick_register()
    if df.empty or "key_mlbam" not in df.columns:
        raise RuntimeError("Chadwick Register 回傳異常")
    df.to_parquet(cache_path, index=False)
    return df


def extract_spotrac_audit_2026(
    session: requests.Session,
    refresh: bool = False,
) -> dict[str, list[pd.DataFrame]]:
    """擷取 Spotrac 2026 豪華稅 30 隊總表與代表性球隊頁作獨立外部稽核。"""
    out_dir = DATA_RAW_DIR / "spotrac"
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        "tax_2026": "https://www.spotrac.com/mlb/tax/_/year/2026",
        "dodgers_tax_2026": "https://www.spotrac.com/mlb/los-angeles-dodgers/tax/_/year/2026",
        "mets_tax_2026": "https://www.spotrac.com/mlb/new-york-mets/tax/_/year/2026",
        "red_sox_tax_2026": "https://www.spotrac.com/mlb/boston-red-sox/tax/_/year/2026",
        "giants_tax_2026": "https://www.spotrac.com/mlb/san-francisco-giants/tax/_/year/2026",
    }
    tables: dict[str, list[pd.DataFrame]] = {}

    for key, url in targets.items():
        cache_path = out_dir / f"{key}.html"
        if cache_path.exists() and not refresh:
            html_text = cache_path.read_text(encoding="utf-8")
        else:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            if "<table" not in resp.text.lower():
                raise RuntimeError(f"Spotrac {key} 未包含資料表")
            html_text = resp.text
            cache_path.write_text(html_text, encoding="utf-8")
            time.sleep(random.uniform(0.3, 0.6))
        tables[key] = pd.read_html(StringIO(html_text))

    return tables
