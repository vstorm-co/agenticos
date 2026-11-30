"""Inventory every access decision the API makes, for a review of access control.

For each route the app serves: who reaches it (the authentication dependency), the
permission gate on the route, and what its handler and the service methods it calls
check - grants (`resolve_access` and its relatives), role permissions, key scopes,
the dedicated authorization modules, owner comparisons - and which of those land as
a predicate in a SQL query rather than in Python over a loaded row.

It reads the code with `ast`, following methods, module functions and imported
application functions a few calls deep, so it reports what the code names rather
than what it proves: a shared helper lends its checks to every route that calls it,
and a call through another service's attribute is not followed. Use a row as a
pointer to where to look.

Usage, from the repository root::

    uv run --directory backend python3 ../scripts/access_inventory.py <out_dir>

writes `<out_dir>/inventory.json` and `<out_dir>/routes.csv`.
"""

import ast
import csv
import importlib
import inspect
import json
import re
import sys
import textwrap
import typing
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.routing import APIRoute, APIWebSocketRoute, iter_route_contexts

from app.core.config import settings
from app.core.permissions import Perm
from app.main import app

ROOT = Path(__file__).resolve().parents[1] / "backend"
MAX_DEPTH = 5

PERM_BY_NAME = {p.name: p.value for p in Perm}
RT_KEYS: dict[str, str] = {}
access_mod = importlib.import_module("app.services.access")
for _n, _v in vars(access_mod).items():
    if type(_v).__name__ == "ResourceType":
        RT_KEYS[_n] = _v.key

AUTHZ_MODULES = {
    "app.services.access": "grants",
    "app.services.collection_access": "collection_access",
    "app.services.task_access": "task_access",
    "app.services.criterion_access": "criterion_access",
    "app.services.routine_authority": "routine_authority",
    "app.services.workflow_authority": "workflow_authority",
    "app.services.artifact_consent": "artifact_consent",
    "app.services.conversation_share": "conversation_share",
    "app.services.personal_model_policy": "personal_model_policy",
    "app.services.chat_cost_visibility": "chat_cost_visibility",
    "app.core.platform_tool_policy": "platform_tool_policy",
    "app.services.sharing": "sharing",
}
GRANT_FUNCS = {"resolve_access", "accessible_ids", "visible_resource_ids", "grant_level"}
OWNER_ATTRS = {
    "owner_user_id",
    "created_by_user_id",
    "user_id",
    "created_by",
    "owner_id",
    "started_by_user_id",
    "author_user_id",
}
SUBJECT_EXPRS = re.compile(
    r"^(ctx|auth|context|self\.ctx|caller)\.(user_id|subject_id)$|^(user|current_user)\.id$"
)
TENANT_EXPRS = re.compile(r"^(ctx|auth|context|self\.ctx)\.organization_id$")
IDS_KWARGS = {"shared_ids", "granted_ids", "extra_ids", "visible_ids"}
REPO_SQL_HELPERS = re.compile(
    r"\b(visible_to_caller|shared_with_caller|reached_by_scope|_visible\w*|_visible_clauses)\("
)


@dataclass
class Markers:
    grants: set[str] = field(default_factory=set)
    role: set[str] = field(default_factory=set)
    key: set[str] = field(default_factory=set)
    custom: set[str] = field(default_factory=set)
    owner: set[str] = field(default_factory=set)
    sql: set[str] = field(default_factory=set)
    app_admin: bool = False
    raises_authz: int = 0
    flags: set[str] = field(default_factory=set)

    def merge(self, o: Markers) -> None:
        self.grants |= o.grants
        self.role |= o.role
        self.key |= o.key
        self.custom |= o.custom
        self.owner |= o.owner
        self.sql |= o.sql
        self.flags |= o.flags
        self.app_admin |= o.app_admin
        self.raises_authz += o.raises_authz


def perm_of(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "Perm"
    ):
        return PERM_BY_NAME.get(node.attr, node.attr)
    return None


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return "?"


_ast_cache: dict[object, object] = {}


