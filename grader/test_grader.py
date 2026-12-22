#!/usr/bin/env python3
"""
自動化測試：
1. 驗證 quizData.js 載入正常
2. 驗證從實際掃描數學答案卷中觀察到的各種「帶單位／時間／分數」寫法正規化
3. 驗證 國語、英語、數學 計分與級距輸出 + CSV/JSON 匯出
4. 驗證實際上傳的三份掃描 PDF 切頁數（國文 18 頁=18人、英文 38 頁=19人、數學 19 頁=19人）
"""

import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_scans as gs


def test_math_normalization():
    cases = [
        ("2/5", "2/5", True),
        ("6包", "6", True),
        ("12 min後", "12", True),
        ("12分鐘後", "12", True),
        ("12分鐘", "12", True),
        ("1260公尺", "1260", True),
        ("1260 m", "1260", True),
        ("46根", "46", True),
        ("200秒", "200", True),
        ("49.12公分", "49.12", True),
        ("187.92 公尺", "187.92", True),
        ("5段", "5", True),
        ("9:12", "09:12", True),
        ("9時12分", "09:12", True),
        ("9hr12min", "09:12", True),
        ("9h12m", "09:12", True),
        ("10時12分", "09:12", False),
        ("0.4公升", "0.4", True),
        ("0.4 L", "0.4", True),
        ("62元", "62", True),
        ("0.1 m", "0.1", True),
        ("0.628 m²", "0.628", True),
        ("0.628平方公尺", "0.628", True),
        ("38輛", "38", True),
        ("每分鐘 90 公尺", "90", True),
        ("6盞", "6", True),
        ("11題", "11", True),
        ("19支", "19", True),
        ("2公尺", "2", True),
        ("31.4 m^2", "31.4", True),
        ("1/8 kg", "1/8", True),
        ("501元", "501", True),
        ("36公升", "36", True),
        ("1又13/24", "1 13/24", True),
        ("0.4", "2/5", False),  # 原卷要求最簡分數，未化簡不應誤判通過
        # 五福校實際卷面：單位清單沒列到的量詞也要剝除
        ("6人", "6", True),
        ("3次", "3", True),
        ("91枚", "91", True),
        ("5個面", "5", True),
        ("20個", "20", True),
        ("68m/min", "68", True),
        ("4 4/5公斤", "4 4/5", True),
        ("60cm^2", "60", True),
        # 不可放寬的情況
        ("80個", "8", False),
        ("0.80", "8", False),
        ("2:5", "2/5", False),
        ("0.2/0.5", "2/5", False),
        ("(38+62)*26", "2600", False),
        ("2.13公里", "2.1", False),
        ("1 26/48", "1 13/24", False),
        ("10時12分", "09:12", False),
    ]
    for stu, exp, expected_ok in cases:
        got = gs.is_math_correct(stu, exp)
        assert got == expected_ok, f"Failed: {stu!r} vs {exp!r} -> {got} (expected {expected_ok})"
    print(f"[PASS] test_math_normalization ({len(cases)} cases)")


def test_grading_and_export():
    all_data = gs.load_quiz_data(gs.DEFAULT_QUIZ_DATA)
    grade_name = "2026學築盃學力競賽(小六)"
    cfg = all_data[grade_name]

    # 測試國語滿分
    chi_rec = {
        "student_name": "陳虹羽",
        "grade_name": grade_name,
        "answers": [q["correct"] for q in cfg["國語"]["questions"]],
    }
    res_chi = gs.grade_student(chi_rec, cfg, "國語")
    assert res_chi["total_score"] == 100.0 and res_chi["grade_band"] == "A++"

    # 測試英語 (36 題單選全對 + 翻譯 4.5/6)
    eng_rec = {
        "student_name": "溫珮茹",
        "grade_name": grade_name,
        "answers": [q["correct"] for q in cfg["英語"]["questions"]],
        "translation_suggested_score": 4.5,
    }
    res_eng = gs.grade_student(eng_rec, cfg, "英語")
    assert res_eng["total_score"] == 95.0 and res_eng["grade_band"] == "A++"

    # 測試數學 (含單位手寫)
    math_answers = [q["correct"] for q in cfg["數學"]["questions"]]
    math_answers[1] = "6包"
    math_answers[9] = "9時12分"
    math_answers[13] = "0.628平方公尺"
    math_rec = {
        "student_name": "王小明",
        "grade_name": grade_name,
        "answers": math_answers,
    }
    res_math = gs.grade_student(math_rec, cfg, "數學")
    assert res_math["total_score"] == 100.0 and res_math["grade_band"] == "A++"

    with tempfile.TemporaryDirectory() as tmp:
        csv_p, json_p = gs.export_outputs([res_math], Path(tmp), "數學")
        assert csv_p.exists() and json_p.exists()
    print("[PASS] test_grading_and_export")


def test_real_pdf_splitting():
    base = Path("/home/antigravity/upload/312c1291-97ce-4493-bcaf-628dc98760f7")
    if not base.exists():
        print("[SKIP] test_real_pdf_splitting (upload folder not present)")
        return
    expected = [("國文答案卷.pdf", 18), ("英文答案卷.pdf", 38), ("數學答案卷.pdf", 19)]
    for fn, pages in expected:
        with tempfile.TemporaryDirectory() as tmp:
            imgs = gs.pdf_to_pngs(base / fn, Path(tmp), dpi=72)
            assert len(imgs) == pages, f"{fn}: got {len(imgs)}, expected {pages}"
    print("[PASS] test_real_pdf_splitting (18 + 38 + 19 pages)")


if __name__ == "__main__":
    test_math_normalization()
    test_grading_and_export()
    test_real_pdf_splitting()
    print("ALL GRADER TESTS PASSED")
