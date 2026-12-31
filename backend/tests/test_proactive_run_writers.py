"""Who may write a run on the `proactive` surface.

`initiated_by_publisher_fallback` on such a run means an agent's own turn in a
watched channel, and spend rules read it that way. Nothing in the schema says so:
a new writer whose runs carry the marker for another reason would pass as a
channel reply. So the writers are listed here, and one that is missing fails.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

STANDS_IN_FOR_A_CHANNEL = {"services/channels/observation.py"}
NAMES_THE_PERSON_ITSELF = {"services/proactive/_thinker.py", "services/proactive/_watch.py"}


def _writes_a_proactive_run(node: ast.AST) -> bool:
    """`surface=RunSurface.PROACTIVE` in a call, or an assignment to `.surface`."""
    if isinstance(node, ast.keyword) and node.arg == "surface":
        value: ast.expr = node.value
    elif isinstance(node, ast.Assign) and any(
        isinstance(target, ast.Attribute) and target.attr == "surface" for target in node.targets
    ):
        value = node.value
    else:
        return False
    return any(
        isinstance(part, ast.Attribute)
        and part.attr == "PROACTIVE"
        and isinstance(part.value, ast.Name)
        and part.value.id == "RunSurface"
        for part in ast.walk(value)
    )


def test_every_writer_of_a_proactive_run_is_known() -> None:
    writers = {
        str(path.relative_to(APP))
        for path in APP.rglob("*.py")
        if any(map(_writes_a_proactive_run, ast.walk(ast.parse(path.read_text()))))
    }

    assert writers == STANDS_IN_FOR_A_CHANNEL | NAMES_THE_PERSON_ITSELF, (
        "Decide whether the new writer's runs are an agent's own channel turns before "
        "listing it: `_in_proactivity_limit` tells them apart by the publisher marker."
    )
