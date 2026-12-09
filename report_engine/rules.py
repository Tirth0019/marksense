"""The report's fixed rules, in one place.

Kept apart from generate_report.py (which loads matplotlib) so MarkSense's web pages can use
the same skill levels without loading the chart libraries. Change a rule here only.
"""
QUESTIONS_PER_SECTION = 35
STRONG_FROM, DEVELOPING_FROM = 70, 45   # % correct: Strong 70+, Developing 45-69, Needs focus under 45
MIN_Q = 3            # a skill or topic is judged only with at least this many questions in the mock
LATE_FROM = 28       # questions 28-35 are checked for timing problems
MIN_CLASS = 3        # class averages are shown only when at least this many students sat the mock
MAX_SKILL_BARS = 10  # page 2 chart shows the skills that lost the most marks, up to this many (keeps the page fixed)
SHOW_CUTOFFS = False  # school cut-off chart + "marks to the next tier": off until the centre sets real cut-offs


def shown_total(total: float) -> int:
    """The total exactly as the report prints it ({:.0f}). Bands are judged on this number, so a
    report never shows "235" beside "Good" (decided 2026-12-10: 234.6 prints 235 and is Excellent)."""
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