def func_ast(fn: object):
    fn = inspect.unwrap(fn) if callable(fn) else fn
    if fn in _ast_cache:
        return _ast_cache[fn]
    res = None
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        mod = inspect.getmodule(fn)
        if mod is not None and mod.__name__.startswith("app."):
            res = (tree, mod)
    except OSError, TypeError, SyntaxError:
        res = None
    _ast_cache[fn] = res
    return res


_repo_cache: dict[object, bool] = {}


def repo_uses_visibility_sql(fn: object) -> bool:
    if fn not in _repo_cache:
        try:
            _repo_cache[fn] = bool(REPO_SQL_HELPERS.search(inspect.getsource(fn)))
        except OSError, TypeError:
            _repo_cache[fn] = False
    return _repo_cache[fn]


_analysis_cache: dict[tuple[object, int], Markers] = {}


def analyze(fn: object, cls: type | None, depth: int) -> Markers:
    key = (fn, depth)
    if key in _analysis_cache:
        return _analysis_cache[key]
    m = Markers()
    _analysis_cache[key] = m
    parsed = func_ast(fn)
    if parsed is None:
        return m
    tree, mod = parsed
    authz_kind = AUTHZ_MODULES.get(mod.__name__)
    callees: list[tuple[object, type | None]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if dotted(target).endswith(("AuthorizationError", "ForbiddenError")):
                m.raises_authz += 1
        if isinstance(node, ast.Attribute):
            if node.attr == "is_app_admin":
                m.app_admin = True
            elif node.attr == "subject_is_publisher_fallback":
                m.flags.add("publisher_fallback")
            elif node.attr == "api_key_id":
                m.flags.add("api_key_distinction")
            elif "impersonat" in node.attr:
                m.flags.add("impersonation")
        if isinstance(node, ast.Compare):
            names = [dotted(x) for x in [node.left, *node.comparators]]
            if any(n.split(".")[-1] in OWNER_ATTRS for n in names) and any(
                SUBJECT_EXPRS.match(n) for n in names
            ):
                m.owner.add("compare")
        if not isinstance(node, ast.Call):
            continue
        name = dotted(node.func)
        last = name.split(".")[-1]
        perms = [
            p for p in (perm_of(a) for a in [*node.args, *[k.value for k in node.keywords]]) if p
        ]
        is_repo = ("_repo." in name or name.startswith("repo.")) and not re.match(
            r"^(member|user|audit\w*|notification\w*|session|api_key|organization|group\w*|usage\w*|agent_run|budget\w*|preferences?|invitation)_repo\.",
            name,
        )
        shallow = depth >= MAX_DEPTH - 2
        for kw in node.keywords:
            val = dotted(kw.value)
            if kw.arg in OWNER_ATTRS | {"owner"} and SUBJECT_EXPRS.match(val):
                m.owner.add(f"query:{kw.arg}")
                if is_repo and shallow:
                    m.sql.add("owner-where")
            if kw.arg in IDS_KWARGS and is_repo and shallow:
                m.sql.add("grant-ids-IN")
            if kw.arg == "organization_id" and TENANT_EXPRS.match(val) and is_repo:
                m.sql.add("tenant-where")
        if last in GRANT_FUNCS:
            rt = next((dotted(k.value) for k in node.keywords if k.arg == "resource_type"), None)
            if rt is None:
                rt = next((dotted(a) for a in node.args if dotted(a) in RT_KEYS), None)
            rtk = RT_KEYS.get(rt.split(".")[-1], rt) if rt else "?"
            if rtk in {"resource_type", "rt", "kind"}:
                rtk = "<generic>"
            m.grants.add(f"{last}({rtk}{', ' + ','.join(perms) if perms else ''})")
        elif last == "has" and perms:
            m.role.update(perms)
        elif last == "role_has" and perms:
            m.role.update(f"{p}@membership-role" for p in perms)
        elif last == "scope_for" and perms:
            m.role.update(f"{p}@scope" for p in perms)
        elif last == "key_allows" and perms:
            m.key.update(perms)
        if depth <= 0:
            continue
        target: object | None = None
        tcls: type | None = None
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in {"self", "cls"}
            and cls is not None
        ):
            target = getattr(cls, node.func.attr, None)
            tcls = cls
        elif isinstance(node.func, ast.Name):
            target = vars(mod).get(node.func.id)
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            base = vars(mod).get(node.func.value.id)
            if isinstance(base, ModuleType):
                target = getattr(base, node.func.attr, None)
            elif inspect.isclass(base):
                target = getattr(base, node.func.attr, None)
                tcls = base
        if target is None:
            continue
        if isinstance(target, (staticmethod, classmethod)):
            target = target.__func__
        if not inspect.isfunction(target):
            continue
        tmod = getattr(target, "__module__", "") or ""
        if tmod.startswith("app.repositories"):
            if repo_uses_visibility_sql(target) and depth >= MAX_DEPTH - 2:
                m.sql.add("visibility-sql")
            continue
        if not tmod.startswith("app.") or tmod.startswith(("app.schemas", "app.db")):
            continue
        if tmod in AUTHZ_MODULES and tmod != "app.services.access":
            m.custom.add(f"{AUTHZ_MODULES[tmod]}.{target.__name__}")
        if tcls is None and "." in target.__qualname__:
            tcls = getattr(importlib.import_module(tmod), target.__qualname__.split(".")[0], None)
        callees.append((target, tcls))

    if authz_kind and authz_kind != "grants":
        m.custom.add(f"{authz_kind}.{getattr(fn, '__name__', '?')}")
    for t, c in callees:
        m.merge(analyze(t, c, depth - 1))
    return m


