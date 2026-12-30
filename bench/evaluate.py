"""Compare breakwho, the TypeScript compiler and a plain word search, line by line.

usage: evaluate.py KIND [what_if] [-v], where KIND is clients (npm packages, used for tuning) | repos (awesome-actions list, held out)
"""

import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

from breakwho.client import BUNDLED, SKIP
from breakwho.impact import judge
from breakwho.spec import Spec, compare

ROOT = Path(__file__).resolve().parent.parent
kind = sys.argv[1]
pretend = "what_if" in sys.argv
old, new = (Spec.load(ROOT / "data" / f"{v}.json") for v in ("2022-11-28", "what-if" if pretend else "2026-03-10"))
field = "what_if" if pretend else "lines"
kind_out = kind + ("-what-if" if pretend else "")
changes = compare(old, new)
# Names a person would search for after reading the changelog. Migration resources lose dozens of common names, so those are left out.
NAMES = {c.path[-1] for c in changes if c.kind in ("reply field", "request field") and "migrations" not in c.op}
WORD = re.compile(r"\b(" + "|".join(sorted(NAMES)) + r")\b")
verdicts, rows, projects = {}, [], []


def look(path):
    d = json.loads(path.read_text())
    files = {n: t for n, t in (d.get("files") or {}).items() if not SKIP.search(n) and len(t) <= BUNDLED}
    if not re.search(r"octokit|actions/github|api\.github\.com", "\n".join(files.values())):
        return None
    p = judge(d["name"], old, changes, files)
    if not p.calls:
        return {"verdict": "none"}, []
    ours = {((b.use or b.call).file, (b.use or b.call).line) for b in p.breaks}
    seen = {(u.file, u.line) for u in p.unsure}
    found = {(n, i) for n, t in files.items() for i, line in enumerate(t.split("\n"), 1) if WORD.search(line)}
    key = ROOT / "data/oracle" / f"answers-{kind}" / path.name
    answer = json.loads(key.read_text()) if key.exists() else None
    compiled = {(f, n) for f, n, _, _ in answer[field]} if answer and field in answer else set()
    row = ({"name": d["name"], "version": d["version"][:12], "verdict": p.verdict, "calls": len(p.calls), "touched": len(p.touched),
                     "breaks": len(ours), "compiler": len(compiled), "word_search": len(found)})
    lines = []
    for at in sorted(ours | compiled | found):
        lines.append({"project": d["name"], "file": at[0], "line": at[1], "breakwho": at in ours, "compiler": at in compiled, "words": at in found,
                     "unsure": at in seen, "text": files[at[0]].split("\n")[at[1] - 1].strip()[:160]})
    return row, lines


with Pool(6) as pool:
    for got in pool.imap(look, sorted((ROOT / "data" / kind).glob("*.json"))):
        if got:
            verdicts[got[0]["verdict"]] = verdicts.get(got[0]["verdict"], 0) + 1
            if got[0]["verdict"] != "none":
                projects.append(got[0])
                rows += got[1]
count = lambda *want: sum(all(r[w] for w in want) for r in rows)
summary = {
    "projects_that_call_the_api": len(projects), "verdicts": verdicts, "calls": sum(p["calls"] for p in projects),
    "lines": {"breakwho": count("breakwho"), "compiler": count("compiler"), "word_search": count("words")},
    "compiler_lines_found": {"breakwho": count("compiler", "breakwho"), "word_search": count("compiler", "words")},
    "projects_flagged": {w: len({r["project"] for r in rows if r[w]}) for w in ("breakwho", "compiler", "words")},
}
(ROOT / "bench/results").mkdir(exist_ok=True)
(ROOT / f"bench/results/{kind_out}.json").write_text(json.dumps({"summary": summary, "projects": projects}, indent=1))
(ROOT / f"data/lines-{kind_out}.json").write_text(json.dumps(rows, indent=1))
print(json.dumps(summary, indent=1))
if "-v" in sys.argv:
    for r in rows:
        if r["breakwho"] or r["compiler"]:
            print("B" if r["breakwho"] else "-", "C" if r["compiler"] else "-", "W" if r["words"] else "-", r["project"], r["file"], r["line"], r["text"][:120])
