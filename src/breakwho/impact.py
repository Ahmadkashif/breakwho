"""Join what changed with what each project does, and say who breaks and how."""

import re
from dataclasses import dataclass, field, replace

from .client import Call, Scan, Use
from .spec import Change, Spec

PIN = re.compile(r"(?i)api-version[\"'`]?\s*[:,=]\s*[\"'`](\d{4}-\d\d-\d\d)")


@dataclass(frozen=True)
class Break:
    change: Change
    use: Use | None
    call: Call
    effect: str
    certain: bool = True


@dataclass
class Project:
    name: str
    verdict: str  # breaks, check, safe, clear, none
    calls: list[Call]
    touched: list[Call]
    breaks: list[Break]
    unsure: list[Use]
    failed: list[str] = field(default_factory=list)
    asks_for: list[str] = field(default_factory=list)  # API versions the code names in a header


def spec_path(spec: Spec, use: Use) -> tuple[str, ...]:
    """Turn the path a client reads (`data[].user`) into the path in the reply schema."""
    if not use.path or use.path[0] != "data":
        return ("<" + ".".join(use.path) + ">",)
    path = use.path[1:]
    if use.call.paged and path[:1] == ("[]",):
        wrap = spec.list_field(use.call.op)
        if wrap:
            path = (wrap, *path)
    return path


def judge(name: str, spec: Spec, changes: list[Change], files: dict[str, str]) -> Project:
    by_op: dict[str, list[Change]] = {}
    for c in changes:
        by_op.setdefault(c.op, []).append(c)
    scan = Scan(spec, files)
    calls = sorted(set(scan.calls.values()), key=lambda c: (c.file, c.line, c.op))
    touched = [c for c in calls if c.op in by_op]
    found: dict[tuple, Break] = {}

    def add(b: Break):
        at = b.use or b.call
        key = (b.change.op, b.change.kind, b.change.path[-1:], at.file, at.line)
        if b.use and re.search(r"api.?version", b.use.text, re.I):
            b = replace(b, certain=False, effect="the line already picks by API version, so it may be ready")
        old = found.get(key)
        if not old or (b.use and b.use.crashes and not (old.use and old.use.crashes)):
            found[key] = b

    for call in touched:
        for c in by_op[call.op]:
            if c.kind == "gone":
                add(Break(c, None, call, "the call fails, because the endpoint is gone"))
    for use in scan.reads:
        for c in by_op.get(use.call.op, []):
            if c.kind == "status" and use.path == ("status",) and use.equals in c.path and c.detail != "new error status":
                add(Break(c, use, use.call, f"it waits for status {use.equals}, but the reply is {c.detail}"))
            if c.side != "reply" or c.kind == "status":
                continue
            path = spec_path(spec, use)
            if c.kind == "reply field" and path == c.path and use.equals is None:
                add(Break(c, use, use.call, "the field is missing, so the next read crashes" if use.crashes else "the field is missing, so the code gets undefined"))
            elif c.kind == "reply value" and path == c.path and use.equals == c.detail:
                add(Break(c, use, use.call, f'the value "{c.detail}" is never sent, so this test never matches'))
            elif c.kind == "reply type" and path == c.path:
                add(Break(c, use, use.call, f"the type changes from {c.detail}", certain=False))
    for use in scan.sent:
        for c in by_op.get(use.call.op, []):
            if c.kind == "request field" and use.path == c.path:
                add(Break(c, use, use.call, "the setting is no longer accepted"))
            elif c.kind == "request value" and use.path == c.path and use.equals == c.detail:
                add(Break(c, use, use.call, f'the value "{c.detail}" is no longer accepted'))
            elif c.kind == "request type" and use.path == c.path:
                add(Break(c, use, use.call, f"the type changes from {c.detail}", certain=False))
    for call in touched:
        given = {u.path[0] for u in scan.sent if u.call == call}
        for c in by_op[call.op]:
            if c.kind == "needed" and call not in scan.open_args and c.path[0] not in given:
                add(Break(c, None, call, f"{c.path[0]} is now required and is not sent"))

    hit = {(b.call.file, b.call.line) for b in found.values()}
    unsure = [u for u in scan.lost if u.call.op in by_op and (u.call.file, u.call.line) not in hit and _may_hold(spec, u, by_op[u.call.op])]
    unsure = sorted({(u.file, u.line): u for u in unsure}.values(), key=lambda u: (u.file, u.line))
    breaks = sorted(found.values(), key=lambda b: ((b.use or b.call).file, (b.use or b.call).line, b.change.path))
    verdict = "breaks" if any(b.certain for b in breaks) else "check" if breaks or unsure else "safe" if touched else "clear" if calls else "none"
    pins = sorted({m for t in files.values() for m in PIN.findall(t)})
    return Project(name, verdict, calls, touched, breaks, unsure, scan.failed, pins)


def _may_hold(spec: Spec, use: Use, changes: list[Change]) -> bool:
    """A value handed to code we cannot follow matters only if a changed field sits inside it."""
    if use.path == ():
        return any(c.side == "reply" for c in changes)
    path = spec_path(spec, use)
    return any(c.kind == "reply field" and c.path[: len(path)] == path for c in changes)
