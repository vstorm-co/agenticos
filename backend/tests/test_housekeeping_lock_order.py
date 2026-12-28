"""The housekeeping lock before the audit chain, in every change that takes both.

`record_audit` holds an organization's audit chain lock to the end of the
transaction. `HousekeepingService.reconsider` takes the organization's
housekeeping lock whenever the resource still has an open finding, `freed`
whenever it is handed resources, and
`record_keep` writes its audit entry while it holds that lock. So a change that
audits and then reconsiders closes an ABBA cycle against a keep in the same
organization:

    A  archive from the Review menu   chain lock ──▶ housekeeping lock
    B  keep from the Review menu      housekeeping lock ──▶ chain lock

Postgres aborts one side and the person gets a 500. The order is fixed by
`hold_housekeeping_then_audit`, called before the first audit entry of any such
change. A notice key-shares its recipient's user row, so whatever housekeeping
writes to a person - a planned pause called off, a pause made - comes before the
audit chain lock too. Static, as `test_audit_lock_order.py` is: a runtime check needs two
concurrent transactions and a deadlock to observe, and passes vacuously without
one.
"""

import ast
from functools import cache
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent / "app"
HOLD = "hold_housekeeping_then_audit"
HOUSEKEEPING = APP_ROOT / "services" / "housekeeping"

type Function = ast.FunctionDef | ast.AsyncFunctionDef


@cache
def _parsed() -> tuple[tuple[Path, ast.Module], ...]:
    return tuple((path, ast.parse(path.read_text())) for path in sorted(APP_ROOT.rglob("*.py")))


