"""Phase 1B ETL 純轉換與防資料洩漏離線單元測試（不含任何模擬球員資料）。"""

from datetime import date

import pytest

from src.etl.utils import (
    baseball_ip_to_decimal,
    classify_contract_split,
    compute_cbt_inflation_factor,
    derive_signing_dates,
    estimate_service_at_signing,
    normalize_player_name,
    parse_dollar_str,
    parse_service_time_days,
    prorate_covid_2020,
)


def test_baseball_ip_to_decimal() -> None:
    assert baseball_ip_to_decimal(180.0) == pytest.approx(180.0)
    assert baseball_ip_to_decimal(180.1) == pytest.approx(180.0 + 1.0 / 3.0)
    assert baseball_ip_to_decimal(180.2) == pytest.approx(180.0 + 2.0 / 3.0)
    assert baseball_ip_to_decimal(None) == 0.0


def test_prorate_covid_2020() -> None:
    assert prorate_covid_2020(100.0, 2020) == pytest.approx(270.0)
    assert prorate_covid_2020(100.0, 2021) == pytest.approx(100.0)
    assert prorate_covid_2020(None, 2020) is None


def test_derive_signing_dates_cutoff() -> None:
    # 11–12 月休賽季簽約 -> 次年市場
    sy, lc, cut, is_mid = derive_signing_dates(date(2023, 12, 9), 2024)
    assert (sy, lc, cut, is_mid) == (2024, 2023, 2023, False)

    # 8 月季中延長約隔年生效 -> 排除當年賽季，防止洩漏
    sy2, lc2, cut2, is_mid2 = derive_signing_dates(date(2022, 8, 1), 2023)
    assert (sy2, lc2, cut2, is_mid2) == (2022, 2021, 2021, True)

    # 2 月簽約未來 2027 生效 -> 取 min(2025, 2026) = 2025
    sy3, lc3, cut3, is_mid3 = derive_signing_dates(date(2026, 2, 24), 2027)
    assert (sy3, lc3, cut3, is_mid3) == (2026, 2025, 2025, False)

    assert derive_signing_dates(None, 2025) == (None, None, None, False)


def test_service_time_172_day_conversion() -> None:
    assert parse_service_time_days("5.159") == 5 * 172 + 159
    assert parse_service_time_days("0.000") == 0

    srv, src = estimate_service_at_signing(2019, 2020, "1.159", "0.159")
    assert src == "servicetime"
    assert srv == pytest.approx(159 / 172.0, abs=1e-4)

    srv_fb, src_fb = estimate_service_at_signing(2024, 2026, None, "6.138")
    assert src_fb == "servicetime_fallback"
    assert srv_fb == pytest.approx((5 * 172 + 138) / 172.0, abs=1e-4)


def test_cbt_inflation_factor_bounds() -> None:
    t20, f20 = compute_cbt_inflation_factor(2020)
    assert t20 == 208.0
    assert f20 == pytest.approx(244.0 / 208.0)

    # 超出 2017..2026 不拋 KeyError
    assert compute_cbt_inflation_factor(2027) == (None, None)
    assert compute_cbt_inflation_factor(None) == (None, None)


def test_classify_contract_split_rules() -> None:
    # 訓練集 FA
    assert classify_contract_split(
        "Free Agent", date(2023, 12, 1), 2024, 2024, 6.0, False, True
    ) == (True, "train_2020_2025", None)
    # 2026 OOT Holdout
    assert classify_contract_split(
        "Free Agent", date(2025, 11, 20), 2026, 2026, 6.5, False, True
    ) == (True, "oot_2026", None)
    # 往年預簽於 2026 生效延長約不得進入 OOT
    assert classify_contract_split(
        "Extension", date(2024, 5, 1), 2024, 2026, 6.0, False, True
    ) == (True, "excluded", "presigned_2026_old_ext")
    # 未來生效或 2027 市場約不崩潰
    assert classify_contract_split(
        "Extension", date(2026, 2, 24), 2026, 2027, 13.0, False, True
    ) == (True, "excluded", "future_start_season")
    assert classify_contract_split(
        "Free Agent", date(2026, 12, 1), 2027, 2027, 7.0, False, True
    ) == (True, "excluded", "post_2026_signing")
    # 早期買斷延長約與 Free Agent/Arb 排除
    assert classify_contract_split(
        "Extension", date(2022, 8, 1), 2022, 2023, 2.1, False, True
    ) == (False, "excluded", "early_extension_lt5yr")
    assert classify_contract_split(
        "Free Agent/Arb", date(2025, 11, 23), 2026, 2026, 4.1, False, True
    ) == (False, "excluded", "non_market_type")


def test_normalize_and_parse_dollar() -> None:
    assert normalize_player_name("Ronald Acuña Jr.") == "ronald acuna"
    assert parse_dollar_str("$433,057,244") == pytest.approx(433057244.0)
    assert parse_dollar_str("--") is None
