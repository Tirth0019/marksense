"""Read a photographed answer sheet.

Pipeline:
  1. find the four corner squares
  2. warp the page flat to a fixed pixel grid (PX_PER_MM)
  3. measure the fill ratio of every bubble from layout.py
  4. decide each question: answer / blank / FLAGGED  (never guess)

Rule from the plan: prefer flagging. A flag costs a tutor ten seconds,
a silent wrong mark costs the client's trust.
"""
from dataclasses import dataclass, field, asdict
from pathlib import Path

import cv2
import numpy as np

import layout as L
import settings

PX_PER_MM = 8
W, H = int(L.PAGE_W * PX_PER_MM), int(L.PAGE_H * PX_PER_MM)


class SheetNotFound(Exception):
    """Corner squares not found -> status 'Retake photo'."""


@dataclass
class QuestionRead:
    answer: str | None          # "A".."E", None if blank or flagged
    flagged: bool
    reason: str = ""            # "ambiguous", "multiple", "blank" ...
    fills: dict = field(default_factory=dict)


@dataclass
class SheetRead:
    student_id: str | None
    id_flagged: bool
    questions: dict             # "RC1" -> QuestionRead
    status: str                 # "Uploaded" (clean read) | "Needs review"
    debug_image: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


# ---------------------------------------------------------------- step 1 + 2
def _find_markers(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    # block must be several times the marker size or solid squares go hollow
    block = (min(h, w) // 12) | 1
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY_INV, block, 10)
    contours, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_area = (min(h, w) * 0.012) ** 2
    max_area = (min(h, w) * 0.10) ** 2
    cands = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if not min_area < area < max_area:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        aspect = bw / bh
        # solid ink, not a hollow box (ID write-in boxes) or a filled circle (0.785)
        ink = cv2.countNonZero(th[y:y + bh, x:x + bw]) / (bw * bh)
        if 0.7 < aspect < 1.4 and ink > 0.85:
            m = cv2.moments(cnt)
            cands.append((m["m10"] / m["m00"], m["m01"] / m["m00"], area))
    if len(cands) < 4:
        raise SheetNotFound("fewer than 4 corner squares visible")

    corners = [(0, 0), (w, 0), (w, h), (0, h)]  # TL TR BR BL
    picked = []
    for cx, cy in corners:
        best = min(cands, key=lambda c: (c[0] - cx) ** 2 + (c[1] - cy) ** 2)
        picked.append(best[:2])
    if len({p for p in picked}) < 4:
        raise SheetNotFound("corner squares ambiguous")
    return np.array(picked, dtype=np.float32)


def _warp(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    src = _find_markers(gray)
    dst = np.array([(x * PX_PER_MM, y * PX_PER_MM) for x, y in L.marker_centres()],
                   dtype=np.float32)
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(gray, M, (W, H))


# ---------------------------------------------------------------- step 3
def _fill_ratios(warped: np.ndarray) -> dict[tuple[str, str], float]:
    # Local threshold copes with shadows across the page.
    th = cv2.adaptiveThreshold(cv2.GaussianBlur(warped, (3, 3), 0), 255,
                               cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                               61, 15)
    r = int(L.BUBBLE_R * PX_PER_MM * 0.7)  # inner circle: ignore printed outline
    mask = np.zeros((2 * r + 1, 2 * r + 1), np.uint8)
    cv2.circle(mask, (r, r), r, 255, -1)
    area = cv2.countNonZero(mask)
    out = {}
    for b in L.all_bubbles():
        x, y = int(b.x * PX_PER_MM), int(b.y * PX_PER_MM)
        patch = th[y - r:y + r + 1, x - r:x + r + 1]
        out[(b.group, b.value)] = cv2.countNonZero(cv2.bitwise_and(patch, mask)) / area
    return out


# ---------------------------------------------------------------- step 4
def _decide(fills: dict[str, float], multiple_as_wrong: bool = False) -> QuestionRead:
    """multiple_as_wrong: two or more filled bubbles become the answer MULTIPLE_MARK (scored wrong), not a flag.
    Never for the student ID: a digit must be read, never assumed."""
    ranked = sorted(fills.items(), key=lambda kv: kv[1], reverse=True)
    (top_opt, top), (_, second) = ranked[0], ranked[1]
    rounded = {k: round(v, 2) for k, v in fills.items()}
    if top < settings.FILL_BLANK:
        return QuestionRead(None, False, "blank", rounded)
    if second >= settings.FILL_MARKED:
        if multiple_as_wrong:
            return QuestionRead(settings.MULTIPLE_MARK, False, "multiple", rounded)
        return QuestionRead(None, True, "multiple", rounded)
    if top < settings.FILL_MARKED:
        return QuestionRead(None, True, "ambiguous", rounded)
    if top - second < settings.MIN_GAP or second > settings.FILL_BLANK:
        return QuestionRead(None, True, "erasure or stray mark", rounded)
    return QuestionRead(top_opt, False, "", rounded)


def read_sheet(path: Path, debug_dir: Path | None = None) -> SheetRead:
    img = cv2.imread(str(path))
    if img is None:
        raise SheetNotFound("image could not be opened")
    warped = _warp(img)
    ratios = _fill_ratios(warped)

    grouped: dict[str, dict[str, float]] = {}
    for (group, value), f in ratios.items():
        grouped.setdefault(group, {})[value] = f

    # Student ID
    digits, id_flagged = [], False
    for col in range(settings.ID_DIGITS):
        q = _decide(grouped[f"ID{col}"])
        if q.answer is None:
            id_flagged = True
            digits.append("?")
        else:
            digits.append(q.answer)
    student_id = "".join(digits)

    questions = {g: _decide(f, settings.MULTIPLE_IS_WRONG) for g, f in grouped.items() if not g.startswith("ID")}
    any_flag = id_flagged or any(q.flagged for q in questions.values())

    debug_path = None
    if debug_dir:
        debug_path = str(debug_dir / f"{path.stem}_warped.jpg")
        _draw_debug(warped, questions, debug_path)

    return SheetRead(student_id if not id_flagged else None, id_flagged, questions,
                     "Needs review" if any_flag else "Uploaded", debug_path)


def _draw_debug(warped, questions, out_path) -> None:
    vis = cv2.cvtColor(warped, cv2.COLOR_GRAY2BGR)
    r = int(L.BUBBLE_R * PX_PER_MM)
    for b in L.answer_bubbles():
        q = questions[b.group]
        colour = None
        if q.flagged:
            colour = (0, 140, 255)
        elif q.answer == settings.MULTIPLE_MARK:
            colour = (40, 40, 220)          # two answers: counted wrong
        elif q.answer == b.value:
            colour = (0, 180, 0)
        if colour:
            cv2.circle(vis, (int(b.x * PX_PER_MM), int(b.y * PX_PER_MM)), r + 2, colour, 2)
    cv2.imwrite(out_path, vis)


if __name__ == "__main__":
    import json, sys
    res = read_sheet(Path(sys.argv[1]))
    print(json.dumps({"id": res.student_id, "status": res.status,
                      "flagged": [k for k, v in res.questions.items() if v.flagged]},
                     indent=2))
