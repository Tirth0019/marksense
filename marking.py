"""Turn a reader result + answer key into scores and skill gaps."""
from collections import defaultdict

import settings
import storage


def final_answers(result: dict) -> dict[str, str | None]:
    """Reader answers with tutor corrections applied on top."""
    answers = {q: v["answer"] for q, v in result["questions"].items()}
    answers.update(result.get("overrides", {}))
    return answers


def unresolved_flags(result: dict) -> list[str]:
    overrides = result.get("overrides", {})
    return [q for q, v in result["questions"].items()
            if v["flagged"] and q not in overrides]


def score(result: dict, key: dict) -> dict:
    answers = final_answers(result)
    sections, skills = {}, defaultdict(lambda: [0, 0])  # skill -> [correct, total]
    sec_skills = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    total = 0.0
    for sec in settings.SECTIONS:
        code = sec["code"]
        items = key["sections"][code]
        correct = 0
        for item in items:
            qid = f"{code}{item['q']}"
            ok = answers.get(qid) == item["answer"]
            correct += ok
            skills[item["skill"]][1] += 1
            skills[item["skill"]][0] += ok
            sec_skills[code][item["skill"]][1] += 1
            sec_skills[code][item["skill"]][0] += ok
        scaled = round(correct / len(items) * settings.MARKS_PER_SECTION, 1)
        ranked = sorted(sec_skills[code].items(), key=lambda kv: (kv[1][0] / kv[1][1], kv[0]))
        sections[code] = {"label": sec["label"], "correct": correct,
                          "of": len(items), "scaled": scaled,
                          "weakest": ranked[0][0] if ranked and ranked[0][1][0] < ranked[0][1][1] else None,
                          "strongest": ranked[-1][0] if ranked else None}
        total += scaled

    skill_rows = sorted(
        ({"skill": s, "correct": c, "total": t, "pct": round(100 * c / t)}
         for s, (c, t) in skills.items()),
        key=lambda r: (r["pct"], r["skill"]))
    return {"sections": sections, "total": round(total, 1),
            "max_total": settings.MARKS_PER_SECTION * len(settings.SECTIONS),
            "skills": skill_rows}


def progress(student_id: str, up_to_test: str | None = None) -> list[dict]:
    """One row per mock in DATE order; missed mocks have total None (a gap, not 0).
    up_to_test: stop at that mock, so a re-sent Mock 3 report never shows Mock 4."""
    keys = storage.load_keys()
    if up_to_test in keys:
        cutoff = keys[up_to_test].get("date", "")
        keys = {t: k for t, k in keys.items() if k.get("date", "") <= cutoff}
    by_test = {r["test_id"]: r for r in storage.results_for_student(student_id)
               if not unresolved_flags(r)}
    rows, prev = [], None
    for test_id, key in keys.items():
        r = by_test.get(test_id)
        tot = score(r, key)["total"] if r else None
        change = round(tot - prev, 1) if (tot is not None and prev is not None) else None
        rows.append({"test_id": test_id, "title": key["title"], "date": key.get("date"),
                     "total": tot, "change": change})
        if tot is not None:
            prev = tot
    # Drop mocks that have not happened yet (after the last sat one)
    while rows and rows[-1]["total"] is None:
        rows.pop()
    return rows
