# Project Engineering & Verification Rules (MLB Salary Valuation & ROI)
1. Execute First, Deliver Second: 必須在本機親自執行所有腳本、測試與介面檢查，嚴禁僅憑靜態閱讀程式碼就宣告完成。
2. Hard Verification Gates: 每次階段交付前必須提供實際終端機執行結果：
   - 執行 ruff check . 與 pytest -v，所有核心測試須通過。
   - 輸出資料筆數、缺失率、30 隊總薪資對帳與 SHAP 加總對帳（誤差小於 1,000 美元）。
   - 驗證防資料洩漏：訓練特徵嚴格來自簽約前賽季，2026 驗證嚴格採時間外推。
   - UI 階段須本機啟動 Streamlit（http://localhost:8501），用 /browser 巡檢所有分頁、確認無紅字例外與 Console Error，並實測篩選與滑桿互動。
3. Standards: 模組化置於 src/、分析底表採 DuckDB + Parquet；採野手與投手雙軌模型；歷史 AAV 校正為 2026 等值美元，延遲付款採 CBT AAV；嚴禁偽造或使用模擬球員資料；UI 與解釋文字採繁體中文。
4. Handoff Report: 每階段結束須列出新增／修改檔案、執行指令與 exit code、關鍵指標與對帳結果，以及需人工確認的邊界狀況。
