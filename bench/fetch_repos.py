"""Shallow-clone the repositories on the awesome-actions list, one at a time, and keep their sources.

Nothing is checked out or run: files are read from `git archive`.
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_clients import DATA, sources

LIST = "https://raw.githubusercontent.com/sdras/awesome-actions/main/README.md"
OUT = DATA / "repos"
ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}

OUT.mkdir(parents=True, exist_ok=True)
page = urllib.request.urlopen(LIST, timeout=30).read().decode()
names = [m.removesuffix(".git") for m in re.findall(r"https://github\.com/([\w.-]+/[\w.-]+)", page)]
names = [n for n in dict.fromkeys(names) if n.split("/")[0] not in ("sponsors", "features", "marketplace", "topics", "apps", "orgs")]
print(len(names), "repositories", flush=True)
for name in names:
    target = OUT / (name.replace("/", "__") + ".json")
    if target.exists():
        continue
    time.sleep(1)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(["git", "clone", "-q", "--bare", "--depth", "1", f"https://github.com/{name}.git", tmp + "/r"],
                           env=ENV, timeout=40, check=True, capture_output=True)
            git = ["git", "-C", tmp + "/r"]
            sha = subprocess.run([*git, "rev-parse", "HEAD"], env=ENV, check=True, capture_output=True, text=True).stdout.strip()
            tar = subprocess.run([*git, "archive", "--format=tar", "--prefix=x/", "HEAD"], env=ENV, timeout=40, check=True, capture_output=True).stdout
            files, licence = sources(tar)
            files = {k: v for k, v in files.items() if not re.search(r"(^|/)(dist|build|out|vendor)/", k)}
            row = {"name": name, "version": sha, "files": files, "license_text": licence}
        except Exception as e:
            row = {"name": name, "error": type(e).__name__}
    target.write_text(json.dumps(row))
print("done", flush=True)
