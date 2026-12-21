# 分校掃描答案卷「網頁上傳 → 雲端硬碟 → Agent 定時閱卷」技術方案

本文件記錄供未來擴充與交接使用之技術架構：讓各分校透過網頁介面統一上傳掃描 PDF 至總部 Google Drive，再由定時執行的 Agent 批次呼叫 [`grader/grade_scans.py`](../grader/grade_scans.py) 完成視覺辨識、計分與歸檔。

---

## 1. 系統架構與資料流

```text
[各分校瀏覽器]
   │ 選擇：分校名稱 / 測驗項目 / 科目 + 上傳掃描 PDF (+ Access Token)
   ▼
[Google Apps Script Web App 接口 (免費 Serverless)]
   │ 1. 驗證 Access Token
   │ 2. 標準化檔名：{分校}_{測驗}_{科目}_{YYYYMMDD_HHMMSS}.pdf
   │ 3. 寫入同名中繼檔：{檔名}.meta.json
   ▼
[Google Drive: 01_待閱卷/]
   │
   ▼  (總部 Agent 每小時定時掃描)
[總部閱卷 Agent + grader/grade_scans.py]
   │ 1. 讀取 .meta.json 取得 grade / subject / cramSchool
   │ 2. 立即將 PDF + .meta.json 移至 02_處理中/ (防止下小時重複抓取)
   │ 3. 呼叫 pdftoppm 切頁 + Gemini/GPT 視覺辨識 + quizData.js 批改
   │ 4. 完成後將原檔移至 03_已閱卷歸檔/
   ▼
[Google Drive: 04_閱卷結果/]
   └─ 輸出：{分校}_{科目}_閱卷結果.csv / .json（含低信心人工複核標記）
```

---

## 2. 各元件規格

### A. `.meta.json` 中繼檔格式
由上傳接口與 PDF 成對產生，確保定時 Agent 100% 準確對應 `quizData.js` 題庫：
```json
{
  "cramSchool": "學築",
  "branch": "福山校",
  "grade": "2026學築盃學力競賽(小六)",
  "subject": "數學",
  "originalFilename": "數學答案卷.pdf",
  "uploadedAt": "2026-12-21T13:50:00+08:00"
}
```

### B. Google Apps Script (`Code.gs`) 上傳接口重點
- **檔案大小上限**：GAS 單次 `doPost(e)` 上限約 50 MB；實測 20～40 頁掃描 PDF 約 0.5～1.5 MB，餘裕充足。
- **安全性**：須於 Script Properties 設定 `UPLOAD_TOKEN`，前端傳入相符 Token 才允許寫入 Drive。
- **建議 `Code.gs` 骨架**：
```javascript
const PENDING_FOLDER_ID = '填入_01_待閱卷_資料夾_ID';

function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents);
    const expectedToken = PropertiesService.getScriptProperties().getProperty('UPLOAD_TOKEN');
    if (!expectedToken || body.token !== expectedToken) {
      return ContentService.createTextOutput(JSON.stringify({ ok: false, error: 'Unauthorized' }))
        .setMimeType(ContentService.MimeType.JSON);
    }

    const folder = DriveApp.getFolderById(PENDING_FOLDER_ID);
    const ts = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMdd_HHmmss');
    const baseName = `${body.cramSchool}_${body.grade}_${body.subject}_${ts}`;

    const bytes = Utilities.base64Decode(body.fileBase64);
    const pdfBlob = Utilities.newBlob(bytes, 'application/pdf', `${baseName}.pdf`);
    const pdfFile = folder.createFile(pdfBlob);

    const meta = {
      cramSchool: body.cramSchool,
      grade: body.grade,
      subject: body.subject,
      originalFilename: body.originalFilename || '',
      uploadedAt: new Date().toISOString()
    };
    folder.createFile(`${baseName}.meta.json`, JSON.stringify(meta, null, 2), MimeType.PLAIN_TEXT);

    return ContentService.createTextOutput(JSON.stringify({ ok: true, fileId: pdfFile.getId(), baseName }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}
```

### C. 定時 Agent 執行流程（每小時 Cron）
1. `gdrive readonly ls <01_待閱卷_ID> --json` 列出所有 `.pdf` 與 `.meta.json`。
2. 逐對下載後，立即 `gdrive mutate mv <fileId> <02_處理中_ID>` 鎖定。
3. 執行：
   ```bash
   python3 grader/grade_scans.py \
     --pdf "<baseName>.pdf" \
     --grade "<meta.grade>" \
     --subject "<meta.subject>" \
     --out "./out/<baseName>"
   ```
4. 上傳 `./out/<baseName>/*` 至 `04_閱卷結果/`，並將原 PDF 與 `.meta.json` 移至 `03_已閱卷歸檔/`。

---

## 3. 人工／Agent 直接判讀模式（本次採用）
當批次量不大或尚未部署 GAS 接口時，可直接由 AI Agent 讀取上傳之掃描 PDF，產出結構化學生作答 JSON 後，呼叫 [`grader/grade_scans.py`](../grader/grade_scans.py) 內的 `grade_student()` 與 `export_outputs()` 完成單位正規化、批改、等級判定並上傳結果至 Google Drive。
