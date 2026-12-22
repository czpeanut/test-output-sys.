#!/usr/bin/env python3
"""
產生「學築盃閱卷工具包」：python3 agent-kit/build_kit.py
輸出 agent-kit/dist/學築盃閱卷工具包/ 與 agent-kit/dist/學築盃閱卷工具包.zip，並在工具包內跑自我測試。
題庫（quizData.js）或批改程式（grader/）更新後重新執行即可；標準答案.md 與範例結果會一併重新產生。
"""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent
REPO = KIT.parent
OUT = KIT / "dist" / "學築盃閱卷工具包"
ZIP = KIT / "dist" / "學築盃閱卷工具包.zip"

sys.path.insert(0, str(REPO / "grader"))
import grade_scans as gs  # noqa: E402

DOCS = ["README.md", "AGENT_PROMPT.md", "作業流程.md", "批改標準.md", "檔案格式.md"]
TOOLS = ["grade_scans.py", "pipeline_grade.py", "verify_results.py", "import_results.py", "fetch_pdf.py", "test_grader.py"]


def answer_key_md(data: dict) -> str:
    lines = ["# 標準答案（由 quizData.js 自動產生，請勿手改）", ""]
    for exam in [e for e in data if "學築盃" in e]:
        lines += [f"## {exam}", ""]
        for subject in ["國語", "英語", "數學"]:
            cfg = data[exam][subject]
            qs = cfg["questions"]
            extra = ""
            if cfg.get("weightedConfig"):
                extra = "；總分 = 選擇答對率 × 80 ＋ 翻譯分 ÷ 6 × 20"
            lines += [f"### {subject}（{len(qs)} 題{extra}）", "", "| 題號 | 標準答案 | 配分 | 知識點 |", "|---|---|---|---|"]
            for q in qs:
                lines.append(f"| {q['id']} | {q['correct']} | {q['weight']} | {'、'.join(q['skill'])} |")
            if cfg.get("nonChoice"):
                lines.append("| 翻譯 | 6 題中翻英，每題 0／0.5／1 分（見 批改標準.md） | 0～6 | 翻譯 |")
            lines.append("")
    return "\n".join(lines) + "\n"


def run(cmd: list[str], cwd: Path) -> str:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"失敗：{' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "tools").mkdir(parents=True)
    (OUT / "examples").mkdir()

    for d in DOCS:
        shutil.copy2(KIT / d, OUT / d)
    for t in TOOLS:
        shutil.copy2(REPO / "grader" / t, OUT / "tools" / t)
    shutil.copy2(REPO / "quizData.js", OUT / "quizData.js")  # grade_scans 預設讀 tools/ 的上一層
    for f in (KIT / "examples").iterdir():
        shutil.copy2(f, OUT / "examples" / f.name)

    data = gs.load_quiz_data(REPO / "quizData.js")
    (OUT / "標準答案.md").write_text(answer_key_md(data), encoding="utf-8")
    shutil.copy2(OUT / "標準答案.md", KIT / "標準答案.md")

    # 範例結果：用工具包內的工具實際跑一次（同時驗證工具包可獨立運作）
    ex = OUT / "examples"
    run([sys.executable, "tools/pipeline_grade.py", "--meta", "examples/meta_數學.json", "--answers", "examples/raw_數學.json", "--out", "examples/results_數學.json"], OUT)
    shutil.copy2(ex / "results_數學.json", KIT / "examples" / "results_數學.json")
    print(run([sys.executable, "tools/verify_results.py", "--meta", "examples/meta_數學.json", "--results", "examples/results_數學.json"], OUT).strip())
    print(run([sys.executable, "tools/test_grader.py"], OUT).strip().splitlines()[-1])

    if ZIP.exists():
        ZIP.unlink()
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(OUT.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, Path(OUT.name) / f.relative_to(OUT))
    names = [r["student_name"] for r in json.loads((ex / "results_數學.json").read_text(encoding="utf-8"))]
    print(f"範例批改：{names}")
    print(f"完成：{ZIP}（{ZIP.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
