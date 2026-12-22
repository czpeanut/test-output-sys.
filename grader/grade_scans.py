#!/usr/bin/env python3
"""
學築盃／模擬考 掃描答案卷自動閱卷程式
- 直接讀取上層目錄的 quizData.js 作為標準答案與級距唯一來源
- 使用 pdftoppm 將掃描 PDF 轉為每份考卷影像（國語/數學 1 頁/人；英語 2 頁/人）
- 透過 Gemini Vision API 辨識手寫姓名、選擇題、數學填充（含單位自動正規化）與英文翻譯建議分
- 輸出 Excel 相容 CSV (results.csv) 與結構化 JSON (results.json)
"""

import argparse
import base64
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_QUIZ_DATA = Path(__file__).resolve().parent.parent / "quizData.js"

UNIT_PATTERN = re.compile(
    r"(平方公尺|平方公分|平方公里|立方公分|立方公尺|分鐘後|分鐘|小時|公升|毫升|公斤|公克|公尺|公分|公里|"
    r"m\^?2|cm\^?2|km\^?2|m²|cm²|min後|min|sec|hr|kg|km|cm|ml|g|m|l|s|"
    r"包|根|秒|段|元|輛|盞|題|支|枝|張|條|個|本|位|顆|只|隻|倍|度|分|時|後)+$",
    re.IGNORECASE,
)


def load_quiz_data(quiz_js_path: Path) -> dict:
    """使用 Node.js 安全載入 quizData.js 內的 allGradeData"""
    script = (
        f'const fs=require("fs"),vm=require("vm");'
        f'const code=fs.readFileSync({json.dumps(str(quiz_js_path))},"utf8");'
        f'const ctx={{document:{{addEventListener:()=>{{}}}},window:{{}}}};'
        f'ctx.window=ctx;vm.createContext(ctx);vm.runInContext(code,ctx);'
        f'console.log(JSON.stringify(vm.runInContext("allGradeData",ctx)));'
    )
    out = subprocess.check_output(["node", "-e", script], text=True)
    return json.loads(out)


# 數字（整數／小數／分數／帶分數）後面接的純文字單位
NUMBER_THEN_TEXT = re.compile(r"^(\d+(?:\.\d+)?(?: \d+/\d+|/\d+)?)\s*([^\d\s/:.].*)$")


def strip_trailing_unit_text(s: str) -> str:
    """「6人」「3次」「91枚」「5個面」「68m/min」→ 只留數字；剩下的文字若還含數字（m^2 的次方除外）則不動，避免把算式誤判成答案"""
    m = NUMBER_THEN_TEXT.match(s)
    if not m:
        return s
    rest = re.sub(r"\^[23]|[²³]", "", m.group(2))
    if re.search(r"\d", rest):
        return s
    return m.group(1)


def normalize_math_answer(raw: str) -> str:
    """正規化學生手寫數學填充答案（支援去單位、全形轉半形、時間與帶分數）"""
    if not raw:
        return ""
    s = str(raw).strip()
    # 全形轉半形
    out_chars = []
    for ch in s:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out_chars.append(chr(code - 0xFEE0))
        elif ch == "\u3000":
            out_chars.append(" ")
        else:
            out_chars.append(ch)
    s = "".join(out_chars).strip()
    # 移除常見前導詞（如 "每分鐘"、"約"、"共"）
    s = re.sub(r"^(每分鐘|大約|約|共|剩|還剩)\s*", "", s)
    # 帶分數「1又13/24」->「1 13/24」
    s = s.replace("又", " ")
    # 中文時間「9時12分」->「9:12」
    m_zh_time = re.match(r"^0?(\d{1,2})\s*[時點]\s*(\d{1,2})\s*分?$", s)
    if m_zh_time:
        return f"{int(m_zh_time.group(1))}:{int(m_zh_time.group(2)):02d}"
    # 英文時間「9hr12min」「9h12m」->「9:12」
    m_en_time = re.match(r"^0?(\d{1,2})\s*(?:hrs?|h)\s*(\d{1,2})\s*(?:mins?|m)?$", s, re.IGNORECASE)
    if m_en_time:
        return f"{int(m_en_time.group(1))}:{int(m_en_time.group(2)):02d}"
    # 剝除尾端單位（可能重複兩層，例如 "min後"）
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(2):
        s_stripped = UNIT_PATTERN.sub("", s).strip()
        if s_stripped == s:
            break
        s = s_stripped
    # 移除斜線與冒號兩側空白
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"\s*:\s*", ":", s)
    s = re.sub(r"\s+", " ", s).strip()
    # 單位清單沒列到的量詞（如 人、次、枚、個面）：數字後面只剩文字、不含其他數字時，視為單位一律剝除
    s = strip_trailing_unit_text(s)
    # 時間前導零正規化 09:12 -> 9:12
    m_time = re.match(r"^0?(\d{1,2}):(\d{2})$", s)
    if m_time:
        return f"{int(m_time.group(1))}:{m_time.group(2)}"
    return s.upper()


