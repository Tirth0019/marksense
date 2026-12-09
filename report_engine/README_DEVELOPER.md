# MarkSense parent report: developer guide

> **In MarkSense (v0.5.0).** This folder is the parent report engine. Where this guide and the centre's
> WhatsApp answers differ, the answers win:
> - **Bands:** three only, out of 400: Excellent 235+, Good 210–234, Developing below 210 (`config/score_bands.csv`).
> - **Writing is required.** No report is built without it: the "Not marked yet / out of 300" route and the
>   sample `writing_note` are gone.
> - **School cut-offs are hidden** (the chart, the "marks short of the next line" sentence and the tier in the
>   goal box) until `SHOW_CUTOFFS` is turned on: `rules.py` here, `SHOW_CUTOFFS=on` in `/etc/marksense.env`.
> - **Skill levels** (Strong 70%+, Developing 45–69%, Needs focus under 45%, min 3 questions) live in `rules.py`,
>   shared with the web app. There is no other copy.
> - MarkSense writes the responses itself (`parent_reports.py`, same columns as `examples/responses_TEMPLATE.csv`)
>   and calls `load_inputs` / `analyse` / `build_report` directly with the rows, no CSV file in between.
> - `banks/` is not in git (it holds the answers). Copy her bank CSVs there on each machine.
> - `examples/` holds her template and simulated sample; `tests/test_parent_reports.py` checks the sample still
>   gives the numbers on her sample PDFs.
> - Not yet: progress across mocks (section 7 of REPORT_SPEC.md), needed from Mock 2.

This folder makes the 3-page parent report (the Ava Thompson sample) for any student and any mock.

## No AI and no API key

The report is **static**. Nothing is sent to any AI service, and no API key or paid service is needed.

- The marking is plain counting: each answer is compared with the answer key in the question bank CSVs.
- The analysis (skills, topics, difficulty, marks lost) is a group-by on the tags already in the question banks.
- The charts are drawn with **matplotlib**, and the PDF is laid out with **reportlab**. Both are free Python libraries.
- The practice tips are fixed sentences in `config/tips.csv`, one per skill, chosen by which skills lost the most marks.

It runs offline and takes about a second per student.

## Folder layout

```
Report template/
  generate_report.py        the whole generator: data -> charts -> PDF
  README_DEVELOPER.md       this guide
  REPORT_SPEC.md            what every block on the report means and how it is calculated
  banks/                    question banks: answer key + tags for every question
    question_bank_READING.csv
    question_bank_QR.csv
    question_bank_AR.csv
  config/                   settings the centre can edit without touching code
    mocks.csv               which paper of each section is in each mock, and the date
    tips.csv                one practice tip per skill
    score_bands.csv         band names and minimum totals (235+ = Excellent)
    school_cutoffs.csv      school tiers and minimum totals (example values)
    centre.csv              logo, report title, test name, writing note
  assets/logo.png           centre logo shown in the header
  data/
    responses_TEMPLATE.csv  the format the OMR step must write
    responses_mock1_SAMPLE.csv  simulated answers for 6 students (for testing)
  output/                   PDFs are written here
```

## 1. Install and try it

```bash
pip install matplotlib reportlab
cd "Report template"
python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --student 120101
python3 generate_report.py --mock "Mock 1" --responses data/responses_mock1_SAMPLE.csv --all
```

The first command makes `output/Ava_Thompson_Mock1_Report.pdf`. The second makes one PDF for each of the 6 sample students.

## 2. The one input MarkSense must produce: the responses CSV

After the OMR reader has read a sheet and the tutor has approved it, write **one row per student per question**:

| column | example | notes |
|---|---|---|
| mock | Mock 1 | must match a row in `config/mocks.csv` |
| student_id | 120101 | |
| student_name | Ava Thompson | first word is used as "Ava" in the text |
| year_level | Year 5 | Year 4 and Year 5 sit the same papers |
| section | Reading Comprehension | exactly one of: Reading Comprehension, Quantitative Reasoning, Abstract Reasoning, Writing |
| question_id | RD-P1-Q01 | must match `question_id` in the bank (RD- / QR- / AR- prefix, paper, question) |
| question | 1 | 1-35 |
| response | B | A-D, or **empty for a blank**. Unclear or double marks must be resolved by the tutor first |

