import json
import re
import socket
from pathlib import Path

import pytest

from breakwho.cli import main, page
from breakwho.impact import judge
from breakwho.spec import Spec, camel, compare, slim

USER = {"type": "object", "properties": {"login": {"type": "string"}, "id": {"type": "integer"}}}
PULL = {"type": "object", "properties": {
    "number": {"type": "integer"}, "merge_sha": {"type": "string", "nullable": True}, "state": {"type": "string", "enum": ["open", "closed", "locked"]},
    "assignee": {"$ref": "#/components/schemas/user"}, "user": {"$ref": "#/components/schemas/user"}}}


def reply(schema, code="200"):
    return {code: {"content": {"application/json": {"schema": schema}}}}


def api(change=None):
    doc = {"info": {"title": "T", "version": "1"}, "components": {"schemas": json.loads(json.dumps({"user": USER, "pull": PULL}))}, "paths": {
        "/repos/{owner}/{repo}/pulls": {
            "get": {"operationId": "pulls/list", "responses": reply({"type": "array", "items": {"$ref": "#/components/schemas/pull"}})},
            "post": {"operationId": "pulls/create", "responses": reply({"$ref": "#/components/schemas/pull"}, "201"), "requestBody": {"content": {"application/json": {
                "schema": {"type": "object", "required": ["title"], "properties": {"title": {"type": "string"}, "head": {"type": "string"}, "assignee": {"type": "string"}, "mode": {"type": "string", "enum": ["fast", "slow"]}}}}}}},
        },
        "/repos/{owner}/{repo}/pulls/{pull_number}": {"get": {"operationId": "pulls/get", "responses": reply({"$ref": "#/components/schemas/pull"})}},
        "/repos/{owner}/{repo}/actions/runs": {"get": {"operationId": "actions/list-runs", "responses": reply(
            {"type": "object", "properties": {"total_count": {"type": "integer"}, "runs": {"type": "array", "items": {"$ref": "#/components/schemas/pull"}}}})}},
        "/repos/{owner}/{repo}/dispatch": {"post": {"operationId": "actions/dispatch", "responses": {"204": {}}}},
        "/users/{username}": {"get": {"operationId": "users/get", "responses": reply({"$ref": "#/components/schemas/user"})}},
    }}
    if change:
        change(doc)
    return Spec(slim(doc))


def pull_fields(doc):
    return doc["components"]["schemas"]["pull"]["properties"]


def drop(doc):
    del pull_fields(doc)["merge_sha"], pull_fields(doc)["assignee"]


OLD = api()


def look(code, change=drop, name="src/index.ts"):
    return judge("p", OLD, compare(OLD, api(change)), {name: code} if isinstance(code, str) else code)


def hits(code, change=drop):
    return [(b.use or b.call).line for b in look("// octokit\n" + code, change).breaks]


# 1. The comparison lists what a client could rely on and lost.

def kinds(change):
    return {(c.op.split("/")[-1], c.kind, c.path, c.detail) for c in compare(OLD, api(change))}


def test_same_version_changes_nothing():
    assert compare(OLD, api()) == []


