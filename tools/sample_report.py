"""Sample parent reports + correction sheets for client sign-off, made the way MarkSense makes them.

Her six simulated students (report_engine/examples/responses_mock1_SAMPLE.csv) go through the real
pipeline: checked sheets -> exporter -> her report engine. It also checks that the exporter writes
her sample CSV back exactly, so the format is proven to match.

Runs in a throwaway data folder: nothing touches students.csv, answer_keys/ or data/.

    python tools/sample_report.py [--mocks mocks.csv] [--responses CSV] [--out samples]

Needs her question banks in report_engine/banks/. The PDFs hold real answers: samples/ is not in git.
"""
import argparse
import csv
import os
import shutil
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="marksense-sample-"))
os.environ["MARKSENSE_DATA_DIR"] = str(TMP / "data")

import _path  # noqa: E402,F401
import settings  # noqa: E402

settings.KEYS_DIR = TMP / "keys"
settings.STUDENTS_CSV = TMP / "students.csv"
settings.KEYS_DIR.mkdir(parents=True)

import corrections  # noqa: E402
import import_bank  # noqa: E402
import marking  # noqa: E402
import parent_reports  # noqa: E402
import storage  # noqa: E402

CODE = {s["label"]: s["code"] for s in settings.SECTIONS}

# Made-up Writing feedback for the six sample students (criterion marks are spread from their mark)
SAMPLE_FEEDBACK = [
    ("Clear central idea and relevant examples.", "Develop ideas in more detail and check sentence punctuation."),
    ("Vivid word choices and a strong opening.", "Link the ending back to the picture prompt."),
    ("Ideas follow a sensible order.", "Use paragraphs for each new part of the story."),
    ("Good use of dialogue to move the story on.", "Check capital letters and full stops in long sentences."),
    ("Confident voice and varied sentence starts.", "Add one more detail to show how the character feels."),
    ("Stays on the topic of the prompt.", "Plan for two minutes first, then write in paragraphs."),
]


def sample_rubric(total: float, seed: int) -> dict:
    """Realistic made-up criterion marks (halves allowed, each within its maximum) adding up to total."""
    rubric = marking.writing_rubric()
    tilt = [(1.5, -1, 0.5, -1.5, 0.5), (-1, 1.5, 0, -0.5, 0), (0.5, 0, -1.5, 1, 0),
            (-0.5, -1, 1, 0.5, 0), (1, 0.5, -0.5, -1, 0), (0, -0.5, 1, -1, 0.5)][seed % 6]
    marks = {}
    for i, c in enumerate(rubric):
        share = total * c["max"] / sum(x["max"] for x in rubric) + (tilt[i] if i < len(tilt) else 0)
        marks[c["key"]] = max(0.0, min(c["max"], round(share * 2) / 2))
    last = rubric[-1]["key"]
    marks[last] = round(marks[last] + total - sum(marks.values()), 1)
    if not 0 <= marks[last] <= rubric[-1]["max"]:   # fall back to an even spread
        each = round(total / len(rubric) * 2) / 2
        marks = {c["key"]: each for c in rubric}
        marks[last] = round(total - each * (len(rubric) - 1), 1)
    return marks