Writing is one extra row per student: `section = Writing`, `question_id = WR-P1` (the mock's paper), `response` = mark out of 100. If Writing is not marked yet, leave `response` empty: the report then shows "Not marked yet", totals out of 300 and hides the band.

`data/responses_TEMPLATE.csv` shows these rows. If MarkSense already stores results in a database, export the same columns, or adapt `load_inputs()` to read from the database instead; nothing else needs to change.

**Question ID rule:** `RD-P{paper}-Q{nn}`, `QR-P{paper}-Q{nn}`, `AR-P{paper}-Q{nn}`, with two-digit question numbers. For Mock 1 that is RD-P1-Q01 ... RD-P1-Q35, and the same for QR and AR.

## 3. Plugging it into the MarkSense app (FastAPI)

The generator is a normal Python module. Call it after the tutor approves a mock's sheets:

```python
# app.py
from fastapi import FastAPI
from fastapi.responses import FileResponse
import generate_report as gr

app = FastAPI()
RESPONSES = "data/responses_mock1.csv"   # or export from your database first

@app.post("/reports/{mock}/build")
def build_all(mock: str):
    paths = gr.build_all(mock, RESPONSES)          # one PDF per student
    return {"made": len(paths), "files": paths}

@app.get("/reports/{mock}/{student_id}")
def one_report(mock: str, student_id: str):
    path = gr.build_report(student_id, mock, RESPONSES)
    return FileResponse(path, media_type="application/pdf")
```

The existing email step then attaches the PDF from `output/` as before.

If you want the numbers for a web page or dashboard rather than a PDF, call:

```python
inp = gr.load_inputs("Mock 1", RESPONSES, "banks", "config")
data = gr.analyse("120101", inp)   # dict: scores, total, band, skills, topics, focus, strengths, slips, timing ...
```

## 4. How the code is organised

`generate_report.py` has four parts, in this order:

1. **Data** (`load_inputs`, `mark_sheet`, `analyse`): reads the CSVs and works out every figure. No drawing happens here, so this is the part to test.
2. **Charts** (`chart_cutoffs`, `chart_strips`, `chart_lost`, `chart_difficulty`): matplotlib figures turned into PNG images in memory.
3. **Layout** (`page_one`, `page_two`, `page_three`): reportlab places text, cards, bars and the chart images on 3 A4 pages. Colours are set at the top of the file (`SEC_COL`, `NAVY`, `GOOD`, `MID`, `LOW`).
4. **Entry points** (`build_report`, `build_all`, and the command line).

The rules live as constants at the top of the file: `MIN_Q = 3` (a skill needs 3 questions before it is judged), `STRONG_FROM = 70`, `DEVELOPING_FROM = 45`, `LATE_FROM = 28` (timing check), `MIN_CLASS = 3` (class averages need 3 students).

## 5. What the centre can change without code

| To change | Edit |
|---|---|
| Which papers are in a mock, or the date | `config/mocks.csv` |
| Practice tips | `config/tips.csv` (one row per section + skill) |
| Band names or edges | `config/score_bands.csv` |
| Schools and cut-offs | `config/school_cutoffs.csv` (up to 6 tiers) |
| Logo, title, test name, writing note | `config/centre.csv`, `assets/logo.png` |
| New or corrected question tags | `banks/*.csv` (copy the latest from the MarkSense tags folder) |

## 6. Checks the generator makes

- Stops with a clear message if a mock is missing from `mocks.csv`, or if a section does not have exactly 35 questions for that mock's paper in the bank.
- Stops if the student has no answers for that mock.
- A tip missing from `tips.csv` falls back to a general sentence, so the report still prints.
- Class averages are hidden when fewer than 3 students sat the mock.

## 7. Before the first real mock (20 December)

- [ ] OMR step writes the responses CSV in the format above (check against `responses_TEMPLATE.csv`).
- [ ] `banks/` holds the latest question banks (Reading, QR and AR Paper 1 are tagged and checked).
- [ ] The centre confirms `school_cutoffs.csv`, the band edges below Excellent, and the tips.
- [ ] Writing: decide whether the mark is entered for Mock 1 or left empty.
- [ ] Remove or change the sample `writing_note` in `config/centre.csv`.
- [ ] Run `--all` on the real data and open two or three PDFs before emailing.
