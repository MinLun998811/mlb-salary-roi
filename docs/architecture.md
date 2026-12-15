# 系統架構文件（Architecture Specification）

> **文件狀態**：Phase 0.5 架構定案版（已於本機實測外部資料源並依獨立審查意見修訂口徑，詳見 [phase0_5_data_probe.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_5_data_probe.md)；欄位級 Parquet DDL 與例外映射細則待 Phase 1A 規格審查定案）  
> **適用專案**：MLB 球員薪資估值與投資報酬率（ROI）分析系統

---

## 1. 專案目標與系統邊界

- **核心目標**：以真實 MLB 球員場上表現與合約薪資資料為基礎，建立野手／投手雙軌機器學習薪資估值模型，量化公平市場年均價值（Fair Market Value）、超額價值（Surplus Value）與投資報酬率倍數（ROI），並透過互動式儀表板呈現全聯盟 30 隊與球員估值分析。
- **資料真實性紅線**：嚴禁使用偽造、隨機生成或模擬球員資料；所有訓練、驗證與展示數據必須來自可重現、可稽核之真實 MLB 公開來源。
- **語言與介面規範**：所有 UI 介面、圖表標籤、解釋文字與階段報告皆採**繁體中文**。

---

## 2. 專案目錄與模組分層

| 路徑 | 職責說明 |
| --- | --- |
| `src/etl/` | 外部資料擷取、HTTP 重試與快取、ID 對映、2026 通膨／CBT 校正、30 隊對帳與 Parquet 產出 |
| `src/modeling/` | 野手／投手雙軌訓練管線、時間外推驗證、SHAP 計算與加總精度驗證 |
| `src/analytics/` | 30 隊總薪資對帳、球員與團隊 ROI／Surplus Value 彙總、DuckDB 查詢封裝 |
| `app/`、`app/pages/` | Streamlit 繁體中文互動式儀表板主入口與各分析分頁 |
| `data/raw/` | 原始擷取快照（JSON/CSV/Parquet）與本機快取（不入 Git） |
| `data/processed/` | 清洗後 Parquet 分析底表與 DuckDB 唯讀查詢層（不入 Git） |
| `data/artifacts/` | 模型權重、SHAP 明細、時間外推評估指標與對帳報表（不入 Git） |
| `tests/` | 單元測試、防資料洩漏測試、30 隊對帳測試、SHAP `< $1,000` 測試與 Smoke Tests |
| `docs/` | 架構規格（`architecture.md`）、路線圖（`roadmap.md`）、探測與階段驗收報告 |

---

## 3. 經實測驗證之資料來源與實體主鍵

### 3.1 資料來源矩陣

| 角色 | 資料來源 | 擷取方式 | 用途說明 |
| --- | --- | --- | --- |
| **合約與薪資（主）** | FanGraphs RosterResource（30 隊 `payroll/{slug}?season={yr}` 與 `breakdowns/payroll/data`） | 解析頁面 `__NEXT_DATA__` 與 JSON API | 涵蓋 **2020–2026** 全 30 隊合約主檔（`contractSummary`）、年度明細（`contractYears`）、`AAV`（含延遲付款折現）與球隊彙總（`dataOverall`） |
| **表現統計（主）** | FanGraphs Leaders JSON API（`qual=0`） | HTTP JSON API（`stats=bat\|pit`） | 涵蓋 **2017–2025**（供嚴格簽約前 `S-3..S-1` 回溯），`qual=0` 確保納入低出賽與傷癒復出樣本；**嚴禁將 2026 表現資料載入任何特徵表** |
| **擊球／投球品質（主）** | Baseball Savant（經 `pybaseball` 聚合 API） | `pybaseball` + 本機快取 | `xBA` / `xSLG` / `xwOBA`、擊球初速與 Barrel%、OAA 守備、Sprint Speed 跑壘（採 LEFT JOIN 與缺失旗標，不因門檻誤刪樣本） |
| **ID 對照（輔）** | Chadwick Register（`pybaseball.chadwick_register()`） | `pybaseball` + 快取 | 補齊少數跨系統缺漏之 `key_mlbam` / `key_fangraphs` |
| **外部稽核（輔）** | Spotrac（`tax/_/year/2026`、`payroll/_/year/2026`、`free-agents`） | HTML Table 擷取 | 僅用於 2026 團隊 CBT 薪資與大額延遲付款合約之獨立交叉稽核 |

> **明確排除來源**：Baseball-Reference（實測 HTTP 403）、`pybaseball.batting_stats`/`pitching_stats`（在 `pybaseball 2.2.7` 回傳空表）、MLB Stats API（本機實測逾時且無合約財務欄位）。

