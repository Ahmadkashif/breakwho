"""Follow API replies through JavaScript and TypeScript code. The code is parsed, never run.

Every expression gets a set of facts about where its value came from. The facts are small tuples:
  ("reply", call, path)  part of the answer to an API call
  ("bag", id)            an object or array literal, whose fields are kept in Scan.bags
  ("fn", id)             a function
  ("text", s)            a known string, with * for the parts that vary
  ("rest",) ("group", g) ("method", op)   steps on the way to octokit.rest.pulls.get
Facts only ever grow, so the files are walked again until nothing new turns up.
"""

import re
from dataclasses import dataclass, field

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from .spec import Spec

LANGUAGES = {
    "js": Language(tree_sitter_javascript.language()),
    "ts": Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
}
SKIP = re.compile(r"(^|/)(node_modules|__tests__|__mocks__|__fixtures__|tests?|spec|fixtures|e2e)/|\.(test|spec)\.[cm]?[jt]sx?$|\.d\.[cm]?ts$")
BUNDLED = 150_000
RECEIVER = re.compile(r"octokit|github|\bgh\b|client|\bapi\b|kit\b|\brest\b", re.I)
HOST = re.compile(r"^(?:https?://api\.github\.com|\*(?=/(?:repos|orgs|users|user|search|gists|issues)\b))")
ROUTE = re.compile(r"(GET|POST|PUT|PATCH|DELETE) /")
FUNCTIONS = {"function_declaration", "function_expression", "arrow_function", "method_definition", "function",
             "generator_function_declaration", "generator_function"}
SAME = {"filter", "slice", "sort", "reverse", "concat", "catch", "finally", "toSorted", "toReversed", "flat"}
ONE = {"find", "at", "pop", "shift", "findLast"}
EACH = {"map", "flatMap", "forEach", "filter", "find", "findLast", "some", "every", "findIndex", "sort"}
QUIET = {"includes", "indexOf", "startsWith", "endsWith", "join", "push", "toString", "split", "trim", "toLowerCase", "toUpperCase",
         "replace", "match", "test", "has", "add", "getTime", "localeCompare", "keys", "substring", "substr", "padEnd", "padStart", "isArray",
         "debug", "info", "log", "error", "warn", "warning", "notice", "parseInt", "Number", "String", "Boolean", "Date", "Set", "isNaN"}
NOTHING: frozenset = frozenset()
LIMIT = 40


@dataclass(frozen=True)
class Call:
    file: str
    line: int
    op: str
    paged: bool = False
    text: str = field(default="", compare=False)


@dataclass(frozen=True)
class Use:
    """A field read from a reply, or sent in a request."""

    call: Call
    path: tuple[str, ...]
    file: str
    line: int
    text: str = field(default="", compare=False)
    crashes: bool = False
    equals: str | None = None


@dataclass
class Function:
    node: Node
    file: str
    params: list[Node]
    scope: "Scope"
    returns: set = field(default_factory=set)

    @property
    def small(self) -> bool:
        body = self.node.child_by_field_name("body")
        return body is not None and body.end_byte - body.start_byte < 300


@dataclass
class Scope:
    parent: "Scope | None"
    names: dict[str, set] = field(default_factory=dict)
    function: Function | None = None

    def find(self, name: str) -> "Scope | None":
        scope = self
        while scope and name not in scope.names:
            scope = scope.parent
        return scope


def parse(name: str, text: str) -> Node:
    kind = "tsx" if name.endswith("x") else "ts" if name.endswith("ts") else "js"
    return Parser(LANGUAGES[kind]).parse(text.encode()).root_node


