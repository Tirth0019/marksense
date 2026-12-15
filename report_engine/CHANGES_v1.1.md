# Report engine v1.1 (client feedback, December 2026)

- Palette: Deep Navy #243162, Vibrant Orange #F5953E, Bright Blue #376BDF. Reading = navy, Quantitative = blue,
  Abstract = orange. Colour logo on a white tile in the header.
- 4 pages: 1 results + every answer as circles + Writing card; 2 questions missed per subject (one chart each),
  difficulty, topics; 3 skill by skill with a plain description; 4 focus skills, This week's plan, strengths,
  watch-outs, goal.
- Bands (`config/score_bands.csv`): 245+ Likely well prepared · 220 Some improvement needed ·
  200 Alright, but needs significant improvement · under 200 Developing.
- Wording: "questions missed", never "marks lost". "Possible pacing concern" only with 3+ blanks in the last 8
  questions of a section (`rules.PACING_BLANKS`); otherwise counts only. Easy questions missed:
  "Potential careless errors – review required", no cause claimed.
- Writing card: criteria in `config/writing_rubric.csv` (key, criterion, max). MarkSense sends one
  "Writing rubric" row per criterion and "Writing feedback" rows (strength / next) after the Writing row.
- `config/skill_descriptions.csv` and `config/weekly_plan.csv`: drafts for the client's approval
  (`tools/sample_report.py` writes samples/FOR_CLIENT_APPROVAL.md from them).
