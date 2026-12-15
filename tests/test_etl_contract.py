"""Phase 1B Parquet 分析底表自動化契約與防資料洩漏測試（實際檢驗 data/processed/）。"""

import pytest

from src.analytics.duckdb_client import query_parquet_rows
from src.etl.config import DATA_PROCESSED_DIR


@pytest.mark.processed_data
def test_no_2026_stats_in_feature_tables() -> None:
    """斷言野手與投手表現底表最高賽季嚴格 <= 2025。"""
    bat_max = query_parquet_rows("SELECT MAX(season) FROM fact_player_stats_bat")[0][0]
    pit_max = query_parquet_rows("SELECT MAX(season) FROM fact_player_stats_pit")[0][0]
    assert bat_max <= 2025
    assert pit_max <= 2025


@pytest.mark.processed_data
def test_strict_pre_signing_cutoff_and_train_purity() -> None:
    """斷言所有訓練與 OOT 合約嚴格符合簽約前賽季隔離。"""
    bad_cutoff = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_contracts_market
        WHERE dataset_split IN ('train_2020_2025', 'oot_2026')
          AND (
            contract_date IS NULL
            OR feature_cutoff_season > last_completed_season
            OR feature_cutoff_season >= start_season
            OR feature_cutoff_season >= signing_year
            OR is_market_priced = FALSE
            OR is_two_way_contract = TRUE
          )
        """
    )[0][0]
    assert bad_cutoff == 0

    bad_train = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_contracts_market
        WHERE dataset_split = 'train_2020_2025'
          AND (signing_year < 2020 OR signing_year > 2025 OR contract_date >= DATE '2025-11-01')
        """
    )[0][0]
    assert bad_train == 0


@pytest.mark.processed_data
def test_oot_2026_holdout_purity() -> None:
    """斷言 2026 時間外推驗證集不含任何往年預簽舊約。"""
    bad_oot = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_contracts_market
        WHERE dataset_split = 'oot_2026'
          AND (signing_year <> 2026 OR start_season <> 2026 OR contract_date < DATE '2025-11-01')
        """
    )[0][0]
    assert bad_oot == 0


@pytest.mark.processed_data
def test_two_way_no_nl_pitcher_false_positive() -> None:
    """斷言 2017–2021 國聯純投手不因三年累計 PA 被誤判為二刀流，且大谷翔平正確標記。"""
    false_pos = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_contracts_market
        WHERE is_two_way_contract = TRUE
          AND mlbam_id <> 660271
        """
    )[0][0]
    assert false_pos == 0

    ohtani_cnt = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_contracts_market
        WHERE mlbam_id = 660271 AND is_two_way_contract = TRUE
        """
    )[0][0]
    assert ohtani_cnt >= 1


@pytest.mark.processed_data
def test_30_team_payroll_reconciliation_2020_2026() -> None:
    """斷言 2020–2026 共 210 隊季總薪資誤差皆 < $1,000，且 2026 ROI 表單人單列。"""
    total_rows, failed_rows = query_parquet_rows(
        """
        SELECT COUNT(*),
               SUM(CASE WHEN recon_passed_lt_1000 = FALSE THEN 1 ELSE 0 END)
        FROM fact_team_payroll_reconciliation
        """
    )[0]
    assert total_rows == 210
    assert failed_rows == 0

    teams_2026, min_cov_2026 = query_parquet_rows(
        """
        SELECT COUNT(*), MIN(line_coverage_pct)
        FROM fact_team_payroll_reconciliation
        WHERE season = 2026
        """
    )[0]
    assert teams_2026 == 30
    assert min_cov_2026 >= 99.0

    dup_roi = query_parquet_rows(
        """
        SELECT COUNT(*) - COUNT(DISTINCT mlbam_id)
        FROM mart_2026_player_roster_roi_input
        """
    )[0][0]
    assert dup_roi == 0


@pytest.mark.processed_data
def test_covid_2020_proration_invariants() -> None:
    """驗證 2020 縮水賽季僅累積項縮放 2.7 倍（過濾 0 值分母）。"""
    bad_bat = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_player_stats_bat
        WHERE season = 2020 AND pa > 0 AND ABS((pa_norm162 / CAST(pa AS DOUBLE)) - 2.7) > 1e-6
        """
    )[0][0]
    bad_pit = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_player_stats_pit
        WHERE season = 2020 AND ip > 0 AND ABS((ip_norm162 / ip) - 2.7) > 1e-6
        """
    )[0][0]
    assert bad_bat == 0
    assert bad_pit == 0


@pytest.mark.processed_data
def test_duckdb_parquet_pks_and_real_ids() -> None:
    """驗證全 8 張分析底表主鍵唯一、無模擬 ID、且高薪市場合約零未對映。"""
    required_files = [
        "dim_teams.parquet",
        "dim_players.parquet",
        "fact_player_stats_bat.parquet",
        "fact_player_stats_pit.parquet",
        "fact_contracts_market.parquet",
        "fact_team_payroll_lines.parquet",
        "fact_team_payroll_reconciliation.parquet",
        "mart_2026_player_roster_roi_input.parquet",
    ]
    for fn in required_files:
        assert (DATA_PROCESSED_DIR / fn).exists()

    pk_checks = [
        ("dim_teams", "team_id"),
        ("dim_players", "mlbam_id"),
        ("fact_contracts_market", "contract_id"),
        ("fact_team_payroll_lines", "line_id"),
        ("mart_2026_player_roster_roi_input", "mlbam_id"),
    ]
    for tbl, col in pk_checks:
        dups = query_parquet_rows(f"SELECT COUNT(*) - COUNT(DISTINCT {col}) FROM {tbl}")[0][0]
        assert dups == 0

    bad_ids = query_parquet_rows(
        """
        SELECT COUNT(*)
        FROM fact_team_payroll_lines
        WHERE mlbam_id IS NOT NULL AND mlbam_id <= 0
        """
    )[0][0]
    assert bad_ids == 0

    high_val_orphans = query_parquet_rows(
        "SELECT COUNT(*) FROM qa_orphan_ids WHERE COALESCE(cbt_aav, 0) >= 5000000"
    )[0][0]
    assert high_val_orphans == 0
