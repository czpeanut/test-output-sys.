# 學築盃閱卷工具包（給閱卷 Agent）

各分校在成績單系統按「⬆ 上傳答案卷」後，掃描 PDF 會出現在雲端硬碟。閱卷 Agent 定時把新卷批改好、放回雲端硬碟並直接匯入成績單，分校頁面立刻看得到成績與「待確認」事項。本工具包包含 Agent 需要的一切。

## 內容

| 檔案 | 用途 |
|---|---|
| `AGENT_PROMPT.md` | **直接貼給 Agent 的排程指令**（每小時執行一次） |
| `作業流程.md` | 逐步作業：找新卷 → 領取 → 下載 → 批改 → 檢查 → 回傳 |
| `批改標準.md` | 看卷轉錄規則、選擇題、數學判對規則、英語翻譯評分、配分與等級、需複核條件 |
| `標準答案.md` | 小五、小六 國語／英語／數學 每題標準答案、配分、知識點（由題庫自動產生） |
| `檔案格式.md` | `.meta.json`、`raw.json`、`.results.json`、`.claim.json`、`.error.txt` 格式 |
| `examples/` | 各種檔案的範例（`raw_數學.json` 裡的「林大銅」示範姓名會依名冊自動校正為「林大同」） |
| `quizData.js` | 題庫（標準答案與等級級距的唯一來源，與成績單系統相同） |
| `tools/pipeline_grade.py` | 批改一份答案卷 → 產生 `{base}.results.json` |
| `tools/verify_results.py` | 上傳前檢查 `results.json` |
| `tools/grade_scans.py` | 批改核心（判對規則、計分、等級、姓名校正、Gemini 辨識） |
| `tools/test_grader.py` | 自我測試：`python3 tools/test_grader.py` 應顯示 ALL GRADER TESTS PASSED |

## 環境需求
- Python 3.10 以上（只用標準函式庫）、Node.js（讀題庫用）
- 雲端硬碟存取：能讀 `01_待閱卷`、能在 `02_閱卷結果` 新增檔案
- 選用：`poppler-utils`（`pdftoppm`）＋ 環境變數 `GEMINI_API_KEY`，可全自動辨識手寫；沒有的話由 Agent 自己看卷

## 雲端硬碟位置
- `答案卷上傳管線`：https://drive.google.com/drive/folders/19oE0GlZwnBOG1XuDlGb_B3SohE2fUOnU
  - `01_待閱卷`　ID `1YcTDKFLSh-S75x7QR-ctszwj0AJoK1de`（只讀，不可搬移／改名／刪除）
  - `02_閱卷結果`　ID `167r04VWBhTVNKgJ62f2k0qLGukTWBfgF`（只新增檔案）

## 快速開始
```bash
python3 tools/test_grader.py                                   # 1. 自我測試
python3 tools/pipeline_grade.py --meta X.meta.json --answers raw.json --out X.results.json   # 2. 批改
python3 tools/verify_results.py --meta X.meta.json --results X.results.json                  # 3. 檢查
# 4. 把 X.results.json 上傳到 02_閱卷結果
```

工具包由 test-output-sys 的 `agent-kit/build_kit.py` 產生；題庫或批改程式更新後重新產生即可。