def is_math_correct(student_raw: str, expected: str) -> bool:
    a = normalize_math_answer(student_raw)
    b = normalize_math_answer(expected)
    return bool(a and b and a == b)



NEAREST_CHOICE_MAP = {
    "P": "D",
    "O": "D",
    "0": "D",
    "Q": "D",
    "F": "B",
    "E": "B",
    "8": "B",
    "R": "B",
    "G": "C",
    "L": "C",
    "4": "A",
}


def coerce_choice_option(raw: str, valid_options: tuple[str, ...] = ("A", "B", "C", "D")) -> str:
    """將手寫單選辨識結果約束在合法選項內，避免出現 P/F 等不可能的字母"""
    if not raw:
        return ""
    ch = str(raw).strip().upper()
    if len(ch) > 1:
        # 若有多字元，優先取最後一個合法選項（塗改後重寫通常寫在右側）
        for c in reversed(ch):
            if c in valid_options:
                return c
        ch = ch[-1]
    if ch in valid_options:
        return ch
    mapped = NEAREST_CHOICE_MAP.get(ch, "")
    return mapped if mapped in valid_options else ""


def reconcile_student_names(records: list[dict], reference_names: list[str] | None = None) -> list[dict]:
    """跨科／名單模糊比對：若姓名與已知標準名單僅差 1 字（如 林旭勳 vs 林昶勳），自動校正"""
    from difflib import SequenceMatcher
    pool = list(dict.fromkeys(reference_names or []))
    if not pool:
        return records
    for rec in records:
        name = (rec.get("student_name") or "").strip()
        if not name or name in pool:
            continue
        best_match = None
        best_ratio = 0.0
        for cand in pool:
            if len(cand) == len(name):
                ratio = SequenceMatcher(None, name, cand).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_match = cand
        if best_match and best_ratio >= 0.65:
            rec["student_name"] = best_match
    return records

def compute_grade_band(grade_cfg: dict, subject: str, correct_count: int, total_score: float) -> str:
    bands = grade_cfg.get("gradeBands", {}).get(subject)
    if not bands:
        return "—"
    mode = bands.get("mode", "correct") if isinstance(bands, dict) else "correct"
    thresholds = bands.get("thresholds", bands) if isinstance(bands, dict) else bands
    val = total_score if mode == "score" else correct_count
    for tier in ["A++", "A+", "A", "B++", "B+", "B"]:
        if tier in thresholds and val >= float(thresholds[tier]):
            return tier
    return "C"


def pdf_to_pngs(pdf_path: Path, out_dir: Path, dpi: int = 200) -> list[Path]:
    prefix = out_dir / "page"
    subprocess.run(
        ["pdftoppm", "-png", "-r", str(dpi), str(pdf_path), str(prefix)],
        check=True,
    )
    return sorted(out_dir.glob("page-*.png"))


