"""Single source of truth for the answer-sheet geometry.

Both make_sheet.py (drawing) and omr_reader.py (reading) import this, so the
printed sheet and the reader can never disagree. Units are millimetres,
origin at the TOP-LEFT of the A4 page, y growing downwards.

If C2 changes the question count or options, this is the file that changes
(that is the "6 to 8 hour rebuild" in the plan).
"""
from dataclasses import dataclass

import settings

PAGE_W, PAGE_H = 210.0, 297.0

# Four solid corner squares used to find and flatten the page.
MARKER_SIZE = 8.0
MARKER_INSET = 10.0  # distance from page edge to marker's outer edge


def marker_centres() -> list[tuple[float, float]]:
    """Centres in order TL, TR, BR, BL."""
    a = MARKER_INSET + MARKER_SIZE / 2
    return [(a, a), (PAGE_W - a, a), (PAGE_W - a, PAGE_H - a), (a, PAGE_H - a)]


BUBBLE_R = 2.1          # printed bubble radius
OPT_PITCH = 5.6         # horizontal gap between option bubbles
ROW_PITCH = 4.85        # vertical gap between questions

# Student ID grid: one column per digit, rows 0-9.
ID_TOP = 50.0
ID_LEFT = 128.0
ID_COL_PITCH = 6.5
ID_ROW_PITCH = 4.5

# Answer area: one column block per section.
ANS_TOP = 106.0
SECTION_LEFTS = [22.0, 84.0, 146.0]
QNUM_WIDTH = 8.0        # space for the question number before bubble A


@dataclass(frozen=True)
class Bubble:
    kind: str           # "id" or "answer"
    group: str          # "ID3" or "RC12"
    value: str          # digit or option letter
    x: float
    y: float


def id_bubbles() -> list[Bubble]:
    out = []
    for col in range(settings.ID_DIGITS):
        for d in range(10):
            out.append(Bubble("id", f"ID{col}", str(d),
                              ID_LEFT + col * ID_COL_PITCH,
                              ID_TOP + d * ID_ROW_PITCH))
    return out


def answer_bubbles() -> list[Bubble]:
    out = []
    for s_idx, sec in enumerate(settings.SECTIONS):
        left = SECTION_LEFTS[s_idx]
        for q in range(settings.QUESTIONS_PER_SECTION):
            y = ANS_TOP + q * ROW_PITCH
            for o_idx, opt in enumerate(settings.OPTIONS):
                out.append(Bubble("answer", f"{sec['code']}{q + 1}", opt,
                                  left + QNUM_WIDTH + o_idx * OPT_PITCH, y))
    return out


def all_bubbles() -> list[Bubble]:
    return id_bubbles() + answer_bubbles()


def check_fits() -> None:
    """Fail loudly if a settings change pushes bubbles off the page."""
    last_y = ANS_TOP + (settings.QUESTIONS_PER_SECTION - 1) * ROW_PITCH
    bottom_limit = PAGE_H - MARKER_INSET - MARKER_SIZE - 4
    assert last_y + BUBBLE_R < bottom_limit, (
        f"Answer grid ends at {last_y:.1f}mm, limit {bottom_limit:.1f}mm - "
        "rebuild layout (C2 changed)")
    assert len(settings.SECTIONS) <= len(SECTION_LEFTS), "Too many sections"
    right = SECTION_LEFTS[-1] + QNUM_WIDTH + (len(settings.OPTIONS) - 1) * OPT_PITCH
    assert right + BUBBLE_R < PAGE_W - MARKER_INSET, "Options overflow right edge"


check_fits()