def approval_note(path: Path) -> None:
    """samples/FOR_CLIENT_APPROVAL.md: every skill description and the weekly-plan wording, to send to the client."""
    import csv as _csv
    cfg = settings.ENGINE_CONFIG_DIR
    with open(cfg / "skill_descriptions.csv", newline="", encoding="utf-8") as f:
        desc = list(_csv.DictReader(f))
    with open(cfg / "weekly_plan.csv", newline="", encoding="utf-8") as f:
        plan = list(_csv.DictReader(f))
    lines = ["# For approval: skill descriptions and weekly-plan wording", "",
             "These sentences appear on the parent report. Please reply \"Approved\" or send any changes.", "",
             "## 1. Skill descriptions (one plain line under each skill)", ""]
    for sec in [s["label"] for s in settings.SECTIONS]:
        lines += [f"### {sec}", ""]
        lines += [f"- **{r.get('short') or r['skill']}** (bank tag: {r['skill']}): {r['description']}"
                  for r in desc if r["section"] == sec]
        lines.append("")
    lines += ["## 2. \"This week's plan\" (three numbered tasks on the last page)", "",
              "The report picks three tasks for each student: \"Finish every section\" first if 3 or more questions "
              "were left blank in any section, then one task per focus skill, then the Writing task when a "
              "\"Next improvement\" was entered on the check page.", ""]
    kinds = {r["kind"]: r["task"] for r in plan if r["kind"] != "skill"}
    lines += [f"- **Finish every section**: {kinds.get('finish', '')}",
              f"- **Writing**: \"<Next improvement>\" + {kinds.get('writing', '').replace('{next}', '').strip()}",
              f"- **If fewer than three tasks**: {kinds.get('default', '')}", ""]
    for sec in [s["label"] for s in settings.SECTIONS]:
        lines += [f"### {sec}", ""]
        lines += [f"- **{r['skill']}**: {r['task']}" for r in plan if r["kind"] == "skill" and r["section"] == sec]
        lines.append("")
    topics_path = cfg / "qr_topics.csv"
    if topics_path.exists():
        with open(topics_path, newline="", encoding="utf-8") as f:
            topics = list(_csv.DictReader(f))
        lines += ["## 2b. Quantitative Reasoning topics (the simple report shows QR by topic)", ""]
        for r in topics:
            lines += [f"- **{r['topic']}**: {r['description']} *How to practise:* {r['tip']} *This week:* {r['task']}"]
        lines.append("")
    with open(cfg / "school_cutoffs.csv", newline="", encoding="utf-8") as f:
        tiers = list(_csv.DictReader(f))
    lines += ["## 2c. School cut-offs shown on the report", ""]
    lines += [f"- **{float(r['min_total']):g}+**: {r['schools']}" for r in tiers]
    lines += ["", "Source: 2027 Year 7 entry, WA Department of Education Round 1 cut-offs as published by "
              "wagateprep.com. Please confirm these, or tell us to leave the chart out.", ""]
    rubric = marking.writing_rubric()
    lines += ["## 3. Writing criteria (entered by the tutor on the check page)", ""]
    lines += [f"- {c['label']}: out of {c['max']:g}" for c in rubric]
    lines += ["", "## 4. Overall bands (total out of 400)", ""]
    lines += [f"- {name}: {m}+" if m else f"- {name}: under {settings.BANDS[i - 1][0]}"
              for i, (m, name, _) in enumerate(settings.BANDS)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _safe(text: str) -> str:
    return "".join(c for c in text if c.isalnum() or c in " -_()").strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mocks", default=str(settings.BASE_DIR / "mocks.csv"))
    ap.add_argument("--responses", default=str(settings.ENGINE_DIR / "examples" / "responses_mock1_SAMPLE.csv"))
    ap.add_argument("--out", default=str(settings.BASE_DIR / "samples"))
    ap.add_argument("--style", choices=settings.REPORT_STYLES, default=settings.REPORT_STYLE,
                    help="which parent report to make (default: REPORT_STYLE)")
    a = ap.parse_args(argv)
    settings.REPORT_STYLE = a.style
    parent_reports.BACKGROUND = False
    try:
        banks = sorted(str(p) for p in settings.ENGINE_BANKS_DIR.glob("question_bank_*.csv"))
        if not banks or import_bank.main([*banks, "--mocks", a.mocks, "--out", str(settings.KEYS_DIR)]):
            print("could not import the banks in report_engine/banks/")
            return 1
        with open(a.responses, newline="", encoding="utf-8-sig") as f:
            given = list(csv.DictReader(f))
        title = given[0]["mock"]
        test_id = next(t for t, k in storage.load_keys().items() if k["title"] == title)

        students, results = {}, {}
        for row in given:
            sid = row["student_id"]
            students.setdefault(sid, {"student_id": sid, "name": row["student_name"], "year": row["year_level"],
                                      "parent_email": f"parent{sid}@example.com", "parent_email_2": "",
                                      "batch": "", "opt_out": ""})
            r = results.setdefault(sid, {"upload_id": f"sample-{sid}", "test_id": test_id, "student_id": sid,
                                         "created_at": storage.now_iso(), "questions": {}, "overrides": {},
                                         "error": None, "status": "Verified"})
            if row["section"] == "Writing":
                n = len(results) - 1
                r["writing_rubric"] = sample_rubric(float(row["response"]), n)
                r["writing_strength"], r["writing_next"] = SAMPLE_FEEDBACK[n % len(SAMPLE_FEEDBACK)]
                r["writing"] = marking.writing_mark(r)
            else:   # what the reader would have stored after a tutor checked the sheet
                r["questions"][f"{CODE[row['section']]}{row['question']}"] = {
                    "answer": row["response"] or None, "flagged": False, "reason": "", "fills": {}}
        storage.save_students(students)
        for r in results.values():
            storage.save_result(r)

        exported = [r for r in parent_reports.export_rows(test_id)
                    if r["section"] not in (parent_reports.RUBRIC, parent_reports.FEEDBACK)]   # the Writing card rows
        same = sorted(tuple(r.values()) for r in exported) == sorted(tuple(r.values()) for r in given)
        print(f"exporter output identical to {Path(a.responses).name}: {'yes' if same else 'NO'}")
        manifest = parent_reports.build(test_id)

        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        key = storage.load_key(test_id)
        built = parent_reports.ready_dir(test_id)
        for sid in manifest["students"]:
            s, r = students[sid], results[sid]
            name = f"{_safe(s['name'])} - {key['title']}"
            shutil.copy2(built / f"{sid}.pdf", out / f"{name} report.pdf")
            corrections.build_corrections(r, out / f"{name} corrections.pdf")
            sc = marking.score(r, key)
            secs = "  ".join(f"{x['label'].split()[0]} {x['correct']}/35={x['scaled']:g}" for x in sc["sections"].values())
            print(f"{s['name']:<15} {s['year']}  {secs}  Writing {r['writing']:g}  "
                  f"total {sc['total']:g} {settings.band_for(sc['total'])[0]}")
        print(f"wrote {2 * len(manifest['students'])} PDFs to {out}")
        approval_note(out / "FOR_CLIENT_APPROVAL.md")
        print(f"wrote {out / 'FOR_CLIENT_APPROVAL.md'}")
        return 0 if same else 1
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
