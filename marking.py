"""Turn a reader result + answer key into scores, skill analysis and progress.

Section marks, Writing and the skill thresholds all come from settings.py, so
changing how the total is made up never needs a code change.
"""
from collections import defaultdict

import settings
import storage
import writing_import
from report_engine import rules  # the skill levels: one source for the report and the web pages

# Statuses whose sheet has been checked by a person (scores count for progress).
CHECKED = ("Verified", "Approved", "Sent")


def final_answers(result: dict) -> dict[str, str | None]:
    """Reader answers with tutor corrections applied on top."""
    answers = {q: v["answer"] for q, v in result["questions"].items()}
    answers.update(result.get("overrides", {}))
    return answers


def unresolved_flags(result: dict) -> list[str]:
    overrides = result.get("overrides", {})
    return [q for q, v in result["questions"].items()
            if v["flagged"] and q not in overrides]


def writing_rubric() -> list[dict]:
    """The Writing criteria now in force (settings, from the report engine's writing_rubric.csv)."""
    return settings.load_writing_rubric()


def writing_criteria(result: dict) -> dict[str, float]:
    """The criterion marks entered so far for this sheet (key -> mark)."""
    return {k: float(v) for k, v in (result.get("writing_rubric") or {}).items() if v is not None and v != ""}


def writing_mark(result: dict) -> float | None:
    """The Writing mark out of 100. With a rubric it is the sum of the criteria, and only once every
    criterion has a mark: a report is never built from part of a Writing mark."""
    imported = writing_import.for_result(result)
    if imported:                                   # Mock 1: the client's own Writing report
        return float(imported["score"])
    rubric = writing_rubric()
    if rubric:
        got = writing_criteria(result)
        if any(c["key"] not in got for c in rubric):
            return None
        return round(sum(got[c["key"]] for c in rubric), 1)
    w = result.get("writing")
    return None if w is None or w == "" else float(w)


def missing_criteria(result: dict) -> list[str]:
    """Labels of the Writing criteria still without a mark."""
    if writing_import.for_result(result):
        return []
    got = writing_criteria(result)
    return [c["label"] for c in writing_rubric() if c["key"] not in got]


def needs_writing(result: dict) -> bool:
    return bool(settings.WRITING) and writing_mark(result) is None


def fmt_acc(correct: int, total: int) -> str:
    """'1 of 4 (25%)' - the one way accuracy is written everywhere."""
    return f"{correct} of {total} ({round(100 * correct / total) if total else 0}%)"


def _skill_row(skill: str, correct: int, total: int) -> dict:
    """Level as on the parent report (rules.py). Judged on the exact %, so 69.6% is Developing,
    as in the report, even though it is shown rounded as 70%."""
    exact = 100 * correct / total if total else 0
    level = rules.level_name(exact, total)
    return {"skill": skill, "correct": correct, "total": total, "pct": round(exact),
            "text": fmt_acc(correct, total), "enough": total >= rules.MIN_Q, "level": level,
            "weak": level == "Needs focus", "strong": level == "Strong"}


def scaling(key: dict) -> dict:
    """The centre's raw -> scaled tables for this mock (config/score_scaling.csv), the same ones
    the parent report uses, so screens and reports always agree."""
    from report_engine import generate_report
    try:
        return generate_report.load_scaling(str(settings.ENGINE_CONFIG_DIR), key.get("title", ""))
    except (OSError, KeyError, ValueError):
        return {}


def score(result: dict, key: dict) -> dict:
    answers = final_answers(result)
    tables = scaling(key)
    sections = {}
    skills = defaultdict(lambda: [0, 0])  # skill -> [correct, total]
    total = 0.0
    complete = True
    for sec in settings.SECTIONS:
        code, items = sec["code"], key["sections"].get(sec["code"]) or []
        if not items:  # no paper mapped for this section yet
            sections[code] = {"label": sec["label"], "marks": sec["marks"], "correct": None,
                              "of": 0, "scaled": None, "missing": True, "weakest": None,
                              "strongest": None, "text": "not marked"}
            complete = False
            continue
        correct, sec_skills = 0, defaultdict(lambda: [0, 0])
        for item in items:
            ok = answers.get(f"{code}{item['q']}") == item["answer"]
            correct += ok
            for bucket in (skills, sec_skills):
                bucket[item["skill"]][0] += ok
                bucket[item["skill"]][1] += 1
        table = tables.get(sec["label"])
        if table and correct in table:   # Mock 1 Reading: the centre's scale, not % right
            scaled = round(table[correct] / 100 * sec["marks"], 1)
        else:
            scaled = round(correct / len(items) * sec["marks"], 1)
        rows = sorted((_skill_row(s, c, t) for s, (c, t) in sec_skills.items()),
                      key=lambda r: (r["pct"], r["skill"]))
        weak = [r for r in rows if r["weak"]]
        strong = [r for r in rows if r["strong"]]
        sections[code] = {"label": sec["label"], "marks": sec["marks"], "correct": correct,
                          "of": len(items), "scaled": scaled, "missing": False,
                          "text": fmt_acc(correct, len(items)),
                          "weakest": weak[0]["skill"] if weak else None,
                          "strongest": strong[-1]["skill"] if strong else None}
        total += scaled

    writing = None
    if settings.WRITING:
        mark = writing_mark(result)
        writing = {"label": settings.WRITING["label"], "marks": settings.WRITING["marks"], "mark": mark}
        if mark is None:
            complete = False
        else:
            total += mark

    skill_rows = sorted((_skill_row(s, c, t) for s, (c, t) in skills.items()),
                        key=lambda r: (r["pct"], r["skill"]))
    return {"sections": sections, "writing": writing, "total": round(total, 1),
            "max_total": settings.max_total(), "complete": complete, "skills": skill_rows}