def test_each_kind_of_change_is_listed():
    assert ("{pull_number}", "reply field", ("merge_sha",), "") in kinds(drop)
    assert ("pulls", "reply field", ("[]", "assignee"), "") in kinds(drop)
    assert kinds(lambda d: d["paths"].pop("/users/{username}")) == {("{username}", "gone", (), "")}
    body = lambda d: d["paths"]["/repos/{owner}/{repo}/pulls"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert kinds(lambda d: body(d)["properties"].pop("assignee")) == {("pulls", "request field", ("assignee",), "")}
    assert kinds(lambda d: body(d)["required"].append("head")) == {("pulls", "needed", ("head",), "")}
    assert kinds(lambda d: body(d)["properties"]["mode"]["enum"].remove("fast")) == {("pulls", "request value", ("mode",), "fast")}
    assert ("{username}", "reply type", ("id",), "integer to string") in kinds(lambda d: d["components"]["schemas"]["user"]["properties"].update(id={"type": "string"}))

    def moved(d):
        d["paths"]["/repos/{owner}/{repo}/dispatch"]["post"]["responses"] = {"200": {}}
    assert kinds(moved) == {("dispatch", "status", ("204",), "now 200")}


def test_additions_are_not_changes():
    def more(d):
        pull_fields(d)["extra"] = {"type": "string"}
        pull_fields(d)["state"]["enum"].append("merged")
        d["paths"]["/new"] = {"get": {"operationId": "x/y", "responses": {}}}
    assert compare(OLD, api(more)) == []


def test_schemas_that_contain_themselves_do_not_hang():
    def loop(d):
        pull_fields(d)["parent"] = {"$ref": "#/components/schemas/pull"}
    a = api(loop)

    def loop_and_drop(d):
        loop(d)
        drop(d)
    assert any(c.path == ("merge_sha",) for c in compare(a, api(loop_and_drop)))


# 2. A break is reported at the line that reads the lost field, however the reply got there.

@pytest.mark.parametrize("code", [
    "const { data } = await octokit.rest.pulls.get({ owner }); console.log(data.merge_sha)",
    "const { data: { merge_sha } } = await octokit.rest.pulls.get({ owner })",
    "const sha = (await octokit.pulls.get({ owner })).data.merge_sha",
    "const sha = (await this.octokit.request('GET /repos/{owner}/{repo}/pulls/{pull_number}', { owner })).data.merge_sha",
    "octokit.rest.pulls.get({ owner }).then(({ data }) => use(data['merge_sha']))",
    "const { data } = await octokit.rest.pulls.list({ owner }); for (const p of data) use(p.merge_sha)",
    "const all = await octokit.paginate(octokit.rest.pulls.list, { owner }); all.filter(p => p.state).map(p => p.merge_sha)",
    "const all = await octokit.paginate('GET /repos/{owner}/{repo}/pulls', { owner }); all[0].merge_sha",
    "const runs = await octokit.paginate(octokit.rest.actions.listRuns, { owner }); runs.find(r => r.merge_sha)",
    "for await (const { data } of octokit.paginate.iterator(octokit.rest.pulls.list, {})) for (const p of data) p.merge_sha",
    "const r = await fetch(`https://api.github.com/repos/${o}/${r}/pulls/${n}`); const j = await r.json(); j.merge_sha",
    "const { pulls } = octokit.rest; const r = await pulls.get({}); r.data.merge_sha",
    "const [a, b] = await Promise.all([octokit.rest.users.get({}), octokit.rest.pulls.get({})]); b.data.merge_sha",
    "const m = new Map(); const { data } = await octokit.rest.pulls.get({}); m.set(1, data); m.get(1).merge_sha",
    "const first = (x) => x[0]; const { data } = await octokit.rest.pulls.list({}); first(data).merge_sha",
    "async function load() { const { data } = await octokit.rest.pulls.get({}); return data }; const p = await load(); p!.merge_sha",
    "const p = (await octokit.rest.pulls.get({})).data as any; const { merge_sha = '' } = p",
])
def test_reads_are_followed(code):
    assert hits(code) == [2]


@pytest.mark.parametrize("code", [
    "const p = context.payload.pull_request; use(p.merge_sha)",                                      # webhook, not this API
    "const { data } = await octokit.rest.users.get({}); data.merge_sha",                             # another endpoint
    "const { data } = await octokit.rest.pulls.get({}); data.number; row.merge_sha",                 # another object
    "const { data } = await octokit.rest.pulls.get({}); { const data = other(); data.merge_sha }",   # shadowed name
    "// data.merge_sha is gone\nconst { data } = await octokit.rest.pulls.get({}); log('merge_sha')",  # words only
    "const { data } = await octokit.rest.pulls.get({}); data.user.login",
    "const q = await octokit.graphql(`{ pullRequest { merge_sha } }`); q.pullRequest.merge_sha",
])
def test_look_alikes_are_not_reported(code):
    assert hits(code) == []


def test_two_callers_of_a_helper_are_kept_apart():
    code = """const inner = (r) => r.data;
const user = inner(await octokit.rest.users.get({}));
const pull = inner(await octokit.rest.pulls.get({}));
user.merge_sha;
pull.merge_sha;"""
    assert hits(code) == [6]


def test_following_a_reply_across_files():
    p = look({"a.ts": "export async function load(octokit) { return (await octokit.rest.pulls.get({})).data }",
              "b.ts": "import { load } from './a'\n// pull\nconst p = await load(kit)\nif (p.merge_sha) go()"})
    assert [(b.use.file, b.use.line, b.call.file) for b in p.breaks] == [("b.ts", 4, "a.ts")]


def test_what_is_sent_counts_too():
    body = lambda d: d["paths"]["/repos/{owner}/{repo}/pulls"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    gone = lambda d: body(d)["properties"].pop("assignee")
    assert hits("octokit.rest.pulls.create({ title, assignee: 'x' })", gone) == [2]
    assert hits("const o = { title, assignee };\noctokit.rest.pulls.create({ ...o })", gone) == [2]
    assert hits("octokit.rest.pulls.create({ title })", gone) == []
    needs = lambda d: body(d)["required"].append("head")
    assert hits("octokit.rest.pulls.create({ title })", needs) == [2]
    assert hits("octokit.rest.pulls.create({ title, head })", needs) == []
    assert hits("octokit.rest.pulls.create({ title, ...rest })", needs) == []
    value = lambda d: body(d)["properties"]["mode"]["enum"].remove("fast")
    assert hits("octokit.rest.pulls.create({ title, mode: 'fast' })\noctokit.rest.pulls.create({ title, mode: 'slow' })", value) == [2]


def test_status_and_value_checks():
    def moved(d):
        d["paths"]["/repos/{owner}/{repo}/dispatch"]["post"]["responses"] = {"200": {}}
    assert hits("const r = await octokit.rest.actions.dispatch({});\nif (r.status === 204) ok()", moved) == [3]
    assert hits("const r = await octokit.rest.actions.dispatch({});\nif (r.status >= 200) ok()", moved) == []
    lost = lambda d: pull_fields(d)["state"]["enum"].remove("locked")
    assert hits("const { data } = await octokit.rest.pulls.get({});\nif (data.state === 'locked') a()\nif (data.state === 'open') b()", lost) == [3]


# 3. How it breaks.

@pytest.mark.parametrize("read, crash", [
    ("data.assignee.login", True), ("data.assignee!.login", True), ("data.assignee?.login", False), ("data.assignee", False),
    ("data.assignee && data.assignee.login", False), ("data.assignee ? data.assignee.login : ''", False), ("other && data.assignee.login", True),
])
def test_crash_or_quiet(read, crash):
    p = look(f"// octokit\nconst {{ data }} = await octokit.rest.pulls.get({{}});\nx({read})")
    assert any(b.use.crashes for b in p.breaks) is crash and p.breaks


# 4. Saying so when the trail is lost.

def test_verdicts():
    assert look("const { data } = await octokit.rest.pulls.get({}); data.number").verdict == "safe"
    assert look("const { data } = await octokit.rest.users.get({}); data.login").verdict == "clear"
    assert look("const { data } = await octokit.rest.pulls.get({}); library.render(data)").verdict == "check"
    assert look("const { data } = await octokit.rest.pulls.get({}); library.render(data.user)").verdict == "safe"
    assert look("const merge = 1").verdict == "none"
    assert look("const { data } = await octokit.rest.pulls.get({}); data.merge_sha").verdict == "breaks"


def test_code_that_already_picks_by_version_is_only_a_maybe():
    p = look("const { data } = await octokit.rest.pulls.get({});\nconst sha = apiVersion < '2026' ? data.merge_sha : null")
    assert p.verdict == "check" and not p.breaks[0].certain


def test_version_header_is_noticed():
    assert look("octokit.rest.pulls.get({ headers: { 'X-GitHub-Api-Version': '2026-03-10' } })").asks_for == ["2026-03-10"]


@pytest.mark.parametrize("text", ["", "octokit.(((", "const = octokit", "\x00octokit", "octokit" + "(" * 3000, "let a = octokit; a = a.b; a = a.c",
                                  "function f(x) { return f(f(x)) } f(octokit)", "const o = {}; o.o = o; octokit.x(o)"])
def test_broken_or_odd_code_does_not_crash(text):
    look(text)


def test_large_bundles_are_named_not_read():
    assert look({"bundle.js": "octokit;" * 30000}).failed == ["bundle.js"]


def test_octokit_names():
    assert camel("create-or-update-file") == "createOrUpdateFile" and OLD.by_method_name["actions", "listRuns"]
    assert OLD.route("get", "/repos/*/*/pulls/*") and OLD.route("get", "/*/*/*") is None


# 5. Command line and demo.

@pytest.fixture
def folder(tmp_path):
    def write(name, change=None):
        doc = {"paths": {"/users/{username}": {"get": {"operationId": "users/get", "responses": reply(json.loads(json.dumps(USER)))}}}}
        if change:
            change(doc["paths"]["/users/{username}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["properties"])
        (tmp_path / name).write_text(json.dumps(doc))
    write("old.json")
    write("new.json", lambda p: p.pop("login"))
    for name, code in (("app", "octokit.rest.users.get({}).then(r => r.data.login)"), ("fine", "octokit.rest.users.get({}).then(r => r.data.id)")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "index.js").write_text(code)
    return tmp_path


def test_command_line(folder, capsys):
    base = ["check", str(folder / "old.json"), str(folder / "new.json")]
    assert main([*base, str(folder / "app"), str(folder / "fine"), "--fail", "--json", str(folder / "o.json")]) == 1
    out = capsys.readouterr().out
    assert "BREAKS (1)\n  app" in out and "index.js:1" in out
    assert json.loads((folder / "o.json").read_text())["counts"] == {"breaks": 1, "safe": 1}
    assert main([*base, str(folder / "fine"), "--fail"]) == 0
    assert main([*base, str(folder / "missing")]) == 2
    (folder / "bad.json").write_text("[1]")
    assert main(["check", str(folder / "bad.json"), str(folder / "new.json"), str(folder / "app")]) == 2


def test_page_cannot_be_broken_by_client_code():
    html = page({"projects": [{"name": "</script><script>alert(1)</script>"}]})
    assert html.count("</script>") == 1 and "innerHTML" not in html


def test_demo_is_offline_and_self_contained(tmp_path, capsys, monkeypatch):
    def blocked(*_):
        raise AssertionError("the demo used the network")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    out = tmp_path / "index.html"
    assert main(["demo", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "BREAKS" in printed and "merge_commit_sha" in printed
    assert not re.search(r"<(script|link|img|iframe)[^>]+(src|href)=", out.read_text())
