"""The report's fixed rules, in one place.

Kept apart from generate_report.py (which loads matplotlib) so MarkSense's web pages can use
the same skill levels without loading the chart libraries. Change a rule here only.
"""
QUESTIONS_PER_SECTION = 35
STRONG_FROM, DEVELOPING_FROM = 70, 45   # % correct: Strong 70+, Developing 45-69, Needs focus under 45
MIN_Q = 3            # a skill or topic is judged only with at least this many questions in the mock
LATE_FROM = 28       # questions 28-35 are the "last 8 questions" of a section
PACING_BLANKS = 3    # "Possible pacing concern" only when at least this many of the last 8 are left blank
MIN_CLASS = 3        # class averages are shown only when at least this many students sat the mock
SHOW_CLASS = False   # client: no class averages on reports (each report is built on its own)
SHOW_CUTOFFS = False   # client 18 Dec 2026: no school cut-off list in the report
PLAN_TASKS = 3       # "This week's plan" on the last page: this many numbered tasks


def shown_total(total: float) -> int:
    """The total exactly as the report prints it ({:.0f}). Bands are judged on this number, so a
    report never shows "245" beside the band below it (234.6 prints 235)."""
    return int(f"{total:.0f}")


def level_name(pct: float, n: int) -> str:
    """Strong / Developing / Needs focus, or Few questions when there are too few to judge."""
    if n < MIN_Q:
        return 'Few questions'
    if pct >= STRONG_FROM:
        return 'Strong'
    if pct >= DEVELOPING_FROM:
        return 'Developing'
    return 'Needs focus'


def pacing_concern(blanks_in_last_8: int) -> bool:
    """Blanks at the end of a section are the only sign used. Wrong answers near the end never are."""
    return blanks_in_last_8 >= PACING_BLANKS
