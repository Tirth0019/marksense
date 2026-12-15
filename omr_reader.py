"""Read a photographed answer sheet.

Pipeline:
  1. find the four corner squares
  2. warp the page flat to a fixed pixel grid (PX_PER_MM)
  3. find each row of bubbles on the page (photos bend), measure how dark every bubble is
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
# Real photos are never perfectly flat: a page lying over a book edge or curling slightly bends the
# grid by up to a row after the corner warp. So each row of bubbles is found on the page itself:
#   - darkness = how much darker than the paper around it (shadows and grey paper cancel out)
#   - every printed bubble, empty or filled, is a dark ring: a ring detector finds them
#   - each block (Student ID, each section) is anchored at its first and last row, where blank paper
#     beyond the grid stops it locking one row off, then followed row by row (small steps only)
#   - the two passes (from the top, from the bottom) must agree, or the row is flagged
TRACK_STEP = 8          # px a row may move relative to the row before it
ANCHOR_DY, ANCHOR_DX = 44, 30   # px the first / last row may be off after the warp
AGREE_PX = 6


def _dark_map(warped: np.ndarray) -> np.ndarray:
    paper = cv2.morphologyEx(warped, cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8)).astype(np.float32)
    return np.clip(1 - warped.astype(np.float32) / np.maximum(paper, 1), 0, 1)


def _ring_map(dark: np.ndarray) -> np.ndarray:
    r = L.BUBBLE_R * PX_PER_MM
    k = int(r * 1.4) + 1
    yy, xx = np.mgrid[-k:k + 1, -k:k + 1]
    rr = np.sqrt(xx * xx + yy * yy)
    ring = ((rr >= 0.8 * r) & (rr <= 1.1 * r)).astype(np.float32)
    around = ((rr >= 1.18 * r) & (rr <= 1.35 * r)).astype(np.float32)
    return cv2.filter2D(dark, -1, ring / ring.sum() - around / around.sum())


def _blocks() -> list[list[list]]:
    """Each block is a list of rows; a row of bubbles moves together."""
    ids = L.id_bubbles()
    out = [[[b for b in ids if b.value == str(d)] for d in range(10)]]
    ans = L.answer_bubbles()
    for s in settings.SECTIONS:
        out.append([[b for b in ans if b.group == f"{s['code']}{q}"]
                    for q in range(1, settings.QUESTIONS_PER_SECTION + 1)])
    return out


def _pts(row) -> np.ndarray:
    return np.array([(b.x * PX_PER_MM, b.y * PX_PER_MM) for b in row])


def _score(S: np.ndarray, pts: np.ndarray, dx: int, dy: int) -> float:
    h, w = S.shape
    xs = np.clip(np.round(pts[:, 0] + dx).astype(int), 0, w - 1)
    ys = np.clip(np.round(pts[:, 1] + dy).astype(int), 0, h - 1)
    return float(S[ys, xs].mean())


def _anchor(S, rows, top: bool) -> tuple[int, int]:
    r0, r1 = _pts(rows[0 if top else -1]), _pts(rows[1 if top else -2])
    beyond = r0 + (r0 - r1)                       # where a row would be past the end: blank paper
    side = r0[1] - r0[0]                          # one bubble to the right
    best = (-9.0, 0, 0)
    for dy in range(-ANCHOR_DY, ANCHOR_DY + 1, 2):
        for dx in range(-ANCHOR_DX, ANCHOR_DX + 1, 2):
            s = (_score(S, r0, dx, dy) + _score(S, r1, dx, dy) - 1.5 * _score(S, beyond, dx, dy)
                 - 0.75 * _score(S, np.vstack([r0[-1:] + side, r1[-1:] + side]), dx, dy)
                 - 0.75 * _score(S, np.vstack([r0[:1] - side, r1[:1] - side]), dx, dy))
            if s > best[0]:
                best = (s, dx, dy)
    return best[1], best[2]


def _track(S, rows, order, start) -> dict[int, tuple[int, int, float]]:
    out, (dx, dy) = {}, start
    for i in order:
        p = _pts(rows[i])
        best = (-9.0, dx, dy)
        for ddy in range(-TRACK_STEP, TRACK_STEP + 1):
            for ddx in range(-TRACK_STEP, TRACK_STEP + 1):
                s = _score(S, p, dx + ddx, dy + ddy)
                if s > best[0]:
                    best = (s, dx + ddx, dy + ddy)
        _, dx, dy = best
        out[i] = (dx, dy, best[0])
    return out


def _row_offsets(S: np.ndarray) -> dict[tuple[str, str], tuple[int, int, bool]]:
    """(group, value) -> (dx, dy, sure) in warped pixels."""
    res = {}
    for rows in _blocks():
        n = len(rows)
        down = _track(S, rows, range(n), _anchor(S, rows, True))
        up = _track(S, rows, range(n - 1, -1, -1), _anchor(S, rows, False))
        for i, row in enumerate(rows):
            a, b = down[i], up[i]
            pick = a if a[2] >= b[2] else b
            sure = abs(a[0] - b[0]) <= AGREE_PX and abs(a[1] - b[1]) <= AGREE_PX
            for bub in row:
                res[(bub.group, bub.value)] = (pick[0], pick[1], sure)
    return res


def _fill_ratios(warped: np.ndarray):
    """Darkness inside each bubble (0 = paper, 1 = black), measured where the bubble really is.
    Returns (fills, offsets)."""
    dark = _dark_map(warped)
    off = _row_offsets(_ring_map(dark))
    r = int(L.BUBBLE_R * PX_PER_MM * 0.6)         # inner part: ignore the printed outline
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    mask = (xx * xx + yy * yy) <= r * r
    h, w = dark.shape
    out = {}
    for b in L.all_bubbles():
        dx, dy, _ = off[(b.group, b.value)]
        x = min(max(int(round(b.x * PX_PER_MM + dx)), r), w - r - 1)
        y = min(max(int(round(b.y * PX_PER_MM + dy)), r), h - r - 1)
        out[(b.group, b.value)] = float(dark[y - r:y + r + 1, x - r:x + r + 1][mask].mean())
    return out, off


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
    ratios, offsets = _fill_ratios(warped)
    unsure = {g for (g, _), (_, _, sure) in offsets.items() if not sure}

    grouped: dict[str, dict[str, float]] = {}
    for (group, value), f in ratios.items():
        grouped.setdefault(group, {})[value] = f

    # Student ID
    digits, id_flagged = [], False
    for col in range(settings.ID_DIGITS):
        q = _decide(grouped[f"ID{col}"])
        if q.answer is None or f"ID{col}" in unsure:
            id_flagged = True
            digits.append("?")
        else:
            digits.append(q.answer)
    student_id = "".join(digits)

    questions = {g: _decide(f, settings.MULTIPLE_IS_WRONG) for g, f in grouped.items() if not g.startswith("ID")}
    for g in unsure & set(questions):       # could not be sure where this row is on the photo
        questions[g] = QuestionRead(None, True, "ambiguous", questions[g].fills)
    # Two answers count as wrong only on a sheet that otherwise reads cleanly. On a sheet with
    # anything unclear, a "double" may be a misread, so a person decides it like any other flag.
    if id_flagged or any(q.flagged for q in questions.values()):
        for g, q in questions.items():
            if q.answer == settings.MULTIPLE_MARK:
                questions[g] = QuestionRead(None, True, "multiple", q.fills)
    any_flag = id_flagged or any(q.flagged for q in questions.values())

    debug_path = None
    if debug_dir:
        debug_path = str(debug_dir / f"{path.stem}_warped.jpg")
        _draw_debug(warped, questions, debug_path, offsets)

    return SheetRead(student_id if not id_flagged else None, id_flagged, questions,
                     "Needs review" if any_flag else "Uploaded", debug_path)


def _draw_debug(warped, questions, out_path, offsets=None) -> None:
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
            dx, dy, _ = (offsets or {}).get((b.group, b.value), (0, 0, True))
            cv2.circle(vis, (int(b.x * PX_PER_MM + dx), int(b.y * PX_PER_MM + dy)), r + 2, colour, 2)
    cv2.imwrite(out_path, vis)


if __name__ == "__main__":
    import json, sys
    res = read_sheet(Path(sys.argv[1]))
    print(json.dumps({"id": res.student_id, "status": res.status,
                      "flagged": [k for k, v in res.questions.items() if v.flagged]},
                     indent=2))