class Scan:
    """All the API calls in one project, with what it reads from each reply and sends in each request."""

    def __init__(self, spec: Spec, files: dict[str, str]):
        self.spec = spec
        self.groups = {g for g, _ in spec.by_method_name}
        self.calls: dict[tuple, Call] = {}
        self.reads: set[Use] = set()
        self.sent: set[Use] = set()
        self.open_args: set[Call] = set()   # request arguments we could not list in full
        self.lost: set[Use] = set()         # replies handed to code we cannot follow
        self.bags: dict[tuple, dict[str, set]] = {}
        self.functions: dict[tuple, Function] = {}
        self.methods: dict[str, set] = {}
        self.classes: dict[str, set] = {}   # class name to its constructor
        self.scopes: dict[tuple, Scope] = {}
        self.fields: dict[tuple, set] = {}
        self.failed: list[str] = []
        self.context: tuple = ()            # call sites we are inside, for small helpers
        self.size = 0
        trees, self.texts = {}, {}
        for name, text in files.items():
            if SKIP.search(name):
                continue
            if len(text) > BUNDLED:
                self.failed.append(name)
            elif re.search(r"octokit|github|merge|assignee|pull|issue", text, re.I):
                trees[name], self.texts[name] = parse(name, text), text.split("\n")
        for _ in range(8):
            before, self.seen, self.budget = self.size, {}, 3000
            for name, tree in trees.items():
                self.file, self.lines = name, self.texts[name]
                try:
                    self.visit(tree, self.scope(tree, None))
                except RecursionError:
                    if name not in self.failed:
                        self.failed.append(name)
            if self.size == before:
                break

    # Bookkeeping

    def scope(self, node: Node, parent: Scope | None) -> Scope:
        return self.scopes.setdefault((self.file, node.id, self.context), Scope(parent))

    def grow(self, target: set, facts) -> None:
        if facts and len(target) < LIMIT:
            before = len(target)
            target |= facts
            self.size += len(target) - before

    def declare(self, scope: Scope, name: str, facts) -> None:
        self.grow(scope.names.setdefault(name, set()), facts)

    def line(self, node: Node) -> tuple[int, str]:
        row = node.start_point[0]
        return row + 1, self.lines[row].strip()[:200] if row < len(self.lines) else ""

    def note(self, book: set, fact: tuple, node: Node, **more) -> None:
        number, text = self.line(node)
        book.add(Use(fact[1], fact[2], self.file, number, text, **more))

    # Following a value into one of its parts

    def part(self, facts, name: str, node: Node | None = None) -> frozenset:
        out = set()
        for f in facts:
            if f[0] == "reply":
                path = f[2]
                if name == "[]" and path == ():
                    out.add(f)
                    continue
                if len(path) >= 9:
                    continue
                if path == () and name == "body":
                    name = "data"
                out.add(("reply", f[1], (*path, name)))
                if node is not None and name != "[]":
                    self.note(self.reads, ("reply", f[1], (*path, name)), node, crashes=self.crashes(node))
            elif f[0] == "bag":
                bag = self.bags[f[1]]
                out |= bag.get(name, set())
                if name.isdigit() and name not in bag:
                    out |= bag.get("[]", set())
                if name == "[]" and "[]" not in bag:
                    out |= set().union(*(v for k, v in bag.items() if k.isdigit()))
            elif f[0] == "rest" and name in self.groups:
                out.add(("group", name))
            elif f[0] == "group" and (f[1], name) in self.spec.by_method_name:
                out.add(("method", self.spec.by_method_name[f[1], name]))
        return frozenset(out)

    @staticmethod
    def crashes(node: Node) -> bool:
        """True when code reads further into this field with nothing guarding against it being missing."""
        outer = node.parent
        while outer and outer.type in ("non_null_expression", "parenthesized_expression", "as_expression"):
            node, outer = outer, outer.parent
        if not outer or outer.type not in ("member_expression", "subscript_expression") or outer.child_by_field_name("object") != node:
            return False
        if any(c.type == "optional_chain" for c in outer.children):
            return False
        text = re.sub(rb"[?!]", b"", node.text)
        inner = outer
        while inner.parent and inner.type not in FUNCTIONS:
            above = inner.parent
            guard = None
            if above.type == "binary_expression" and above.child_by_field_name("operator").type == "&&":
                guard = above.child_by_field_name("left")
            elif above.type in ("if_statement", "ternary_expression"):
                guard = above.child_by_field_name("condition")
            if guard is not None and guard != inner and text in re.sub(rb"[?!]", b"", guard.text):
                return False
            inner = above
        return True

    def bind(self, pattern: Node, facts, scope: Scope) -> None:
        kind = pattern.type
        if kind in ("identifier", "shorthand_property_identifier_pattern"):
            self.declare(scope, pattern.text.decode(), facts)
        elif kind in ("required_parameter", "optional_parameter"):
            inner = pattern.child_by_field_name("pattern")
            if inner and inner.type == "identifier" and any(c.type in ("accessibility_modifier", "readonly") for c in pattern.children):
                self.grow(self.fields.setdefault((self.file, inner.text.decode()), set()), facts)
            if inner:
                value = pattern.child_by_field_name("value")
                self.bind(inner, facts | self.visit(value, scope) if value else facts, scope)
        elif kind in ("assignment_pattern", "object_assignment_pattern"):
            left, right = pattern.child_by_field_name("left"), pattern.child_by_field_name("right")
            facts = facts | self.visit(right, scope)
            if left.type == "shorthand_property_identifier_pattern" and kind == "object_assignment_pattern":
                facts = facts | self.part(facts, left.text.decode(), left)
            self.bind(left, facts, scope)
        elif kind == "object_pattern":
            for child in pattern.named_children:
                if child.type == "shorthand_property_identifier_pattern":
                    self.bind(child, self.part(facts, child.text.decode(), child), scope)
                elif child.type == "pair_pattern":
                    key = child.child_by_field_name("key")
                    self.bind(child.child_by_field_name("value"), self.part(facts, _key(key), key), scope)
                elif child.type == "object_assignment_pattern":
                    left = child.child_by_field_name("left")
                    extra = self.visit(child.child_by_field_name("right"), scope)
                    self.bind(left, self.part(facts, left.text.decode(), left) | extra, scope)
                elif child.type == "rest_pattern":
                    self.bind(child.named_children[0], facts, scope)
        elif kind == "array_pattern":
            for i, child in enumerate(pattern.named_children):
                self.bind(child, self.part(facts, "[]" if not _numbered(self, facts) else str(i)), scope)
        elif kind == "rest_pattern":
            pass

    # Expressions and statements

    def visit(self, node: Node | None, scope: Scope) -> frozenset:
        if node is None:
            return NOTHING
        if node.type in ("call_expression", "member_expression"):  # long chains reach these from two sides
            key = (self.file, node.id, self.context)
            if key not in self.seen:
                self.seen[key] = getattr(self, "on_" + node.type)(node, scope) or NOTHING
            return self.seen[key]
        handler = getattr(self, "on_" + node.type, None)
        if handler:
            return handler(node, scope) or NOTHING
        if node.type in FUNCTIONS:
            return self.function(node, scope)
        for child in node.named_children:
            self.visit(child, scope)
        return NOTHING

    def through(self, node, scope):
        out = NOTHING
        for child in node.named_children:
            got = self.visit(child, scope)
            out = got or out
        return out

    on_await_expression = on_parenthesized_expression = on_non_null_expression = on_sequence_expression = through

    def on_as_expression(self, node, scope):
        return self.visit(node.named_children[0], scope)

    on_satisfies_expression = on_as_expression

    def on_type_annotation(self, node, scope):
        return NOTHING

    on_interface_declaration = on_type_alias_declaration = on_type_arguments = on_comment = on_type_annotation

    def on_statement_block(self, node, scope):
        inner = self.scope(node, scope)
        for child in node.named_children:
            self.visit(child, inner)

    def on_identifier(self, node, scope):
        name = node.text.decode()
        home = scope.find(name)
        if home:
            return frozenset(home.names[name])
        return frozenset(self.methods.get(name, ()))

    on_shorthand_property_identifier = on_identifier

    def on_string(self, node, scope):
        return frozenset([("text", node.text.decode()[1:-1])])

    def on_template_string(self, node, scope):
        out = ""
        for child in node.children:
            if child.type == "template_substitution":
                texts = [f[1] for f in self.visit(child.named_children[0], scope) if f[0] == "text"]
                out += texts[0] if len(texts) == 1 and len(texts[0]) < 80 else "*"
            elif child.type in ("string_fragment", "escape_sequence"):
                out += child.text.decode()
        return frozenset([("text", out)])

    def on_number(self, node, scope):
        return frozenset([("text", node.text.decode())])

    def on_variable_declarator(self, node, scope):
        facts = self.visit(node.child_by_field_name("value"), scope)
        self.bind(node.child_by_field_name("name"), facts, scope)

    def on_assignment_expression(self, node, scope):
        left, facts = node.child_by_field_name("left"), self.visit(node.child_by_field_name("right"), scope)
        if left.type == "parenthesized_expression":
            left = left.named_children[0]
        if left.type == "identifier":
            self.declare(scope.find(left.text.decode()) or scope, left.text.decode(), facts)
        elif left.type in ("object_pattern", "array_pattern"):
            self.bind(left, facts, scope)
        elif left.type == "member_expression":
            owner, name = left.child_by_field_name("object"), left.child_by_field_name("property").text.decode()
            if owner.type == "this":
                self.grow(self.fields.setdefault((self.file, name), set()), facts)
            else:
                for f in self.visit(owner, scope):
                    if f[0] == "bag":
                        self.grow(self.bags[f[1]].setdefault(name, set()), facts)
            if owner.text in (b"exports", b"module.exports"):
                self.grow(self.methods.setdefault(name, set()), {f for f in facts if f[0] == "fn"})
        return facts

    def on_augmented_assignment_expression(self, node, scope):
        return self.visit(node.child_by_field_name("right"), scope) | self.visit(node.child_by_field_name("left"), scope)

    def on_ternary_expression(self, node, scope):
        self.visit(node.child_by_field_name("condition"), scope)
        return self.visit(node.child_by_field_name("consequence"), scope) | self.visit(node.child_by_field_name("alternative"), scope)

    def on_binary_expression(self, node, scope):
        a, b = node.child_by_field_name("left"), node.child_by_field_name("right")
        left, right, op = self.visit(a, scope), self.visit(b, scope), node.child_by_field_name("operator").type
        if op in ("||", "??"):
            return left | right
        if op == "&&":
            return right
        if op in ("==", "===", "!=", "!=="):
            for side, other, at in ((left, b, a), (right, a, b)):
                if other.type in ("string", "number"):
                    value = other.text.decode().strip("'\"")
                    for f in side:
                        if f[0] == "reply":
                            self.note(self.reads, f, at, equals=value)
        if op == "+":
            texts = [next((f[1] for f in s if f[0] == "text"), "*") for s in (left, right)]
            if texts != ["*", "*"]:
                return frozenset([("text", "".join(texts)[:300])])
        return NOTHING

    def on_member_expression(self, node, scope):
        owner, name = node.child_by_field_name("object"), node.child_by_field_name("property").text.decode()
        if owner.type == "this":
            return frozenset(self.fields.get((self.file, name), ())) | frozenset(self.methods.get(name, ()))
        facts = self.visit(owner, scope)
        got = self.part(facts, name, node)
        if got:
            return got
        if name == "rest" or name == "endpoint" and not facts:
            return frozenset([("rest",)])
        if name in self.groups and RECEIVER.search(owner.text.decode()[-40:]):
            return frozenset([("group", name)])
        if not facts:
            return frozenset(f for f in self.methods.get(name, ()) if f[0] == "fn")
        return NOTHING

    def on_subscript_expression(self, node, scope):
        facts, index = self.visit(node.child_by_field_name("object"), scope), node.child_by_field_name("index")
        self.visit(index, scope)
        if index is not None and index.type == "string":
            return self.part(facts, _key(index), node)
        return self.part(facts, index.text.decode() if index is not None and index.type == "number" and _numbered(self, facts) else "[]", node)

    def bag(self, node) -> tuple[tuple, dict]:
        key = (self.file, node.id, self.context)
        return ("bag", key), self.bags.setdefault(key, {})

    def on_object(self, node, scope):
        fact, bag = self.bag(node)
        for child in node.named_children:
            if child.type == "pair":
                name, value = _key(child.child_by_field_name("key")), self.visit(child.child_by_field_name("value"), scope)
                self.grow(bag.setdefault(name, set()), value | {("at", self.file, *self.line(child))})
            elif child.type == "shorthand_property_identifier":
                self.grow(bag.setdefault(child.text.decode(), set()), self.visit(child, scope) | {("at", self.file, *self.line(child))})
            elif child.type == "spread_element":
                facts = self.visit(child.named_children[0], scope)
                for f in facts:
                    if f[0] == "bag" and f[1] != fact[1]:
                        for name, value in list(self.bags[f[1]].items()):
                            self.grow(bag.setdefault(name, set()), value)
                if not any(f[0] == "bag" for f in facts):
                    bag.setdefault("...", set())
            else:
                self.visit(child, scope)
        return frozenset([fact])

    def on_array(self, node, scope):
        fact, bag = self.bag(node)
        for i, child in enumerate(node.named_children):
            if child.type == "spread_element":
                self.grow(bag.setdefault("[]", set()), self.part(self.visit(child.named_children[0], scope), "[]"))
            else:
                self.grow(bag.setdefault(str(i), set()), self.visit(child, scope))
        return frozenset([fact])

    def on_for_in_statement(self, node, scope):
        inner = self.scope(node, scope)
        facts = self.visit(node.child_by_field_name("right"), scope)
        if any(c.type == "of" for c in node.children):
            self.bind(node.child_by_field_name("left"), self.part(facts, "[]"), inner)
        self.visit(node.child_by_field_name("body"), inner)

    def on_return_statement(self, node, scope):
        facts = self.through(node, scope)
        while scope and not scope.function:
            scope = scope.parent
        if scope:
            self.grow(scope.function.returns, facts)

    def function(self, node, scope):
        key = (self.file, node.id, self.context)
        inner = self.scope(node, scope)
        if key not in self.functions:
            params = node.child_by_field_name("parameters") or node.child_by_field_name("parameter")
            listed = [] if params is None else [params] if params.type == "identifier" else [p for p in params.named_children if p.type != "comment"]
            inner.function = self.functions[key] = Function(node, self.file, listed, inner)
            name = node.child_by_field_name("name")
            if name is not None:
                if node.type.endswith("declaration"):
                    self.declare(scope, name.text.decode(), {("fn", key)})
                self.grow(self.methods.setdefault(name.text.decode(), set()), {("fn", key)})
            elif node.parent and node.parent.type == "variable_declarator":
                self.grow(self.methods.setdefault(node.parent.child_by_field_name("name").text.decode(), set()), {("fn", key)})
            for p in listed:
                self.bind(p, NOTHING, inner)
        body = node.child_by_field_name("body")
        got = self.visit(body, inner)
        if body is not None and body.type != "statement_block":
            self.grow(self.functions[key].returns, got)
        return frozenset([("fn", key)])

    def invoke(self, facts, args: list, site: int = 0) -> frozenset:
        out = set()
        targets = [f for f in facts if f[0] == "fn"]
        if len(targets) > 3:
            return NOTHING
        for f in targets:
            fn = self.functions[f[1]]
            here = self.file, self.lines, self.context
            self.file, self.lines = fn.file, self.texts[fn.file]
            if fn.small and self.budget > 0 and len(self.context) < 4 and any(self.inside(a) for a in args) and fn.node.id not in self.context:
                # A small helper such as `const first = list => list[0]` is worked out afresh for each caller.
                self.budget -= 1
                self.context = (*self.context, fn.node.id, site)
                inner = self.scope(fn.node, fn.scope.parent)
                inner.function = own = inner.function or Function(fn.node, fn.file, fn.params, inner)
                for p, a in zip(fn.params, args):
                    self.bind(p, a, inner)
                got = self.visit(fn.node.child_by_field_name("body"), inner)
                out |= own.returns | (got if fn.node.child_by_field_name("body").type != "statement_block" else NOTHING)
            else:
                for p, a in zip(fn.params, args):
                    if a:
                        self.bind(p, a, fn.scope)
                out |= fn.returns
            self.file, self.lines, self.context = here
        return frozenset(out)

    # Calls

    def on_new_expression(self, node, scope):
        args = node.child_by_field_name("arguments")
        given = [self.visit(a, scope) for a in args.named_children] if args else []
        kind = node.child_by_field_name("constructor").text
        if kind in (b"Map", b"Set", b"WeakMap", b"Array"):
            fact, bag = self.bag(node)
            for facts in given[:1]:
                item = self.part(facts, "[]")
                self.grow(bag.setdefault("[]", set()), item if kind == b"Set" else self.part(item, "1"))
            return frozenset([fact])
        self.invoke(self.classes.get(kind.decode(), NOTHING), given, node.id)
        return NOTHING

    def on_class_declaration(self, node, scope):
        name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
        for child in body.named_children:
            got = self.visit(child, scope)
            if name is not None and child.type == "method_definition" and child.child_by_field_name("name").text == b"constructor":
                self.grow(self.classes.setdefault(name.text.decode(), set()), got)

    def on_spread_element(self, node, scope):
        return self.part(self.visit(node.named_children[0], scope), "[]")

    def on_call_expression(self, node, scope):
        target, holder = node.child_by_field_name("function"), node.child_by_field_name("arguments")
        if target.type == "parenthesized_expression" and target.named_children[0].type == "sequence_expression":
            target = target.named_children[0].named_children[-1]
        nodes = [c for c in holder.named_children if c.type != "comment"] if holder.type == "arguments" else []
        args = [self.visit(a, scope) for a in nodes]
        name, owner, owner_text = "", NOTHING, ""
        if target.type == "member_expression":
            name = target.child_by_field_name("property").text.decode()
            owner_node = target.child_by_field_name("object")
            owner, owner_text = self.visit(owner_node, scope), owner_node.text.decode()
        elif target.type == "identifier":
            name = target.text.decode()

        if name in ("paginate", "iterator") and args:
            op = next((f[1] for f in args[0] if f[0] == "method"), None) or self.routed(args[0], args[1:2])
            if op:
                whole = self.call(node, op, args[1:2], paged=True)
                if name == "iterator":
                    return whole
                if len(args) > 2:
                    mapped = self.invoke(args[-1], [whole], node.id)
                    return mapped or self.part(self.part(whole, "data"), "[]")
                return self.part(whole, "data")
        if name in ("then",):
            return self.invoke(args[0], [owner], node.id) if args else owner
        if name in ("json", "text") and any(f[0] == "reply" and f[2] == () for f in owner):
            return frozenset(("reply", f[1], ("data",)) if f[0] == "reply" and f[2] == () else f for f in owner)
        if owner and name in EACH | SAME | ONE | {"reduce"} and not any(f[0] in ("rest", "group", "method") for f in owner):
            item = self.part(owner, "[]")
            if args and name in EACH:
                got = self.invoke(args[0], [item, item] if name == "sort" else [item], node.id)
                if name in ("map", "flatMap"):
                    fact, bag = self.bag(node)
                    self.grow(bag.setdefault("[]", set()), self.part(got, "[]") if name == "flatMap" else got)
                    return frozenset([fact])
            if name == "reduce" and args:
                start = args[1] if len(args) > 1 else item
                return self.invoke(args[0], [start, item], node.id) | start
            return owner if name in SAME else item if name in ONE else NOTHING
        if name in ("push", "unshift", "add", "set") and any(f[0] == "bag" for f in owner):
            for f in owner:
                if f[0] == "bag" and args:
                    self.grow(self.bags[f[1]].setdefault("[]", set()), args[-1])
            return owner
        if name in ("get", "values") and any(f[0] == "bag" for f in owner):
            return self.part(owner, "[]") if name == "get" else owner
        if name == "includes" and nodes and nodes[0].type == "string":
            for f in owner:
                if f[0] == "reply":
                    self.note(self.reads, ("reply", f[1], (*f[2], "[]")), node, equals=_key(nodes[0]))
            return NOTHING
        if owner_text == "Promise" and name in ("all", "resolve") and args:
            return args[0]
        if owner_text == "JSON" and name == "parse" and args:
            return args[0]
        if owner_text == "Object" and name == "assign" and args:
            return frozenset().union(*args)
        if owner_text == "Object" and name == "values" and args:
            return args[0]

        facts = self.visit(target, scope)
        for f in facts:
            if f[0] == "method":
                return self.call(node, f[1], args[:1])
        if name in ("request", "fetch", "get", "post", "put", "patch", "delete", "axios", "got", "default", "ajax") or target.type == "identifier" or (nodes and nodes[0].type in ("string", "template_string") and ROUTE.match(_key(nodes[0]))):
            op = self.routed(args[0], args[1:2], name) if args else None
            named = name == "request" or bool(nodes) and bool(ROUTE.match(_key(nodes[0])))
            if op and (named or any(f[0] == "text" and HOST.match(f[1]) for f in args[0])):
                sends = args[1:2] if named else [self.part(args[1], "body") | self.part(args[1], "json")] if len(args) > 1 else []
                return self.call(node, op, sends, known=named)
        if any(f[0] == "fn" for f in facts):
            return self.invoke(facts, args, node.id)
        if name not in QUIET:
            for a in args:
                for f in self.inside(a):
                    self.note(self.lost, f, node)
        return NOTHING

    def inside(self, facts) -> set:
        """Replies held by a value, including those placed in object literals."""
        out, todo, seen = set(), [(facts, 0)], set()
        while todo:
            some, depth = todo.pop()
            for f in some:
                if f[0] == "reply":
                    out.add(f)
                elif f[0] == "bag" and depth < 3 and f[1] not in seen:
                    seen.add(f[1])
                    todo += [(v, depth + 1) for v in self.bags[f[1]].values()]
        return out

    def routed(self, facts, options, name="") -> str | None:
        """The operation for `GET /repos/{owner}/{repo}` or `https://api.github.com/repos/...`."""
        for f in facts:
            if f[0] != "text":
                continue
            text = HOST.sub("", f[1])
            found = re.match(r"(?:(GET|POST|PUT|PATCH|DELETE)\s+)?(/.*)", text)
            if not found or (text == f[1] and not found[1] and not found[2].startswith("/repos")):
                continue
            chosen = [o[1].upper() for a in options for o in self.part(a, "method") if o[0] == "text"]
            method = found[1] or (chosen[0] if chosen else name.upper() if name in ("post", "put", "patch", "delete") else "GET")
            op = self.spec.route(method, re.sub(r"\{[^}]*\}|/:\w+", lambda m: "/*" if m[0][0] == "/" else "*", found[2]))
            if op:
                return op
        return None

    def call(self, node, op, params, paged=False, known=True) -> frozenset:
        key = (self.file, node.id)
        if key not in self.calls:
            number, text = self.line(node)
            self.calls[key] = Call(self.file, number, op, paged, text)
            self.size += 1
        call = self.calls[key]
        self.send(call, params[0] if params else NOTHING, ())
        if params and (not known or not any(f[0] == "bag" for f in params[0])):
            self.open_args.add(call)
        return frozenset([("reply", call, ())])

    def send(self, call, facts, path) -> None:
        for f in facts:
            if f[0] != "bag" or len(path) > 3:
                continue
            for name, value in self.bags[f[1]].items():
                if name == "...":
                    self.open_args.add(call)
                    continue
                name = "[]" if name.isdigit() else name
                for at in (v for v in value if v[0] == "at"):
                    texts = [v[1] for v in value if v[0] == "text"]
                    self.sent.add(Use(call, (*path, name), at[1], at[2], at[3], equals=texts[0] if len(texts) == 1 else None))
                self.send(call, value, (*path, name))


def _key(node: Node) -> str:
    return node.text.decode().strip("'\"`")


def _numbered(scan: Scan, facts) -> bool:
    return any(f[0] == "bag" and "0" in scan.bags[f[1]] for f in facts)