def _functions(tree: ast.AST) -> list[Function]:
    return [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else None


def _calls(node: ast.AST) -> list[ast.Call]:
    return [call for call in ast.walk(node) if isinstance(call, ast.Call)]


@cache
def _wrapping(name: str) -> frozenset[str]:
    """`name`, and every private helper that calls it directly."""
    return frozenset(
        {name}
        | {
            function.name
            for _, tree in _parsed()
            for function in _functions(tree)
            if function.name.startswith("_")
            and any(_name(call) == name for call in _calls(function))
        }
    )


def _audits(node: ast.AST) -> list[int]:
    return [call.lineno for call in _calls(node) if _name(call) in _wrapping("record_audit")]


def _reconsiders(node: ast.AST) -> list[int]:
    """Calls that take the housekeeping lock: `reconsider` and its wrappers, and `freed`."""
    return [
        call.lineno
        for call in _calls(node)
        if "reconsider" in (name := _name(call) or "") or name == "freed"
    ]


def _holds(node: ast.AST) -> list[int]:
    return [call.lineno for call in _calls(node) if _name(call) in _wrapping(HOLD)]


def _changes() -> list[tuple[Path, Function]]:
    """Functions outside housekeeping itself that both audit and reconsider."""
    return [
        (path, function)
        for path, tree in _parsed()
        if not path.is_relative_to(HOUSEKEEPING)
        for function in _functions(tree)
        if "reconsider" not in function.name and _audits(function) and _reconsiders(function)
    ]


def _audits_before_reconsidering(function: Function) -> bool:
    """An audit entry precedes a reconsider - by line, or in an earlier pass of a loop."""
    if min(_audits(function)) < max(_reconsiders(function)):
        return True
    loops = [
        node for node in ast.walk(function) if isinstance(node, ast.For | ast.AsyncFor | ast.While)
    ]
    return any(_audits(loop) and _reconsiders(loop) for loop in loops)


def _where(path: Path, line: int) -> str:
    return f"{path.relative_to(APP_ROOT.parent)}:{line}"


def test_the_sweep_finds_changes_that_audit_and_then_reconsider() -> None:
    assert any(_audits_before_reconsidering(function) for _, function in _changes())


def test_each_change_holds_housekeeping_before_its_first_audit_entry() -> None:
    for path, function in _changes():
        if not _audits_before_reconsidering(function):
            continue
        first_audit = min(_audits(function))
        assert any(line < first_audit for line in _holds(function)), (
            f"{_where(path, function.lineno)} {function.name}() writes an audit entry and then "
            f"reconsiders a resource. Call {HOLD}() before the audit entry."
        )


def test_archiving_an_agent_holds_housekeeping_before_its_cascade() -> None:
    """The cascade archives each routine and watch with an audit entry and a
    reconsider, so the next one reconsiders after the last one's audit."""
    path = APP_ROOT / "services" / "agent_registry.py"
    [archive] = [
        function
        for function in _functions(dict(_parsed())[path])
        if function.name == "archive" and any(_name(call) == "cascade" for call in _calls(function))
    ]
    cascade = min(call.lineno for call in _calls(archive) if _name(call) == "cascade")
    assert any(line < cascade for line in _holds(archive)), (
        f"{_where(path, archive.lineno)} archive() cascades before calling {HOLD}()."
    )


def test_publishing_holds_housekeeping_before_anything_it_audits() -> None:
    """A publish withdraws creator consent, which writes an audit entry, before it
    reconsiders the agent and frees what the old version bound."""
    path = APP_ROOT / "services" / "agent_registry.py"
    [freeze] = [
        function for function in _functions(dict(_parsed())[path]) if function.name == "_freeze"
    ]
    first = min(
        call.lineno
        for call in _calls(freeze)
        if _name(call) in {"withdraw_creator_consent", "record_audit"}
    )
    assert any(line < first for line in _holds(freeze)), (
        f"{_where(path, freeze.lineno)} _freeze() audits before calling {HOLD}()."
    )


NOTICES = frozenset(
    {"housekeeping_failed", "housekeeping_pause_settled", "housekeeping_pause_planned"}
)
"""What the nightly passes write to a person: each key-shares the recipient's user row."""


@cache
def _reaching(path: Path, names: frozenset[str]) -> frozenset[str]:
    """`names`, and every private helper in `path` that calls one, however indirectly.

    Helpers resolve in their own module: a private name says nothing across modules.
    """
    found = set(names)
    while True:
        more = {
            function.name
            for function in _functions(dict(_parsed())[path])
            if function.name.startswith("_")
            and function.name not in found
            and any(_name(call) in found for call in _calls(function))
        }
        if not more:
            return frozenset(found)
        found |= more


def _calls_to(path: Path, node: ast.AST, names: frozenset[str]) -> list[int]:
    return [call.lineno for call in _calls(node) if _name(call) in _reaching(path, names)]


def _passes() -> list[tuple[Path, Function]]:
    """Functions in housekeeping that both notify somebody and audit."""
    return [
        (path, function)
        for path, tree in _parsed()
        if path.is_relative_to(HOUSEKEEPING)
        for function in _functions(tree)
        if _calls_to(path, function, NOTICES)
        and _calls_to(path, function, frozenset({"record_audit"}))
    ]


def test_the_sweep_finds_the_nightly_pause_pass() -> None:
    assert "apply" in {function.name for _, function in _passes()}


def test_each_pass_writes_its_notices_before_its_first_audit_entry() -> None:
    """A notice after an audit entry key-shares a user row while the audit chain lock is
    held, the reverse of a change that locks its audience first. A loop counts as both
    orders, and so does a call to a helper that itself notifies and audits."""
    for path, function in _passes():
        first_audit = min(_calls_to(path, function, frozenset({"record_audit"})))
        late = [line for line in _calls_to(path, function, NOTICES) if line > first_audit]
        assert not late, (
            f"{_where(path, late[0])} {function.name}() writes a notice after its audit entry "
            f"at line {first_audit}. Write every notice first."
        )
        for loop in ast.walk(function):
            if not isinstance(loop, ast.For | ast.AsyncFor | ast.While):
                continue
            audits = _calls_to(path, loop, frozenset({"record_audit"}))
            notices = _calls_to(path, loop, NOTICES)
            assert not (audits and notices), (
                f"{_where(path, loop.lineno)} {function.name}() notifies and audits in one "
                "loop, so each pass after the first notifies under the audit chain lock."
            )


PAUSED = frozenset({"routine", "knowledge_base"})
"""The types whose planned pause a reconsider calls off, telling whoever was warned."""


def _may_call_off(call: ast.Call) -> bool:
    name = _name(call) or ""
    if name.startswith("call_off"):
        return True
    if name != "reconsider":
        return False
    kind = next((word.value for word in call.keywords if word.arg == "resource_type"), None)
    return not isinstance(kind, ast.Constant) or kind.value in PAUSED


@cache
def _calling_off(path: Path) -> frozenset[str]:
    """Private helpers in `path` that reach a call that may call off a pause."""
    tree = dict(_parsed())[path]
    found: set[str] = set()
    while True:
        more = {
            function.name
            for function in _functions(tree)
            if function.name.startswith("_")
            and function.name not in found
            and any(_may_call_off(call) or _name(call) in found for call in _calls(function))
        }
        if not more:
            return frozenset(found)
        found |= more


def _calls_off(path: Path, node: ast.AST) -> list[int]:
    return [
        call.lineno
        for call in _calls(node)
        if _may_call_off(call) or _name(call) in _calling_off(path)
    ]


def _pausing_changes() -> list[tuple[Path, Function]]:
    """Functions outside housekeeping that audit and may call off a planned pause."""
    return [
        (path, function)
        for path, tree in _parsed()
        if not path.is_relative_to(HOUSEKEEPING)
        for function in _functions(tree)
        if _audits(function) and _calls_off(path, function)
    ]


def test_the_sweep_finds_the_changes_that_may_call_off_a_pause() -> None:
    found = {(path.name, function.name) for path, function in _pausing_changes()}
    assert {
        ("sync_source.py", "update_source"),
        ("sync_source.py", "delete_source"),
        ("agent_trigger.py", "update"),
        ("knowledge_base.py", "archive"),
    } <= found


def test_each_change_calls_off_a_pause_before_its_first_audit_entry() -> None:
    """Calling off a planned pause notifies whoever was warned of it, so a change that
    audits first writes that notice under the audit chain lock."""
    for path, function in _pausing_changes():
        first_audit = min(_audits(function))
        late = [line for line in _calls_off(path, function) if line > first_audit]
        assert not late, (
            f"{_where(path, late[0])} {function.name}() reconsiders a routine or base after "
            f"its audit entry at line {first_audit}. Reconsider before the audit entry."
        )
        for loop in ast.walk(function):
            if isinstance(loop, ast.For | ast.AsyncFor | ast.While):
                assert not (_audits(loop) and _calls_off(path, loop)), (
                    f"{_where(path, loop.lineno)} {function.name}() audits and reconsiders a "
                    "routine or base in one loop."
                )


def test_a_source_change_holds_housekeeping_before_it_writes_the_source() -> None:
    """Auto-pause writes a base's sources while it holds the housekeeping lock, so a
    change that wrote the source row first and then waited for that lock would close
    the cycle the other way round."""
    path = APP_ROOT / "services" / "sync_source.py"
    for name in ("update_source", "delete_source"):
        [function] = [f for f in _functions(dict(_parsed())[path]) if f.name == name]
        write = min(
            call.lineno
            for call in _calls(function)
            if isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "sync_source_repo"
            and call.func.attr in {"update", "delete"}
        )
        assert any(line < write for line in _holds(function)), (
            f"{_where(path, write)} {name}() writes the source before calling {HOLD}()."
        )


TRIGGERS = APP_ROOT / "services" / "agent_trigger.py"
HOUSEKEEPING_LOCKS = frozenset({"reconsider", "freed", HOLD})


def _locks_a_routine(call: ast.Call) -> bool:
    return _name(call) == "_owned" and any(
        word.arg == "for_update" and isinstance(word.value, ast.Constant) and word.value.value
        for word in call.keywords
    )


def _routine_changes() -> list[Function]:
    """Changes that lock a routine's row and then may take the housekeeping lock."""
    return [
        function
        for function in _functions(dict(_parsed())[TRIGGERS])
        if any(_locks_a_routine(call) for call in _calls(function))
        and _calls_to(TRIGGERS, function, HOUSEKEEPING_LOCKS)
    ]


def test_the_sweep_finds_the_routine_changes_that_reach_housekeeping() -> None:
    assert {"update", "archive"} <= {function.name for function in _routine_changes()}


def test_a_routine_change_holds_housekeeping_before_it_locks_the_routine() -> None:
    """Auto-pause pauses a routine while it holds the housekeeping lock, and publication
    locks the agent before it, so `_owned`'s locking read takes the agent, then
    housekeeping, then the routine."""
    [owned] = [f for f in _functions(dict(_parsed())[TRIGGERS]) if f.name == "_owned"]
    agent = min(call.lineno for call in _calls(owned) if _name(call) == "get")
    routine = max(call.lineno for call in _calls(owned) if _name(call) == "get")
    holds = [
        call.lineno
        for call in _calls(owned)
        if _name(call) == "hold_subject"
        and any(
            isinstance(arg, ast.Attribute) and arg.attr == "HOUSEKEEPING_PER_ORGANIZATION"
            for arg in call.args
        )
    ]
    assert any(agent < line < routine for line in holds), (
        f"{_where(TRIGGERS, owned.lineno)} _owned() must take the housekeeping lock "
        "between the agent's row and the routine's."
    )


ARCHIVE = APP_ROOT / "services" / "agent_archive.py"


def _own_calls(node: ast.AST) -> list[ast.Call]:
    """The calls `node` makes itself, leaving out the bodies of what it defines: a step
    that returns its audit entry as a function has not written it."""
    found: list[ast.Call] = []
    pending: list[ast.AST] = list(ast.iter_child_nodes(node))
    while pending:
        child = pending.pop()
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(child, ast.Call):
            found.append(child)
        pending.extend(ast.iter_child_nodes(child))
    return found


@cache
def _writing_audits() -> frozenset[str]:
    """`record_audit`, and every private helper that calls it itself."""
    return frozenset(
        {"record_audit"}
        | {
            function.name
            for _, tree in _parsed()
            for function in _functions(tree)
            if function.name.startswith("_")
            and any(_name(call) == "record_audit" for call in _own_calls(function))
        }
    )


def _own_audits(node: ast.AST) -> list[int]:
    return [call.lineno for call in _own_calls(node) if _name(call) in _writing_audits()]


def _archive_function(name: str) -> Function:
    [function] = [
        function for function in _functions(dict(_parsed())[ARCHIVE]) if function.name == name
    ]
    return function


def test_the_agent_cascade_writes_its_notices_before_its_audit_entries() -> None:
    """Each item the cascade stops may call off a planned pause, and is told it moved
    with its agent: an entry written inside the loop puts the next item's notices under
    the audit chain lock. Each step returns its entry instead, written after the loop."""
    cascade = _archive_function("cascade")
    steps = {
        name for call in _calls(cascade) if (name := _name(call)) and name.endswith("_with_agent")
    } - {"routine_moved_with_agent"}
    assert {"archive_with_agent", "cancel_task_with_agent", "pause_with_agent"} <= steps
    for path, tree in _parsed():
        for function in _functions(tree):
            if function.name in steps:
                audits = _own_audits(function)
                assert not audits, (
                    f"{_where(path, audits[0])} {function.name}() writes its audit entry "
                    "itself. Return it for the cascade to write after every notice."
                )
    loops = [
        node for node in ast.walk(cascade) if isinstance(node, ast.For | ast.AsyncFor | ast.While)
    ]
    for loop in loops:
        if any(_name(call) in steps for call in _calls(loop)):
            audits = _own_audits(loop)
            assert not audits, (
                f"{_where(ARCHIVE, audits[0])} cascade() writes an audit entry in the loop "
                "that notifies."
            )


def test_restoring_an_agent_holds_whoever_it_tells_before_its_first_audit() -> None:
    """Each routine and watch audits as it comes back, before its person is told."""
    restore = _archive_function("restore")
    first = min(
        call.lineno
        for call in _calls(restore)
        if _name(call) in {"unarchive", "restore_with_agent"}
    )
    holds = [call.lineno for call in _calls(restore) if _name(call) == "hold_key_share"]
    assert any(line < first for line in holds), (
        f"{_where(ARCHIVE, restore.lineno)} restore() brings back an audited item before "
        "holding the people it tells."
    )
