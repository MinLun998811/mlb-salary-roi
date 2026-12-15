# Phase 0 驗收報告：建立專案骨架、環境與 CI 基礎

專案根目錄：`C:\Users\a0975\.gemini\antigravity\scratch\mlb-salary-roi`

## 1. 新增／修改檔案清單

- [AGENTS.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/AGENTS.md)：專案工程與驗證規則（完整寫入指定規範並讀回確認）
- [pyproject.toml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/pyproject.toml)：專案中繼資料、Ruff 與 Pytest 設定
- [requirements.txt](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/requirements.txt)：核心套件相依清單（依實際安裝版本鎖定 `>=X.Y` 下限，其中 `pybaseball>=2.2.7`）
- [.gitignore](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/.gitignore)：排除 `.venv/`、快取、`data/` 內容物（保留 `.gitkeep`）及機敏設定
- [ci.yml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/.github/workflows/ci.yml)：GitHub Actions CI（`push` / `pull_request` 自動執行 `ruff check .` 與 `pytest -v`）
- [src/__init__.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/__init__.py)
- [src/etl/__init__.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/etl/__init__.py)
- [src/modeling/__init__.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/modeling/__init__.py)
- [src/analytics/__init__.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/src/analytics/__init__.py)
- [tests/__init__.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/tests/__init__.py)
- [test_smoke.py](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/tests/test_smoke.py)：套件匯入、DuckDB/Parquet 往返、Statcast 實際連線與快取 smoke tests
- [app/pages/.gitkeep](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/app/pages/.gitkeep)
- [data/raw/.gitkeep](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/data/raw/.gitkeep)
- [data/processed/.gitkeep](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/data/processed/.gitkeep)
- [data/artifacts/.gitkeep](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/data/artifacts/.gitkeep)
- [phase0_report.md](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/docs/phase0_report.md)：本驗收報告

## 2. 執行指令與 Exit Code

| 指令 | Exit Code | 摘要結果 |
| --- | --- | --- |
| `python -m venv .venv` | 0 | 成功建立 Python 3.12.10 虛擬環境 |
| `.\.venv\Scripts\python.exe -m pip install --upgrade pip` | 0 | 升級至 `pip 26.3.1` |
| `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` | 0 | 初次安裝完成（期間曾因 pip 回溯將 `pybaseball` 裝為 `1.0.7`） |
| `.\.venv\Scripts\python.exe -m pip install "pybaseball>=2.2.7"` | 0 | 升級 `pybaseball` 至 `2.2.7` 並補齊其相依套件 |
| `.\.venv\Scripts\ruff.exe check .`（初測） | 0 | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m pytest -v`（初測） | 1 | 12 passed, 1 failed（`test_duckdb_parquet_roundtrip` 因 DuckDB 2.x 移除 `relation.fetchone()` 而失敗，已修正為 `.limit(1).fetchall()`） |
| `.\.venv\Scripts\ruff.exe check .`（最終） | 0 | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m pytest -v -rP`（最終） | 0 | `13 passed, 2 warnings in 23.83s` |

## 3. 關鍵指標與對帳結果

### 已安裝核心套件版本（`pip freeze` 實測）

| 套件 | 版本 |
| --- | --- |
| `duckdb` | 2.0.1 |
| `lightgbm` | 4.7.0 |
| `numpy` | 2.5.5 |
| `pandas` | 3.1.2 |
| `plotly` | 7.2.0 |
| `pyarrow` | 26.0.1 |
| `pybaseball` | 2.2.7 |
| `pytest` | 9.2.0 |
| `ruff` | 0.17.7 |
| `scikit-learn` | 1.10.0 |
| `shap` | 0.54.1 |
| `streamlit` | 1.68.0 |

### 連線與驗證指標

- **Statcast 實測（`2024-04-15`）**：回傳 `4,362` 筆資料，快取目錄產生 `3` 個快取檔；第二次同參數查詢由快取命中於 `<0.1s` 內完成且 `shape` 一致。
- **資料筆數／缺失率／30 隊總薪資對帳／SHAP 加總對帳**：N/A（Phase 0 無資料與模型），將於後續 Phase 執行。
- **防資料洩漏驗證**：N/A（Phase 0 無資料與模型），將於後續 Phase 執行。
- **Streamlit UI 巡檢**：N/A（Phase 0 尚未建置介面），將於後續 Phase 執行。