### 3.2 跨來源主鍵與實體粒徑
- **球員全域主鍵**：一律採 **`mlbam_id`（64-bit 整數）**，對應 FanGraphs `MLBAMID` / `xMLBAMID` 及 Savant `player_id`；少數缺漏者由 `fg_playerid` 透過 Chadwick Register 補齊，未覆蓋之例外映射規則於 Phase 1A 定案。
- **合約訓練事實表粒徑**：`contract_id`（對應 `(contract_id, mlbam_id)` 唯一，供市場定價訓練與 2026 OOT 驗證）。
- **球隊年度薪資對帳明細表粒徑**：拆分為「球員年度明細 `(season, team_id, contract_id, mlbam_id)`」與「非球員／現金調整項 `(season, team_id, payment_id)`」，以精確對帳球隊年度總額；在球員級 **ROI 評估表** 中依 `(season, mlbam_id)` 彙總（僅保留單一實際薪資總額，防止季中異動或二刀流重複計薪）。

---

## 4. 薪資口徑、2026 通膨校正與 30 隊對帳設計

### 4.1 延遲付款與 CBT AAV 口徑
- 所有合約一律採用 **CBT AAV（Competitive Balance Tax Average Annual Value）**，即 FanGraphs RosterResource 合約層 `contractSummary.AAV`（等於 `contractSummary.TotalCBTHit / contractSummary.YearsTotal`），已依 MLB CBA 規範折現計算延遲付款現值，避免如大谷翔平 `$700M / 10 年` 名目 `$70M` 失真（實測 CBT AAV 為 `$46,078,769`，與 Spotrac Tax 頁面 `$46,081,476` 誤差僅 `0.006%`）。

### 4.2 簽約基準年定義與歷史 AAV 校正（2026 等值美元）
- 由於延續合約（`Extension`）與季中簽約的談判價格取決於 **簽約當下（`ContractDate`）的市場環境** 而非未來生效年 `startSeason`，本專案以 `ContractDate` 定義統一的 **`signing_year`（市場議價年）**：
  - 若 `ContractDate` 落於 **11 月～12 月**（休賽季開市後，如 `2024-11-02`、`2025-12-09`）：視為次年度市場議價，`signing_year = year(ContractDate) + 1`，且簽約前最後完整賽季 `last_completed_season = year(ContractDate)`。
  - 若 `ContractDate` 落於 **1 月～10 月**（春訓／例行賽期間／10 月季後賽結束前，如 `2026-02-24` 或 `2022-08-01`）：當年度賽季尚未開打或尚未完整結束，視為當年度市場／季中議價，`signing_year = year(ContractDate)`，且為避免納入簽約當年後半季表現，強制 `last_completed_season = year(ContractDate) - 1`。
  - 凡 `ContractDate` 缺漏（`NULL`）或 `signing_year < 2017` 之合約，一律**不納入模型訓練與 OOT 驗證集**。
- **歷史 AAV 校正公式（零未來資料洩漏）**：以官方 MLB CBA 豪華稅（CBT）門檻作為外生制度基準，依 **簽約議價年 `signing_year`** 換算為 2026 等值美元：
  $$\text{AAV}_{2026\_\text{USD}} = \text{AAV}_{\text{CBT}} \times \frac{\text{CBT\_Threshold}_{2026}}{\text{CBT\_Threshold}_{\text{signing\_year}}}$$
- 官方 CBA CBT 門檻基準表（單位：百萬美元）：
  - `2017: 195`、`2018: 197`、`2019: 206`、`2020: 208`、`2021: 210`、`2022: 230`、`2023: 233`、`2024: 237`、`2025: 241`、`2026: 244`
- **敏感度備案**：Phase 1B / 2 可於**事後靜態附錄**計算「聯盟 30 隊實際總 CBT 薪資指數」對照結果，但絕不將任何未來年度市場彙總值帶入訓練特徵或 CV 選模。

### 4.3 市場定價訓練母體 vs. 2026 全聯盟 ROI 推論母體
- **市場定價訓練母體（Training Universe）**：僅納入具自由市場議價機制之大聯盟合約，使模型學習真實的「市場公允價值（Fair Market Value）」：
  1. `ContractType == 'Free Agent'`（明確排除 `Free Agent/Arb` 類之未滿 6 年資歷或小聯盟分約）。
  2. `ContractType == 'Extension'` 且同時滿足：`ContractDate IS NOT NULL`、非買斷廉價 Arb/Pre-Arb 控制權之老將延長約（操作門檻：**推算簽約時服務年資 `est_service_at_signing >= 5.000`**，並於 Phase 1A 檢核覆蓋率與例外清單）。
