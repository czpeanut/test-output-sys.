#!/usr/bin/env python3
"""
答案卷上傳管線：批改一份從雲端硬碟「01_待閱卷」下載的答案卷，產出「{base}.results.json」。

兩種用法（輸出格式相同，都是 grade_scans 的 results.json 陣列，可直接上傳到「02_閱卷結果」）：

1) 全自動（需要 GEMINI_API_KEY）：
   python3 grader/pipeline_grade.py --pdf {base}.pdf --meta {base}.meta.json --out {base}.results.json

2) Agent 自己看卷：Agent 讀完 PDF 後，把每位學生的原始作答寫成 JSON，再交給本程式批改：
   python3 grader/pipeline_grade.py --meta {base}.meta.json --answers raw.json --out {base}.results.json
   raw.json 格式（依 PDF 頁序，每位學生一筆）：
   [
     {"student_name": "王小明",
      "answers": ["B", "D", "", ...],              # 國語／英語：選項字母，空白題填 ""
                                                   # 數學：照抄手寫內容（含單位也沒關係），例 "6包"、"1 13/24"、"9:12"
      "translation_suggested_score": 4.5,          # 只有英語：翻譯題建議分 0～6（可 0.5）
      "low_confidence_questions": [12],            # 看不清楚的題號（沒有就給 []）
      "review_notes": ["姓名字跡潦草，推測為「王小明」"]}  # 選填：請分校確認的事項，會列在分校頁面
   ]

批改規則、數學單位處理與成績單系統一致；姓名會依 .meta.json 內的名冊（rosterNames）校正一字之差。
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_scans as gs  # noqa: E402


def grade_records(records: list[dict], meta: dict) -> list[dict]:
    all_data = gs.load_quiz_data(gs.DEFAULT_QUIZ_DATA)
    exam, subject = meta["exam"], meta["subject"]
    if exam not in all_data:
        raise SystemExit(f"quizData.js 沒有測驗項目：{exam}")
    grade_cfg = all_data[exam]
    if subject not in grade_cfg:
        raise SystemExit(f"{exam} 沒有科目：{subject}")
    num_q = len(grade_cfg[subject]["questions"])
    results = []
    for i, rec in enumerate(records, 1):
        answers = list(rec.get("answers") or [])
        if len(answers) != num_q:
            raise SystemExit(f"第 {i} 位（{rec.get('student_name', '?')}）作答數 {len(answers)} 題，應為 {num_q} 題")
        rec = {**rec, "answers": answers, "grade_name": exam, "branch": meta.get("branch", "")}
        graded = gs.grade_student(rec, grade_cfg, subject)
        notes = [str(n).strip() for n in (rec.get("review_notes") or []) if str(n).strip()]
        if notes:  # 待分校確認的事項（姓名辨識、塗改、與老師手寫分數不同等），會顯示在分校頁面
            graded["review_notes"] = notes
            graded["needs_review"] = True
        results.append(graded)
    return gs.reconcile_student_names(results, meta.get("rosterNames") or [])


def recognize_pdf(pdf: Path, meta: dict, model: str, dpi: int) -> list[dict]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("未設定 GEMINI_API_KEY：請改用 --answers（Agent 自行看卷）")
    all_data = gs.load_quiz_data(gs.DEFAULT_QUIZ_DATA)
    subj_cfg = all_data[meta["exam"]][meta["subject"]]
    pps = 2 if meta["subject"] == "英語" else 1
    prompt = gs.build_vision_prompt(meta["subject"], len(subj_cfg["questions"]), bool(subj_cfg.get("nonChoice")), subj_cfg.get("inputMode") == "fill")
    with tempfile.TemporaryDirectory() as tmp:
        imgs = gs.pdf_to_pngs(pdf, Path(tmp), dpi=dpi)
        if not imgs or len(imgs) % pps:
            raise SystemExit(f"總頁數 {len(imgs)} 不是每人 {pps} 頁的倍數，請在 02_閱卷結果 寫入 {meta['base']}.error.txt 說明")
        return [gs.call_gemini_vision(imgs[i:i + pps], prompt, api_key, model=model) for i in range(0, len(imgs), pps)]


def main() -> None:
    p = argparse.ArgumentParser(description="答案卷上傳管線：批改一份答案卷")
    p.add_argument("--meta", required=True, help="{base}.meta.json")
    p.add_argument("--pdf", help="{base}.pdf（全自動辨識時需要）")
    p.add_argument("--answers", help="Agent 自行看卷產生的原始作答 JSON")
    p.add_argument("--out", required=True, help="輸出 {base}.results.json")
    p.add_argument("--model", default="gemini-2.5-flash")
    p.add_argument("--dpi", type=int, default=200)
    args = p.parse_args()

    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    if args.answers:
        records = json.loads(Path(args.answers).read_text(encoding="utf-8"))
    elif args.pdf:
        records = recognize_pdf(Path(args.pdf), meta, args.model, args.dpi)
    else:
        raise SystemExit("請提供 --pdf（全自動）或 --answers（Agent 看卷）")

    results = grade_records(records, meta)
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    review = sum(1 for r in results if r["needs_review"])
    print(f"{meta['branch']} {meta['exam']} {meta['subject']}：{len(results)} 位學生，{review} 位需複核 → {args.out}")


if __name__ == "__main__":
    main()