def wrong_answers(result: dict, key: dict) -> list[dict]:
    """Every question marked wrong (or left blank), for the correction sheet."""
    answers, out = final_answers(result), []
    for sec in settings.SECTIONS:
        for item in key["sections"].get(sec["code"]) or []:
            qid = f"{sec['code']}{item['q']}"
            given = answers.get(qid)
            if given != item["answer"]:
                out.append({"section": sec["label"], "code": sec["code"], "q": item["q"],
                            "given": given, "correct": item["answer"], "skill": item["skill"],
                            "unit": item.get("unit", ""), "topic": item.get("topic", "")})
    return out


def _counted(r: dict) -> bool:
    """A result counts towards progress once a person has checked it and nothing is missing."""
    return (r["status"] in CHECKED and not unresolved_flags(r) and not needs_writing(r))


def progress(student_id: str, up_to_test: str | None = None) -> list[dict]:
    """One row per mock in mock order (storage.load_keys); missed mocks have total None (a gap, not 0).
    up_to_test: stop at that mock, so a re-sent Mock 3 report never shows Mock 4."""
    keys = storage.load_keys()
    if up_to_test in keys:
        ids = list(keys)
        keys = {t: keys[t] for t in ids[:ids.index(up_to_test) + 1]}
    by_test = {r["test_id"]: r for r in storage.results_for_student(student_id) if _counted(r)}
    rows, prev = [], None
    for test_id, key in keys.items():
        r = by_test.get(test_id)
        sc = score(r, key) if r else None
        tot = sc["total"] if sc else None
        change = round(tot - prev, 1) if (tot is not None and prev is not None) else None
        rows.append({"test_id": test_id, "title": key["title"], "date": key.get("date"),
                     "total": tot, "change": change,
                     "sections": {c: s["scaled"] for c, s in sc["sections"].items()} if sc else {},
                     "writing": sc["writing"]["mark"] if sc and sc["writing"] else None,
                     "skills": sc["skills"] if sc else []})
        if tot is not None:
            prev = tot
    # Drop mocks that have not happened yet (after the last sat one)
    while rows and rows[-1]["total"] is None:
        rows.pop()
    return rows


def recurring_weaknesses(prog: list[dict]) -> list[dict]:
    """Skills at "Needs focus" (min-question rule applied) in RECURRING_MIN_MOCKS or more
    mocks. Each row: skill, weak_in, mocks (sat with enough questions), cumulative accuracy."""
    acc = defaultdict(lambda: {"weak_in": 0, "mocks": 0, "correct": 0, "total": 0})
    for row in prog:
        for s in row["skills"]:
            a = acc[s["skill"]]
            a["correct"] += s["correct"]
            a["total"] += s["total"]
            if s["enough"]:
                a["mocks"] += 1
                a["weak_in"] += s["weak"]
    out = [{"skill": k, **v, "text": fmt_acc(v["correct"], v["total"])}
           for k, v in acc.items() if v["weak_in"] >= settings.RECURRING_MIN_MOCKS]
    return sorted(out, key=lambda r: (-r["weak_in"], r["correct"] / max(r["total"], 1), r["skill"]))


def skill_summary(prog: list[dict]) -> list[dict]:
    """Every skill across all counted mocks, weakest first (student page table)."""
    acc = defaultdict(lambda: [0, 0, 0])  # correct, total, weak_in
    for row in prog:
        for s in row["skills"]:
            acc[s["skill"]][0] += s["correct"]
            acc[s["skill"]][1] += s["total"]
            acc[s["skill"]][2] += s["weak"]
    rows = [{**_skill_row(k, c, t), "weak_in": w} for k, (c, t, w) in acc.items()]
    return sorted(rows, key=lambda r: (r["pct"], r["skill"]))
