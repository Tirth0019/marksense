"""Check every answer key before it goes live (plan step 1.5).

- each section has exactly QUESTIONS_PER_SECTION questions, numbered 1..N
- every answer is one of settings.OPTIONS
- every question has a skill, and the skill is in report_engine/config/tips.csv (catches "Inference ")
- dates are unique; a mock with no date yet is a warning (mocks are then ordered by number)
- optional bank metadata (difficulty, steps) is a whole number
- a section with no paper mapped is a warning, not an error (it shows "not marked")

    python3 tools/validate_keys.py          # exit code 1 on any problem
"""
import sys

import _path  # noqa: F401
import settings
import storage


def validate(warns: list[str] | None = None) -> list[str]:
    errs = []
    warns = [] if warns is None else warns
    skills = storage.load_skills()
    keys = storage.load_keys()
    if not keys:
        errs.append("no answer keys found")
    dates = {}
    for tid, k in keys.items():
        if not k.get("date"):
            warns.append(f"{tid}: no date yet (mocks are ordered by number)")
        elif k["date"] in dates:
            errs.append(f"{tid}: same date as {dates[k['date']]}")
        else:
            dates[k["date"]] = tid
        for sec in settings.SECTIONS:
            items = k["sections"].get(sec["code"], [])
            if not items:
                warns.append(f"{tid}: no {sec['code']} paper mapped, so {sec['label']} is not marked")
                continue
            nums = [i["q"] for i in items]
            if nums != list(range(1, settings.QUESTIONS_PER_SECTION + 1)):
                errs.append(f"{tid} {sec['code']}: questions are {len(nums)}, "
                            f"expected 1..{settings.QUESTIONS_PER_SECTION} with no gaps")
            for i in items:
                where = f"{tid} {sec['code']}{i['q']}"
                if i["answer"] not in settings.OPTIONS:
                    errs.append(f"{where}: answer {i['answer']!r} not in {settings.OPTIONS}")
                if not i["skill"]:
                    errs.append(f"{where}: no skill")
                elif i["skill"] not in skills:
                    errs.append(f"{where}: skill {i['skill']!r} not in tips.csv")
                for m in ("difficulty", "steps"):
                    if m in i and not str(i[m]).isdigit():
                        errs.append(f"{where}: {m} {i[m]!r} is not a whole number")
    return errs


if __name__ == "__main__":
    warns: list[str] = []
    errs = validate(warns)
    for w in warns:
        print("WARN ", w)
    for e in errs:
        print("ERROR", e)
    print(f"{len(errs)} problem(s)" if errs else "All keys valid")
    sys.exit(1 if errs else 0)
