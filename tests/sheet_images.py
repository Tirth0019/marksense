"""Draw answer-sheet 'photos' straight from layout.py, so the reader can be tested
without a printer, a camera or a PDF renderer."""
from pathlib import Path

import cv2
import numpy as np

import layout as L
import settings

PX = 10  # px per mm for the flat sheet


def _p(mm: float) -> int:
    return int(round(mm * PX))


def draw_sheet(student_id: str, answers: dict[str, str], half: tuple = (), double: tuple = (),
               id_double_col: int | None = None, hide_corner=None, shade: int = 45,
               erased: tuple = ()) -> np.ndarray:
    """Flat grayscale sheet. answers: {"RC1": "B"}; half: questions with a faint half-filled A;
    double: questions with both A and B filled; shade: grey of the fill (45 dark pen, ~185 light pencil);
    erased: questions whose A was filled and rubbed out (a light grey smudge is left);
    hide_corner: index or tuple of indexes of corner squares to leave out."""
    hidden = hide_corner if isinstance(hide_corner, tuple) else (hide_corner,)
    img = np.full((_p(L.PAGE_H), _p(L.PAGE_W)), 250, np.uint8)
    for i, (cx, cy) in enumerate(L.marker_centres()):
        if i in hidden:
            continue
        s = L.MARKER_SIZE / 2
        cv2.rectangle(img, (_p(cx - s), _p(cy - s)), (_p(cx + s), _p(cy + s)), 0, -1)
    r_out, r_fill = _p(L.BUBBLE_R), _p(L.BUBBLE_R * 0.92)
    for b in L.all_bubbles():
        centre = (_p(b.x), _p(b.y))
        cv2.circle(img, centre, r_out, 90, 2, cv2.LINE_AA)  # printed outline
        if b.kind == "id":
            col = int(b.group[2:])
            fill = student_id[col] == b.value or (col == id_double_col and b.value == "9")
        else:
            fill = answers.get(b.group) == b.value or (b.group in double and b.value in "AB")
        if fill:
            cv2.circle(img, centre, r_fill, shade, -1, cv2.LINE_AA)  # pencil
        elif b.group in erased and b.value == "A":
            cv2.circle(img, centre, r_fill, 175, -1, cv2.LINE_AA)    # rubbed out
        if b.group in half and b.value == "A":
            cv2.ellipse(img, centre, (r_fill, r_fill), 0, 0, 120, 80, -1, cv2.LINE_AA)
    return img


def photograph(flat: np.ndarray, seed: int = 0) -> np.ndarray:
    """Make a flat sheet look like a phone photo: desk background, tilt, perspective,
    uneven light, blur and sensor noise."""
    rng = np.random.default_rng(seed)
    h, w = flat.shape
    W, H = int(w * 1.3), int(h * 1.25)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    jitter = lambda: rng.uniform(-0.025, 0.025) * w  # noqa: E731
    ox, oy = (W - w) / 2, (H - h) / 2
    dst = np.float32([[ox + jitter(), oy + jitter()], [ox + w + jitter(), oy + jitter()],
                      [ox + w + jitter(), oy + h + jitter()], [ox + jitter(), oy + h + jitter()]])
    M = cv2.getPerspectiveTransform(src, dst)
    photo = cv2.warpPerspective(flat, M, (W, H), borderValue=110)  # grey desk
    yy, xx = np.mgrid[0:H, 0:W]
    light = 1.0 - 0.18 * (xx / W) - 0.08 * (yy / H)  # shadow towards one corner
    photo = photo.astype(np.float32) * light
    photo = cv2.GaussianBlur(photo, (5, 5), 1.1)
    photo += rng.normal(0, 4, photo.shape)
    return np.clip(photo, 0, 255).astype(np.uint8)


def save(img: np.ndarray, path: Path) -> Path:
    cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return path


def random_answers(seed: int) -> dict[str, str]:
    rng = np.random.default_rng(seed)
    return {f"{s['code']}{q}": str(rng.choice(settings.OPTIONS))
            for s in settings.SECTIONS for q in range(1, settings.QUESTIONS_PER_SECTION + 1)}
