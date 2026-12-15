# Phase 1A 規格書：ETL 管線、Parquet Schema DDL 與防資料洩漏契約

> **文件狀態**：Phase 1A 規格審查版（依據 [architecture.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/architecture.md) 與 [phase0_5_data_probe.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_5_data_probe.md) 實測結果制定，供 Phase 1B `src/etl/` 實作與測試）  
> **核心規範**：嚴禁偽造或使用模擬球員資料；所有訓練特徵嚴格來自簽約前賽季；分析底表採 DuckDB + Parquet（DuckDB 2.x 統一採 `.fetchall()` / `.df()`）。

---

## 1. 外部資料擷取與快取契約（`src/etl/extract.py`）

### 1.1 真實資料來源清單與擷取規則

| 序號 | 來源端點 / 函式 | 年份範圍 | 分頁與參數契約 | 原始快照路徑（`data/raw/`） |
| --- | --- | --- | --- | --- |
| **E1** | `https://www.fangraphs.com/roster-resource/payroll/{slug}?season={yr}` | `2020..2026`（30 隊 × 7 季 = 210 頁） | 解析 `<script id="__NEXT_DATA__">` 取得 `dehydratedState.queries[0].state.data`（含 `dataContract`、`dataOverall`、`dataOtherPayments`、`dataOtherPaymentsLuxuryTax`） | `raw/fg_payroll/{yr}/{slug}.json` |
| **E2** | `https://www.fangraphs.com/api/roster-resource/breakdowns/payroll/data?season={yr}` | `2020..2026`（7 頁） | 驗證回傳 JSON list 長度 `== 30` | `raw/fg_breakdowns/{yr}.json` |
| **E3** | `https://www.fangraphs.com/api/leaders/major-league/data?pos=all&stats={bat\|pit}&lg=all&qual=0&type=8&season={yr}&month=0&season1={yr}&ind=1&pageitems=200&pagenum={p}` | **`2017..2025`（嚴禁抓 `2026`）** | 因實測單頁上限硬鎖 `200` 筆，必須依 `totalCount` 計算 `ceil(totalCount / 200)` 逐頁拉取並斷言合併筆數 `== totalCount` | `raw/fg_leaders/{yr}_{bat\|pit}.parquet` |
| **E4** | `pybaseball` Statcast 聚合 API：`statcast_batter_expected_stats(minPA=1)`、`statcast_batter_exitvelo_barrels(minBBE=1)`、`statcast_pitcher_expected_stats(minPA=1)`、`statcast_outs_above_average(pos='all', min_att=1)`、`statcast_sprint_speed(min_opp=1)` | **`2017..2025`（嚴禁抓 `2026`）** | 實測 2017–2025 皆有回傳；啟用 `pybaseball.cache` 並額外保存 Parquet 快照 | `raw/savant/{yr}_{metric}.parquet` |
| **E5** | `pybaseball.chadwick_register()` | 全量靜態對照 | 僅供主鍵缺漏補全與歷史年份查核 | `raw/chadwick_register.parquet` |
| **E6** | Spotrac：`mlb/tax/_/year/2026`、`mlb/los-angeles-dodgers/tax/_/year/2026` 等延遲付款抽檢頁 | `2026` | 僅供 30 隊與延遲付款獨立稽核，**絕不入訓練集** | `raw/spotrac/tax_2026.html` 等 |

### 1.2 HTTP 穩定度、快取與防汙染保護
- **重試與節流**：複用既有 `requests` + `urllib3.util.retry.Retry`（`total=4`, `backoff_factor=1.5`, `status_forcelist=[429, 500, 502, 503, 504]`），不額外新增 `requirements-lock.txt` 以外第三方套件；RosterResource HTML 抓取採單線程＋隨機間隔 `0.4s..0.9s`。
- **快取防呆**：寫入 `data/raw/` 前必須先驗證 `status_code == 200` 且必要鍵值存在（例如 `__NEXT_DATA__` 含 `dataContract`、`dataOverall`），否則禁止寫入快取；支援 `--refresh` 旗標強制重抓，預設優先讀本地快照以利 CI／本機重現。
- **2026 表現資料硬封鎖**：`extract.py` 參數 `STATS_SEASONS = range(2017, 2026)` 硬性鎖定上限為 `2025`，拒絕任何 `season >= 2026` 表現統計寫入特徵路徑。