## 4. 需人工確認的邊界狀況

1. **Git 未安裝與 CI 未實跑**：本機未偵測到 `git` 指令，尚未初始化 Git 倉儲或推送至 GitHub，因此 `.github/workflows/ci.yml` 尚未在 GitHub Actions 實際觸發執行。
2. **pip 回溯鎖定**：初次無下限安裝時 `pip` 曾因解析逾時回溯至 `pybaseball==1.0.7`，目前已升級至 `2.2.7` 並在 `requirements.txt` 鎖定 `pybaseball>=2.2.7` 防止重演。
3. **DuckDB 2.x API 變更**：`duckdb==2.0.1` 已移除 `DuckDBPyRelation.fetchone()`，後續 ETL 與分析查詢應統一使用 `.limit(1).fetchall()` 或 `conn.execute(...).fetchone()`。
4. **Pandas 3.x 相容性警告**：`pybaseball 2.2.7` 呼叫 `convert_dtypes(convert_string=False)` 時會觸發 `Pandas4Warning`（共 2 筆），目前不影響功能與回傳格式。
5. **Statcast 快取驗證與外部依賴**：`test_pybaseball_statcast_cache` 透過 `monkeypatch` 將 `pybaseball.cache.config.cache_directory` 導向 pytest `tmp_path` 並驗證檔案寫入；該測試標記為 `@pytest.mark.network`，CI 執行結果將依賴 Baseball Savant 服務可用性。
6. **本機網路下載速度**：安裝階段曾出現 PyPI `ReadTimeoutError` 重試與較慢下載速度，若後續需要重裝環境建議維持穩定網路。
7. **Workspace 設定建議**：目前對話無 active workspace，建議將 `C:\Users\a0975\.gemini\antigravity\scratch\mlb-salary-roi` 設為 active workspace。

---

## 5. Phase 0 補強與環境調整記錄

### 新增／修改檔案
- [pyproject.toml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/pyproject.toml)：於 `[tool.pytest.ini_options]` 新增 `filterwarnings`，過濾 `pybaseball` 呼叫 `DataFrame.convert_dtypes(convert_string=...)` 所產生的 `DeprecationWarning`（`Pandas4Warning`）。
- [ci.yml](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/.github/workflows/ci.yml)：拆分為 `lint-and-unit-tests`（離線單元測試 `-m "not network"`）與 `network-smoke-tests`（`-m network` 含 1 次重試）兩個 job，並加入 `workflow_dispatch` 與 `pip` `--default-timeout=120 --retries 10`。
- [requirements-lock.txt](file:///C:/Users/a0975/.gemini/antigravity/scratch/mlb-salary-roi/requirements-lock.txt)：以純 UTF-8（無 BOM）產生完整 67 個已安裝套件之版本鎖定檔。

### 執行指令與 Exit Code
| 指令 | Exit Code | 摘要結果 |
| --- | --- | --- |
| `pip freeze` 輸出 `requirements-lock.txt` | `0` | 寫入 `67` 個套件版本（純 UTF-8） |
| `winget install --id Git.Git -e --source winget ...` | `-1978335226` | 失敗（結束代碼 1）：安裝程式要求 Windows UAC 系統管理員權限提示，非互動背景終端機無法授權 |
| `winget install --id Git.Git -e --source winget --scope user ...` | `-1978335226` | 失敗（結束代碼 1）：仍要求 Windows UAC 系統管理員權限提示 |
| `.\.venv\Scripts\ruff.exe check .` | `0` | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m pytest -v -m "not network"` | `0` | `12 passed, 1 deselected in 10.36s`（**0 warnings**） |
| `.\.venv\Scripts\python.exe -m pytest -v` | `0` | `13 passed in 10.27s`（**0 warnings**） |

### 邊界狀況更新
- **Git 安裝與初始化改列人工執行**：因 `Git.Git` 安裝程式要求 Windows UAC 提權視窗，背景終端機無法代為確認，故已將安裝 Git 與 `git init -b main` 併入第二類人工步驟引導使用者於互動式 PowerShell 執行。
- **警告與 CI 風險已排除**：`pytest -v` 已達成 `13 passed` 且 **0 warnings**，CI 也已完成離線／網路分層與重試機制設定。