def build_vision_prompt(subject: str, num_questions: int, has_translation: bool, is_fill: bool) -> str:
    if is_fill:
        ans_desc = (
            f"1 到 {num_questions} 題為手寫數學填充題（可能包含分數如 2/5、帶分數、小數、時間如 09:12，以及學生手寫的單位如 公尺/包/分鐘）。"
            "請忠實轉錄學生手寫的內容，分數請用 a/b 表示，帶分數請用 '整數 分子/分母' 表示，空白請填 ''。"
        )
    else:
        ans_desc = (
            f"1 到 {num_questions} 題為手寫單選題，合法選項嚴格僅限 A、B、C、D（絕不可回傳 P、F 等非選項字母）。"
            "若字跡看似 P 請依筆畫歸為最接近的 D，看似 F 請歸為最接近的 B；"
            "塗改／劃掉重寫屬於正常作答，不因塗改扣分或標記低信心，請直接回傳最終保留的清楚選項；僅在完全空白時填 ''。"
        )
    trans_desc = ""
    if has_translation:
        trans_desc = (
            "\n另外第 2 頁下方有 6 題手寫中翻英翻譯題，請同時轉錄 6 題學生作答文字到 translation_texts 陣列（長度 6），"
            "並以英文文法與語意完整性給出建議總分 translation_suggested_score（0 到 6 分，每題最多 1 分，可給 0.5 分）。"
        )
    return (
        f"你是一位嚴謹的台灣學校閱卷助理。這是一份「{subject}」學生手寫答案卷掃描圖。\n"
        f"請辨識：\n"
        f"1. student_name：上方「姓名：」欄位的手寫中文姓名（若無法辨識請填 '未辨識'）。\n"
        f"2. answers：長度為 {num_questions} 的字串陣列，依序對應第 1 題到第 {num_questions} 題。{ans_desc}\n"
        f"3. low_confidence_questions：字跡模糊、塗改或有疑問的題號陣列（整數陣列）。"
        f"{trans_desc}\n"
        "請只回傳純 JSON 物件，不要加 markdown 標記。"
    )


