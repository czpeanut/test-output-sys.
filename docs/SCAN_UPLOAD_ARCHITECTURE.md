# 答案卷上傳管線：分校網頁上傳 → 雲端硬碟 → 閱卷 Agent 定時批改 → 匯入成績單

```text
[分校頁面（成績單系統）]  按「⬆ 上傳答案卷」，選科目、選 PDF
        │  POST（帶分校／測驗／科目）
        ▼
[Google Apps Script 網頁應用程式]  docs/gas/Code.gs
        │  存檔：{base}.pdf ＋ {base}.meta.json（分校、測驗、科目、名冊姓名）
        ▼
[雲端硬碟 答案卷上傳管線/01_待閱卷]
        │  閱卷 Agent 每小時檢查
        ▼
[閱卷 Agent]  建立 {base}.claim.json → 批改（grader/pipeline_grade.py）→ 上傳 {base}.results.json
        ▼
[雲端硬碟 答案卷上傳管線/02_閱卷結果]
        │  分校頁面讀回結果（顯示「已批改・待匯入」、需複核名單）
        ▼
[分校頁面]  按「匯入成績」→ 寫入成績單系統（分數由系統依作答重新計算）→ Apps Script 建立 {base}.imported.json
```

**只新增、不搬移**：雲端硬碟連接器通常只能修改自己建立的檔案，所以整條管線沒有任何一步會搬移、改名或刪除別人建立的檔案。進度完全由「02_閱卷結果」裡有哪些檔案決定：

| 02_閱卷結果 裡有 | 分校頁面顯示 |
|---|---|
| （都沒有） | 待批改 |
| `{base}.claim.json` | 批改中 |
| `{base}.error.txt` | 批改失敗（顯示原因） |
| `{base}.results.json` | 已批改・待匯入 |
| `{base}.imported.json` | 已匯入 |

---

## 一、一次性設定

### 1. 雲端硬碟資料夾（已建立）
- `答案卷上傳管線`：https://drive.google.com/drive/folders/19oE0GlZwnBOG1XuDlGb_B3SohE2fUOnU
  - `01_待閱卷`（ID `1YcTDKFLSh-S75x7QR-ctszwj0AJoK1de`）：分校上傳的 PDF 與 .meta.json
  - `02_閱卷結果`（ID `167r04VWBhTVNKgJ62f2k0qLGukTWBfgF`）：Agent 的領取標記、批改結果、錯誤說明

### 2. Google Apps Script
1. 開 https://script.google.com → 新專案，把 [`docs/gas/Code.gs`](gas/Code.gs) 全部貼上取代預設內容，存檔。
2. 左側「專案設定」→「指令碼屬性」新增三筆：
   - `UPLOAD_TOKEN`：自訂一串 32 字以上的亂碼（等一下 Vercel 也要填同一串）
   - `PENDING_FOLDER_ID`：`1YcTDKFLSh-S75x7QR-ctszwj0AJoK1de`
   - `RESULTS_FOLDER_ID`：`167r04VWBhTVNKgJ62f2k0qLGukTWBfgF`
3. 右上「部署」→「新增部署作業」→ 類型選「網頁應用程式」→ 執行身分「我」→ 存取權「所有人」→ 部署，依畫面授權雲端硬碟。
4. 複製「網頁應用程式網址」（`https://script.google.com/macros/s/…/exec`）。

### 3. Vercel（成績單系統）環境變數
專案 report-card → Settings → Environment Variables（Production）：
- `SCAN_UPLOAD_URL`：上一步的網頁應用程式網址
- `SCAN_UPLOAD_TOKEN`：與 `UPLOAD_TOKEN` 相同

存檔後到 Deployments 對最新一次部署按「Redeploy」，新設定才會套用。分校頁面的「⬆ 上傳答案卷」若顯示「上傳服務尚未設定」，代表這兩個值沒填好。
這組金鑰只能放 PDF 進「01_待閱卷」和讀取上傳進度，無法修改成績。

---

## 二、閱卷 Agent 每小時要做的事

> 只需雲端硬碟連接器（讀 `01_待閱卷`、在 `02_閱卷結果` 新增檔案）與本 repo 的 `grader/`。

1. **找新卷**：列出 `01_待閱卷` 的 `*.meta.json`。對每個 `{base}`，若 `02_閱卷結果` 已有 `{base}.results.json` 或 `{base}.error.txt` 就跳過；
   有 `{base}.claim.json` 但建立超過 2 小時仍無結果，視為前一次中斷，可以再批一次。
2. **領取**：在 `02_閱卷結果` 新增 `{base}.claim.json`，內容 `{"worker": "你的名字", "claimedAt": "ISO 時間"}`。
3. **下載**：`{base}.pdf` 與 `{base}.meta.json`。meta 內有 `branch`（上傳分校，系統完整名稱）、`exam`、`subject`、`rosterNames`（名冊姓名）。
4. **批改**（擇一）：
   - 全自動（有 `GEMINI_API_KEY`）：
     `python3 grader/pipeline_grade.py --pdf {base}.pdf --meta {base}.meta.json --out {base}.results.json`
   - Agent 自己看卷：依頁序把每位學生的原始作答寫成 `raw.json`（格式見 `grader/pipeline_grade.py` 開頭說明：國語／英語寫選項字母、數學照抄手寫內容、英語加翻譯建議分、看不清楚的題號列進 `low_confidence_questions`），再執行
     `python3 grader/pipeline_grade.py --meta {base}.meta.json --answers raw.json --out {base}.results.json`
   - 頁數規則：國語、數學每人 1 頁；英語每人 2 頁。
5. **回傳**：把 `{base}.results.json` 上傳到 `02_閱卷結果`（檔名必須完全相同）。
   無法批改時（不是答案卷、頁數不是倍數、檔案損壞）改上傳 `{base}.error.txt`，寫清楚原因，分校頁面會顯示給老師看。
6. **不要**搬移、改名或刪除任何檔案；匯入成績由分校老師在頁面上按「匯入成績」完成。

### results.json 格式
`grade_scans.grade_student()` 的輸出陣列，每位學生一筆。成績單系統只採用其中的 `student_name`、`per_question[].student`（依題號排序的原始作答）、`non_choice_score`（英語翻譯分）、`needs_review`、`low_confidence_questions`；分數一律由成績單系統重新計算，判對規則與 `grade_scans.py` 相同。
姓名無法辨識（空白或「未辨識」）的學生不會匯入，頁面會列出來請老師人工登記。
