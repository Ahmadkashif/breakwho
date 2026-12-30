"""Find npm packages that use GitHub's client libraries and keep their JavaScript and TypeScript sources.

Uses only the public registry API, at one request a second, as npm's crawler policy asks.
Files are read out of each archive in memory and never extracted or run.
"""

import io
import json
import re
import tarfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
REGISTRY = "https://registry.npmjs.org"
SEARCHES = ["octokit", "github pull request", "github release", "github issues", "github action", "probot app",
            "github changelog", "github api cli", "github repository tool", "github merge"]
CLIENT = re.compile(r"^(@octokit/(rest|core|request|action|app|webhooks|types|plugin-rest-endpoint-methods)|octokit|@actions/github|probot)$")
last = 0.0


def get(url):
    global last
    time.sleep(max(0, last + 1 - time.time()))
    last = time.time()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        return r.read()


def sources(body):
    files, licence = {}, ""
    with tarfile.open(fileobj=io.BytesIO(body)) as tar:
        for m in tar:
            name = m.name.split("/", 1)[-1]
            if not m.isfile() or m.size > 400_000 or "node_modules/" in name:
                continue
            code = re.search(r"\.([cm]?[jt]s|[jt]sx)$", name) and not re.search(r"\.d\.[cm]?ts$|\.min\.js$", name)
            text = tar.extractfile(m).read().decode("utf-8", "replace") if code or re.match(r"(?i)licen[sc]e|copying", name) else ""
            if code:
                files[name] = text
            elif text:
                licence = text
    return files, licence


def main():
    names, out = [], DATA / "clients"
    out.mkdir(parents=True, exist_ok=True)
    for text in SEARCHES:
        found = json.loads(get(f"{REGISTRY}/-/v1/search?size=100&text={urllib.parse.quote(text)}"))
        names += [o["package"]["name"] for o in found["objects"]]
    names = [n for n in dict.fromkeys(names) if not n.startswith("@octokit/") and n not in ("octokit", "@actions/github", "probot")]
    print(len(names), "packages to look at", flush=True)
    for name in names:
        target = out / (name.replace("/", "__") + ".json")
        if target.exists():
            continue
        try:
            meta = json.loads(get(f"{REGISTRY}/{name.replace('/', '%2f')}/latest"))
            deps = {**meta.get("dependencies", {}), **meta.get("devDependencies", {}), **meta.get("peerDependencies", {})}
            row = {"name": name, "version": meta["version"], "license": meta.get("license"), "uses": [d for d in deps if CLIENT.match(d)]}
            if row["uses"] and meta["dist"].get("unpackedSize", 0) < 15_000_000:
                row["dependencies"] = deps
                row["integrity"] = meta["dist"].get("integrity")
                row["files"], row["license_text"] = sources(get(meta["dist"]["tarball"]))
        except Exception as e:
            row = {"name": name, "error": f"{type(e).__name__}: {e}"[:120]}
        target.write_text(json.dumps(row))
    print("done", flush=True)


if __name__ == "__main__":
    main()