---

## 2. Parquet 分析底表 Schema DDL（`data/processed/`）

> 所有欄位採 PyArrow / DuckDB 相容標準型別；字串日期或 ISO 時間戳統一正規化為 `DATE` / `INT64` / `DOUBLE` / `BOOLEAN` / `VARCHAR`。

### 2.1 `dim_players.parquet`（球員維度表，PK: `mlbam_id`）
| 欄位名 | 型別 | Nullable | 說明 |
| --- | --- | --- | --- |
| `mlbam_id` | `INT64` | `NO` (PK) | MLBAM 全域主鍵（`MLBAMID` / `xMLBAMID` / `player_id`） |
| `fg_playerid` | `VARCHAR` | `YES` | FanGraphs `playerid` / `playerId`（保留字串以容納 `sa...` 新秀 ID） |
| `bbref_id` | `VARCHAR` | `YES` | Chadwick `key_bbref`（僅參考紀錄） |
| `player_name` | `VARCHAR` | `NO` | 顯示姓名（UTF-8） |
| `player_name_norm` | `VARCHAR` | `NO` | 去重音、去後綴 `Jr./Sr./II/III`、小寫正規化姓名（供 Spotrac 比對） |
| `birth_date` | `DATE` | `YES` | 來自 RosterResource `BirthDate` |
| `bats` / `throws` | `VARCHAR` | `YES` | 打／投慣用手（若來源缺漏容許 NULL） |
| `mlb_played_first` / `mlb_played_last` | `INT32` | `YES` | 來自 Chadwick Register |
| `id_mapping_method` | `VARCHAR` | `NO` | `direct_mlbam` / `chadwick_fg` / `chadwick_name_dob` / `manual_override` |

### 2.2 `dim_teams.parquet`（MLB 30 隊維度表，PK: `team_id`）
| 欄位名 | 型別 | Nullable | 說明 |
| --- | --- | --- | --- |
| `team_id` | `INT32` | `NO` (PK) | FanGraphs `TeamId`（共 30 隊，嚴格對應 `breakdowns`） |
| `abb_name` | `VARCHAR` | `NO` | 3 碼標準縮寫（如 `LAD`, `NYY`, `TBR`, `ATH`/`OAK` 對映） |
| `fg_slug` | `VARCHAR` | `NO` | RosterResource URL slug（如 `dodgers`, `athletics`, `guardians`） |
| `team_name_zh` | `VARCHAR` | `NO` | 繁體中文隊名（供 Streamlit UI 顯示） |
| `league` / `division` | `VARCHAR` | `NO` | `AL` / `NL` 與分區（East / Central / West） |

### 2.3 `fact_player_stats_bat.parquet`（野手單季表現底表，PK: `(season, mlbam_id)`）
> `season` 嚴格限定 `2017..2025`（單一球員同季若轉隊，在 FanGraphs Leaders `ind=1` / `team=0`? **注意**：實測檢查 `ind=1` 可能拆分轉隊紀錄或匯總紀錄，Phase 1B 須以 `lg=all` 彙總單季總和 `team='0'` 或於 ETL 依 `(season, xMLBAMID)` 彙總為全季單筆後再寫入；`PK` 嚴格保證 `(season, mlbam_id)` 唯一）。

