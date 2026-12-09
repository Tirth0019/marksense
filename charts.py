"""Tiny inline SVG line charts for the student page (no images, sharp on phones)."""
from html import escape


def line_chart(points: list[tuple[str, float | None]], max_value: float, colour: str = "currentColor",
               width: int = 320, height: int = 120) -> str:
    """points: (label, value or None). None = mock not sat: a gap in the line, not a zero."""
    if not points:
        return ""
    pad_l, pad_r, pad_t, pad_b = 30, 10, 10, 22
    w, h = width - pad_l - pad_r, height - pad_t - pad_b
    n = len(points)
    x = (lambda i: pad_l + (w / 2 if n == 1 else i * w / (n - 1)))
    y = (lambda v: pad_t + h - (v / max_value) * h if max_value else pad_t + h)
    parts = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" '
             f'aria-label="{escape(", ".join(f"{l}: {v:g}" for l, v in points if v is not None))}">']
    for frac in (0, 0.5, 1):  # grid + y labels
        gy = y(max_value * frac)
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{gy:.1f}" y2="{gy:.1f}" class="grid"/>'
                     f'<text x="{pad_l - 5}" y="{gy + 3:.1f}" class="ylab">{max_value * frac:g}</text>')
    seg: list[str] = []
    for i, (_, v) in enumerate(points + [("", None)]):  # sentinel closes the last segment
        if v is None:
            if len(seg) > 1:
                parts.append(f'<polyline points="{" ".join(seg)}" fill="none" stroke="{colour}" stroke-width="2"/>')
            seg = []
        else:
            seg.append(f"{x(i):.1f},{y(v):.1f}")
    for i, (label, v) in enumerate(points):
        if v is not None:
            parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3" fill="{colour}"><title>{escape(label)}: {v:g}</title></circle>')
        if n <= 8 or i in (0, n - 1):
            parts.append(f'<text x="{x(i):.1f}" y="{height - 6}" class="xlab">{escape(label)}</text>')
    parts.append("</svg>")
    return "".join(parts)