AUTH_KINDS = {
    "get_auth_context": "org member",
    "get_current_user": "signed-in user",
    "_require_app_admin": "app admin",
    "get_current_user_ws": "signed-in user (ws)",
}


def walk_deps(dependant, out: list, seen: set) -> None:
    for d in dependant.dependencies:
        if d.call is not None and id(d.call) not in seen:
            seen.add(id(d.call))
            out.append(d.call)
        walk_deps(d, out, seen)


def gate_perms(call) -> tuple[str, list[str]] | None:
    qn = getattr(call, "__qualname__", "")
    if ".<locals>.dependency" not in qn:
        return None
    perms: list[str] = []
    for cell in getattr(call, "__closure__", None) or ():
        try:
            v = cell.cell_contents
        except ValueError:
            continue
        if isinstance(v, Perm):
            perms.append(v.value)
        elif isinstance(v, (tuple, list, set, frozenset)):
            perms += [x.value for x in v if isinstance(x, Perm)]
    return (qn.split(".")[0], perms)


def service_params(endpoint) -> dict[str, type]:
    out: dict[str, type] = {}
    try:
        hints = typing.get_type_hints(endpoint, include_extras=True)
    except Exception:
        return out
    for pname, h in hints.items():
        if typing.get_origin(h) is typing.Annotated:
            base = typing.get_args(h)[0]
            if inspect.isclass(base) and base.__module__.startswith(
                ("app.services", "app.agents", "app.workflows", "app.core")
            ):
                out[pname] = base
    return out


PLURAL = {
    "agents": "agent",
    "skills": "skill",
    "collections": "collection",
    "workflows": "workflow",
    "datasets": "dataset",
    "artifacts": "artifact",
    "tables": "table",
    "projects": "project",
    "secrets": "secret",
    "mcp": "mcp_connection",
}


def classify(r: dict) -> str:
    if not r["auth"] and not r["gates"]:
        return "own-auth (token/signature)" if r["deps"] else "public / no auth dependency"
    if "app admin" in r["auth"]:
        return "app admin"
    if r["grants"]:
        return "grants (resolve_access)"
    if r["custom"]:
        return "custom module"
    if r["gates"] or r["role"]:
        return "role (ctx.has / gate)"
    if r["owner"]:
        return "owner-only"
    if r["app_admin"]:
        return "app-admin check in service"
    if r["raises_authz"]:
        return "ad-hoc (raises AuthorizationError)"
    return "membership only / not found"


def resource_of(r: dict) -> str:
    for g in r["grants"]:
        mm = re.match(r"\w+\(([\w?.<>]+)", g)
        if mm and mm.group(1) != "?":
            return "generic sharing" if mm.group(1) == "<generic>" else mm.group(1)
    perms = [
        *[p for g in r["gates"] for p in re.findall(r"[\w:]+", g.split("(", 1)[1])],
        *r["role"],
    ]
    for p in perms:
        base = p.split(":")[0].split("@")[0]
        return PLURAL.get(base, base)
    seg = [s for s in r["path"].split("/") if s and not s.startswith("{")]
    return f"~{seg[0]}" if seg else "~"


