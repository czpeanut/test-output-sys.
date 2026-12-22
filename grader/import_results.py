#!/usr/bin/env python3
"""
把批改好的 results.json 直接匯入成績單系統（等同分校頁面按「匯入成績」），並通知 Apps Script 標記已匯入。

  python3 grader/import_results.py --meta {base}.meta.json --results {base}.results.json \
      [--site https://report-card-snowy.vercel.app] [--dry-run]

規則與分校頁面 src/exams/pipeline.ts convertResults 相同：
- 作答取 per_question（依題號），英語帶入翻譯分 non_choice_score
- 姓名空白／「未辨識」、重複姓名的那份不匯入
- 分校已建名冊時，姓名只差一個字的自動改成名冊上的名字；名冊沒有的學生會建立，就讀學校填分校完整名稱
- 已經有這一科成績的學生「不覆蓋」（老師可能已經手動輸入或修改過），列在輸出中
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SITE = "https://report-card-snowy.vercel.app"
MODULE = "xuezhu-cup"


def http_json(url: str, body: dict | None = None, text_plain: bool = False) -> dict:
    data = None
    headers = {"User-Agent": "xuezhu-grader-import"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "text/plain;charset=utf-8" if text_plain else "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code} {url}: {detail}") from None


def convert(results: list, subject: str) -> tuple[list[dict], list[str]]:
    rows, problems, seen = [], [], set()
    for i, r in enumerate(results, 1):
        name = str(r.get("student_name") or "").strip()
        if not name or name == "未辨識":
            problems.append(f"第 {i} 份：姓名無法辨識，未匯入")
            continue
        if name in seen:
            problems.append(f"第 {i} 份：「{name}」重複出現，只匯入第一份")
            continue
        pq = sorted(r.get("per_question") or [], key=lambda q: int(q["id"]))
        answers = [str(q.get("student") or "").strip() for q in pq] if pq else [str(a or "").strip() for a in r.get("answers") or []]
        if subject != "數學":
            answers = [a.upper() for a in answers]
        extra = {}
        if subject == "英語":
            extra["nonChoice"] = float(r.get("non_choice_score") or 0)
        seen.add(name)
        rows.append({"student": name, "answers": answers, "extra": extra})
    return rows, problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--meta", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--site", default=DEFAULT_SITE)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.loads(Path(a.meta).read_text(encoding="utf-8"))
    results = json.loads(Path(a.results).read_text(encoding="utf-8"))
    exam, branch, subject, base = meta["exam"], meta["branch"], meta["subject"], meta["base"]
    q = urllib.parse.urlencode({"module": MODULE, "exam": exam, "branch": branch})

    roster = {s["student"] for s in http_json(f"{a.site}/api/exam/students?{q}").get("students", [])}
    existing = {r["student"] for r in http_json(f"{a.site}/api/exam/answers?{q}").get("rows", []) if r.get("subject") == subject}
    rows, problems = convert(results, subject)

    # 名冊對應：分校已建名冊時，辨識出的姓名若不在名冊上，找名冊中同字數、至少只差一個字、且唯一的名字取代
    renamed = []
    for row in rows:
        name = row["student"]
        if name in roster or not roster:
            continue
        cands = [r for r in roster if len(r) == len(name) and sum(a == b for a, b in zip(r, name)) >= max(1, len(name) - 1)]
        if len(cands) == 1 and cands[0] not in {x["student"] for x in rows}:
            renamed.append(f"{name}→{cands[0]}")
            row["student"] = cands[0]
    if renamed:
        problems.append("依名冊更正姓名：" + "、".join(renamed))

    imported, skipped = [], []
    for row in rows:
        if row["student"] in existing:
            skipped.append(row["student"])
            continue
        if a.dry_run:
            imported.append(row["student"])
            continue
        if row["student"] not in roster:
            http_json(f"{a.site}/api/exam/students", {"module": MODULE, "exam": exam, "branch": branch,
                                                       "student": row["student"], "info": {"school": branch, "examDate": ""}})
        http_json(f"{a.site}/api/exam/answers", {"module": MODULE, "exam": exam, "branch": branch, "student": row["student"],
                                                  "subject": subject, "answers": row["answers"], "extra": row["extra"]})
        imported.append(row["student"])
    if skipped:
        problems.append(f"已有{subject}成績、未覆蓋：{'、'.join(skipped)}")

    if not a.dry_run and imported:
        cfg = http_json(f"{a.site}/api/exam/scan-config")
        if cfg.get("configured"):
            res = http_json(cfg["url"], {"action": "markImported", "token": cfg["token"], "base": base,
                                         "imported": len(imported), "problems": problems}, text_plain=True)
            if not res.get("ok"):
                print(f"[警告] 標記已匯入失敗：{res.get('error')}", file=sys.stderr)

    print(f"{branch} {exam} {subject}：匯入 {len(imported)} 位" + ("（試跑）" if a.dry_run else "")
          + (f"；{'；'.join(problems)}" if problems else ""))


if __name__ == "__main__":
    main()