| 欄位名 | 型別 | Nullable | 來源與說明 |
| --- | --- | --- | --- |
| `season` | `INT32` | `NO` (PK) | 賽季年份（`2017 <= season <= 2025`） |
| `mlbam_id` | `INT64` | `NO` (PK) | 球員主鍵 |
| `primary_pos` | `VARCHAR` | `YES` | FanGraphs `Pos` / `position` |
| `age_season` | `DOUBLE` | `YES` | FanGraphs `Age` |
| `g` / `pa` / `ab` | `INT32` | `NO` | 原始出賽場數、打席、打數 |
| `pa_norm162` / `g_norm162` | `DOUBLE` | `NO` | 2020 縮水賽季正規化後出賽負荷（詳見 §4） |
| `war_bat` / `war_bat_norm162` | `DOUBLE` | `YES` | FanGraphs `WAR`（原始與 2020 正規化） |
| `offense_runs` / `offense_runs_norm162` | `DOUBLE` | `YES` | FanGraphs **`Offense`**（實測鍵名，非 `Off`） |
| `defense_runs` / `defense_runs_norm162` | `DOUBLE` | `YES` | FanGraphs **`Defense`**（實測鍵名，非 `Def`） |
| `bsr_runs` / `bsr_runs_norm162` | `DOUBLE` | `YES` | FanGraphs **`BaseRunning`**（實測鍵名，非 `BsR`） |
| `obp` / `slg` / `iso` / `woba` / `wrc_plus` | `DOUBLE` | `YES` | 率值與進攻效率（**2020 不縮放**） |
| `bb_pct` / `k_pct` | `DOUBLE` | `YES` | `BB%`、`K%`（**2020 不縮放**） |
| `sc_xwoba` / `sc_xba` / `sc_xslg` | `DOUBLE` | `YES` | Savant `woba` / `est_ba` / `est_slg`（LEFT JOIN） |
| `sc_avg_ev` / `sc_max_ev` / `sc_barrel_pct` | `DOUBLE` | `YES` | Savant `exitvelo_barrels`（LEFT JOIN） |
| `sc_oaa` / `sc_sprint_speed` | `DOUBLE` | `YES` | Savant OAA（2017–2019 僅含外野）與 Sprint Speed（LEFT JOIN） |
| `has_savant_ev` / `has_savant_oaa` / `has_savant_sprint` | `BOOLEAN` | `NO` | 顯式缺失旗標（防止樹模型混淆缺值與 0） |
| `is_covid_2020_season` | `BOOLEAN` | `NO` | `season == 2020` 標記 |

### 2.4 `fact_player_stats_pit.parquet`（投手單季表現底表，PK: `(season, mlbam_id)`）
| 欄位名 | 型別 | Nullable | 來源與說明 |
| --- | --- | --- | --- |
| `season` | `INT32` | `NO` (PK) | 賽季年份（`2017 <= season <= 2025`） |
| `mlbam_id` | `INT64` | `NO` (PK) | 球員主鍵 |
| `age_season` | `DOUBLE` | `YES` | FanGraphs `Age` |
| `g` / `gs` / `ip` | `DOUBLE` | `NO` | 原始登板數、先發場數、投球局數（MLB 局數 `.1`/`.2` 須轉真十進位 `.333`/`.667`！） |
| `gs_ratio` | `DOUBLE` | `NO` | `gs / NULLIF(g, 0)`（區分先發與後援角色） |
| `ip_norm162` / `gs_norm162` / `war_pit_norm162` | `DOUBLE` | `YES` | 2020 縮水賽季依 `2.7` 倍縮放後數值 |
| `war_pit` | `DOUBLE` | `YES` | 原始 FanGraphs 投手 `WAR` |
| `era` / `fip` / `xfip` / `siera` / `whip` / `hr_per_9` | `DOUBLE` | `YES` | 率值指標（**2020 不縮放**） |
| `k_pct` / `bb_pct` / `k_minus_bb_pct` | `DOUBLE` | `YES` | `K%`、`BB%`、`K-BB%`（**2020 不縮放**） |
| `fg_fbv` / `fg_sp_stuff` / `fg_pb_stuff` | `DOUBLE` | `YES` | FanGraphs `FBv`、`sp_stuff`、`pb_stuff`（若早期年份缺失採 `NULL` + 旗標） |
| `sc_xwoba_allowed` / `sc_xera` / `sc_xba_allowed` | `DOUBLE` | `YES` | Savant `statcast_pitcher_expected_stats`（LEFT JOIN） |
| `has_savant_pit_xstats` / `has_stuff_plus` | `BOOLEAN` | `NO` | 缺失旗標 |
| `is_covid_2020_season` | `BOOLEAN` | `NO` | `season == 2020` 標記 |

