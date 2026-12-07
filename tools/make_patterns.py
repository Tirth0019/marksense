"""Generate fill-in patterns for the client's sample sheets (plan step 1.8).

    python3 tools/make_patterns.py 5      # -> patterns/sheet_1.json ... + patterns.txt

The .txt is what you email her; the .json files are the truth for
compare_to_pattern.py on Day 3. Also prints pre-filled PDFs you can use yourself.
"""
import json
import random
import sys
from pathlib import Path

import _path  # noqa: F401
import settings

OUT = Path("patterns")


def main(n: int) -> None:
    OUT.mkdir(exist_ok=True)
    lines = []
    for i in range(1, n + 1):
        rnd = random.Random(i)
        sid = f"{900000 + i}"
        answers = {f"{s['code']}{q}": rnd.choice(settings.OPTIONS)
                   for s in settings.SECTIONS for q in range(1, settings.QUESTIONS_PER_SECTION + 1)}
        (OUT / f"sheet_{i}.json").write_text(json.dumps({"id": sid, "answers": answers}, indent=1))
        lines.append(f"Sheet {i}  -  Student ID {sid}")
        for s in settings.SECTIONS:
            code = s["code"]
            row = ", ".join(f"Q{q} {answers[code + str(q)]}"
                            for q in range(1, settings.QUESTIONS_PER_SECTION + 1))
            lines.append(f"  {s['label']}: {row}")
        lines.append("")
    (OUT / "patterns.txt").write_text("\n".join(lines))
    print(f"wrote {n} patterns to {OUT}/")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 5)
