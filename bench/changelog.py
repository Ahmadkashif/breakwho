"""Compare our list of changes with the one GitHub published for version 2026-03-10."""

import json
import re
import sys
from pathlib import Path

from breakwho.spec import Spec, compare

ROOT = Path(__file__).resolve().parent.parent
# What each published entry removes, in the words of its own title. None: the entry is not about JSON shape.
FIELDS = {
    "Remove deprecated `rate`": ["rate"], "Remove deprecated `permission`": ["permission"], "Updates the \"Get repository content\"": None,
    "Change Content-Type of SARIF": None, "Remove deprecated `use_squash": ["use_squash_pr_title_as_default"],
    "Remove `authorizations_url`": ["authorizations_url"], "Deprecate support for the `beta`": ["emails", "pull_request", "user", "master_branch"],
    "This changeset removes": ["history", "forks"], "Change success status code from `204` to `202`": ["204"],
    "Remove `secret_scanning_push": ["secret_scanning_push_protection_custom_link_enabled"], "Remove `javascript`": ["javascript", "typescript"],
    "Remove deprecated `has_downloads`": ["has_downloads"], "Change create repository response": ["451"], "Change delete organization response": ["451"],
    "Change remove organization member": ["451"], "Change update organization membership": ["451"], "Change accept repository invitation": ["451"],
    "Remove deprecated `hub_url`": ["hub_url"], "Deprecate `cvss`": ["cvss"], "Remove repository detail fields": ["has_wiki", "visibility", "archived"],
    "Remove deprecated `/hub`": None, "Remove `merge_commit_sha`": ["merge_commit_sha"], "Change workflow dispatch response": ["204", "return_run_details"],
    "Remove deprecated singular \"assignee\"": ["assignee"], "Change `selected_repository_ids`": ["[]"], "Remove the `bundle`": ["bundle"],
}


def entries(text):
    for block in re.split(r"\n(?=- \*\*)", text)[1:]:
        title = re.match(r"- \*\*(.+?)\*\*", block, re.S)[1]
        ops = set(re.findall(r"^\s+- `([A-Z]+ /[^`]*)`", block, re.M))
        words = next(v for k, v in FIELDS.items() if title.startswith(k))
        yield title, ops, words


old, new = (Spec.load(ROOT / "data" / f"{v}.json") for v in ("2022-11-28", "2026-03-10"))
ours: dict[str, set[str]] = {}
for c in compare(old, new):
    for word in {c.path[-1] if c.path else c.kind, c.detail}:
        ours.setdefault(word, set()).add(c.op)
rows, published = [], set()
for title, ops, words in entries((ROOT / "data/changelog.md").read_text()):
    if words is None:
        rows.append({"entry": title, "endpoints": len(ops), "found": None})
        continue
    hit = set().union(*(ours.get(w, set()) for w in words)) & ops
    published |= {(w, op) for w in words for op in ops}
    absent = {op for op in ops if op not in old.ops}
    rows.append({"entry": title, "endpoints": len(ops), "found": len(hit), "not_in_description": len(absent), "missed": sorted(ops - hit - absent)})
in_scope = [r for r in rows if r["found"] is not None]
named = {w for ws in FIELDS.values() if ws for w in ws}
extra = sorted((w, op) for w in named for op in ours.get(w, ()) if (w, op) not in published)
summary = {
    "entries": len(rows), "about_shape": len(in_scope), "entries_found": sum(r["found"] > 0 for r in in_scope),
    "endpoint_pairs": sum(r["endpoints"] for r in in_scope), "pairs_found": sum(r["found"] for r in in_scope),
    "pairs_not_in_description": sum(r["not_in_description"] for r in in_scope),
    "pairs_we_list_and_they_do_not": len(extra), "examples": extra[:12],
}
(ROOT / "bench/results").mkdir(exist_ok=True)
(ROOT / "bench/results/changelog.json").write_text(json.dumps({"summary": summary, "entries": rows}, indent=1))
print(json.dumps(summary, indent=1))
for r in rows:
    print(r["found"], "/", r["endpoints"], r["entry"][:90], r.get("missed", ""))
