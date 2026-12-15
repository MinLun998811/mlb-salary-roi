# Phase 0.5 真實資料來源實測盤點報告（Data Source Probe）

**實測日期**：2026-12-15  
**執行環境**：專案 `.venv`（Python 3.12.10、`pybaseball==2.2.7`、`pandas==3.1.2`）

---

## 1. 實測來源總表（皆為本機實際連線取得）

| 類別 | 來源端點 / 函式 | 實測結果 | 涵蓋年份 / 筆數 | 主鍵與關鍵欄位 | 角色定位 |
| --- | --- | --- | --- | --- | --- |
| **合約與薪資（主）** | `https://www.fangraphs.com/roster-resource/payroll/{slug}?season={yr}`（`__NEXT_DATA__`） | **OK**（30 隊全數 HTTP 200） | 2020–2026 完整覆蓋（2026 實測 30 隊 `ok=30, err=0`；2019 僅 8 筆跨季故排除） | `MLBAMID`、`playerId`、`ContractId`、`ContractDate`、`ContractType`、`startSeason`、`endSeason`、`YearsTotal`、`ContractTotal`、`TotalCBTHit`、`AAV`、`contractYears`、`dataOverall`、`dataOtherPayments`、`dataOtherPaymentsLuxuryTax` | **唯一主合約與薪資來源** |
| **30 隊彙總基準（主）** | `https://www.fangraphs.com/api/roster-resource/breakdowns/payroll/data?season={yr}` | **OK**（HTTP 200） | 2019–2026 每年皆回傳 `30` 隊 | `AbbName`、`TeamId`、`EstPayrollCurrent`、`EstLuxuryTaxPayroll` | **30 隊總薪資對帳基準** |
| **球員表現（主）** | `https://www.fangraphs.com/api/leaders/major-league/data?pos=all&stats={bat\|pit}&qual=0&season={yr}...` | **OK**（HTTP 200） | 2017 / 2020 / 2025 實測皆成功：`bat` 1,358 / 1,289 / 1,470 筆（475 欄）；`pit` 755 / 735 / 873 筆（544 欄）；`qual=50` 2026 亦有 534 / 327 筆 | `xMLBAMID`、`playerid`、`PlayerName`、`TeamName`、`Age`、`PA`/`IP`、`WAR`、`wRC+`、`FIP` | **主表現特徵來源**（含 `qual=0` 低打席與傷兵） |
| **擊球／投球品質（主）** | `pybaseball` Statcast 聚合函式（`statcast_batter_expected_stats`、`statcast_batter_exitvelo_barrels`、`statcast_pitcher_expected_stats`、`statcast_outs_above_average`、`statcast_sprint_speed`） | **OK** | 2025 實測：673 / 486 / 873 / 256 / 617 筆 | `player_id`（即 `MLBAMID`）、`est_ba`、`est_slg`、`woba`、`avg_hit_speed`、`outs_above_average`、`sprint_speed` | **Statcast 進階進攻與守備跑壘特徵** |
| **跨系統 ID 對照（輔）** | `pybaseball.chadwick_register()` | **OK** | 實測 `26,185` 筆、8 欄 | `key_mlbam`、`key_fangraphs`、`key_bbref`、`mlb_played_first`、`mlb_played_last` | **ID 缺失補全與稽核用對照表** |
| **薪資與合約稽核（輔）** | Spotrac：`mlb/tax/_/year/2026`、`mlb/payroll/_/year/2026`、`mlb/free-agents/_/year/{yr}` | **OK**（HTTP 200） | 2026 Tax 30 隊；FA 2016（173 筆）～2026（180 筆） | `Team`、`Tax Payroll`、`Luxury Tax`、`Contract`、`AAV` | **獨立跨源對帳與檢核（非主訓練源）** |

---

## 2. 已實測排除之來源（避免後續重踩雷）

| 排除來源 | 實測現象 | 決策 |
| --- | --- | --- |
| Baseball-Reference (`baseball-reference.com`) | HTTP `403`（Cloudflare / 爬蟲擋截） | **不採用** |
| `pybaseball.batting_stats` / `pitching_stats` | 在 `pybaseball==2.2.7` 回傳空表 `shape=(0, 1)`（僅含 `IDfg`） | **改以 FanGraphs Leaders JSON API 直接取代** |
| MLB Stats API (`statsapi.mlb.com`) | 本機實測 `15s` 連線／讀取逾時（`ReadTimeout` / `ConnectTimeout`），且官方 API 不公開合約財務金額 | **不列為主來源** |

