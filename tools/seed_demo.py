"""LOCAL DEMO ONLY - never run on the production server.

Creates 10 mock keys, 3 students, and fake results so one student has
all 10 mocks (with one missed) - use it to check the progress block (step 3.4).

    python3 tools/seed_demo.py
"""
import json
import random

import _path  # noqa: F401
import settings
import storage

SKILLS = ["Inference", "Main idea", "Vocabulary in context", "Fractions",
          "Ratios", "Word problems", "Patterns", "Spatial reasoning", "Analogies"]


def main() -> None:
    tips = storage.load_skills()
    for s in SKILLS:
        tips.setdefault(s, f"Practise 10 {s.lower()} questions a week and review every mistake.")
    settings.SKILLS_FILE.write_text(json.dumps(tips, indent=2))
    skills = list(storage.load_skills())
    for n in range(1, 11):
        rnd = random.Random(n)
        key = {"test_id": f"mock_test_{n}", "title": f"Mock {n}", "date": f"2027-01-{n * 2:02d}",
               "sections": {s["code"]: [{"q": q, "answer": rnd.choice(settings.OPTIONS),
                                         "skill": rnd.choice(skills)}
                                        for q in range(1, settings.QUESTIONS_PER_SECTION + 1)]
                            for s in settings.SECTIONS}}
        (settings.KEYS_DIR / f"mock_test_{n}.json").write_text(json.dumps(key, indent=1))

    storage.save_students({
        "100001": {"student_id": "100001", "name": "Aarav Demo-Longname Sharma", "parent_email": "parent1@example.com", "batch": "Sat AM", "opt_out": ""},
        "100002": {"student_id": "100002", "name": "Mia Demo", "parent_email": "parent2@example.com", "batch": "Sat AM", "opt_out": ""},
        "100003": {"student_id": "100003", "name": "Opted Out", "parent_email": "parent3@example.com", "batch": "Sun PM", "opt_out": "yes"},
    })

    rnd = random.Random(42)
    for n in range(1, 11):
        if n == 4:
            continue  # missed mock -> must show as a gap, not zero
        key = storage.load_key(f"mock_test_{n}")
        skill_rate = 0.45 + n * 0.04
        qs = {}
        for code, items in key["sections"].items():
            for it in items:
                ans = it["answer"] if rnd.random() < skill_rate else rnd.choice(settings.OPTIONS)
                qs[f"{code}{it['q']}"] = {"answer": ans, "flagged": False, "reason": "", "fills": {}}
        storage.save_result({"upload_id": f"demo-{n}", "test_id": key["test_id"],
                             "created_at": f"{key['date']}T10:00:00+00:00", "student_id": "100001",
                             "questions": qs, "overrides": {}, "status": "Ready", "error": None})
    print("demo data created: 10 keys, 3 students, 9 results for 100001")


if __name__ == "__main__":
    main()
