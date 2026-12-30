"""Pack the two trimmed API versions and the openly licensed clients that the demo reads."""

import gzip
import json
import re
from pathlib import Path

from breakwho.client import BUNDLED, SKIP, Scan
from breakwho.spec import Spec

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src/breakwho/demo_data"
LICENCES = [("MIT", r"Permission is hereby granted, free of charge"), ("Apache-2.0", r"Apache License\s+Version 2\.0"),
            ("ISC", r"Permission to use, copy, modify, and/or distribute"), ("BSD", r"Redistributions of source code must retain")]


def pack(value) -> bytes:
    return gzip.compress(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode(), 9, mtime=0)


OUT.mkdir(exist_ok=True)
for v in ("2022-11-28", "2026-03-10"):
    spec = Spec.load(ROOT / "data" / f"{v}.json")
    (OUT / f"{v}.json.gz").write_bytes(pack(spec.doc))
old = Spec.load(ROOT / "data/2022-11-28.json")
clients, notes, left_out = {}, [], []
for kind in ("clients", "repos"):
    for path in sorted((ROOT / "data" / kind).glob("*.json")):
        d = json.loads(path.read_text())
        text = d.get("license_text") or ""
        licence = next((n for n, p in LICENCES if re.search(p, text)), None)
        files = {n: t for n, t in (d.get("files") or {}).items() if not SKIP.search(n) and len(t) <= BUNDLED
                 and re.search(r"octokit|github|merge|assignee|pull|issue", t, re.I)}
        if not files or not Scan(old, files).calls:
            continue
        if not licence:
            left_out.append(d["name"])
            continue
        npm = kind == "clients"
        url = f"https://www.npmjs.com/package/{d['name']}/v/{d['version']}" if npm else f"https://github.com/{d['name']}/tree/{d['version']}"
        clients[d["name"]] = {"url": url, "version": d["version"][:12], "licence": licence, "licence_text": text, "files": files}
        owner = next((" ".join(m.split()) for m in re.findall(r"(?im)^\W*(copyright (?!notice|owner|license|holder|and |statement|\[yyyy).{3,90})$", text)), "")
        owner = re.sub(r"\s*[<(]?[\w.+-]+@[\w.-]+\w[>)]?", "", owner)  # emails stay in the full licence text only
        notes.append(f"| [{d['name']}]({url}) | {licence} | {owner.replace('|', ' ')} |")
(OUT / "clients.json.gz").write_bytes(pack(clients))
(ROOT / "THIRD_PARTY.md").write_text("# Client code in the demo\n\nSource files copied unchanged. Each project's full licence text is stored beside its code in `src/breakwho/demo_data/clients.json.gz`.\n\n"
                                      "| Project | Licence | Notice |\n|---|---|---|\n" + "\n".join(notes) + "\n")
print(len(clients), "clients;", len(left_out), "left out for lack of an open licence text;", sum(p.stat().st_size for p in OUT.iterdir()) // 1000, "KB")