def route_rows() -> list[dict]:
    rows = []
    for rc in iter_route_contexts(app.routes):
        r = rc.original_route
        if not isinstance(r, (APIRoute, APIWebSocketRoute)):
            continue
        methods = sorted((getattr(r, "methods", None) or {"WS"}) - {"HEAD", "OPTIONS"})
        calls: list = []
        walk_deps(r.dependant, calls, set())
        auth = sorted(
            {AUTH_KINDS[c.__name__] for c in calls if getattr(c, "__name__", "") in AUTH_KINDS}
        )
        gates, dep_names = [], []
        for c in calls:
            g = gate_perms(c)
            if g:
                gates.append(f"{g[0]}({','.join(g[1])})")
            else:
                n = getattr(c, "__name__", type(c).__name__)
                if n != "get_api_key_service" and re.search(
                    r"require|admin|verify|signature|token|embed|key|scope|guard|owner|member|webhook|consent|deployment",
                    n,
                    re.I,
                ):
                    dep_names.append(n)
        endpoint = r.endpoint
        m = Markers()
        svc = service_params(endpoint)
        parsed = func_ast(endpoint)
        svc_calls: list[str] = []
        if parsed:
            for node in ast.walk(parsed[0]):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in svc
                ):
                    cls = svc[node.func.value.id]
                    meth = getattr(cls, node.func.attr, None)
                    svc_calls.append(f"{cls.__name__}.{node.func.attr}")
                    if inspect.isfunction(meth):
                        m.merge(analyze(meth, cls, MAX_DEPTH))
            m.merge(analyze(endpoint, None, MAX_DEPTH))
        for c in calls:
            if (
                inspect.isfunction(c)
                and getattr(c, "__module__", "").startswith("app.")
                and not gate_perms(c)
                and c.__name__ not in AUTH_KINDS
            ):
                dm = analyze(c, None, 2)
                if dm.grants or dm.role or dm.custom or dm.owner or dm.app_admin:
                    m.merge(dm)
                    dep_names.append(c.__name__)
        path = rc.path.removeprefix(settings.API_V1_STR)
        src = inspect.getsourcefile(endpoint) or ""
        for meth in methods:
            rows.append(
                {
                    "method": meth,
                    "path": path,
                    "handler": f"{endpoint.__module__.removeprefix('app.api.routes.v1.')}.{endpoint.__name__}",
                    "file": src.replace(str(ROOT) + "/", ""),
                    "line": inspect.getsourcelines(endpoint)[1] if parsed else 0,
                    "auth": auth,
                    "gates": sorted(set(gates)),
                    "deps": sorted(set(dep_names)),
                    "services": sorted(set(svc_calls)),
                    "grants": sorted(m.grants),
                    "role": sorted(m.role),
                    "key": sorted(m.key),
                    "custom": sorted(m.custom),
                    "owner": sorted(m.owner),
                    "sql": sorted(m.sql),
                    "app_admin": m.app_admin,
                    "raises_authz": m.raises_authz,
                    "flags": sorted(m.flags),
                }
            )
    return rows


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    routes = route_rows()
    for r in routes:
        r["mechanism"] = classify(r)
        r["resource"] = resource_of(r)
    (out / "inventory.json").write_text(json.dumps({"routes": routes}, indent=1))
    cols = [
        "method",
        "path",
        "resource",
        "mechanism",
        "auth",
        "gates",
        "grants",
        "role",
        "key",
        "custom",
        "owner",
        "sql",
        "app_admin",
        "flags",
        "deps",
        "services",
        "handler",
        "file",
        "line",
    ]
    with (out / "routes.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in routes:
            w.writerow([" | ".join(r[c]) if isinstance(r[c], list) else r[c] for c in cols])
    print(f"routes={len(routes)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: access_inventory.py <out_dir>")
    main(Path(sys.argv[1]))