### 2.5 `fact_contracts_market.parquet`（合約訓練與 OOT 驗證事實表，PK: `contract_id`）
| 欄位名 | 型別 | Nullable | 計算／規則說明 |
| --- | --- | --- | --- |
| `contract_id` | `INT64` | `NO` (PK) | FanGraphs `ContractId`（跨 2020–2026 快照去重，取滿足 `S_page >= signing_year` 之**最早快照**） |
| `mlbam_id` | `INT64` | `NO` | 經 §3 映射之球員主鍵 |
| `player_name` | `VARCHAR` | `NO` | 球員姓名 |
| `signing_team_id` | `INT32` | `YES` | `SigningTeamID` |
| `contract_type` | `VARCHAR` | `NO` | `Free Agent` / `Extension` / `Arbitration` / `Pre-Arbitration` / `Free Agent/Arb` |
| `contract_date` | `DATE` | `YES` | `ContractDate`（空值保留供追溯，但不得進入訓練／OOT） |
| `start_season` / `end_season` / `years_total` | `INT32` | `NO` | 合約起訖與總年限 |
| `contract_total_nominal` / `total_cbt_hit` / `cbt_aav` | `DOUBLE` | `NO` | 名目總額、CBT 總折現額、`contractSummary.AAV`（延遲付款已折現） |
| `has_deferrals` | `BOOLEAN` | `NO` | `ContractSummaryPayrollNote` 含 `Deferral` 或 `total_cbt_hit < contract_total_nominal * 0.98` |
| `signing_year` | `INT32` | `YES` | `ContractDate` 月份 `11..12 -> Y+1`；`1..10 -> Y`；`NULL` 時為 `NULL` |
| `last_completed_season` | `INT32` | `YES` | `11..12 -> Y`；`1..10 -> Y-1` |
| `feature_cutoff_season` | `INT32` | `YES` | `min(last_completed_season, start_season - 1)` |
| `is_midseason_signing` | `BOOLEAN` | `NO` | `ContractDate` 月份落於 `4..10` |
| `est_service_at_signing` | `DOUBLE` | `YES` | 依最早快照 `S_page` 之 `servicetime` 回推（詳見 §2.5.1） |
| `age_at_signing` | `DOUBLE` | `YES` | `(ContractDate - BirthDate) / 365.25`（無精確日則以 `signing_year-07-01` 計） |
| `cbt_threshold_signing_yr` / `cbt_inflation_factor` | `DOUBLE` | `YES` | 官方 CBA 門檻及 `244.0 / CBT_Threshold[signing_year]` |
| `aav_2026_usd` | `DOUBLE` | `YES` | `cbt_aav * cbt_inflation_factor`（訓練／驗證標籤） |
| `is_two_way_contract` | `BOOLEAN` | `NO` | 簽約前窗口內**任一單一賽季** `PA >= 100 AND IP >= 20` 或 `mlbam_id == 660271` / `Pos` 含 `SP/DH` |
| `is_market_priced` | `BOOLEAN` | `NO` | `(contract_type == 'Free Agent') OR (contract_type == 'Extension' AND est_service_at_signing >= 5.0)` 且 `contract_date IS NOT NULL` |
| `dataset_split` | `VARCHAR` | `NO` | `train_2020_2025` / `oot_2026` / `excluded` |
| `exclusion_reason` | `VARCHAR` | `YES` | `non_market_type` / `early_extension_lt5yr` / `missing_contract_date` / `pre_2020_signing` / `two_way_contract` / `presigned_2026_old_ext` / `unmapped_mlbam` |

#### §2.5.1 `est_service_at_signing` 確定性反推公式（已以 Braves 2020–2026 實測驗證）
- FanGraphs RosterResource 每個年度快照 `S_page` 的 `contractSummary.servicetime` 為該球員**進入 `S_page` 賽季前**的累計大聯盟年資（採 MLB 標準 `172` 天 = `1.000` 年，格式 `Y.DDD`，小數三位代表天數 `000..171`）。
- 換算函式：
  `days_total = int_part * 172 + int(round((val - int_part) * 1000))`
  `est_service_days_at_signing = max(0, days_total_at_S_page - 172 * (S_page - signing_year))`
  `est_service_at_signing = est_service_days_at_signing / 172.0`
- 取該合約所有可用快照中滿足 `S_page >= signing_year` 的**最小 `S_page`** 計算；若該快照 `servicetime` 為空，改以 `servicetimeFallback`（對應 `S_page - 1` 進入年資，故扣除 `172 * (S_page - 1 - signing_year)`）計算；兩者皆空則標記 `NULL` 並於訓練母體排除（防止不精確年資混入）。

