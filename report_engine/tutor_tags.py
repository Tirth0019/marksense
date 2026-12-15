"""
Tutor tags: every student's answer to every question, with the question's tags from the banks
(topic, sub-skill, skill, difficulty). For tutors planning the next lessons; never sent to parents.

The parent report no longer shows sub-skills, but the banks keep them (the "subtopic" column), and this
file is where tutors see them. Two CSVs are written next to the reports when a mock is built:

  tutor_tags.csv        one row per student per question
  tutor_subskills.csv   one row per student per sub-skill: right out of asked, and the questions missed
"""
import csv

try:
    from report_engine import generate_report as base
except ImportError:
    import generate_report as base

LEVEL = {'1': 'Easy', '2': 'Medium', '3': 'Hard'}
QUESTION_COLS = ['Student ID', 'Student', 'Section', 'Question', 'Result', 'Their answer', 'Correct answer',
                 'Topic', 'Sub-skill', 'Skill', 'Difficulty']
SUBSKILL_COLS = ['Student ID', 'Student', 'Section', 'Topic', 'Sub-skill', 'Right', 'Asked', 'Percent',
                 'Questions missed']


def question_rows(inp):
    out = []
    for sid, s in inp['students'].items():
        for x in base.mark_sheet(s, inp['bank']):
            out.append({'Student ID': sid, 'Student': s['name'], 'Section': x['section'], 'Question': x['question'],
                        'Result': x['res'], 'Their answer': x['given'], 'Correct answer': x['answer'],
                        'Topic': x.get('topic', ''), 'Sub-skill': x.get('subtopic', ''), 'Skill': x.get('skill', ''),
                        'Difficulty': LEVEL.get(x.get('difficulty', ''), x.get('difficulty', ''))})
    return out


def subskill_rows(inp):
    groups = {}
    for r in question_rows(inp):
        k = (r['Student ID'], r['Section'], r['Topic'], r['Sub-skill'])
        g = groups.setdefault(k, {'Student ID': r['Student ID'], 'Student': r['Student'], 'Section': r['Section'],
                                  'Topic': r['Topic'], 'Sub-skill': r['Sub-skill'], 'Right': 0, 'Asked': 0, 'missed': []})
        g['Asked'] += 1
        if r['Result'] == 'right':
            g['Right'] += 1
        else:
            g['missed'].append(f"Q{r['Question']}")
    out = []
    for g in groups.values():
        g['Percent'] = round(100 * g['Right'] / g['Asked'])
        g['Questions missed'] = ' '.join(g.pop('missed'))
        out.append(g)
    return sorted(out, key=lambda g: (g['Student'], g['Section'], g['Percent'], g['Sub-skill']))


def _write(path, cols, rows):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:   # utf-8-sig: Excel opens it cleanly
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return path


def write(inp, folder):
    """Write both CSVs into folder; returns their paths."""
    import os
    return (_write(os.path.join(folder, 'tutor_tags.csv'), QUESTION_COLS, question_rows(inp)),
            _write(os.path.join(folder, 'tutor_subskills.csv'), SUBSKILL_COLS, subskill_rows(inp)))
