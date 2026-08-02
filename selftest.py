# -*- coding: utf-8 -*-
"""بررسی صحت بانک سوالات و منطق کوییز — بدون نیاز به اتصال تلگرام.
اجرا:  python selftest.py
"""
import random

from bot import CAT_LABELS, build_q, fa, level_of, pick_questions
from questions import QUESTIONS


def main() -> None:
    total = 0
    for level, qs in QUESTIONS.items():
        texts = [q["q"] for q in qs]
        assert len(texts) == len(set(texts)), f"سوال تکراری در سطح {level}"
        for q in qs:
            assert len(q["options"]) == 4, f"تعداد گزینه‌ها نادرست: {q['q']}"
            assert 0 <= q["correct"] <= 3, f"ایندکس جواب نادرست: {q['q']}"
            assert q["cat"] in CAT_LABELS, f"دسته‌بندی نامعتبر: {q['q']}"
            assert q["options"][q["correct"]].strip(), f"جواب صحیح خالی است: {q['q']}"
            assert len({o.strip() for o in q["options"]}) == 4, f"گزینه تکراری: {q['q']}"
        total += len(qs)
        print(f"✅ {level}: {len(qs)} سوال")

    # شبیه‌سازی انتخاب سوال برای هر سطح
    random.seed(7)
    for diff in ("easy", "medium", "hard", "mix"):
        qs = pick_questions(diff, 5)
        assert len(qs) == 5
        for q in qs:
            assert len(q["opts"]) == 4 and 0 <= q["correct"] <= 3
    print("✅ شبیه‌سازی انتخاب سوال: موفق")

    # بررسی جابه‌جایی گزینه‌ها: جواب صحیح باید همان گزینه‌ی اصلی بماند
    q0 = QUESTIONS["easy"][0]
    bq = build_q(q0)
    assert bq["opts"][bq["correct"]] == q0["options"][q0["correct"]]
    print("✅ جابه‌جایی گزینه‌ها: موفق")

    print(f"\n🎉 جمع کل سوالات: {total}")
    print("نمونه‌ی ارقام فارسی:", fa(12345))

    # سیستم امتیاز و لول: ۱۵ امتیاز هر جواب درست، لول = امتیاز ÷ ۱۰۰
    assert level_of(0) == 0 and level_of(99) == 0
    assert level_of(100) == 1 and level_of(199) == 1
    assert level_of(200) == 2 and level_of(300) == 3
    pts = 0
    for _ in range(7):  # ۷ جواب درست = ۱۰۵ امتیاز = لول ۱
        pts += 15
    assert pts == 105 and level_of(pts) == 1
    print("✅ سیستم امتیاز/لول: موفق (هر جواب درست ۱۵ امتیاز؛ ۱۰۰→لول ۱، ۲۰۰→لول ۲، ۳۰۰→لول ۳)")


if __name__ == "__main__":
    main()