### 2.6 `fact_team_payroll_lines.parquet` 與 `fact_team_payroll_reconciliation.parquet`
- **`fact_team_payroll_lines.parquet`（明細表）**：
  - 球員年度薪資列：來自 `contractYears`（`Season == Y`），**嚴格過濾僅保留 `Type IN ('GUARANTEED', 'ARBITRATION', 'PRE-ARB', 'NOT 40 MAN')`**，明確排除未執行選擇權列（如實測 Guardians 2020 `CLUB OPTION`）；欄位含 `season, team_id, contract_id, mlbam_id, line_category, payroll_type, base_salary, aav, total_cbt_hit`。
  - 球隊調整／估算列（`line_category = 'team_adjustment'`）：
    - `est40ManMinor`、`estPlayerBenefits`、`estPreArbBonusPool`
    - `est_other_pre_arb_uncontracted`：**取 `max(0, dataOverall.estOtherPreArb)` 但僅在 `TotalPreArb` 與合約 `PRE-ARB` 明細加總之間補差**，實測證明 `sum(contractYears[PRE-ARB].TotalCBTHit) + estOtherPreArb == TotalPreArb`（見 Braves 2022 實測：`1,430,000 + 1,400,000 = 2,830,000`），**嚴禁重複計入 `TotalPreArb` 與 `estOtherPreArb`**！
    - `TotalOtherPayments`（保留薪資／現金讓渡淨調整）與 `TotalOtherPaymentsLuxuryTax`（買斷未付 CBT 折抵）。
- **`fact_team_payroll_reconciliation.parquet`（對帳彙總表，PK: `(season, team_id)`，共 `210` 列）**：
  - 欄位：`season, team_id, abb_name, players_cbt_sum, team_adjustments_sum, computed_luxury_tax_payroll, fg_overall_luxury_tax_payroll, fg_breakdowns_luxury_tax_payroll, recon_diff_usd, recon_passed_lt_1000, spotrac_tax_payroll_2026, spotrac_diff_usd, spotrac_diff_note`。

### 2.7 `mart_2026_player_roster_roi_input.parquet`（2026 全聯盟球員推論與 ROI 底表，PK: `mlbam_id`）
- **粒徑與不重複計薪保證**：全聯盟每位球員於 2026 年**僅存在 1 筆紀錄**。
- **`actual_2026_cbt_usd` 定義**：彙總該球員 2026 年在現役名單類型 `Type IN ('GUARANTEED', 'ARBITRATION', 'PRE-ARB')` 之 `contractYears.TotalCBTHit`（含多隊分攤加總；`NOT 40 MAN` 死錢／前隊保留薪資與選項買斷不作為「現役球員 ROI 分母」，但完整保留在 `fact_team_payroll_reconciliation` 中）。
- **關鍵欄位**：`mlbam_id, primary_team_id, player_name, roster_track ('batter'|'pitcher'|'two_way'), contract_tier ('FA'|'Extension'|'Arbitration'|'Pre-Arbitration'|'FA_Arb'), actual_2026_cbt_usd, cbt_source_type, feature_window ('2023-2025'), has_mlb_history_3yr, seasons_played_3yr, total_pa_or_ip_3yr, roi_eligible`（`actual_2026_cbt_usd > 0 AND has_mlb_history_3yr`）。

---

## 3. 跨來源球員 ID 映射與例外處理規則

1. **四層確定性映射鏈（禁止模糊機率自動合併）**：
   - **Tier 1（直連）**：FanGraphs `MLBAMID` / `xMLBAMID` 與 Savant `player_id` 皆為正整數 `mlbam_id`（實測 2025 Leaders `null_xMLBAMID = 0`、6 隊季 RosterResource `null_mlbam = 0`）。
   - **Tier 2（Chadwick `key_fangraphs`）**：當 `MLBAMID` 缺失且 `fg_playerid` 為純數字時，查詢 `chadwick_register.key_fangraphs`（僅限一對一唯一匹配）。
   - **Tier 3（正規化姓名＋出生年／活躍年份）**：針對小聯盟 `sa...` ID 或缺乏 `key_fangraphs` 者，以 `player_name_norm` 搭配 `year(BirthDate)` 或 `mlb_played_last >= season - 1` 查 Chadwick 唯一匹配。
   - **Tier 4（人工覆寫表與隔離區）**：仍無法唯一匹配者，寫入版本控制檔 `src/etl/id_overrides.csv`（手動查證真實 `mlbam_id`）或輸出至 `data/processed/qa_orphan_ids.parquet` 隔離追蹤。
