#!/usr/bin/env python3
"""
上傳前檢查 {base}.results.json：格式、題數、選項、姓名、翻譯分是否符合成績單系統的匯入規則。
用法：python3 grader/verify_results.py --meta {base}.meta.json --results {base}.results.json
全部通過才回傳 0；有任何「錯誤」回傳 1（請修正後再上傳）。「提醒」不會擋上傳，但會顯示在分校頁面的需複核名單。
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_scans as gs  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="上傳前檢查 results.json")
    p.add_argument("--meta", required=True)
    p.add_argument("--results", required=True)
    args = p.parse_args()

    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    try:
        results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[錯誤] results.json 不是合法 JSON：{e}")
        return 1
    errors, warns = [], []
    all_data = gs.load_quiz_data(gs.DEFAULT_QUIZ_DATA)
    exam, subject = meta.get("exam"), meta.get("subject")
    if exam not in all_data or subject not in all_data[exam]:
        print(f"[錯誤] 題庫沒有 {exam} / {subject}")
        return 1
    cfg = all_data[exam][subject]
    n = len(cfg["questions"])
    is_fill = cfg.get("inputMode") == "fill"
    has_nc = bool(cfg.get("nonChoice"))

    if not isinstance(results, list) or not results:
        print("[錯誤] results.json 必須是至少一筆的陣列")
        return 1
    names = set()
    roster = set(meta.get("rosterNames") or [])
    for i, r in enumerate(results, 1):
        who = f"第 {i} 位"
        name = str(r.get("student_name") or "").strip()
        if not name or name == "未辨識":
            warns.append(f"{who}：姓名無法辨識，系統不會匯入這位（請老師人工登記）")
        else:
            who = f"第 {i} 位「{name}」"
            if name in names:
                errors.append(f"{who}：姓名重複（同一份 PDF 不應有同名兩份）")
            names.add(name)
            if roster and name not in roster:
                warns.append(f"{who}：不在名冊中，匯入後會成為新學生（請確認姓名沒有辨識錯字）")
        pq = r.get("per_question")
        if not isinstance(pq, list) or len(pq) != n:
            errors.append(f"{who}：per_question 應有 {n} 題，實際 {len(pq) if isinstance(pq, list) else '無'}")
            continue
        ids = sorted(int(q.get("id", 0)) for q in pq)
        if ids != list(range(1, n + 1)):
            errors.append(f"{who}：題號應為 1～{n}")
        for q in pq:
            a = str(q.get("student") or "").strip()
            if not is_fill and a and a.upper() not in ("A", "B", "C", "D"):
                errors.append(f"{who} 第 {q.get('id')} 題：選項「{a}」不是 A～D")
            if is_fill and len(a) > 20:
                errors.append(f"{who} 第 {q.get('id')} 題：作答超過 20 字（請只抄答案，不抄算式）")
        if has_nc:
            sc = r.get("non_choice_score")
            if not isinstance(sc, (int, float)) or sc < 0 or sc > 6 or (sc * 2) != int(sc * 2):
                errors.append(f"{who}：英語翻譯分 non_choice_score 必須是 0～6、間隔 0.5（目前：{sc}）")
        blanks = sum(1 for q in pq if not str(q.get("student") or "").strip())
        if blanks == n:
            warns.append(f"{who}：整份空白，請確認不是掃描漏頁或頁序錯位")
        if r.get("needs_review"):
            low = r.get("low_confidence_questions") or []
            warns.append(f"{who}：標記需複核" + (f"（第 {', '.join(map(str, low))} 題）" if low else ""))

    for w in warns:
        print(f"[提醒] {w}")
    for e in errors:
        print(f"[錯誤] {e}")
    print(f"共 {len(results)} 位，錯誤 {len(errors)} 項，提醒 {len(warns)} 項 → {'可以上傳' if not errors else '請修正後再上傳'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
