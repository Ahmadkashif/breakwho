"""breakwho: which client projects would an API change break?"""

import argparse
import gzip
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from importlib import resources
from pathlib import Path

from .impact import Project, judge
from .spec import Change, Spec, compare

LABEL = {"breaks": "BREAKS", "check": "CHECK BY HAND", "safe": "USES CHANGED ENDPOINTS, SAFELY", "clear": "NOT TOUCHED", "none": "NO API CALLS FOUND"}
CODE = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"}


def say(change: Change) -> str:
    name = ".".join(change.path)
    return {
        "gone": "endpoint removed", "status": f"status {name}, {change.detail}", "needed": f"now requires `{name}`",
        "reply field": f"reply loses `{name}`", "request field": f"request loses `{name}`",
        "reply value": f"`{name}` loses the value `{change.detail}`", "request value": f"`{name}` no longer takes `{change.detail}`",
        "reply type": f"`{name}` changes type, {change.detail}", "request type": f"`{name}` changes type, {change.detail}",
    }[change.kind]


def short(change: Change) -> str:
    """Name used to group one removal that hits many endpoints."""
    last = next((p for p in reversed(change.path) if p != "[]"), "")
    if change.kind == "status":
        return "a status code"
    return "a whole endpoint" if change.kind == "gone" else change.detail if change.kind.endswith("value") else last or "a list entry"


def load(folder: Path) -> dict[str, str]:
    skip = {"node_modules", "dist", "build", "out", "coverage", ".git"}
    files = {}
    for p in sorted(folder.rglob("*")):
        parts = p.relative_to(folder).parts
        if p.suffix in CODE and p.is_file() and not p.is_symlink() and not skip & set(parts[:-1]) and p.stat().st_size < 1_000_000:
            files["/".join(parts)] = p.read_text("utf-8", "replace")
    return files


def _judge(old, changes, item):
    return judge(item[0], old, changes, item[1])


def report(old: Spec, new: Spec, projects: dict[str, dict], labels=("old", "new")) -> dict:
    changes = compare(old, new)
    work = partial(_judge, old, changes)
    items = [(name, p["files"]) for name, p in projects.items()]
    if len(items) < 20:
        found = list(map(work, items))
    else:
        with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            found = list(pool.map(work, items, chunksize=4))
    order = list(LABEL)
    found.sort(key=lambda p: (order.index(p.verdict), -len(p.breaks), p.name.lower()))
    groups: dict[str, dict] = {}
    for c in changes:
        g = groups.setdefault(short(c), {"name": short(c), "endpoints": set(), "projects": set(), "maybe": set()})
        g["endpoints"].add(c.op)
    for p in found:
        for b in p.breaks:
            groups[short(b.change)]["projects" if b.certain else "maybe"].add(p.name)
    return {
        "from": labels[0], "to": labels[1], "endpoints": len(old.ops), "changed_endpoints": len({c.op for c in changes}),
        "counts": dict(Counter(p.verdict for p in found)),
        "changes": sorted(({"name": g["name"], "endpoints": len(g["endpoints"]), "projects": sorted(g["projects"]), "maybe": sorted(g["maybe"] - g["projects"])} for g in groups.values()),
                          key=lambda g: (-len(g["projects"]), -len(g["maybe"]), -g["endpoints"], g["name"])),
        "projects": [as_dict(p, projects[p.name]) for p in found],
    }


def as_dict(p: Project, extra: dict) -> dict:
    return {
        "name": p.name, "url": extra.get("url"), "version": extra.get("version"), "verdict": p.verdict, "calls": len(p.calls),
        "touched": len(p.touched), "asks_for": p.asks_for, "not_read": p.failed,
        "breaks": [{"file": (b.use or b.call).file, "line": (b.use or b.call).line, "code": (b.use or b.call).text, "call": b.change.op,
                    "call_file": b.call.file, "call_line": b.call.line, "change": say(b.change), "effect": b.effect, "certain": b.certain,
                    "crash": bool(b.use and b.use.crashes and b.change.kind == "reply field")} for b in p.breaks],
        "unsure": [{"file": u.file, "line": u.line, "code": u.text, "call": u.call.op} for u in p.unsure],
    }


def show(result: dict) -> str:
    out = [f"{result['from']} to {result['to']}: {result['changed_endpoints']} of {result['endpoints']} endpoints change."]
    for verdict, label in LABEL.items():
        group = [p for p in result["projects"] if p["verdict"] == verdict]
        if not group:
            continue
        out.append(f"\n{label} ({len(group)})")
        for p in group:
            if verdict not in ("breaks", "check"):
                continue
            out.append(f"  {p['name']}" + (f"  (already asks for {', '.join(p['asks_for'])})" if p["asks_for"] else ""))
            for b in p["breaks"]:
                out.append(f"    {b['file']}:{b['line']}  {b['code'][:100]}")
                out.append(f"      {b['call']}: {b['change']}. {'' if b['certain'] else 'Maybe: '}{b['effect'][0].upper() + b['effect'][1:]}.")
            for u in p["unsure"][:3]:
                out.append(f"    {u['file']}:{u['line']}  {u['code'][:100]}")
                out.append(f"      The reply from {u['call']} goes into code we could not follow.")
        if verdict not in ("breaks", "check"):
            out.append("  " + ", ".join(p["name"] for p in group))
    return "\n".join(out)


def page(result: dict) -> str:
    data = json.dumps(result, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return (resources.files(__package__) / "page.html").read_text("utf-8").replace("/*DATA*/null", data)


def write(result: dict, html: str | None, as_json: str | None) -> None:
    for target, text in ((html, page), (as_json, lambda r: json.dumps(r, indent=1))):
        if target:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_text(text(result), "utf-8")
            print(f"\nWrote {target}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="breakwho", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="compare two OpenAPI files (JSON) and scan client folders")
    check.add_argument("old")
    check.add_argument("new")
    check.add_argument("clients", nargs="+", help="one folder per client project")
    check.add_argument("--html")
    check.add_argument("--json")
    check.add_argument("--fail", action="store_true", help="exit with 1 when any project breaks")
    demo = sub.add_parser("demo", help="GitHub's 2026-03-10 API version against real open-source clients, offline")
    demo.add_argument("--out", default="demo/index.html")
    args = parser.parse_args(argv)
    if args.command == "demo":
        box = resources.files(__package__) / "demo_data"
        specs = [Spec(json.loads(gzip.decompress((box / f"{v}.json.gz").read_bytes()))) for v in ("2022-11-28", "2026-03-10")]
        clients = json.loads(gzip.decompress((box / "clients.json.gz").read_bytes()))
        result = report(*specs, clients, ("2022-11-28", "2026-03-10"))
        print(show(result))
        write(result, args.out, None)
        return 0
    try:
        old, new = Spec.load(args.old), Spec.load(args.new)
        if not old.ops or not new.ops:
            raise ValueError("no endpoints found")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"Could not read the API descriptions: {e!r}", file=sys.stderr)
        return 2
    projects = {}
    for name in args.clients:
        if not Path(name).is_dir():
            print(f"Not a folder: {name}", file=sys.stderr)
            return 2
        projects[Path(name).resolve().name if Path(name).resolve().name not in projects else name] = {"files": load(Path(name))}
    result = report(old, new, projects, (Path(args.old).stem, Path(args.new).stem))
    print(show(result))
    write(result, args.html, args.json)
    return 1 if args.fail and result["counts"].get("breaks") else 0


if __name__ == "__main__":
    sys.exit(main())
