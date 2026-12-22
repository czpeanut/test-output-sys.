# 掃描答案卷自動閱卷程式 (`grader/`)

本工具可讀取各校掃描的手寫答案卷 PDF，直接對接上層目錄的 [`quizData.js`](../quizData.js) 標準答案與級距，產出 Excel 可開啟的成績總表（CSV）與結構化資料（JSON）。

## 1. 環境需求
- **Python 3.10+**（不需額外安裝第三方 Python 套件，純標準函式庫實作）
- **Node.js**（用於載入 `quizData.js`）
- **poppler-utils**（提供 `pdftoppm` 將 PDF 轉為影像：`sudo apt-get install poppler-utils`）
- **Gemini API Key**（環境變數 `GEMINI_API_KEY`，用於手寫辨識）

## 2. 使用方式

```bash
# 設定 API Key
export GEMINI_API_KEY="你的_API_KEY"

# 1) 國語答案卷（1 頁/人，30 題手寫 A~D）
python3 grader/grade_scans.py --pdf 國文答案卷.pdf --subject 國語 --out ./grader_output

# 2) 英語答案卷（2 頁/人，36 題手寫 A~D + 6 題手寫翻譯建議分）
python3 grader/grade_scans.py --pdf 英文答案卷.pdf --subject 英語 --out ./grader_output

# 3) 數學答案卷（1 頁/人，25 題手寫填充，自動剝離單位與時間格式正規化）
python3 grader/grade_scans.py --pdf 數學答案卷.pdf --subject 數學 --out ./grader_output
```

若只要測試 PDF 切頁與題庫對應（不消耗 API）：
```bash
python3 grader/grade_scans.py --pdf 國文答案卷.pdf --subject 國語 --dry-run
```

## 3. 各校掃描 SOP 建議（提升閱卷準確率）
1. **掃描解析度**：建議 **200～300 DPI 灰階或彩色**，避免純黑白二值化導致淡鉛筆筆跡斷裂。
2. **頁數固定**：英語科雙面掃描請維持「固定 2 頁/人」順序，避免缺頁造成後續學生錯位。
3. **複核機制**：輸出 CSV 內含 `需人工複核` 與 `低信心題號` 欄位，老師僅需針對標記為「是」的少數格子快速確認即可。

## 4. 答案卷上傳管線（分校網頁上傳 → 雲端硬碟 → Agent 定時批改）
各分校在成績單系統按「上傳答案卷」，PDF 會存進雲端硬碟；閱卷 Agent 每小時抓新卷，用 `grader/pipeline_grade.py` 批改後把結果放回雲端硬碟，分校頁面再一鍵匯入成績。
一次性設定（Apps Script、Vercel 環境變數）與 Agent 的逐步作業說明：[docs/SCAN_UPLOAD_ARCHITECTURE.md](../docs/SCAN_UPLOAD_ARCHITECTURE.md)。