- **2026 全聯盟推論與 ROI 評估母體（2026 Full-League Inference Universe）**：涵蓋 2026 年全部 30 隊現役合約（包含往年簽約於 2026 執行的舊約、2026 新簽 FA、Extension、Arb、Pre-Arb）：
  - **推論特徵窗口**：全聯盟球員在評估「2026 賽季前之市場公允價值」時，統一採用 **`feature_season ∈ {2023, 2024, 2025}`**（嚴禁混入任何 2026 實績）。
  - **實際佔用薪資基準（`Actual_2026_CBT_AAV`）**：取 2026 年帳面實際佔用之 CBT 金額（不對舊合約再乘以歷史通膨比值，方能與 2026 等值美元估值直接比較；具體與 `contractYears.TotalCBTHit` 或 `contractSummary.AAV` 之選用口徑於 Phase 1A 定案）。
  - **價值指標**：
    - $\text{Surplus Value} = \widehat{\text{AAV}}_{2026\_\text{USD}} - \text{Actual\_2026\_CBT\_AAV}$
    - $\text{ROI 倍數（價值薪資比）} = \widehat{\text{AAV}}_{2026\_\text{USD}} \big/ \text{Actual\_2026\_CBT\_AAV}$（實際薪資 $\le 0$ 或缺失者不計分母；且於 UI 預設提供分層篩選避免 Pre-Arb 底薪極端倍數扭曲視覺）。

### 4.4 30 隊總薪資精確對帳公式
對帳目標為 FanGraphs 30 隊 `dataOverall.estLuxuryTaxPayroll`（與 `breakdowns/payroll/data.EstLuxuryTaxPayroll` 一致）。特別注意：**球員年度明細須採 `contractYears.TotalCBTHit`（單季值），不可誤用合約總額 `contractSummary.TotalCBTHit`**；其他付款彙總欄位 `dataOverall.TotalOtherPayments` 與 `dataOverall.TotalOtherPaymentsLuxuryTax` 分別對應 `dataOtherPayments` 與 `dataOtherPaymentsLuxuryTax` 之該季明細加總。實測精確恆等式為：
$$\text{estLuxuryTaxPayroll}_{Y} = \sum_{\text{Season}=Y} \text{contractYears.TotalCBTHit} + \text{estOtherPreArb} + \text{est40ManMinor} + \text{estPlayerBenefits} + \text{estPreArbBonusPool} + \text{TotalOtherPayments} + \text{TotalOtherPaymentsLuxuryTax}$$
- Phase 1B 必須實測 2020–2026 全聯盟 30 隊此對帳式與官網總額誤差 `< $1,000`（2026 樣本 LAD、TBR、NYY 已實測為 `$0` 誤差），並同步輸出與 Spotrac 2026 Tax Payroll 的跨源差異說明。

---

## 5. 野手／投手雙軌模型與二刀流口徑

- **雙軌獨立訓練**：
  - **野手軌道（`model_batter`）**：採用打擊產出（wRC+、WAR、OBP、SLG、ISO、BB%、K%）、Statcast 擊球品質（xwOBA、EV、Barrel%）、OAA 守備、Sprint Speed、出賽負荷（PA/G）與 **簽約時年齡（Age at `ContractDate` / `signing_year`）** 等特徵。
  - **投手軌道（`model_pitcher`）**：採用投球角色（先發 GS 比例 / 後援）、局數負荷（IP）、三振與保送（K%、BB%、K-BB%）、FIP / xFIP / WAR、Statcast 預期被打擊品質（xERA / xwOBA allowed）與 **簽約時年齡** 等特徵。
  - （註：2020 年 60 場縮水賽季之累積特徵正規化與場均／比例還原規則於 Phase 1A 定案。）
