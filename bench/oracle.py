"""An independent answer key: compile each client against types made from each API version.

A line that compiles against the old types and fails against the new ones uses something that went away.
The compiler reads the code but never runs it. It only sees values whose type it can follow.
"""

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from breakwho.client import BUNDLED, SKIP

DATA = Path(__file__).resolve().parent.parent / "data"
HOME = DATA / "oracle"
ERROR = re.compile(r"^(.+?)\((\d+),\d+\): error (TS\d+): (.*)$")


def compile_against(folder: Path, version: str) -> set[tuple[str, int, str, str]]:
    config = {
        "compilerOptions": {
            "target": "es2022", "module": "esnext", "moduleResolution": "bundler", "noEmit": True, "skipLibCheck": True,
            "strict": False, "allowJs": True, "checkJs": True, "maxNodeModuleJsDepth": 0, "types": ["node"], "esModuleInterop": True,
            "resolveJsonModule": True, "jsx": "preserve", "typeRoots": [str(HOME / "node_modules/@types")],
            "paths": {"@octokit/openapi-types": [str(HOME / f"types-{version}.d.ts")]},
        },
        "include": ["src_/**/*"],
    }
    (folder / f"tsconfig.{version}.json").write_text(json.dumps(config))
    run = subprocess.run(["node", "--max-old-space-size=1400", str(HOME / "node_modules/typescript/bin/tsc"), "-p", f"tsconfig.{version}.json", "--pretty", "false"],
                         cwd=folder, capture_output=True, text=True, timeout=150)
    if "heap out of memory" in run.stderr:
        raise MemoryError
    found = set()
    for line in run.stdout.splitlines():
        m = ERROR.match(line)
        if m:
            found.add((m[1].removeprefix("src_/"), int(m[2]), m[3], m[4][:200]))
    return found


def check(path: Path):
    project = json.loads(path.read_text())
    files = {n: t for n, t in (project.get("files") or {}).items() if not SKIP.search(n) and len(t) <= BUNDLED and ".." not in n}
    if not re.search(r"octokit|actions/github", "\n".join(files.values())):
        return None
    folder = HOME / "work" / path.stem
    for name, text in files.items():
        target = folder / "src_" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    try:
        old, new, pretend = (compile_against(folder, v) for v in ("2022-11-28", "2026-03-10", "what-if"))
    except Exception as e:
        return {"name": project["name"], "error": type(e).__name__}
    before = {(f, n) for f, n, _, _ in old}
    return {"name": project["name"], "lines": sorted(e for e in new - old if (e[0], e[1]) not in before), "old_errors": len(old),
            "what_if": sorted(e for e in pretend - old if (e[0], e[1]) not in before)}


if __name__ == "__main__":
    kind = sys.argv[1]
    out = DATA / "oracle" / f"answers-{kind}"
    out.mkdir(exist_ok=True)
    todo = [p for p in sorted((DATA / kind).glob("*.json")) if not (out / p.name).exists()]
    with ThreadPoolExecutor(3) as pool:
        for path, got in zip(todo, pool.map(check, todo)):
            (out / path.name).write_text(json.dumps(got))
    print(len(todo), "checked")
