/**
 * 答案卷上傳管線（Google Apps Script 網頁應用程式）
 *
 * 成績單系統的分校頁面按「上傳答案卷」→ 本程式把 PDF 存進雲端硬碟「01_待閱卷」，
 * 並寫一份同名的 .meta.json 標記 分校／測驗／科目。閱卷 Agent 從「01_待閱卷」抓卷批改，
 * 把結果寫進「02_閱卷結果」，分校頁面再透過本程式讀回結果、匯入成績單。
 *
 * 設計原則：所有步驟都只「新增檔案」、不搬移也不修改別人建立的檔案
 * （雲端硬碟連接器通常只能修改自己建立的檔案）。進度由「02_閱卷結果」裡有哪些檔案決定：
 *   {base}.claim.json    Agent 已領取（批改中）
 *   {base}.results.json  批改結果（grader 的 results.json 陣列）→ 待匯入
 *   {base}.error.txt     無法批改的原因
 *   {base}.imported.json 已匯入成績單（由本程式在分校按「匯入成績」後建立）
 *
 * 設定（專案設定 → 指令碼屬性）：
 *   UPLOAD_TOKEN       與成績單系統（Vercel 環境變數 SCAN_UPLOAD_TOKEN）相同的一串亂碼
 *   PENDING_FOLDER_ID  「01_待閱卷」資料夾 ID
 *   RESULTS_FOLDER_ID  「02_閱卷結果」資料夾 ID
 * 部署：部署 → 新增部署作業 → 類型「網頁應用程式」→ 執行身分「我」→ 存取權「所有人」
 *       → 把網頁應用程式網址填進 Vercel 環境變數 SCAN_UPLOAD_URL。
 */

const MAX_BYTES = 30 * 1024 * 1024; // 單檔 30 MB（Base64 後約 40 MB，低於 Apps Script 50 MB 上限）

function prop_(key) {
  const v = PropertiesService.getScriptProperties().getProperty(key);
  if (!v) throw new Error('尚未設定指令碼屬性：' + key);
  return v;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function checkToken_(token) {
  if (!token || token !== prop_('UPLOAD_TOKEN')) throw new Error('Unauthorized');
}

// 檔名只保留安全字元（分校、測驗等完整資訊在 .meta.json）
function safe_(s) {
  return String(s || '').replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 60);
}

function filesByName_(folder) {
  const map = {};
  const it = folder.getFiles();
  while (it.hasNext()) {
    const f = it.next();
    map[f.getName()] = f;
  }
  return map;
}

function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents);
    checkToken_(body.token);

    if (body.action === 'upload') {
      ['module', 'exam', 'branch', 'subject', 'fileName', 'fileBase64'].forEach(function (k) {
        if (!body[k]) throw new Error('缺少欄位：' + k);
      });
      const bytes = Utilities.base64Decode(body.fileBase64);
      if (bytes.length > MAX_BYTES) throw new Error('檔案超過 30 MB');
      if (String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]) !== '%PDF') throw new Error('不是 PDF 檔');

      const ts = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMdd_HHmmss');
      const rand = Utilities.getUuid().slice(0, 6);
      const base = [safe_(body.branch), safe_(body.exam), safe_(body.subject), ts, rand].join('__');
      const folder = DriveApp.getFolderById(prop_('PENDING_FOLDER_ID'));
      folder.createFile(Utilities.newBlob(bytes, 'application/pdf', base + '.pdf'));
      const meta = {
        base: base,
        module: body.module,
        exam: body.exam,
        branch: body.branch,        // 上傳分校（系統內完整名稱，例：學築文理 五福校）
        subject: body.subject,
        originalFilename: String(body.fileName).slice(0, 200),
        fileSize: bytes.length,
        uploadedAt: new Date().toISOString(),
        rosterNames: Array.isArray(body.rosterNames) ? body.rosterNames.slice(0, 500) : []
      };
      folder.createFile(base + '.meta.json', JSON.stringify(meta, null, 2), 'application/json');
      return json_({ ok: true, base: base });
    }

    if (body.action === 'markImported') {
      if (!body.base) throw new Error('缺少 base');
      const results = DriveApp.getFolderById(prop_('RESULTS_FOLDER_ID'));
      const name = body.base + '.imported.json';
      const existing = results.getFilesByName(name);
      while (existing.hasNext()) existing.next().setTrashed(true); // 重新匯入時只保留最新一筆（本程式建立的檔案）
      results.createFile(name, JSON.stringify({ importedAt: new Date().toISOString(), imported: body.imported || 0, problems: body.problems || [] }), 'application/json');
      return json_({ ok: true });
    }

    throw new Error('unknown action');
  } catch (err) {
    return json_({ ok: false, error: String(err && err.message || err) });
  }
}