- **二刀流球員（Two-Way Players）口徑**：
  - **認定條件（單一賽季嚴格判定，防止誤殺 2017–2021 國聯投手）**：於特徵窗口任一**單一賽季內**同時滿足 `PA >= 100` 且 `IP >= 20`（排除僅因早期國聯無 DH 而三年累計破百打席之純先發投手），或具明確二刀流登錄／官方資格標記（例如 `Pos` 含 `SP/DH` 或大谷翔平 `mlbam_id=660271`）。
  - **訓練階段**：**排除**二刀流捆綁合約，避免「單一合併總薪資」對野手或投手單軌模型造成系統性高估偏誤。
  - **推論階段**：由野手軌與投手軌**分別預測後相加**（$\widehat{\text{AAV}}_{\text{two-way}} = \widehat{\text{AAV}}_{\text{batter}} + \widehat{\text{AAV}}_{\text{pitcher}}$）；若最近一季因傷未登板（如 2024 復健期 `IP = 0`），依嚴格歷史窗口與投球出賽／健康旗標推論並於 UI 明確標註（Phase 2 須檢核雙軌截距疊加之邊界效應）。
  - **薪資對帳階段**：在球隊對帳與球員 ROI 事實表中每位球員僅計 **1 次實際薪資**，嚴禁拆列兩筆薪資導致重複計薪。

---

## 6. 防資料洩漏與 2026 時間外推驗證

- **簽約前特徵硬隔離（以 `ContractDate` 為最高基準）**：
  - 對於每筆合約，其特徵截止賽季必須同時嚴格早於「簽約前最後完整賽季」與「合約生效前一年」：
    $$\text{feature\_cutoff\_season} = \min\left(\text{last\_completed\_season}(\text{ContractDate}),\; \text{start\_season} - 1\right)$$
  - 所有歷史表現特徵僅能取自 `feature_season ∈ [cutoff - 2, cutoff]`（即簽約前 1～3 季），且必須通過硬性程式斷言：**`max(feature_season) <= feature_cutoff_season < signing_year`**（並嚴禁納入 `2026` 表現數據或任何跨期目標編碼）。
- **時間切分與 2026 嚴格時間外推（Temporal Out-of-Time Split）**：
  - **訓練／滾動交叉驗證集**：`signing_year ∈ [2020, 2025]` 之市場定價合約，超參數調整僅能使用 **Expanding Window 時間序列切分**（例如以 `<= 2022` 預測 `2023`、`<= 2023` 預測 `2024`、`<= 2024` 預測 `2025`，嚴禁隨機 K-Fold 洗牌）。
  - **2026 嚴格時間外推驗證集（2026 OOT Holdout）**：僅納入 **`signing_year == 2026` 且 `start_season == 2026`** 之新簽自由球員／老將延長約（特徵嚴格限 `<= 2025`），**明確排除往年預簽（`ContractDate < 2025-11-01`）而於 2026 生效之舊延長約**，確保真實時間外推評估純淨無洩漏。

---

## 7. SHAP 可解釋性與 `< $1,000` 對帳契約

- **尺度選擇與加總一致性**：
  - 主模型採 **線性 2026 等值美元尺度**（LightGBM `regression` 或 `huber`），確保 `shap.TreeExplainer` 具備精確線性可加性：
    $$\left| \text{base\_value} + \sum_{j} \phi_j - \widehat{\text{AAV}}_{2026\_\text{USD}} \right| < \$1,000$$
  - 若於 Phase 2 實測線性模型在低薪推論出現負值或誤差偏高而改採 `log1p(AAV)`（含 Duan's smearing 偏差修正），則必須採用美元空間相容之 SHAP 計算與校準機制，且同樣須通過每筆誤差 `< $1,000` 之硬性測試閘門。
- **雙軌合併 SHAP**：二刀流球員之總預測值拆解為「野手軌道（Base + Features）」與「投手軌道（Base + Features）」，兩軌貢獻總和仍須精確對帳合計預測值（誤差 `< $1,000`）。

---

## 8. Streamlit + DuckDB + Parquet 儀表板架構

- **查詢架構**：`app/` 與 `app/pages/` 透過 `src/analytics/` 封裝之 in-memory / `read_only` DuckDB 連線查詢 `data/processed/*.parquet` 與 `data/artifacts/*.parquet`（依 `duckdb>=2.0` 規範統一使用 `.fetchall()` / `.df()`），搭配 `@st.cache_data` 確保互動流暢。
- **規劃分頁**（Phase 3 定案實作）：
  1. 全聯盟與 30 隊薪資總覽＆對帳總表
  2. 2026 球員估值排行與 ROI 矩陣（野手／投手／二刀流切換、合約類型分層與多維篩選）
  3. 單一球員 SHAP 價值拆解（Waterfall / 繁體中文特徵字典解讀）
  4. 模型驗證（2026 時間外推表現、Expanding Window 指標與方法論說明）
- **UI 驗證閘門**：本機啟動 `streamlit run app/main.py --server.port 8501`，使用 `/browser` 巡檢所有分頁、確認無紅字例外與 Console Error，並實測下拉篩選與數值滑桿互動。
