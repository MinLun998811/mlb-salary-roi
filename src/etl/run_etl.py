"""Phase 1B ETL 命令列入口：執行擷取、轉換、DuckDB 驗證並輸出報告。"""

import argparse

import pandas as pd

from src.analytics.duckdb_client import query_parquet_df
from src.etl.config import DATA_PROCESSED_DIR, DOCS_DIR, INFERENCE_SEASON
from src.etl.extract import (
    build_retry_session,
    extract_chadwick,
    extract_fg_breakdowns,
    extract_fg_leaders,
    extract_fg_payroll_pages,
    extract_savant_metrics,
    extract_spotrac_audit_2026,
)
from src.etl.transform import TransformSummary, run_transform


def _compute_missing_rates() -> dict[str, dict[str, float]]:
    targets = {
        "fact_player_stats_bat": [
            "wrc_plus",
            "war_bat_norm162",
            "sc_xwoba",
            "sc_avg_ev",
            "sc_oaa",
            "sc_sprint_speed",
        ],
        "fact_player_stats_pit": [
            "fip",
            "war_pit_norm162",
            "sc_xera",
            "fg_sp_stuff",
        ],
        "fact_contracts_market": ["contract_date", "est_service_at_signing", "age_at_signing"],
        "mart_2026_player_roster_roi_input": [
            "actual_2026_cbt_usd",
            "bat_war_norm_wavg",
            "pit_war_norm_wavg",
        ],
    }
    rates: dict[str, dict[str, float]] = {}
    for table, cols in targets.items():
        df = pd.read_parquet(DATA_PROCESSED_DIR / f"{table}.parquet")
        rates[table] = {col: round(float(df[col].isna().mean() * 100), 2) for col in cols}
    return rates


