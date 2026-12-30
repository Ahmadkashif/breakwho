"""Read an OpenAPI description, trim it, and list what a new version takes away."""

import gzip
import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

METHODS = ("get", "post", "put", "patch", "delete", "head")
KEEP = {"$ref", "type", "properties", "items", "allOf", "anyOf", "oneOf", "enum", "required", "additionalProperties", "nullable"}
DEPTH = 7


def trim(node):
    """Drop descriptions and examples, which are most of the file and say nothing about shape."""
    if isinstance(node, list):
        return [trim(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "properties":
            out[key] = {name: trim(v) for name, v in value.items()}
        elif key in KEEP:
            out[key] = value if key in ("enum", "required", "$ref") or isinstance(value, bool) else trim(value)
    return out


def _deref(doc, node):
    while isinstance(node, dict) and "$ref" in node:
        target = doc
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        node = target
    return node


def slim(doc: dict) -> dict:
    """The parts of a description that a comparison needs, small enough to keep in a repository."""
    ops = {}
    for path, item in doc["paths"].items():
        shared = item.get("parameters", [])
        for method in METHODS:
            if method not in item:
                continue
            op = item[method]
            params = {}
            for p in [*shared, *op.get("parameters", [])]:
                p = _deref(doc, p)
                params[p["name"]] = {"in": p["in"], "required": bool(p.get("required")), "schema": trim(p.get("schema", {}))}
            body = _deref(doc, op.get("requestBody", {}))
            replies = {}
            for status, reply in op.get("responses", {}).items():
                replies[str(status)] = _json(_deref(doc, reply))
            ops[f"{method.upper()} {path}"] = {"id": op.get("operationId", ""), "params": params, "body": _json(body), "replies": replies}
    schemas = {name: trim(s) for name, s in doc.get("components", {}).get("schemas", {}).items()}
    info = doc.get("info", {})
    return {"title": info.get("title", ""), "version": info.get("version", ""), "ops": ops, "schemas": schemas}


def _json(holder):
    content = holder.get("content", {})
    for kind, media in content.items():
        if "json" in kind:
            return trim(media.get("schema", {}))
    return None


@dataclass(frozen=True)
class Change:
    op: str
    kind: str  # gone, reply field, request field, reply value, request value, reply type, request type, status, needed
    path: tuple[str, ...] = ()
    detail: str = ""

    @property
    def side(self) -> str:
        return "request" if self.kind.startswith(("request", "needed")) else "reply"


@dataclass
class Spec:
    doc: dict
    _cache: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "Spec":
        path = Path(path)
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        doc = json.loads(raw)
        return cls(doc if "ops" in doc else slim(doc))

    @property
    def ops(self) -> dict:
        return self.doc["ops"]

    @cached_property
    def by_method_name(self) -> dict[tuple[str, str], str]:
        """Octokit names: operation id `pulls/list-files` is called as `pulls.listFiles`."""
        names = {}
        for op, d in self.ops.items():
            if "/" in d["id"]:
                group, name = d["id"].split("/", 1)
                names[camel(group), camel(name)] = op
        return names

    @cached_property
    def _routes(self) -> dict[tuple[str, int], list[tuple[list[str], str]]]:
        routes: dict = {}
        for op in self.ops:
            method, path = op.split(" ", 1)
            parts = path.strip("/").split("/")
            routes.setdefault((method, len(parts)), []).append((parts, op))
        return routes

    def route(self, method: str, path: str) -> str | None:
        """Find the operation for a path whose variable parts are written as `*`."""
        parts = path.split("?")[0].strip("/").split("/")
        best, score = None, -1
        for want, op in self._routes.get((method.upper(), len(parts)), []):
            fixed = 0
            for w, p in zip(want, parts):
                if w.startswith("{"):
                    continue
                if w != p:
                    break
                fixed += 1
            else:
                if fixed > score:
                    best, score = op, fixed
        return best if score > 0 or path.strip("/") == "" else None

    def shape(self, schema) -> tuple[frozenset[str], dict[str, list], list, frozenset]:
        """Types, properties, item schemas and allowed values, with refs and combinations flattened."""
        key = json.dumps(schema, sort_keys=True) if schema else ""
        if key in self._cache:
            return self._cache[key]
        types, props, items, values, todo, seen = set(), {}, [], set(), [schema], set()
        open_values = False
        while todo:
            node = todo.pop()
            if not isinstance(node, dict):
                continue
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[-1]
                if name not in seen:
                    seen.add(name)
                    todo.append(self.doc["schemas"].get(name, {}))
                continue
            for word in ("allOf", "anyOf", "oneOf"):
                todo += node.get(word, [])
            kind = node.get("type")
            kinds = kind if isinstance(kind, list) else [kind] if kind else ["object"] if "properties" in node else []
            types.update(kinds)
            if node.get("nullable"):
                types.add("null")
            for name, sub in node.get("properties", {}).items():
                props.setdefault(name, []).append(sub)
            if "items" in node:
                items.append(node["items"])
            if isinstance(node.get("additionalProperties"), dict):  # a map from any key to one shape
                items.append(node["additionalProperties"])
            if "enum" in node:
                values.update(v for v in node["enum"] if v is not None)
            elif kinds and set(kinds) - {"null", "object", "array"}:
                open_values = True
        out = (frozenset(types), props, items, frozenset() if open_values else frozenset(values))
        self._cache[key] = out
        return out

    def reply(self, op: str) -> list:
        return [s for code, s in self.ops[op]["replies"].items() if code.startswith("2") and s is not None]

    def list_field(self, op: str) -> str | None:
        """For replies like {total_count, workflow_runs: [...]}, the field that holds the list."""
        _, props, _, _ = self.shape({"anyOf": self.reply(op)})
        lists = [n for n, s in props.items() if "array" in self.shape({"anyOf": s})[0]]
        return lists[0] if len(lists) == 1 else None


def camel(text: str) -> str:
    first, *rest = re.split(r"[-_]", text)
    return first + "".join(w[:1].upper() + w[1:] for w in rest)


def compare(old: Spec, new: Spec) -> list[Change]:
    """Everything a client could rely on in `old` that is missing or different in `new`."""
    found: list[Change] = []
    for op, a in old.ops.items():
        b = new.ops.get(op)
        if b is None:
            found.append(Change(op, "gone"))
            continue
        good = lambda d: {c for c in d["replies"] if c.startswith("2")}
        for code in sorted(good(a) - good(b)):
            found.append(Change(op, "status", (code,), "now " + ", ".join(sorted(good(b)))))
        for code in sorted(set(b["replies"]) - set(a["replies"]) - good(b)):
            found.append(Change(op, "status", (code,), "new error status"))
        found += _walk(old, new, op, "reply", {"anyOf": old.reply(op)}, {"anyOf": new.reply(op)}, (), frozenset())
        found += _walk(old, new, op, "request", a["body"], b["body"], (), frozenset())
        for name, p in a["params"].items():
            q = b["params"].get(name)
            if q is None:
                found.append(Change(op, "request field", (name,)))
            else:
                found += _leaf(old, new, op, "request", p["schema"], q["schema"], (name,))
        for name, q in b["params"].items():
            if q["required"] and not a["params"].get(name, {}).get("required"):
                found.append(Change(op, "needed", (name,)))
        for name in sorted(_required(new, b["body"]) - _required(old, a["body"])):
            found.append(Change(op, "needed", (name,)))
    return found


def _required(spec: Spec, schema) -> set[str]:
    while isinstance(schema, dict) and "$ref" in schema:
        schema = spec.doc["schemas"].get(schema["$ref"].rsplit("/", 1)[-1], {})
    return set((schema or {}).get("required", []))


def _leaf(old, new, op, side, a, b, path) -> list[Change]:
    types_a, _, _, values_a = old.shape(a)
    types_b, _, _, values_b = new.shape(b)
    out = []
    lost, gained = types_a - types_b - {"null"}, types_b - types_a - {"null"}
    if side == "reply" and gained and types_a or side == "request" and lost and types_b:
        out.append(Change(op, f"{side} type", path, f"{_say(types_a)} to {_say(types_b)}"))
    if values_a and values_b:
        for value in sorted(map(str, values_a - values_b)):
            out.append(Change(op, f"{side} value", path, value))
    return out


def _say(types) -> str:
    return " or ".join(sorted(types - {"null"})) or "any"


def _walk(old, new, op, side, a, b, path, seen) -> list[Change]:
    if not a or not b or len(path) > DEPTH:
        return []
    key = (json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
    if key in seen:
        return []
    seen = seen | {key}
    out = _leaf(old, new, op, side, a, b, path)
    _, props_a, items_a, _ = old.shape(a)
    _, props_b, items_b, _ = new.shape(b)
    if props_b or side == "request":
        for name, subs in props_a.items():
            if name not in props_b:
                out.append(Change(op, f"{side} field", (*path, name)))
            else:
                out += _walk(old, new, op, side, {"anyOf": subs}, {"anyOf": props_b[name]}, (*path, name), seen)
    if items_a and items_b:
        out += _walk(old, new, op, side, {"anyOf": items_a}, {"anyOf": items_b}, (*path, "[]"), seen)
    return out
