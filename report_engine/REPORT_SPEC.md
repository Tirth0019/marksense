# MarkSense parent report: specification (Mock 1 example)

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

The sample report `Ava_Thompson_Mock1_Report.pdf` is built by `build_report.py` from CSV files only. There is no AI anywhere in the report: every number, label and tip comes from the question banks, the answer sheets and four small config files. Run it with:

```
python3 build_report.py 120101 "Mock 1"
```

The answer data in `responses_mock1.csv` is **simulated** (6 students, made by `simulate_mock1.py`). The Writing marks are placeholders until the rubric is ready.

## 1. Inputs

| File | What it holds | Who maintains it |
|---|---|---|
| `../question_bank_READING.csv`, `../question_bank_QR.csv`, `../question_bank_AR.csv` | One row per question: answer key and tags (topic, subtopic, skill, difficulty, steps, format). Rules in `../TAGGING_SPEC.md` | Rohan |
| `responses_mock1.csv` | One row per student per question: `mock, student_id, student_name, year_level, section, question_id, response`. Blank response = left blank. Writing is one row with `question_id = WR-P1` and the mark out of 100 in `response` | Written by the OMR reader and the tutor |
| `tips.csv` | One practice tip per skill (`section, skill, tip`) | Centre approves the wording |
| `score_bands.csv` | Band name and minimum total out of 400 | Centre |
| `school_cutoffs.csv` | Tier, minimum total, school names | Centre, each year |

**Mock mapping:** Mock N = Reading Comprehension Paper N + Quantitative Reasoning Paper N + Abstract Reasoning Paper N + Writing. Year 4 and Year 5 sit the same papers. Section names are always exactly: Reading Comprehension, Quantitative Reasoning, Abstract Reasoning, Writing.

## 2. Scoring rules

- 1 mark per correct answer. No negative marking. A blank or a wrong answer scores 0. All questions carry the same mark; difficulty and steps are for analysis only.
- Section score = correct ÷ 35 × 100 (one decimal place stored, shown rounded).
- Writing score = rubric mark out of 100 (entered by the tutor).
- Total = Reading + Quantitative + Abstract + Writing, out of 400.
- Band = the highest band whose `min_total` the total reaches. 235 and above is Excellent (agreed). The other band edges in `score_bands.csv` are examples.
- Class average = the mean over every student who sat that mock. Show class averages only when at least 3 students sat it.

## 3. Per-question result

For each question in the mock: `right` if the response equals the key, `blank` if the response is empty, otherwise `wrong`. Double-marked or unclear bubbles must be resolved by the tutor before the report is built; the report never guesses.

Every analysis below is a group-by on these result rows, using the tags in the question bank.

## 4. Page 1: results at a glance

| Block | Calculation |
|---|---|
| Total card | Total out of 400, band pill, class average total, number of students |
| Section cards (×4) | Section score /100, correct of 35, class average for that section. The black tick on the bar marks the class average |
| School cut-off chart | Horizontal scale 150–400. One shaded zone per tier from `school_cutoffs.csv`; red line = student total; dashed line = class average. The sentence underneath names the highest tier reached and the marks needed for the next tier up |
| Question-by-question strip | 35 tiles per section in question order: green right, red wrong, white blank. Questions 28–35 are shaded (timing check). Counts of right / wrong / blank underneath |

## 5. Page 2: skills and topics

| Block | Calculation |
|---|---|
| Marks lost by skill | For each (section, skill): `lost` = wrong + blank, `n` = questions in that skill. Bars sorted by lost, coloured by section; label "lost of n". Skills with 0 lost are left out. The three focus skills (section 6) are in bold |
| Summary box | Total lost across the three sections, and the share lost in the three focus skills |
| Skill by skill (3 columns) | For each skill: right / n and % correct. Level: **Strong** ≥ 70%, **Developing** 45–69%, **Needs focus** < 45%. Skills with fewer than 3 questions in the mock show "Few questions" in grey and are not judged; they are added up across mocks instead |
| Easy, medium, hard | % correct per difficulty (1, 2, 3) per section, student next to class |
| By topic | Same calculation grouped by `topic` (Reading = text type, QR = topic, Abstract = rule type). Only topics with 3+ questions are listed; the number of smaller topics is stated |

## 6. Page 3: what to work on

| Block | Calculation |
|---|---|
| Focus skills (3) | From skills with at least 3 questions and at least 1 mark lost: sort by marks lost (high to low), then by % correct (low to high). Take the top 3. Each card shows marks lost, right / n, the question numbers to review, and the tip from `tips.csv` for that section and skill |
| Strengths (up to 3) | Skills with at least 3 questions and ≥ 70% correct, sorted by % correct then by number of questions |
| Possible careless slips | Questions with difficulty 1 that were wrong or blank, listed by section and number |
| Timing | For questions 28–35 in each section: how many were missed and how many were blank |
| Goal for next mock | Half of the marks lost in the three focus skills (rounded per skill) = extra correct answers. Points = extra answers ÷ 35 × 100. Projected total = total + points; name the next cut-off tier if the projection passes it |

## 7. Across mocks (from Mock 2 onwards)

These are not in the Mock 1 example but use the same data:

- Progress line: total and each section across all mocks sat.
- Skill and subtopic levels from the running totals across mocks. Judge a skill once it reaches 3 questions; judge a subtopic once it reaches 4 attempted questions.
- Difficulty recalibration: once about 20 students have sat a paper, set each question's difficulty from the share who got it right (over 75% = 1, 40–75% = 2, under 40% = 3).

## 8. Open items

- Writing: the mark out of 100 from the rubric, who enters it, and whether a tutor comment is printed.
- Band edges below Excellent, and the real school cut-offs, to come from the centre.
- Tips in `tips.csv` are drafts for the centre to approve.
- QR Paper 10 is still to be written and tagged.
