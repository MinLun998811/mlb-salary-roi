# 專案里程碑與開發路線圖（Project Roadmap）

> **使用說明**：每次新對話開工前，請先閱讀 [architecture.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/architecture.md) 與本文件；每次完成階段審查並取得 `Proceed` 後，必須立即更新本文件的階段狀態與「目前下一步」。

---

## 目前進度與下一步

- **目前已完成**：
  - `Phase 0`（專案骨架、Python 3.12 虛擬環境、CI 分層流程、Smoke Tests 與 GitHub 推送完成；詳見 [phase0_report.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_report.md)）。
  - `Phase 0.5`（真實資料來源實測盤點、架構定案與 `mlb-phase-gate` 三方獨立審查 **`Proceed`** 通過；詳見 [architecture.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/architecture.md) 與 [phase0_5_data_probe.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_5_data_probe.md)）。
  - `Phase 1A`（ETL 與防資料洩漏規格書定案，經 `mlb-phase-gate` 三方獨立審查一致 **`Proceed`**；詳見 [phase1a_etl_spec.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase1a_etl_spec.md)）。
  - `Phase 1B`（`src/etl/` 與 `src/analytics/` 實作、全量真實資料擷取與 8 張 Parquet + DuckDB 2.x 底表建置，Layer 1 全 210 隊季誤差 `$0.00`、`qa_orphan_ids = 0`、`27 passed, 0 warnings`，經 `mlb-phase-gate` 三方一致 **`Proceed`**；詳見 [phase1b_etl_report.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase1b_etl_report.md)）。
- **目前進行中**：無。
- **目前下一步**：進入 **Phase 2（雙軌建模、SHAP 解釋與 2026 時間外推驗證）**——實作 `src/modeling/` 野手／投手 LightGBM 雙軌模型、2026 時間外推驗證（`oot_2026` 196 筆 + Expanding Window CV）、SHAP 加總誤差 `< $1,000` 對帳與 30 隊／球員 ROI 產出（並納入 Phase 1B 三方審查所列非阻塞細化項目：`$0`／零履歷過濾門檻、共用視窗特徵擴充、`fg_sp_stuff`/`sc_oaa` 年代漂移消融、二刀流雙軌截距檢核、擴充 `duckdb_client` 至 `data/artifacts/` 及複合主鍵斷言補強）。

---

## 里程碑總覽

| 階段 | 階段名稱 | 狀態 | 核心交付物 | 階段審查門檻 |
| --- | --- | --- | --- | --- |
| **Phase 0** | 專案骨架、環境與 CI 基礎 | ✅ 已完成 | 目錄骨架、`.venv`、CI、`tests/test_smoke.py`、`phase0_report.md` | `ruff` 0 錯誤、`pytest` 13 passed / 0 warnings、GitHub 推送完成 |
| **Phase 0.5** | 架構定案與真實資料來源盤點 | ✅ 已完成 | 定案版 `docs/architecture.md`、`docs/phase0_5_data_probe.md` | 已通過 `mlb-phase-gate` 三角審查（`Proceed`） |
| **Phase 1A** | ETL 與防洩漏規格審查 | ✅ 已完成 | `docs/phase1a_etl_spec.md`（8 張 DDL、ID 映射與契約測試規格） | 已通過 `mlb-phase-gate` 三角審查（`Proceed`） |
| **Phase 1B** | ETL 實作與分析底表建置 | ✅ 已完成 | `src/etl/`、`src/analytics/`、`data/processed/*.parquet`、`phase1b_etl_report.md` | `ruff` 0 錯、`pytest` 27 passed / 0 warnings、Layer 1 全 210 隊季 `$0.00` 誤差 + `mlb-phase-gate`（`Proceed`） |
| **Phase 2** | 雙軌建模、SHAP 與 2026 外推驗證 | ⏭️ 下一步 | `src/modeling/`、`src/analytics/`、`data/artifacts/`、模型與驗證報告 | `ruff` + `pytest`、2026 時間外推指標、SHAP 加總誤差 `< $1,000` + `mlb-phase-gate` |
| **Phase 3** | Streamlit 儀表板與瀏覽器巡檢 | ⏳ 待執行 | `app/`、`app/pages/` 繁體中文儀表板與端到端報告 | `ruff` + `pytest`、本機 `:8501` `/browser` 巡檢無錯 + `mlb-phase-gate` |

