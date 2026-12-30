"""Print a random sample of held-out lines that breakwho flags and the compiler does not, for reading by hand."""

import json
import random
from pathlib import Path

from breakwho.impact import judge
from breakwho.spec import Spec, compare

DATA = Path(__file__).resolve().parent.parent / "data"
rows = [r for r in json.loads((DATA / "lines-repos-what-if.json").read_text()) if r["breakwho"] and not r["compiler"]]
random.seed(7)
old, new = Spec.load(DATA / "2022-11-28.json"), Spec.load(DATA / "what-if.json")
changes, cache = compare(old, new), {}
for i, r in enumerate(random.sample(rows, 50), 1):
    d = cache.setdefault(r["project"], json.loads((DATA / "repos" / (r["project"].replace("/", "__") + ".json")).read_text()))
    if "p" not in d:
        d["p"] = judge(r["project"], old, changes, d["files"])
    b = next(b for b in d["p"].breaks if ((b.use or b.call).file, (b.use or b.call).line) == (r["file"], r["line"]))
    print(f"{i}. {r['project']} {r['file']}:{r['line']} | {b.change.op} {'.'.join(b.change.path)} from {b.call.file}:{b.call.line}")
    code = d["files"][r["file"]].split("\n")
    for n in range(max(0, r["line"] - 4), min(len(code), r["line"] + 1)):
        print("   ", ">" if n == r["line"] - 1 else " ", code[n].strip()[:120])