def call_gemini_vision(
    image_paths: list[Path],
    prompt: str,
    api_key: str,
    model: str = "gemini-2.5-flash",
) -> dict:
    parts = [{"text": prompt}]
    for img in image_paths:
        b64 = base64.b64encode(img.read_bytes()).decode("ascii")
        parts.append({"inline_data": {"mime_type": "image/png", "data": b64}})

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.0,
            "response_mime_type": "application/json",
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Gemini API HTTP {e.code}: {err_body}") from e

    text = body["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


def grade_student(
    student_record: dict,
    grade_cfg: dict,
    subject: str,
) -> dict:
    subj_cfg = grade_cfg[subject]
    questions = subj_cfg["questions"]
    is_fill = subj_cfg.get("inputMode") == "fill"
    answers = student_record.get("answers", [])

    correct_count = 0
    raw_score = 0.0
    per_question = []

    for i, q in enumerate(questions):
        stu_ans = answers[i] if i < len(answers) else ""
        if is_fill:
            ok = is_math_correct(stu_ans, q["correct"])
        else:
            stu_ans = coerce_choice_option(stu_ans)
            ok = stu_ans == str(q["correct"]).strip().upper()
        if ok:
            correct_count += 1
            raw_score += float(q["weight"])
        per_question.append(
            {
                "id": q["id"],
                "student": stu_ans,
                "correct": q["correct"],
                "is_correct": ok,
            }
        )

    non_choice_score = student_record.get("translation_suggested_score")
    wc = subj_cfg.get("weightedConfig")
    if wc and len(questions) > 0:
        nc_val = float(non_choice_score) if non_choice_score is not None else 0.0
        total_score = round(
            (correct_count / len(questions)) * wc["choiceWeight"]
            + (nc_val / wc["nonChoiceMax"]) * wc["nonChoiceWeight"],
            1,
        )
    else:
        total_score = round(raw_score, 1)

    grade_band = compute_grade_band(grade_cfg, subject, correct_count, total_score)
    low_conf = student_record.get("low_confidence_questions", [])
    needs_review = bool(low_conf) or bool(subj_cfg.get("nonChoice")) or (student_record.get("student_name") in ("", "未辨識"))

    return {
        "branch": student_record.get("branch", ""),
        "student_name": student_record.get("student_name", "未辨識"),
        "grade": student_record.get("grade_name", ""),
        "subject": subject,
        "correct_count": correct_count,
        "total_questions": len(questions),
        "non_choice_score": non_choice_score,
        "total_score": total_score,
        "grade_band": grade_band,
        "low_confidence_questions": low_conf,
        "needs_review": needs_review,
        "per_question": per_question,
        "translation_texts": student_record.get("translation_texts", []),
    }


def export_outputs(results: list[dict], out_dir: Path, subject: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{subject}_閱卷結果.csv"
    json_path = out_dir / f"{subject}_閱卷結果.json"

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["頁次/份數", "分校", "學生姓名", "科目", "答對題數", "總題數", "翻譯/非選建議分", "換算總分", "會考等級", "需人工複核", "低信心題號"])
        for idx, r in enumerate(results, 1):
            writer.writerow([
                idx,
                r.get("branch", ""),
                r["student_name"],
                r["subject"],
                r["correct_count"],
                r["total_questions"],
                r["non_choice_score"] if r["non_choice_score"] is not None else "",
                r["total_score"],
                r["grade_band"],
                "是" if r["needs_review"] else "否",
                ",".join(map(str, r["low_confidence_questions"])),
            ])

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    return csv_path, json_path


def main():
    parser = argparse.ArgumentParser(description="學築盃掃描答案卷自動閱卷程式")
    parser.add_argument("--pdf", required=True, help="掃描答案卷 PDF 路徑")
    parser.add_argument("--grade", default="2026學築盃學力競賽(小六)", help="對應 quizData.js 的測驗名稱")
    parser.add_argument("--subject", required=True, choices=["國語", "英語", "數學"], help="科目")
    parser.add_argument("--pages-per-student", type=int, default=0, help="每位學生頁數（預設：英語=2，國/數=1）")
    parser.add_argument("--dpi", type=int, default=200, help="PDF 轉圖解析度")
    parser.add_argument("--branch", default="", help="分校名稱（例如：道明校）")
    parser.add_argument("--out", default="./grader_output", help="輸出資料夾")
    parser.add_argument("--model", default="gemini-2.5-flash", help="Gemini 視覺模型名稱")
    parser.add_argument("--quiz-data", default=str(DEFAULT_QUIZ_DATA), help="quizData.js 路徑")
    parser.add_argument("--dry-run", action="store_true", help="僅切頁與檢查結構，不呼叫 Gemini API")
    args = parser.parse_args()

    all_data = load_quiz_data(Path(args.quiz_data))
    if args.grade not in all_data:
        sys.exit(f"找不到測驗項目：{args.grade}，可用項目：{list(all_data.keys())}")
    grade_cfg = all_data[args.grade]
    subj_cfg = grade_cfg[args.subject]

    pps = args.pages_per_student or (2 if args.subject == "英語" else 1)
    is_fill = subj_cfg.get("inputMode") == "fill"
    has_trans = bool(subj_cfg.get("nonChoice"))
    num_q = len(subj_cfg["questions"])

    with tempfile.TemporaryDirectory() as tmp:
        imgs = pdf_to_pngs(Path(args.pdf), Path(tmp), dpi=args.dpi)
        if len(imgs) % pps != 0:
            print(f"[警告] 總頁數 {len(imgs)} 無法被每位學生頁數 {pps} 整除！", file=sys.stderr)
        students_batches = [imgs[i:i + pps] for i in range(0, len(imgs), pps)]
        print(f"已切割 {len(imgs)} 頁 -> 共 {len(students_batches)} 位學生（{args.grade} / {args.subject}）")

        if args.dry_run:
            print("Dry-run 模式完成，未呼叫視覺 API。")
            return

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            sys.exit("錯誤：請先設定環境變數 GEMINI_API_KEY 再執行正式閱卷（或加上 --dry-run 測試切頁）。")

        prompt = build_vision_prompt(args.subject, num_q, has_trans, is_fill)
        results = []
        for idx, batch in enumerate(students_batches, 1):
            print(f"[{idx}/{len(students_batches)}] 辨識中: {[p.name for p in batch]} ...")
            parsed = call_gemini_vision(batch, prompt, api_key, model=args.model)
            parsed["grade_name"] = args.grade
            parsed["branch"] = args.branch
            results.append(grade_student(parsed, grade_cfg, args.subject))

        csv_p, json_p = export_outputs(results, Path(args.out), args.subject)
        print(f"閱卷完成！輸出：\n  CSV : {csv_p}\n  JSON: {json_p}")


if __name__ == "__main__":
    main()