---

## 各階段詳細規格與驗收門檻

### Phase 0：專案骨架、環境與 CI 基礎（✅ 已完成）
- **目標**：建立模組化專案結構、Python 3.12 本機虛擬環境、GitHub Actions CI 與基礎 Smoke Tests。
- **主要交付物**：[pyproject.toml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/pyproject.toml)、[requirements.txt](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/requirements.txt)、[requirements-lock.txt](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/requirements-lock.txt)、[ci.yml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/.github/workflows/ci.yml)、[test_smoke.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/tests/test_smoke.py)、[phase0_report.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_report.md)。
- **實際驗證結果**：`ruff check .`（exit code 0）、`pytest -v`（13 passed, 0 warnings, exit code 0）、Statcast `2024-04-15` 實測回傳 4,362 筆並寫入快取、Git 倉儲已推送至 GitHub `main` 分支。

### Phase 0.5：架構定案與真實資料來源可行性盤點（✅ 已完成）
- **目標**：在寫入正式 ETL 程式碼前，實際探勘並驗證所有真實 MLB 表現與薪資資料來源，消除口徑歧義。
- **主要交付物**：
  - 定案版 [architecture.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/architecture.md)（涵蓋 `ContractDate` 切分、2017–2026 CBA CBT 門檻通膨、延遲付款 CBT AAV、30 隊總薪資對帳式、單季二刀流判定、2026 OOT Holdout vs 全聯盟推論分離與 SHAP `< $1,000` 契約）。
  - 實測盤點報告 [phase0_5_data_probe.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_5_data_probe.md)（實測 30 隊 RosterResource、Leaders `qual=0`、Savant、Chadwick Register、Spotrac 稽核與 LAD/TBR/NYY `$0` 誤差對帳）。
- **審查結論**：經 `mlb-phase-gate` 三方獨立複審一致裁決 **`Proceed`**（無阻塞項），並將 2020–2025 覆蓋度、Savant 缺值旗標、`est_service_at_signing` 反推與 2020 縮水賽季正規化納入 Phase 1A 規格細化重點。

### Phase 1A：ETL 與防資料洩漏規格審查（✅ 已完成）
- **目標**：將定案架構轉化為可落地測試的資料表 Schema 與轉換契約，在實作 ETL 前先通過規格審查。
- **主要交付物**：
  - [phase1a_etl_spec.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase1a_etl_spec.md)（涵蓋 E1–E6 擷取與 `pageitems=200` 分頁、8 張 Parquet DDL、`est_service_at_signing` 172 天制反推公式、4 層 ID 映射與孤兒表、2020 `2.7` 倍僅縮放累積項規則、`CLUB OPTION` 過濾與 `estOtherPreArb` 防重複公式、以及自動化契約測試藍圖）。
- **審查結論**：經 `mlb-phase-gate` 三方獨立審查一致裁決 **`Proceed`**（0 阻塞項），並將 `fact_team_payroll_lines` 唯一 `line_id`、Leaders `ind=1` 轉隊去重檢查、CI 測試分層與 `train_2020_2025` 對稱斷言納入 Phase 1B 實作細則。

### Phase 1B：ETL 實作與分析底表建置（✅ 已完成）
- **目標**：於 `src/etl/` 完成模組化 ETL 管線，產出真實、可對帳的 DuckDB + Parquet 分析底表。
- **主要交付物**：
  - [config.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/config.py)、[utils.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/utils.py)、[extract.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/extract.py)、[transform.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/transform.py)、[run_etl.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/run_etl.py)、[duckdb_client.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/analytics/duckdb_client.py)。
  - `data/processed/` 8 張分析底表 + `qa_orphan_ids.parquet`（`0` 孤兒）。
  - [test_etl_unit.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/tests/test_etl_unit.py) 與 [test_etl_contract.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/tests/test_etl_contract.py)，及 [phase1b_etl_report.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase1b_etl_report.md)。