2. **驗收品質門檻**：
   - 市場合約主表 `fact_contracts_market` 之未映射率須 **`< 1.0%`**，且 `cbt_aav >= $5,000,000` 之合約未映射筆數必須 **`== 0`**。
   - Spotrac 跨源稽核比對（如同名同姓 `Will Smith` 捕手 vs 後援投手）須以 `player_name_norm + team_abb + Pos` 三鍵比對，嚴禁僅用姓名 join。

---

## 4. 2020 縮水賽季正規化與 3 年窗口特徵聚合規格

### 4.1 2020 賽季正規化（`season == 2020`）
- **縮放目標**：僅對「累積產出／出賽負荷」指標乘以賽程比例因子 **`162.0 / 60.0 = 2.7`**：
  - 野手：`pa`, `g`, `war_bat`, `offense_runs`, `defense_runs`, `bsr_runs`
  - 投手：`ip`, `g`, `gs`, `war_pit`
- **嚴禁縮放**：所有率值、品質與速率指標（`wRC+`, `OBP`, `SLG`, `ISO`, `wOBA`, `BB%`, `K%`, `ERA`, `FIP`, `xFIP`, `SIERA`, `WHIP`, `HR/9`, `K-BB%`, `xwOBA`, `xBA`, `xSLG`, `EV`, `Barrel%`, `Sprint Speed`, `FBv`, `sp_stuff`）保持原值。
- 同時保留原始數值欄與 `*_norm162` 欄及 `is_covid_2020_season` 旗標。

### 4.2 簽約前 3 年窗口特徵聚合（`feature_season ∈ [cutoff - 2, cutoff]`）
- **時間權重**：對實際有出賽（野手 `PA > 0`／投手 `IP > 0`）的年份依近遠加權 `[cutoff: 0.50, cutoff-1: 0.30, cutoff-2: 0.20]`（對缺失年份重正規化使權重和為 `1.0`）。
- **同步計算輔助特徵**：`*_last1`（最近一季）、`*_best3`（三年最佳）、`seasons_played_3yr`（`0..3`）、`has_covid_2020_in_window`，以及 `has_savant_*` / `has_oaa_full`（2020 起含內野 OAA）缺失旗標。
- **2026 全聯盟推論低樣本標記**：若現役新秀在 `2023–2025` 累計 `PA == 0`（野手）且 `IP == 0`（投手），標記 `has_mlb_history_3yr = False` 並設定 `roi_eligible = False`（不強制輸出偽估值或極端 ROI，於 UI 顯示「無近三年 MLB 實績」）。

---

## 5. 30 隊總薪資對帳與延遲付款稽核規格

1. **210 隊季全量對帳（2020–2026 × 30 隊）**：
   - `fact_team_payroll_reconciliation` 必須逐隊逐季驗證：
     `|computed_luxury_tax_payroll - fg_overall_luxury_tax_payroll| < $1,000`
     `|fg_overall_luxury_tax_payroll - fg_breakdowns_luxury_tax_payroll| < $1,000`
   - 嚴格過濾 `* OPTION`（未執行選擇權）且不得重複計入 `estOtherPreArb`。
2. **2026 Spotrac 跨源稽核**：
   - 全聯盟 30 隊與代表性延遲付款合約（大谷翔平、Juan Soto、Mookie Betts、Rafael Devers、Blake Snell 等）須同時比對 FanGraphs CBT 與 Spotrac Tax 2026 數值，輸出差異金額與成因摘要（如受傷名單調整／Pre-Arb 估算口徑差異）。

---

## 6. 自動化防資料洩漏與資料品質測試契約（Phase 1B `tests/test_etl_contract.py` 必過清單）