// GET ?action=download&token=…&base=…&part=0  → 分段下載待閱卷 PDF（給閱卷 Agent；雲端硬碟連接器只能下載 10 MB 以內的檔案）
// 每段 4 MB 原始資料（Base64 後約 5.3 MB），回傳 { ok, size, parts, part, data }
function download_(p) {
  const name = String(p.base || '') + '.pdf';
  const it = DriveApp.getFolderById(prop_('PENDING_FOLDER_ID')).getFilesByName(name);
  if (!it.hasNext()) throw new Error('找不到 ' + name);
  const bytes = it.next().getBlob().getBytes();
  const CHUNK = 4 * 1024 * 1024;
  const parts = Math.max(1, Math.ceil(bytes.length / CHUNK));
  const part = Math.min(Math.max(0, Number(p.part) || 0), parts - 1);
  const slice = bytes.slice(part * CHUNK, Math.min(bytes.length, (part + 1) * CHUNK));
  return json_({ ok: true, size: bytes.length, parts: parts, part: part, data: Utilities.base64Encode(slice) });
}

// GET ?action=list&token=…&module=…&exam=…&branch=…  → 該分校、該測驗的上傳紀錄與批改結果
function doGet(e) {
  try {
    const p = e.parameter || {};
    checkToken_(p.token);
    if (p.action === 'download') return download_(p);
    if (p.action !== 'list') throw new Error('unknown action');
    const pending = filesByName_(DriveApp.getFolderById(prop_('PENDING_FOLDER_ID')));
    const results = filesByName_(DriveApp.getFolderById(prop_('RESULTS_FOLDER_ID')));
    const readJson = function (f) { try { return JSON.parse(f.getBlob().getDataAsString('UTF-8')); } catch (x) { return null; } };

    const uploads = [];
    Object.keys(pending).forEach(function (name) {
      if (!/\.meta\.json$/.test(name)) return;
      const meta = readJson(pending[name]);
      if (!meta || meta.module !== p.module || meta.exam !== p.exam || meta.branch !== p.branch) return;
      const b = meta.base;
      const item = {
        base: b, subject: meta.subject, originalFilename: meta.originalFilename, fileSize: meta.fileSize,
        uploadedAt: meta.uploadedAt, hasPdf: !!pending[b + '.pdf'], status: 'pending'
      };
      if (results[b + '.claim.json']) { item.status = 'processing'; item.claim = readJson(results[b + '.claim.json']); }
      if (results[b + '.error.txt']) { item.status = 'failed'; item.error = results[b + '.error.txt'].getBlob().getDataAsString('UTF-8').slice(0, 1000); }
      if (results[b + '.results.json']) { item.status = 'graded'; item.results = readJson(results[b + '.results.json']); item.gradedAt = results[b + '.results.json'].getDateCreated().toISOString(); }
      if (results[b + '.imported.json']) { item.status = 'imported'; item.imported = readJson(results[b + '.imported.json']); }
      uploads.push(item);
    });
    uploads.sort(function (a, b) { return a.uploadedAt < b.uploadedAt ? 1 : -1; });
    return json_({ ok: true, uploads: uploads });
  } catch (err) {
    return json_({ ok: false, error: String(err && err.message || err) });
  }
}
