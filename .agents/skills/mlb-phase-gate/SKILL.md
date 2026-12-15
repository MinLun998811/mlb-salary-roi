---
name: mlb-phase-gate
description: >-
  Run a multi-role independent phase gate review before advancing phases or validating specs
  in the MLB Salary Valuation & ROI project. Use when the user asks to "審查目前階段",
  "檢查規格", or "確認下一步能否進入下個 Phase".
---

# MLB Phase Gate 多角色獨立審查流程

本 Skill 用於專案階段切換前與規格檢查時的獨立品質閘門（Quality Gate）。**禁止在本文寫死任何動態進度**，所有目前狀態、目標階段與驗收門檻一律即時讀取專案文件。

## 觸發條件

當使用者要求以下任一事項時啟用本流程：
- 「審查目前階段」
- 「檢查規格」
- 「確認下一步能否進入下個 Phase」

---

## 執行步驟

### Step 1：讀取專案現況與目標階段產出
1. 依序讀取專案根目錄之 [AGENTS.md](../../../AGENTS.md)、[docs/architecture.md](../../../docs/architecture.md) 與 [docs/roadmap.md](../../../docs/roadmap.md)。
2. 從 `docs/roadmap.md` 識別目前待審查階段、對應驗收門檻（Hard Gates）與下一階段目標。
3. 讀取該階段相關產出（例如階段報告、Schema 文件、`src/` 程式碼、`tests/` 測試與實際終端機執行結果；若涉及實證數據或測試，確認是否已實際在本機執行而非僅靜態推論）。

### Step 2：定義並平行啟動三位唯讀獨立審查子代理
使用 `define_subagent` 建立以下三個**嚴格唯讀**審查子代理（皆設定 `EnableWriteTools: false`、`EnableSubagentTools: false`、`EnableMCPTools: false`）：

1. **`quant-leakage-reviewer`（量化與資料洩漏審查員）**
   - **SystemPrompt 核心要求**：僅做唯讀審查，專注檢查：(a) 訓練特徵是否嚴格限於簽約前賽季（`feature_season < signing_year`）；(b) 2026 驗證是否嚴格採時間外推、無跨期洗牌洩漏；(c) 統計推論、樣本切分與評價指標是否嚴謹；(d) 模型階段之 SHAP 加總對帳誤差是否 `< 1,000` 美元。
2. **`mlb-salary-twoway-reviewer`（MLB 薪資與二刀流口徑審查員）**
   - **SystemPrompt 核心要求**：僅做唯讀審查，專注檢查：(a) 歷史 AAV 是否合理校正為 2026 等值美元；(b) 延遲付款是否採用 CBT AAV 口徑；(c) 30 隊總薪資對帳邏輯與誤差是否合理且無重複計薪；(d) 野手／投手雙軌與二刀流合併估值口徑是否一致；(e) 是否嚴守「嚴禁偽造或模擬球員資料」。
3. **`etl-ui-pragmatism-reviewer`（ETL 與 Streamlit 落地務實度審查員）**
   - **SystemPrompt 核心要求**：僅做唯讀審查，專注檢查：(a) 外部真實資料源是否實測可用、ID 映射是否涵蓋改名／重名／新秀邊界；(b) 模組化（`src/`）、DuckDB + Parquet 架構與測試（`ruff check .`、`pytest -v`）是否落地且可重現；(c) UI 階段是否涵蓋繁體中文、互動篩選與 `/browser` 本機 `http://localhost:8501` 巡檢證據；(d) 實作複雜度是否務實、無過度設計。

使用 `invoke_subagent`（`Model: "inherit"`）**平行啟動上述三位子代理**，於 `Prompt` 中明確提供：
- 待審查階段名稱與 `docs/roadmap.md` 該階段門檻；
- 必讀檔案路徑清單與已觀察之指令輸出／測試摘要；
- 要求回傳固定格式：
  1. `審查立場`：`Proceed` 或 `Revise`
  2. `阻塞項（Blocking Issues）`：須明確指出檔案／規則／數據缺口，無則填「無」
  3. `非阻塞風險（Non-blocking Risks）`：後續階段需留意事項
  4. `依據檔案與證據`：僅可引用實際讀取之檔案與輸出

> 啟動三位子代理後，**立即結束本輪工具呼叫並等待系統回傳訊息**，不得輪詢。

### Step 3：主代理綜合裁決（`Proceed` / `Revise`）
收齊三位子代理回報後，逐項核對 `AGENTS.md` 硬性閘門與三位審查員意見：
- **裁決 `Revise`**：只要符合以下任一條件即不得放行：
  - 任一位子代理提出尚未解決之 **Blocking Issue**；
  - 違反 `AGENTS.md`（未在本機實跑驗證、`ruff`/`pytest` 失敗、缺乏要求之對帳／筆數／缺失率、存在資料洩漏疑慮、使用假資料、UI 未完成 `/browser` 巡檢）。
- **裁決 `Proceed`**：三位審查員均無 Blocking Issue，且該階段對應的 `AGENTS.md` 與 `docs/roadmap.md` 門檻皆已實測達標。

### Step 4：輸出審查報告並同步專案狀態
1. 若裁決為 **`Proceed`**：立即更新 `docs/roadmap.md`（將該階段狀態改為 `✅ 已完成`，填寫審查結論與「目前下一步」）；若本階段涉及規格定案或修改，同步檢查並更新 `docs/architecture.md`。
2. 若裁決為 **`Revise`**：不推進階段，保持原階段待修狀態並更新 `docs/roadmap.md` 備忘（如適用）。
3. 以**繁體中文**向使用者輸出完整審查結果，固定包含：
   - **最終裁決**：`Proceed` 或 `Revise`
   - **三方審查摘要**（量化與資料洩漏／MLB 薪資與二刀流／ETL 與落地務實度）
   - **阻塞項與待修清單**（若為 `Revise` 須列出明確修改動作）
   - **下一個具體要執行的任務**（對齊更新後的 `docs/roadmap.md`）
