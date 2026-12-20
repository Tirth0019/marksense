"""Imported Writing reports: the centre marks Writing in ChatGPT (to her "GATE Writing Assessment &
Reporting Guide") and sends one report per student, as Word (.docx) or PDF.

They are uploaded on the website (Reports -> Upload Writing reports, or one on a sheet's check page),
or with tools/import_writing_reports.py, into data/writing_reports/<test_id>/<student_id>.json
(the original file beside it in originals/). When a sheet has such a report:
  * its Writing mark is the report's score (no criteria typed on the check page), and
  * the parent report shows the Writing report built from it instead of the rubric card.
A mock (or a student) without one keeps the hand-entered rubric.
"""
import json
import re
import secrets
import shutil
import time
from pathlib import Path

import settings

DIR = settings.DATA_DIR / "writing_reports"
SECTION = "Writing report"   # responses-format section carrying the JSON to the report engine


def path(test_id: str, student_id: str) -> Path:
    return DIR / test_id / f"{student_id}.json"


def load(test_id: str | None, student_id: str | None) -> dict | None:
    if not test_id or not student_id:
        return None
    try:
        return json.loads(path(test_id, student_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def for_result(r: dict) -> dict | None:
    return load(r.get("test_id"), r.get("student_id"))


MAX_FILE_BYTES = 15 * 1024 * 1024
EXTS = (".docx", ".pdf")


def _safe_id(x: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", x or ""):
        raise ValueError("bad id")
    return x


def save(test_id: str, student_id: str, rep: dict, filename: str, data: bytes) -> None:
    """Store a parsed report and its original file (replacing any earlier one)."""
    d = DIR / _safe_id(test_id)
    (d / "originals").mkdir(parents=True, exist_ok=True)
    ext = ".pdf" if data[:5] == b"%PDF-" else ".docx"
    for old in (d / "originals").glob(f"{_safe_id(student_id)}.*"):
        old.unlink()
    (d / "originals" / f"{student_id}{ext}").write_bytes(data)
    rep = {**rep, "student_id": student_id, "source_file": filename, "imported_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tmp = d / f".{student_id}.json.tmp"
    tmp.write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / f"{student_id}.json")


def remove(test_id: str, student_id: str) -> bool:
    d = DIR / _safe_id(test_id)
    found = False
    for p in [d / f"{_safe_id(student_id)}.json", *(d / "originals").glob(f"{student_id}.*")]:
        if p.exists():
            p.unlink()
            found = True
    return found


def all_for(test_id: str) -> dict[str, dict]:
    """student_id -> report, for one mock."""
    d = DIR / _safe_id(test_id)
    out = {}
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            out[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return out


def original(test_id: str, student_id: str) -> Path | None:
    d = DIR / _safe_id(test_id) / "originals"
    return next(iter(sorted(d.glob(f"{_safe_id(student_id)}.*"))), None) if d.exists() else None


# ---------------------------------------------------------------- matching a report to a student
def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", (s or "").lower().replace("-", " ")).split())


def match(names: list[str], students: dict[str, dict], prefer: set[str] = frozenset()) -> tuple[str | None, str]:
    """(student_id, how) for the names a report gives (full name, then first name). Students in `prefer`
    (those with a sheet in this mock) win a tie. None + the reason when there is no single match."""
    names = [n for n in names if _norm(n)]
    for n in names:
        full = [sid for sid, s in students.items() if _norm(s["name"]) == _norm(n)]
        if len(full) == 1:
            return full[0], "full name"
    for n in names:
        first = _norm(n).split()[0]
        hits = [sid for sid, s in students.items() if _norm(s["name"]).split()[:1] == [first]]
        if len(hits) > 1 and prefer:
            hits = [h for h in hits if h in prefer] or hits
        if len(hits) == 1:
            return hits[0], "first name"
        if hits:
            return None, f"{len(hits)} students called {first.title()}: choose one"
    shown = names[0] if names else "?"
    return None, f"no student called {shown}: choose one"


def names_in(rep: dict, filename: str = "") -> list[str]:
    """Names to match on: the report's own, then the file name's first word (Anayah_GATE_... -> Anayah)."""
    out = [rep.get("name", ""), rep.get("first_name", "")]
    stem = re.split(r"[_\-. ]", Path(filename).stem)[0] if filename else ""
    if stem and stem.isalpha():
        out.append(stem)
    return [n for n in out if n]


# ---------------------------------------------------------------- uploads waiting for "Save"
PENDING_HOURS = 24


def _pending_dir(test_id: str) -> Path:
    return DIR / _safe_id(test_id) / "_pending"


def stage(test_id: str, files: list[tuple[str, bytes]], students: dict, prefer: set[str]) -> tuple[str, list[dict]]:
    """Read every uploaded file; keep them until the tutor presses Save. Returns (token, rows)."""
    base = _pending_dir(test_id)
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():   # tidy uploads nobody saved
        if old.is_dir() and time.time() - old.stat().st_mtime > PENDING_HOURS * 3600:
            shutil.rmtree(old, ignore_errors=True)
    token = secrets.token_urlsafe(12)
    d = base / token
    d.mkdir()
    rows = []
    for i, (name, data) in enumerate(files):
        row = {"i": i, "file": Path(name or f"file{i}").name[:120], "error": "", "student_id": None, "how": "", "rep": None}
        if Path(row["file"]).name.startswith("~$"):
            continue                              # Word's lock file
        if len(data) > MAX_FILE_BYTES:
            row["error"] = "larger than 15 MB"
        else:
            try:
                rep = parse_file(row["file"], data)
                row["rep"] = rep
                row["student_id"], row["how"] = match(names_in(rep, row["file"]), students, prefer)
            except Exception as e:   # noqa: BLE001 - shown to the tutor, never a crash
                row["error"] = str(e) or "could not read this file"
        (d / f"{i}.bin").write_bytes(data[:MAX_FILE_BYTES])
        rows.append(row)
    (d / "rows.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return token, rows


def pending(test_id: str, token: str) -> tuple[list[dict], Path] | None:
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,32}", token or ""):
            return None
        d = _pending_dir(test_id) / token
        if not d.is_dir():
            return None
        return json.loads((d / "rows.json").read_text(encoding="utf-8")), d
    except (OSError, ValueError):
        return None


def drop_pending(test_id: str, token: str) -> None:
    if re.fullmatch(r"[A-Za-z0-9_-]{8,32}", token or ""):
        shutil.rmtree(_pending_dir(test_id) / token, ignore_errors=True)


# ------------------------------------------------------------------ reading a .docx
# The reports come from ChatGPT, so headings and layout differ from file to file. We go by keywords.
AREAS = ("Ideas and content", "Organisation and structure", "Voice and language")
_MARK = re.compile(r"^(?P<label>[A-Za-z][^\d]*?)\s*(?:[—–-]\s*)?(?P<mark>\d+(?:\.\d+)?)\s*/\s*(?P<max>\d+)\s*$")
_NUM = re.compile(r"^\s*\d+[.)]\s*(.*)$", re.S)
_QUOTES = "\u201c\"\u2018'"


def _blocks(doc):
    """(style, raw text, table rows) for every non-empty paragraph and table, in order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, doc)
            if p.text.strip():
                yield p.style.name, p.text, None
        elif tag == "tbl":
            t = Table(el, doc)
            yield "TABLE", "", [[c.text for c in row.cells] for row in t.rows]


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("\u00a0", " ")).strip()


def _section(low: str) -> str | None:
    """Which part of the report a heading starts (None = not a heading we know)."""
    tests = [("end", ("original handwritten", "parent summary")), ("prompt", ("supplied prompt",)),
             ("check", ("development check",)), ("priority", ("#1 priority", "number one priority")),
             ("rubric", ("rubric", "marking breakdown", "marks breakdown")),
             ("working", ("already working", "what went well", "strengths and")),
             ("targets", ("targets",)), ("challenge", ("challenge",)),
             ("lines", ("line-by-line", "line by line", "detailed writing feedback", "writing improvements",
                        "specific improvements", "sentence-level", "coaching", "own sentences", "feedback on"))]
    for name, keys in tests:
        if any(k in low for k in keys):
            return name
    if re.fullmatch(r"what .+ wrote", low):
        return "wrote"
    return None


def parse_docx(file) -> dict:
    """A Word report (path or file object)."""
    import docx
    return parse_blocks(list(_blocks(docx.Document(file))))


_BULLETS = "\u2022\uf0b7\uf0a7\u25cf\u25aa\u25e6\u2023\u00b7"
_TARGET = re.compile(r"^(?:\d+[.)]\s*)?(Prompt|Ideas|Structure|Organisation|Voice|Language|Vocabulary|Clarity)\b\s*[\u2014\u2013:-]?\s+(.+)$")
_STARTS = re.compile(r"^(?:[\u2022\uf0b7\uf0a7\u25cf\u25aa]|[-*]\s|(?:Ideas and content|Organisation and structure|Voice and language)\b|\d+[.)]\s|[\u201c\"]|why improve\b|stronger version\b|status:|next action:|"
                     r"next step:|(?:prompt|ideas|structure|language|voice)\s*(?:[\u2014\u2013:-]|\s{2}))", re.I)


def _pdf_blocks(file):
    """A PDF report as (style, text, table) blocks, like _blocks. PDFs have no paragraph styles, so
    lines are joined into paragraphs by font: a bold or larger line starts a new paragraph (headings,
    criterion labels), as do bullets, numbers, quotes and the usual labels. Repeated page headers go."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTChar, LTTextContainer, LTTextLine
    lines, marks = [], set()
    for page in extract_pages(file, laparams=LAParams(line_margin=0.4)):
        boxes = sorted((el for el in page if isinstance(el, LTTextContainer)), key=lambda e: (-round(e.y1), e.x0))
        for box in boxes:
            for ln in box:
                if not isinstance(ln, LTTextLine) or not ln.get_text().strip():
                    continue
                chars = [ch for ch in ln if isinstance(ch, LTChar) and ch.get_text().strip()]
                if chars and all(ch.get_text() in _BULLETS for ch in chars):
                    marks.update((page.pageid, round(ch.y1)) for ch in chars)   # list bullets drawn apart
                    continue
                size = max((ch.size for ch in chars), default=0)
                bold = bool(chars) and sum("bold" in ch.fontname.lower() for ch in chars) > len(chars) / 2
                lines.append({"text": _clean(ln.get_text()), "size": round(size, 1), "bold": bold, "box": id(box),
                              "top": ln.y1, "bottom": ln.y0, "page": page.pageid})
    if not lines:
        raise ValueError("no text in this PDF (a scan or a photo?): ask for the Word file or a PDF saved from it")
    body = sorted(l["size"] for l in lines)[len(lines) // 2]
    paras = []
    for l in lines:
        prev = paras[-1] if paras else None
        gap = (prev["bottom"] - l["top"]) if prev and prev["page"] == l["page"] else 99
        bullet = any((l["page"], round(l["top"]) + d) in marks for d in (-2, -1, 0, 1, 2))
        new = (prev is None or l["box"] != prev["box"] or l["bold"] != prev["bold"] or l["size"] != prev["size"]
               or gap > 0.45 * max(l["size"], 1) or bullet  # paragraph spacing / a list bullet
               or _STARTS.match(l["text"]) or _MARK.match(prev["text"]) or re.fullmatch(r"\d+", prev["text"]))
        if new:
            paras.append(dict(l))
        else:
            prev["text"] += " " + l["text"]
            prev["bottom"] = l["bottom"]
    joined = []
    for p in paras:   # a table cell split from its label: "Ideas and content" + "20 / 60"
        if joined and re.fullmatch(r"\d+(?:\.\d+)?\s*/\s*\d+", p["text"]) and "/" not in joined[-1]["text"] \
                and len(joined[-1]["text"]) < 45:
            joined[-1]["text"] += " " + p["text"]
        else:
            joined.append(p)
    paras = joined
    counts = {}
    for p in paras:
        counts[p["text"]] = counts.get(p["text"], 0) + 1
    out, titled = [], False
    for p in paras:
        t = p["text"]
        labelish = _MARK.match(t) or _STARTS.match(t) or re.match(r"(?i)paragraphs? \d|example \d", t)
        if counts[t] > 1 and len(t) < 90 and not labelish and (t.isupper() or counts[t] > 2
                                                              or any(ch in t for ch in "|\u2022\u00b7")):
            continue                      # running header / footer
        if re.fullmatch(r"(page\s*)?\d+(\s+of\s+\d+)?", t, re.I) and (t.lower().startswith("page") or " of " in t):
            continue                      # page number
        if not t.strip():
            continue
        style = "Normal"
        if p["size"] > body * 1.6 and not titled:
            style, titled = "Title", True
        elif (p["size"] > body * 1.12 or p["bold"]) and len(t) < 70:
            style = "Heading 1"
        out.append((style, t, None))
    return out


def parse_pdf(file) -> dict:
    return parse_blocks(_pdf_blocks(file))


def parse_file(name: str, data: bytes) -> dict:
    """An uploaded report: .docx or .pdf, by name and content. Raises ValueError with a plain reason."""
    import io
    low = name.lower()
    if data[:4] == b"PK\x03\x04" and low.endswith(".docx"):
        return parse_docx(io.BytesIO(data))
    if data[:5] == b"%PDF-":
        return parse_pdf(io.BytesIO(data))
    if low.endswith(".doc"):
        raise ValueError("old Word format (.doc): save it as .docx or PDF")
    raise ValueError("not a Word (.docx) or PDF file")


def parse_blocks(blocks) -> dict:
    """The parts of one report we print. Raises ValueError naming what is missing."""
    out = {"name": "", "summary": "", "prompt": "", "check": "", "priority": "", "title": "",
           "score": None, "band": "", "areas": [], "criteria": [], "lines": [], "working": [],
           "targets": [], "challenge": ""}
    section, pending, first_name = None, None, ""
    for style, raw, table in blocks:
        text = _clean(raw)
        if table is not None:
            flat = _clean(" ".join(c for row in table for c in row))
            if section in (None, "prompt"):
                _scores(out, flat)
                if not first_name and (m := re.search(r"STUDENT\s+([A-Z][a-z]+)", flat)):
                    first_name = m.group(1).lower()
            elif section == "rubric":
                for row in table:
                    m = _MARK.match(_clean(" ".join(row)))
                    area = m and next((a for a in AREAS if m.group("label").lower().startswith(a.lower())), None)
                    if area:
                        out["areas"] = [x for x in out["areas"] if x[0] != area] + [[area, float(m.group("mark")), float(m.group("max"))]]
                        out["_area"] = area
            continue
        low = text.lower().rstrip(":")
        is_head = style.startswith("Heading") or style == "Title" or len(text) < 45
        if style == "Title" and not out["name"]:
            out["name"] = re.split(r"\s*\|\s*|\s+[—–]\s+", text)[0]
        is_area = any(low.startswith(a.lower()) for a in AREAS)
        if is_head and not is_area and (sec := _section(low)):
            section, pending = sec, None
            if sec == "wrote":
                first_name = re.fullmatch(r"what (.+) wrote", low).group(1)
            continue
        # inline "Supplied prompt: ..." / "Prompt: ..." in the header
        m = re.match(r"^(?:supplied prompt|prompt|stimulus)\b\s*:?\s*(.+)$", text, re.I)
        if m and section in (None, "prompt"):
            out["prompt"] = m.group(1)
            continue
        if section is None or section == "prompt":
            if _scores(out, text):
                continue
            if section == "prompt":
                out["prompt"] = (out["prompt"] + " " + text).strip()
            elif "\u2022" in text and re.search(r"Year \d", text):
                if not out["name"] or "GATE" in out["name"] or "assessment" in out["name"].lower():
                    out["name"] = text.split("\u2022")[0].strip()
            elif len(text) > 80 and not text.isupper() and not (re.search(r"Year \d", text) and ("|" in text or "\u2022" in text)):
                out["summary"] = (out["summary"] + " " + text).strip()
        elif section in ("check", "priority", "challenge"):
            prev = out[section]
            joint = " " if not prev or prev[-1] in ".!?:" else " \u2014 "
            out[section] = (prev + joint + text).strip() if prev else text
        elif section == "wrote":
            if low.startswith("title:"):
                out["title"] = text.split(":", 1)[1].strip()
        elif section == "rubric":
            m = _MARK.match(text)
            if m and len(text) < 80:
                label = m.group("label").strip(" \u2014\u2013-:")
                mark, top = float(m.group("mark")), float(m.group("max"))
                area = next((a for a in AREAS if label.lower().startswith(a.lower())), None)
                if area:
                    out["areas"] = [x for x in out["areas"] if x[0] != area] + [[area, mark, top]]
                    out["_area"] = area
                else:
                    out["criteria"].append({"area": out.get("_area"), "label": label, "mark": mark,
                                            "max": top, "comment": ""})
            elif out["criteria"]:
                c = out["criteria"][-1]
                c["comment"] = (c["comment"] + " " + text).strip()
        elif section == "lines":
            _line(out["lines"], text, low)
        elif section == "working":
            item = text.lstrip(_BULLETS + "-* ").strip()
            if item and out["working"] and out["working"][-1][-1:] not in ".!?\u201d\"":
                out["working"][-1] += " " + item     # a wrapped line of the same point
            elif item:
                out["working"].append(item)
        elif section == "targets":
            body = raw.replace("\u00a0", " ").strip().lstrip(_BULLETS + "-* ")
            if (m := _TARGET.match(_clean(body))) and not re.match(r"^\S+\s*[\u2014\u2013:]|\S+\s{2}", body):
                out["targets"].append([m.group(1), _clean(m.group(2))])
                continue
            body = re.sub(r"^\d+[.)]\s*", "", body)
            if not body.strip():
                continue
            parts = re.split(r"\s+[—–]\s+|\s{2,}|\t|:\s+", body, maxsplit=1)
            if len(parts) == 2 and len(parts[0]) < 25:
                out["targets"].append([_clean(parts[0]), _clean(parts[1])])
            elif out["targets"] and out["targets"][-1][1][-1:] not in ".!?":
                out["targets"][-1][1] += " " + _clean(body)
            else:
                out["targets"].append(["", _clean(body)])
    out.pop("_area", None)
    for l in out["lines"]:
        l.pop("_next", None)
        l["quote"] = l["quote"].replace("\n", " ").strip().strip("\u201c\u201d\"").strip()
        l["stronger"] = l["stronger"].strip().strip("\u201c\u201d\"").strip()
    out["lines"] = [l for l in out["lines"] if l["quote"] or l["why"]]
    out["first_name"] = first_name.title() if first_name else out["name"].split()[0] if out["name"] else ""
    out["check"] = re.sub(r"^(?:development )?status:\s*", "", out["check"], flags=re.I)
    out["check"] = re.sub(r"\s*next writing target:\s*", " \u2014 Next step: ", out["check"], flags=re.I)
    out["check"] = re.sub(r"\s*next action:\s*", " \u2014 Next step: ", out["check"], flags=re.I)
    out["check"] = re.sub(r"(\s*\u2014\s*){2,}", " \u2014 ", out["check"]).replace(". \u2014 ", ". ")
    if not out["areas"] and out["criteria"]:
        tot = {}
        for c in out["criteria"]:
            t = tot.setdefault(c["area"] or "Writing", [0, 0])
            t[0] += c["mark"]; t[1] += c["max"]
        out["areas"] = [[k, v[0], v[1]] for k, v in tot.items()]
    if not out["name"] or re.search(r"(?i)\b(gate|mock|assessment|report|writing)\b", out["name"]):
        out["name"] = out["first_name"]
    problems = [k for k in ("score", "name") if not out.get(k)]
    if not out["criteria"]:
        problems.append("rubric criteria")
    if not out["lines"]:
        problems.append("line-by-line feedback")
    if problems:
        raise ValueError("could not find " + ", ".join(problems))
    out["warnings"] = []
    total = sum(c["mark"] for c in out["criteria"])
    if abs(total - out["score"]) > 0.01:
        out["warnings"].append(f"criteria add up to {total:g}, the report says {out['score']:g}")
    for a in out["areas"]:
        got = sum(c["mark"] for c in out["criteria"] if c["area"] == a[0])
        if abs(got - a[1]) > 0.01:
            out["warnings"].append(f"{a[0]}: criteria add up to {got:g}, heading says {a[1]:g}")
    if any(not (l["why"] and l["stronger"]) for l in out["lines"]):
        out["warnings"].append("a line-by-line item is missing its Why improve or Stronger version")
    return out


def _scores(out: dict, text: str) -> bool:
    """Pick the overall score, the band and any headline area marks out of a header line or table."""
    found = False
    if out["score"] is None and (m := re.search(r"(\d+(?:\.\d+)?)\s*/\s*100\b", text)):
        out["score"], found = float(m.group(1)), True
    if not out["band"] and (b := re.search(r"STT Band:\s*([A-Za-z]+(?: [a-z]+)?)", text)):
        out["band"], found = b.group(1).strip(), True
        if out["band"].lower().endswith(" performance"):
            out["band"] = out["band"][:-12]
    for a in re.finditer(r"(\d+(?:\.\d+)?)\s*/\s*(\d+)\s*(Ideas and content|Organisation and structure|Voice and language)"
                         r"|(Ideas and content|Organisation and structure|Voice and language)\s*(\d+(?:\.\d+)?)\s*/\s*(\d+)", text):
        found = True
    return found


def _line(items: list, text: str, low: str) -> None:
    """One paragraph of the line-by-line feedback: a quote, a label, or the text after a label."""
    for label, key in (("why improve", "why"), ("stronger version", "stronger")):
        if low.startswith(label):
            rest = text[len(label):].strip(" :\u2014\u2013-")
            if not items:
                items.append({"quote": "", "why": "", "stronger": ""})
            if rest:
                items[-1][key] = rest
                items[-1]["_next"] = None
            else:
                items[-1]["_next"] = key
            return
    if re.fullmatch(r"example \d+", low) or re.match(r"paragraphs? \d+", low):
        items.append({"quote": "", "why": "", "stronger": ""})
        return
    cur = items[-1] if items else None
    if cur is not None and cur.get("_next"):
        cur[cur.pop("_next")] = text.strip()
        return
    m = _NUM.match(text)
    body = m.group(1).strip() if m else text
    if m or (body[:1] in _QUOTES and (cur is None or cur["stronger"] or cur["why"])):
        if cur is not None and not cur["quote"] and not cur["why"]:
            pass                              # an "Example 3" heading already opened it
        else:
            items.append({"quote": "", "why": "", "stronger": ""})
            cur = items[-1]
        if re.fullmatch(r"paragraph \d+", body.lower()):
            return                            # "1. Paragraph 1": the quote follows
        cur["quote"] = body
        return
    if cur is None:
        return
    if not cur["quote"]:
        cur["quote"] = text
    else:
        k = "stronger" if cur["stronger"] else "why" if cur["why"] else "quote"
        cur[k] = (cur[k] + " " + text).strip()