---

## 3. 關鍵口徑實證對照

### 3.1 延遲付款 CBT AAV（以大谷翔平 `MLBAMID=660271` 實測）
- **Spotrac Free Agents 2024 頁面**：顯示名目合約 `$700,000,000` / 名目 `AAV = $70,000,000`（未折現延遲付款，若直接當訓練標籤會嚴重失真）。
- **FanGraphs RosterResource 2026（Dodgers）**：
  - `ContractTotal = $700,000,000`、`YearsTotal = 10`
  - `ContractSummaryPayrollNote = "Deferrals lower AAV"`
  - `TotalCBTHit = $460,787,690`、`AAV = $46,078,769`
- **Spotrac Dodgers Tax 2026 頁面**：`Luxury Tax = $46,081,476`（與 FanGraphs 僅差 `$2,707` / `0.006%`）。
- **結論**：統一採 **FanGraphs RosterResource `AAV` / `TotalCBTHit`** 作為延遲付款之 CBT AAV 主口徑，並以 Spotrac 2026 Tax 作外部交叉稽核。

### 3.2 FanGraphs 30 隊 2026 總薪資精確對帳公式（實測 `$0` 誤差）
以 Dodgers、Rays、Yankees 三隊 2026 資料逐一驗證 `contractYears` 明細與 `dataOverall` / `breakdowns/payroll`：
```text
estLuxuryTaxPayroll
  = sum(contractYears.TotalCBTHit where Season == Y)
  + coalesce(estOtherPreArb, 0)
  + coalesce(est40ManMinor, 0)
  + coalesce(estPlayerBenefits, 0)
  + coalesce(estPreArbBonusPool, 0)
  + coalesce(TotalOtherPayments, 0)
  + coalesce(TotalOtherPaymentsLuxuryTax, 0)
```
- **Dodgers (LAD)**：`430,592,310 + 0 + 2,500,000 + 18,000,000 + 1,666,667 - 30,871,991 + 0 = 421,886,986`（與 `dataOverall.estLuxuryTaxPayroll` 與 `breakdowns.EstLuxuryTaxPayroll` **完全吻合，誤差 `$0`**）。
- **Rays (TBR)**：`96,285,680 + 780,000 + 2,500,000 + 18,000,000 + 1,666,667 - 8,212,513 - 550,000 = 110,469,834`（**完全吻合，誤差 `$0`**）。
- **Yankees (NYY)**：`318,414,029 + 1,560,000 + 2,500,000 + 18,000,000 + 1,666,667 - 6,319,519 + 0 = 335,821,177`（**完全吻合，誤差 `$0`**）。

### 3.3 `ContractType`、`ContractDate` 與市場議價延長約實測抽樣
以 2026 賽季 Dodgers、Braves、Yankees 三隊 `dataContract` 實測：
- **`ContractType` 實測分類**：`'Free Agent'`、`'Extension'`、`'Arbitration'`、`'Pre-Arbitration'`、`'Free Agent/Arb'`（如 Braves 的 `Joel Payamps`、`Michael Grove`、`Ian Hamilton`、`James Karinchak`，為非續約後簽下之小聯盟／仲裁資格一年約）。
- **`ContractDate` 缺漏狀況**：極少數早期延長約 `ContractDate` 為 `None`（Dodgers 1 筆：`Alex Vesia` 2025 Extension；Yankees 2 筆：`Giancarlo Stanton` 2015 Extension、`Ryan McMahon` 2022 Extension；Braves 0 筆）。
- **`Extension` 提前簽約與買斷年資現象（Braves 樣本實測）**：
  - 季中提前簽約隔年生效：`Austin Riley`（`ContractDate=2022-08-01`, `startSeason=2023`）、`Michael Harris II`（`ContractDate=2022-08-16`, `startSeason=2023`）。
  - 開季後或休賽季預簽未來年：`Chris Sale`（`ContractDate=2026-02-24`, `startSeason=2027`）、`Spencer Strider`（`ContractDate=2022-10-10`, `startSeason=2023`）。
  - 早期買斷 Pre-Arb/Arb 控制年資：`Ronald Acuña Jr.`（`ContractDate=2019-04-02`, 2026 年資 `7.159`，簽約時年資 `< 1` 年）、`Michael Harris II`（簽約時年資 `< 1` 年），價格遠低於自由市場水準，故須以簽約時年資門檻區隔於市場訓練集之外。