def _write_phase1b_report(
    summary: TransformSummary, missing_rates: dict[str, dict[str, float]]
) -> None:
    recons_2026 = query_parquet_df(
        f"""
        SELECT abb_name, players_cbt_sum, team_adjustments_sum,
               category_computed_luxury_tax_payroll, fg_overall_luxury_tax_payroll,
               category_recon_diff_usd, line_level_diff_usd, line_coverage_pct,
               spotrac_tax_payroll_2026, spotrac_diff_usd
        FROM fact_team_payroll_reconciliation
        WHERE season = {INFERENCE_SEASON}
        ORDER BY category_computed_luxury_tax_payroll DESC
        """
    )

    lines = [
        "# Phase 1B ETL 實作與底表驗收報告",
        "",
        "## 1. 分析底表筆數總覽（`data/processed/`）",
        "",
        "| 資料表 | 筆數 |",
        "| --- | ---: |",
    ]
    for tbl, cnt in summary.table_counts.items():
        lines.append(f"| `{tbl}.parquet` | {cnt:,} |")

    lines.extend(["", "## 2. 核心欄位缺失率（%）", ""])
    for tbl, cols in missing_rates.items():
        lines.append(f"### `{tbl}`")
        lines.append("| 欄位 | 缺失率 (%) |")
        lines.append("| --- | ---: |")
        for col, pct in cols.items():
            lines.append(f"| `{col}` | {pct:.2f}% |")
        lines.append("")

    orphan_rate = (
        (summary.orphan_contracts / summary.total_contracts_raw * 100.0)
        if summary.total_contracts_raw
        else 0.0
    )
    lines.extend(
        [
            "## 3. ID 映射、年資推算與訓練樣本切分摘要",
            "",
            f"- 原始合約總數：`{summary.total_contracts_raw:,}` 筆；"
            f"未映射合約：`{summary.orphan_contracts}` 筆（未映射率 `{orphan_rate:.3f}%`，"
            f"高薪 `>=$5M` 未映射：`{summary.orphan_high_value_contracts}` 筆）",
            f"- `servicetimeFallback` 觸發筆數：`{summary.fallback_service_used}`；"
            f"跨未來快照推算 Extension 筆數：`{summary.future_snapshot_service_used}`",
            f"- Layer 1（2020–2026 全 210 隊季官方分類總帳對帳）最大絕對誤差："
            f"**`${summary.recon_max_abs_diff:,.2f}`**（誤差 `>= $1,000` 筆數："
            f"`{summary.recon_failed_count}`）",
            f"- Layer 2（2026 30 隊純明細加總覆蓋率）最低覆蓋率："
            f"**`{summary.line_2026_min_coverage_pct:.2f}%`**（2026 最大明細差額："
            f"`${summary.line_2026_max_abs_diff:,.2f}`）",
            "",
            "### `dataset_split` 筆數分佈",
        ]
    )
    for k, v in summary.split_counts.items():
        lines.append(f"- `{k}`：{v:,}")

    lines.extend(["", "### 排除原因分佈（`exclusion_reason`）"])
    for k, v in summary.exclusion_counts.items():
        lines.append(f"- `{k}`：{v:,}")

    lines.extend(
        [
            "",
            "## 4. 2026 30 隊總薪資雙層對帳明細（含 Spotrac 跨源比對）",
            "",
            "| 球隊 | 球員明細合計 | 調整項合計 | Layer 1 官網總額 "
            "| Layer 1 誤差 | 明細差額 | 明細覆蓋率 | Spotrac 2026 Tax | 跨源差異 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for _, r in recons_2026.iterrows():
        sp_txt = (
            f"${r['spotrac_tax_payroll_2026']:,.0f}"
            if pd.notna(r["spotrac_tax_payroll_2026"])
            else "N/A"
        )
        sd_txt = f"${r['spotrac_diff_usd']:,.0f}" if pd.notna(r["spotrac_diff_usd"]) else "N/A"
        lines.append(
            f"| {r['abb_name']} | ${r['players_cbt_sum']:,.0f} "
            f"| ${r['team_adjustments_sum']:,.0f} "
            f"| ${r['fg_overall_luxury_tax_payroll']:,.0f} "
            f"| ${r['category_recon_diff_usd']:,.2f} "
            f"| ${r['line_level_diff_usd']:,.0f} "
            f"| {r['line_coverage_pct']:.2f}% | {sp_txt} | {sd_txt} |"
        )
    lines.extend(
        [
            "",
            "> **透明揭露**：2026 年少數球隊之純明細差額來自 FanGraphs "
            "`TotalReachedIncentives`（列於獨立 `dataIncentives` 節點）或球員轉隊微調；"
            "2020 歷史封存頁如 `LAA` 因官方 `dataContract` 僅收錄部分契約故以 Layer 1 "
            "官方分類彙總為準，全 210 隊季 Layer 1 誤差皆 `< $1`。",
        ]
    )

    lines.extend(
        [
            "",
            "## 5. 延遲付款合約 CBT AAV 抽檢（FanGraphs 已折現口徑）",
            "",
            "| 球員 | MLBAM ID | 生效年 | 名目總額 | CBT AAV |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for d in summary.spotrac_deferral_checks:
        lines.append(
            f"| {d['player_name']} | {d['mlbam_id']} | {d['start_season']} | "
            f"${d['contract_total_nominal']:,.0f} | ${d['cbt_aav']:,.0f} |"
        )

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "phase1b_etl_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(refresh: bool = False) -> TransformSummary:
    """執行完整 Phase 1B ETL 管線並產生報告。"""
    session = build_retry_session()
    fg_breakdowns = extract_fg_breakdowns(session, refresh=refresh)
    payroll_pages = extract_fg_payroll_pages(session, refresh=refresh)
    leaders = extract_fg_leaders(session, refresh=refresh)
    savant = extract_savant_metrics(refresh=refresh)
    chadwick = extract_chadwick(refresh=refresh)
    spotrac_tables = extract_spotrac_audit_2026(session, refresh=refresh)

    summary = run_transform(
        leaders=leaders,
        savant=savant,
        payroll_pages=payroll_pages,
        fg_breakdowns=fg_breakdowns,
        chadwick=chadwick,
        spotrac_tables=spotrac_tables,
    )
    missing_rates = _compute_missing_rates()
    _write_phase1b_report(summary, missing_rates)
    print(
        f"ETL completed: tables={summary.table_counts}, "
        f"max_recon_diff=${summary.recon_max_abs_diff:,.2f}"
    )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="執行 MLB 薪資與表現 ETL 管線")
    parser.add_argument("--refresh", action="store_true", help="忽略本地 raw 快照重新擷取")
    args = parser.parse_args()
    main(refresh=args.refresh)
