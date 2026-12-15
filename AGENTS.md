# Project Engineering & Verification Rules (MLB Salary Valuation & ROI)
1. Execute First, Deliver Second: 必須在本機親自執行所有腳本、測試與介面檢查，嚴禁僅憑靜態閱讀程式碼就宣告完成。
2. Hard Verification Gates: 每次階段交付前必須提供實際終端機執行結果：
   - 執行 ruff check . 與 pytest -v，所有核心測試須通過。
   - 輸出資料筆數、缺失率、30 隊總薪資對帳與 SHAP 加總對帳（誤差小於 1,000 美元）。
   - 驗證防資料洩漏：訓練特徵嚴格來自簽約前賽季，2026 驗證嚴格採時間外推。
   - UI 階段須本機啟動 Streamlit（http://localhost:8501），用 /browser 巡檢所有分頁、確認無紅字例外與 Console Error，並實測篩選與滑桿互動。
3. Standards: 模組化置於 src/、分析底表採 DuckDB + Parquet；採野手與投手雙軌模型；歷史 AAV 校正為 2026 等值美元，延遲付款採 CBT AAV；嚴禁偽造或使用模擬球員資料；UI 與解釋文字採繁體中文。
4. Handoff Report: 每階段結束須列出新增／修改檔案、執行指令與 exit code、關鍵指標與對帳結果，以及需人工確認的邊界狀況。
5. Project Navigation & Phase Gate Rules:
   - 每次新對話開工前，必須先讀取 `docs/architecture.md` 與 `docs/roadmap.md`，確認系統架構口徑、目前進度與「目前下一步」後再開始作業。
   - 每次準備切換至下一個 Phase，或使用者要求「審查目前階段」、「檢查規格」、「確認下一步能否進入下個 Phase」時，必須依 `.agents/skills/mlb-phase-gate/SKILL.md` 進行多角色獨立審查並取得 `Proceed` 裁決。
   - 任何階段完成審查後，必須立即更新 `docs/roadmap.md`（更新階段狀態、審查結論與「目前下一步」）；若架構口徑有變更，須同步更新 `docs/architecture.md`。
