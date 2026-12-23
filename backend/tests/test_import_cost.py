"""What importing the application must not load (#2225).

Every API worker, every restart and every background worker imports `app.main`
before doing anything: 4.3 s on a laptop, 14 s on the production host, and over a
minute when that host was short of CPU. Some of that was SDKs only one optional
capability or connector ever calls. They are imported where they are used now,
and this keeps them there - an eager import added anywhere puts the cost back on
every process, silently.

Run in a fresh interpreter: the test session has long since imported all of
these, so `sys.modules` here would say nothing.
"""

import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

DEFERRED = {
    "aiogram": "a Telegram bot",
    "pymupdf": "parsing a PDF",
    "docx": "parsing a .docx",
    "boto3": "an S3 source",
    "google.oauth2": "signing a Google Drive service account token",
}


def test_importing_the_app_loads_none_of_the_deferred_sdks() -> None:
    probe = (
        "import json, sys; import app.main; "
        f"print(json.dumps([name for name in {sorted(DEFERRED)!r} if name in sys.modules]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert loaded == [], {name: DEFERRED[name] for name in loaded}


AGENT_RUNTIME = {
    "app.services.agent_runner": "running an agent",
    "app.services.api_runs": "an asynchronous API run",
    "app.services.agent_trigger": "firing a routine",
}


def test_an_ingest_child_loads_no_agent_runtime() -> None:
    """A child holds what it imported for its whole life (#2229).

    It parses and embeds; the agent runtime the other pools need would be a
    quarter of its memory, held once per child for nothing.
    """
    probe = (
        "import json, sys; from app.worker.handlers import ingest; ingest(); "
        f"print(json.dumps([name for name in {sorted(AGENT_RUNTIME)!r} if name in sys.modules]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert loaded == [], {name: AGENT_RUNTIME[name] for name in loaded}


def test_running_an_agent_and_registering_adapters_leave_telegram_unloaded() -> None:
    """An agent run imports `channel_actions`, and the approval sweep registers adapters.

    Either one importing aiogram puts its 125 MB back into every process.
    """
    probe = (
        "import sys; import app.services.channel_actions; "
        "from app.services.channels.handback import ensure_channel_adapters; "
        "ensure_channel_adapters(); print('aiogram' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    assert result.stdout.strip().splitlines()[-1] == "False"
