"""Make a pretend next version of the API with 20 common reply fields gone, to test on many more lines.

The fields were picked before looking at any result.
"""

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
GONE = {"title", "number", "body", "html_url", "sha", "login", "name", "tag_name", "state", "id", "labels", "content", "total_count",
        "merged", "draft", "conclusion", "default_branch", "upload_url", "filename", "created_at"}


def strip(node):
    if isinstance(node, list):
        return [strip(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {k: strip(v) for k, v in node.items()}
    if isinstance(node.get("properties"), dict):
        out["properties"] = {k: strip(v) for k, v in node["properties"].items() if k not in GONE}
        if isinstance(node.get("required"), list):
            out["required"] = [r for r in node["required"] if r not in GONE]
            if not out["required"]:
                del out["required"]
    return out


doc = json.loads((DATA / "2022-11-28.json").read_text())
doc["components"]["schemas"] = strip(doc["components"]["schemas"])
for part in [doc["paths"], doc["components"].get("responses", {})]:
    for item in part.values():
        for op in item.values() if part is doc["paths"] else [{"responses": {"200": item}}]:
            for reply in op.get("responses", {}).values() if isinstance(op, dict) else []:
                for media in reply.get("content", {}).values():
                    if "schema" in media:
                        media["schema"] = strip(media["schema"])
(DATA / "what-if.json").write_text(json.dumps(doc))