Phase 1B 實作完成後，`pytest -v` 必須全部通過以下自動化契約測試：
1. **`test_no_2026_stats_in_feature_tables`**：斷言 `fact_player_stats_bat` 與 `fact_player_stats_pit` 之 `MAX(season) <= 2025`。
2. **`test_strict_pre_signing_cutoff`**：對 `fact_contracts_market` 中所有 `dataset_split IN ('train_2020_2025', 'oot_2026')`，斷言 `feature_cutoff_season <= last_completed_season`、`feature_cutoff_season < start_season`、`feature_cutoff_season < signing_year`，且 `ContractDate` 永不為空。
3. **`test_oot_2026_holdout_purity`**：斷言所有 `dataset_split == 'oot_2026'` 合約必滿足 `signing_year == 2026 AND start_season == 2026 AND contract_date >= '2025-11-01'`（零往年預簽舊約洩漏）。
4. **`test_two_way_no_nl_pitcher_false_positive`**：確認 2017–2021 年單季高局數純國聯先發投手不會因三年累計達 `100 PA` 而被誤標為 `is_two_way_contract == True`（同時確認大谷翔平被正確標記）。
5. **`test_30_team_payroll_reconciliation_2020_2026`**：斷言全部 `210` 隊季之 `ABS(recon_diff_usd) < 1000.0`，且 2026 年恰有 30 支球隊、每位球員在 `mart_2026_player_roster_roi_input` 僅出現 1 次（無二刀流重複計薪）。
6. **`test_covid_2020_proration_invariants`**：驗證 `season == 2020` 之 `pa_norm162 / pa == 2.7`、`ip_norm162 / ip == 2.7`，而 `wrc_plus`、`fip`、`xwoba` 等率值未受縮放。
7. **`test_duckdb_parquet_views_and_real_ids`**：使用 DuckDB 2.x（`.fetchall()` / `.df()`）查詢全部 8 張 Parquet 檔，驗證主鍵無重複、無模擬 ID（`mlbam_id > 0`），且 `fact_contracts_market` 之 `cbt_aav >= 5_000_000` 合約零未對映。

---

## 7. Phase 1B 實作細則備忘（承接 Phase 1A 三方審查非阻塞建議）

為確保 Phase 1B 實作一次到位，以下實作細節須直接納入 `src/etl/` 與 `tests/`：
1. **主鍵與孤兒表邊界**：`fact_team_payroll_lines` 新增決定性主鍵 `line_id`（`mlbam_id` 於 `team_adjustment` 列容許 `NULL`）；未映射 `mlbam_id` 寫入 `qa_orphan_ids.parquet` 而 `fact_contracts_market` 維持 `mlbam_id NOT NULL`；`fact_contracts_market` 去重採 `(S_page, team_id == SigningTeamID 優先, contract_id)` 決定性順序（`contract_date IS NULL` 回退取最早 `S_page`）；`CBT_Threshold` 查表須防 `future_start_season` / `post_2026_signing`（如 `signing_year >= 2027` 或 `start_season >= 2027`）發生 `KeyError`，並入 `exclusion_reason`。
2. **Leaders 轉隊去重與 Savant 保護**：Phase 1B 須先實測確認 FanGraphs Leaders `ind=1` 對季中轉隊球員是否同時存在分隊列與總計列（`- - -`）避免重複累加；`fact_player_stats_bat` 補齊 `has_savant_bat_xstats` 旗標；`E1` `__NEXT_DATA__` 依含 `dataContract` & `dataOverall` 鍵搜尋 `queries` 節點；`E4` `pybaseball` 外層加試錯重試與逐年驗證寫入。
3. **CI 測試分層**：`.github/workflows/ci.yml` 無 `data/processed/`，故須將「不依賴本機底表的純轉換／防洩漏單元測試（`tests/test_etl_unit.py`）」與「驗證本機 `data/processed/*.parquet` 之實表契約測試（標記 `@pytest.mark.processed_data`，本機全量跑過、CI 無底表時僅跑離線單元測試或明確區隔）」分開，並補齊 `train_2020_2025` 對稱斷言、`pa > 0 / ip > 0` 防除以零及 `servicetimeFallback` 觸發稽核報表。
4. **`mart_2026_player_roster_roi_input` 邊界**：純 `NOT 40 MAN` 死錢球員若無現役列，不納入現役 ROI 分母（或 `actual_2026_cbt_usd = 0, roi_eligible = False`）；跨隊分攤球員依最高 2026 `TotalCBTHit` 球隊決定 `primary_team_id`；非二刀流依 2023–2025 `PA` 與 `IP * 3` 比例決定 `roster_track`；`dim_players` 合併多季優先保留純數字正式 `fg_playerid`。
