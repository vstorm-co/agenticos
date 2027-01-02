"""Whoever opens an agent's run from a workflow says whether a person started it.

A step's run names the member its workflow runs as, whatever started the workflow,
and `own_use` can only tell a triggered one apart by the marker
`questions.own_agent_run` leaves. A writer that skips it stores nothing, and its
runs silently stop counting as anybody's use.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

LEAVES_THE_MARKER = {"own_agent_run", "link_agent_run"}


def _names_the_workflow_surface(node: ast.AST) -> bool:
    return any(
        isinstance(part, ast.Attribute)
        and part.attr == "WORKFLOW"
        and isinstance(part.value, ast.Name)
        and part.value.id == "RunSurface"
        for part in ast.walk(node)
    )


def _marks(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in LEAVES_THE_MARKER
        for node in ast.walk(function)
    )


def _writers(source: str) -> list[bool]:
    """For each run opened on the workflow surface, whether its opening hook leaves the marker."""
    tree = ast.parse(source)
    marking = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and _marks(node)
    }
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        given = {keyword.arg: keyword.value for keyword in node.keywords}
        if "surface" in given and _names_the_workflow_surface(given["surface"]):
            hook = given.get("on_run_open")
            found.append(isinstance(hook, ast.Name) and hook.id in marking)
    return found


def test_every_run_a_workflow_opens_says_whether_a_person_started_it() -> None:
    writers = {
        str(path.relative_to(APP)): marked
        for path in APP.rglob("*.py")
        if (marked := _writers(path.read_text()))
    }

    assert set(writers) == {
        "workflows/nodes/_model_step.py",
        "workflows/nodes/agent_run/_handler.py",
    }
    assert all(all(marked) for marked in writers.values()), (
        "Open the run with an `on_run_open` that calls `questions.own_agent_run`: "
        "it stores `workflow_started_by_person`."
    )


def test_a_writer_that_skips_the_marker_is_caught() -> None:
    skipped = """
async def step():
    async def opened(child):
        await check(child)
    await runner.execute(surface=RunSurface.WORKFLOW, on_run_open=opened)
    await runner.execute(surface=RunSurface.WORKFLOW)
"""

    assert _writers(skipped) == [False, False]
