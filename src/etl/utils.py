"""ETL 純轉換與業務規則工具函式（無網路依賴，可獨立單元測試）。"""

import re
import unicodedata
from datetime import date, datetime

from src.etl.config import CBT_THRESHOLDS_M, COVID_2020_SCALE, INFERENCE_SEASON

_SUFFIX_RE = re.compile(r"\b(jr|sr|ii|iii|iv)\b\.?", flags=re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]")


def normalize_player_name(name: str | None) -> str:
    """移除重音符號、世代後綴與標點，轉為小寫標準姓名。"""
    if not name:
        return ""
    ascii_text = (
        unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    )
    cleaned = _SUFFIX_RE.sub("", ascii_text.lower())
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def parse_dollar_str(value: object) -> float | None:
    """將 `$433,057,244` 或數字字串解析為浮點數。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("$", "").replace(",", "")
    if not text or text in {"-", "--", "nan", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def baseball_ip_to_decimal(ip_value: float | int | str | None) -> float:
    """將棒球局數記法（如 `180.1`、`180.2`）轉換為真實十進位局數。"""
    if ip_value is None:
        return 0.0
    val = float(ip_value)
    sign = -1.0 if val < 0 else 1.0
    abs_val = abs(val)
    whole = int(abs_val)
    # 棒球記法小數第一碼僅為 0, 1 (1/3), 2 (2/3)
    rem_tenths = int(round((abs_val - whole) * 10))
    if rem_tenths == 1:
        frac = 1.0 / 3.0
    elif rem_tenths == 2:
        frac = 2.0 / 3.0
    else:
        frac = abs_val - whole
    return sign * (whole + frac)


def prorate_covid_2020(value: float | None, season: int) -> float | None:
    """僅對 2020 年 60 場縮水賽季的累積量指標乘以 162/60 (= 2.7) 比例還原。"""
    if value is None:
        return None
    return float(value) * COVID_2020_SCALE if season == 2020 else float(value)


def parse_iso_date(value: object) -> date | None:
    """解析 ISO 日期字串為 `datetime.date`。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "nat"}:
        return None
    try:
        return datetime.fromisoformat(text[:10]).date()
    except ValueError:
        return None


def derive_signing_dates(
    contract_date: date | None,
    start_season: int,
) -> tuple[int | None, int | None, int | None, bool]:
    """依簽約日推導 `(signing_year, last_completed_season, feature_cutoff_season, is_midseason)`。

    規則：
    - 11–12 月休賽季簽約：`signing_year = Y + 1`, `last_completed_season = Y`。
    - 1–10 月（春訓／例行賽／季後賽結束前）：`signing_year = Y`, `last_completed_season = Y - 1`。
    - `feature_cutoff_season = min(last_completed_season, start_season - 1)`，確保絕無簽約後洩漏。
    """
    if contract_date is None:
        return None, None, None, False
    yr = contract_date.year
    mo = contract_date.month
    if mo >= 11:
        signing_year = yr + 1
        last_completed = yr
    else:
        signing_year = yr
        last_completed = yr - 1
    cutoff = min(last_completed, start_season - 1)
    is_midseason = 4 <= mo <= 10
    return signing_year, last_completed, cutoff, is_midseason


def parse_service_time_days(service_str: object) -> int | None:
    """將 MLB `Y.DDD` 年資字串（172 天 = 1 年）解析為總天數。"""
    if service_str is None:
        return None
    text = str(service_str).strip()
    if not text or text.lower() in {"none", "nan"}:
        return None
    if "." in text:
        yrs_s, days_s = text.split(".", 1)
        years = int(yrs_s or 0)
        # 保留三位數天數（如 "1.1" -> 100? RosterResource 固定補零三位 "1.159"）
        days_padded = (days_s + "000")[:3]
        days = min(int(days_padded), 171)
        return years * 172 + days
    try:
        return int(text) * 172
    except ValueError:
        return None


def estimate_service_at_signing(
    signing_year: int | None,
    snapshot_season: int,
    servicetime: object,
    servicetime_fallback: object = None,
) -> tuple[float | None, str]:
    """依 RosterResource 快照年資反推簽約年進入時之 MLB 服務年資（172 天制）。"""
    if signing_year is None:
        return None, "missing_signing_year"
    days = parse_service_time_days(servicetime)
    source = "servicetime"
    ref_season = snapshot_season
    if days is None:
        days = parse_service_time_days(servicetime_fallback)
        source = "servicetime_fallback"
        ref_season = snapshot_season - 1
    if days is None:
        return None, "missing"
    est_days = max(0, days - 172 * (ref_season - signing_year))
    return round(est_days / 172.0, 4), source


def compute_cbt_inflation_factor(signing_year: int | None) -> tuple[float | None, float | None]:
    """安全查詢簽約議價年 CBT 門檻與 2026 等值美元乘數，超出 2017..2026 不拋 KeyError。"""
    if signing_year is None:
        return None, None
    threshold = CBT_THRESHOLDS_M.get(signing_year)
    if threshold is None:
        return None, None
    return threshold, CBT_THRESHOLDS_M[INFERENCE_SEASON] / threshold


def classify_contract_split(
    contract_type: str,
    contract_date: date | None,
    signing_year: int | None,
    start_season: int,
    est_service_at_signing: float | None,
    is_two_way_contract: bool,
    is_mapped_mlbam: bool,
) -> tuple[bool, str, str | None]:
    """決定合約之市場定價屬性與 `dataset_split`（訓練／2026 OOT／排除與原因碼）。"""
    if not is_mapped_mlbam:
        return False, "excluded", "unmapped_mlbam"
    if contract_date is None or signing_year is None:
        return False, "excluded", "missing_contract_date"

    is_fa = contract_type == "Free Agent"
    is_vet_ext = (
        contract_type == "Extension"
        and est_service_at_signing is not None
        and est_service_at_signing >= 5.0
    )
    if not (is_fa or is_vet_ext):
        reason = "early_extension_lt5yr" if contract_type == "Extension" else "non_market_type"
        return False, "excluded", reason

    if signing_year < 2020:
        return True, "excluded", "pre_2020_signing"
    if signing_year > INFERENCE_SEASON:
        return True, "excluded", "post_2026_signing"
    if start_season > INFERENCE_SEASON:
        return True, "excluded", "future_start_season"
    if is_two_way_contract:
        return True, "excluded", "two_way_contract"

    if signing_year == INFERENCE_SEASON:
        if start_season == INFERENCE_SEASON:
            return True, "oot_2026", None
        return True, "excluded", "future_start_season"

    # 2020 <= signing_year <= 2025
    if start_season >= INFERENCE_SEASON and contract_date < date(2025, 11, 1):
        return True, "excluded", "presigned_2026_old_ext"
    return True, "train_2020_2025", None