- **實際驗證與審查結論**：`ruff check .`（exit code 0）、CI 離線子集 `19 passed`、`pytest -v` 全量 `27 passed, 0 warnings`；Layer 1 全 210 隊季最大誤差 `$0.00`，2026 Layer 2 最低覆蓋率 `99.54%`（28/30 隊 `$0`）；經 `mlb-phase-gate` 三方審查一致 **`Proceed`**（0 阻塞項）。

### Phase 2：雙軌建模、SHAP 解釋與 2026 時間外推驗證（⏭️ 下一步）
- **目標**：分別建立野手與投手估值模型、計算 ROI 與 SHAP 價值拆解，並完成嚴格 2026 時間外推驗證。
- **主要交付物**：
  - `src/modeling/` 野手與投手雙軌訓練／推論／SHAP 模組。
  - `src/analytics/` 球員與 30 隊 ROI 彙總分析模組。
  - `data/artifacts/` 模型產物、2026 估值明細與 SHAP 對帳報表。
  - `tests/` 模型防洩漏測試、雙軌與二刀流測試、SHAP 加總誤差 `< $1,000` 測試。
- **驗收門檻（Hard Gates）**：
  - `ruff check .` 與 `pytest -v` 全部通過（exit code 0）。
  - 訓練特徵嚴格來自簽約前賽季；2026 驗證嚴格採時間外推。
  - **SHAP 加總對帳誤差小於 1,000 美元**（`base_value + sum(shap_values)` 與預測值比對）。
  - 30 隊總薪資與預測總價值對帳完整輸出。
  - 通過 `mlb-phase-gate` 審查（`Proceed`）。

### Phase 3：Streamlit 互動儀表板與瀏覽器巡檢（⏳ 待執行）
- **目標**：打造繁體中文互動式 Streamlit 儀表板，並完成本機實機瀏覽器全分頁巡檢。
- **主要交付物**：
  - `app/` 主入口與 `app/pages/` 各分析分頁（DuckDB + Parquet 查詢、`plotly` 互動圖表、繁體中文解釋文案）。
  - UI 端到端驗證報告（含螢幕截圖或 Console 檢查結果）。
- **驗收門檻（Hard Gates）**：
  - `ruff check .` 與 `pytest -v` 全部通過（exit code 0）。
  - 本機啟動 `http://localhost:8501`，使用 `/browser` 巡檢**所有分頁**、確認無紅字例外與 Console Error，並實測篩選與滑桿互動正常。
  - 通過最終 `mlb-phase-gate` 審查（`Proceed`）。

---

## 進度更新紀錄（Change Log）

| 日期 | 事件 | 備註 |
| --- | --- | --- |
| 2026-12-14 | Phase 0 實作與驗證完成 | `13 passed, 0 warnings`，詳見 `docs/phase0_report.md` |
| 2026-12-15 | GitHub 首次推送與導航系統建置 | 完成 Git 初始化與遠端推送；建立 `roadmap.md`、`architecture.md` 骨架與 `mlb-phase-gate` Skill |
| 2026-12-15 | Phase 0.5 定案與 `mlb-phase-gate` 審查通過 | 完成資料源實測（30 隊全數 HTTP 200、LAD/TBR/NYY `$0` 對帳誤差）；經三方審查先 `Revise` 修訂後複審全數 **`Proceed`**，下一步推進至 Phase 1A |
| 2026-12-15 | Phase 1A 規格定案與 `mlb-phase-gate` 審查通過 | 產出 `docs/phase1a_etl_spec.md`；經三方審查一致 **`Proceed`**（0 阻塞項），下一步推進至 Phase 1B |
| 2026-12-15 | Phase 1B ETL 實作與 `mlb-phase-gate` 審查通過 | 產出 8 張 Parquet 底表（`qa_orphan_ids=0`、`train_2020_2025=1,065`、`oot_2026=196`、`mart_2026=872`）、Layer 1 全 210 隊季 `$0.00` 誤差、`27 passed, 0 warnings`，三方審查一致 **`Proceed`**，推進至 Phase 2 |
