"""Model classes are imported at startup, not on the event loop inside a run.

Anthropic's SDK took 16-26s to import on a busy host, inside the first run that
needed it: the event-loop watchdog ended the worker, and the run continuing
after an approval died with it.
"""

import subprocess
import sys
from unittest.mock import patch

from app.agents import model_resolver


def test_every_module_a_run_builds_a_model_from_is_preloaded() -> None:
    script = (
        "import sys\n"
        "from app.agents.model_resolver import _RUN_MODEL_MODULES, preload_model_modules\n"
        "assert not any(name in sys.modules for name in _RUN_MODEL_MODULES)\n"
        "preload_model_modules()\n"
        "missing = [name for name in _RUN_MODEL_MODULES if name not in sys.modules]\n"
        "assert not missing, missing\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_the_anthropic_model_class_is_among_them() -> None:
    """The one whose import ended a worker; `_anthropic_compatible_model` builds from it."""
    assert "pydantic_ai.models.anthropic" in model_resolver._RUN_MODEL_MODULES


def test_preloading_imports_each_module_in_this_process() -> None:
    """The subprocess check above proves the effect; this one runs the loop here."""
    with patch.object(model_resolver.importlib, "import_module") as imported:
        model_resolver.preload_model_modules()
    assert [call.args[0] for call in imported.call_args_list] == list(
        model_resolver._RUN_MODEL_MODULES
    )
