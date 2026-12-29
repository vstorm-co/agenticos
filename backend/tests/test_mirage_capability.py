"""The virtual terminal (#2191): what may be mounted, and what a person approves.

Runs the real library over in-memory folders. The parts worth a test are the
refusals - a backend this deployment cannot run, a credential in the wrong place,
an endpoint an author must not reach, a write into a folder whose author asked to
be asked - and the one mechanism that is easy to get wrong: the question is put
before the call runs, because Mirage swallows an exception raised from inside it.
"""

import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr, ValidationError
from pydantic_ai import Agent, ApprovalRequired
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults

from app.agents.approval import (
    ApprovalGranted,
    ApprovalPending,
    ApprovalRejected,
    ApprovalRequest,
    approved_by_a_person,
)
from app.agents.capabilities._registry import CapabilityBinding, build, load_builtins
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.mirage import (
    MIRAGE_CAPABILITY_ID,
    MIRAGE_MOUNTS_RESOURCE,
    MirageConfig,
    MirageMount,
    ResolvedMount,
    ResolvedTerminal,
    _backends,
    _policy,
    backend,
    catalog,
)
from app.agents.capabilities.mirage._capability import Mirage, instructions
from app.agents.deps import AgentDeps
from app.agents.organization_rules import OrganizationRules, RuleBook
from app.agents.tool_rules import RuleInForce, ToolRule

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ROOT = Path(__file__).resolve().parents[1]


def _ram(path: str, *, mode: str = "write", approve: bool = False) -> ResolvedMount:
    return ResolvedMount(path, "ram", mode, approve, {}, path.strip("/"))  # ty: ignore[invalid-argument-type]


def _mount(**fields: Any) -> MirageMount:
    return MirageMount.model_validate({"path": "/f/", "backend": "ram", **fields})


# -- the catalog ---------------------------------------------------------------


def test_the_extra_and_the_suite_pin_the_same_mirage() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    extra = project["project"]["optional-dependencies"]["mirage"]
    dev = [dep for dep in project["dependency-groups"]["dev"] if str(dep).startswith("mirage-ai")]
    assert dev == extra


def test_a_saas_backend_offers_its_options_and_asks_the_vault_for_its_token() -> None:
    github = backend("github")
    assert github is not None and github.available and github.credential == "fields"
    assert github.secret_fields == ("token",) and github.required_secrets == ()
    # The endpoint override is not something an author may point elsewhere.
    assert "base_url" not in github.options_schema["properties"]
    assert set(github.options_schema["properties"]) == {"owner", "repo", "ref", "timeout"}


async def test_a_public_github_mount_never_uses_host_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mirage.core.github import client
    from mirage.vfs.github import GitHubVFS

    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-host-token")
    monkeypatch.setenv("GH_TOKEN", "synthetic-other-host-token")
    mount = _mount(backend="github", options={"owner": "public", "repo": "demo"})
    assert mount.secrets == {} and mount.mode == "read"
    vfs = (
        ResolvedMount(mount.path, mount.backend, mount.mode, True, mount.options, "Public")
        .build()
        .vfs
    )
    assert isinstance(vfs, GitHubVFS)
    request = AsyncMock(return_value={"public": True})
    monkeypatch.setattr(client, "api_request", request)
    try:
        assert await client.github_get(vfs.accessor.account, "/repos/public/demo") == {
            "public": True
        }
        assert request.await_args is not None
        assert request.await_args.args == ("GET", "https://api.github.com/repos/public/demo")
        assert "Authorization" not in request.await_args.kwargs["headers"]
    finally:
        await vfs.close()


def test_github_app_credentials_cannot_be_stored_inside_plain_spec_options() -> None:
    with pytest.raises(ValidationError, match="has no setting app"):
        _mount(
            backend="github",
            options={
                "owner": "public",
                "repo": "demo",
                "app": {
                    "app_id": 123,
                    "installation_id": 456,
                    "private_key": "synthetic-private-key-never-store-in-spec",
                },
            },
        )
    github = backend("github")
    assert github is not None
    assert "app" not in github.options_schema["properties"]


def test_ssh_private_key_is_not_offered_as_an_unused_vault_credential() -> None:
    ssh = backend("ssh")
    assert ssh is not None
    assert "private_key" not in ssh.secret_fields
    with pytest.raises(ValidationError, match="has no credential private_key"):
        _mount(backend="ssh", secrets={"private_key": "00000000-0000-0000-0000-000000000001"})


def test_a_google_backend_signs_in_with_an_account_not_with_fields() -> None:
    drive = backend("gdrive")
    assert drive is not None and drive.credential == "google"
    assert drive.secret_fields == ()
    assert not {"access_token", "client_id", "client_secret", "refresh_token", "api_base"} & set(
        drive.options_schema["properties"]
    )


def test_microsoft_backends_take_an_entra_app_and_dify_keeps_its_address() -> None:
    onedrive = backend("onedrive")
    dify = backend("dify")
    assert onedrive is not None and onedrive.credential == "microsoft"
    assert "access_token" not in onedrive.options_schema["properties"]
    assert dify is not None and "base_url" in dify.options_schema["properties"]
    assert dify.address_fields == ("base_url",)


def test_ssh_hides_the_hosts_own_files_and_redis_is_typed_here() -> None:
    ssh = backend("ssh")
    redis = backend("redis")
    assert ssh is not None and not {"identity_file", "known_hosts"} & set(
        ssh.options_schema["properties"]
    )
    assert ssh.secret_fields == ("password",)
    assert ssh.required_secrets == ("password",)
    assert redis is not None and redis.secret_fields == ("url",)


def test_a_backend_this_deployment_cannot_run_says_why() -> None:
    s3 = backend("s3")
    disk = backend("disk")
    assert s3 is not None and not s3.available and "aioboto3" in (s3.reason or "")
    assert disk is not None and not disk.available
    assert [info.available for info in catalog()] == sorted(
        (info.available for info in catalog()), reverse=True
    )
    assert backend("nobody") is None


def test_scratch_takes_no_config_and_a_missing_library_is_unavailable(monkeypatch) -> None:
    ram = backend("ram")
    assert ram is not None and ram.credential == "none" and ram.options_schema == {}

    def missing(name: str) -> None:
        raise ImportError(name)

    monkeypatch.setattr(_backends, "config_class", missing)
    assert _backends._describe("github").reason == "Its library is not installed."


def test_config_class_refuses_what_it_cannot_build(monkeypatch) -> None:
    with pytest.raises(ImportError):
        _backends.config_class("s3")
    from mirage.vfs import registry

    monkeypatch.setitem(
        registry.REGISTRY, "plain", registry.VFSEntry("mirage.vfs.ram:RAMVFS", object)
    )
    with pytest.raises(TypeError):
        _backends.config_class("plain")


def test_without_mirage_the_catalog_is_empty_and_says_so(monkeypatch) -> None:
    import sys

    _backends.catalog.cache_clear()
    monkeypatch.setitem(sys.modules, "mirage.vfs.registry", None)
    try:
        assert catalog() == ()
        with pytest.raises(ValidationError, match="does not have the virtual terminal installed"):
            _mount()
    finally:
        monkeypatch.undo()
        _backends.catalog.cache_clear()


def test_a_secret_hidden_in_an_any_of_is_still_a_secret() -> None:
    assert _backends._is_secret(
        {"anyOf": [{"type": "string", "format": "password"}, {"type": "null"}]}
    )
    assert not _backends._is_secret({"type": "string"})


# -- the config ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"path": "drive"}, "one lowercase name between slashes"),
        ({"backend": "nobody"}, "not a service the terminal can mount"),
        ({"backend": "s3"}, "cannot be mounted here"),
        ({"options": {"colour": "blue"}}, "has no setting colour"),
        ({"backend": "github"}, "requires owner and repo"),
        (
            {"backend": "github", "secrets": {"password": "00000000-0000-0000-0000-000000000001"}},
            "has no credential password",
        ),
        (
            {"backend": "github", "account": {"kind": "personal"}},
            "does not sign in with an account",
        ),
        ({"backend": "gdrive"}, "needs an account"),
        (
            {
                "backend": "gdrive",
                "account": {"kind": "personal"},
                "secrets": {"token": "00000000-0000-0000-0000-000000000001"},
            },
            "signs in with an account, not with secrets",
        ),
        ({"backend": "onedrive"}, "needs the Entra app"),
        (
            {
                "backend": "github",
                "secrets": {"token": "00000000-0000-0000-0000-000000000001"},
                "options": {"owner": "o", "repo": 7},
            },
            "repo",
        ),
        (
            {"backend": "github", "secrets": {"token": "00000000-0000-0000-0000-000000000001"}},
            "requires owner and repo",
        ),
    ],
)
def test_a_mount_that_does_not_fit_its_backend_is_refused(fields, message) -> None:
    with pytest.raises(ValidationError, match=message):
        _mount(**fields)


@pytest.mark.parametrize(
    ("backend_name", "message"),
    [
        ("ssh", "SSH needs a secret for password"),
        ("postgres", "PostgreSQL needs a secret for dsn"),
    ],
)
def test_required_vault_credentials_are_refused_before_building_a_terminal(
    monkeypatch: pytest.MonkeyPatch, backend_name: str, message: str
) -> None:
    build_mount = MagicMock()
    monkeypatch.setattr(ResolvedMount, "build", build_mount)

    with pytest.raises(ValidationError, match=message) as refused:
        MirageConfig.model_validate(
            {"mounts": [{"path": "/private/", "backend": backend_name, "secrets": {}}]}
        )

    assert refused.value.errors()[0]["loc"] == ("mounts", 0)
    build_mount.assert_not_called()


def test_mounts_that_fit_their_backends_validate() -> None:
    secret = "00000000-0000-0000-0000-000000000001"
    config = MirageConfig.model_validate(
        {
            "mounts": [
                {
                    "path": "/code/",
                    "backend": "github",
                    "secrets": {"token": secret},
                    "options": {"owner": "o", "repo": "r"},
                },
                {
                    "path": "/drive/",
                    "backend": "gdrive",
                    "account": {"kind": "organization", "connection_id": secret},
                },
                {"path": "/files/", "backend": "sharepoint", "secrets": {"app": secret}},
            ],
            "allowed_commands": ["ls", "grep"],
            "hidden_paths": ["/drive/HR/"],
        }
    )
    assert [mount.backend for mount in config.mounts] == ["github", "gdrive", "sharepoint"]


@pytest.mark.parametrize(
    ("config", "message"),
    [
        (
            {"mounts": [{"path": "/a/", "backend": "ram"}, {"path": "/a/", "backend": "ram"}]},
            "share a name",
        ),
        (
            {"mounts": [{"path": "/a/", "backend": "ram"}], "allowed_commands": ["rm -rf"]},
            "not a command name",
        ),
        (
            {"mounts": [{"path": "/a/", "backend": "ram"}], "hidden_paths": ["HR"]},
            "not an absolute path",
        ),
        ({"mounts": []}, "at least 1"),
    ],
)
def test_a_terminal_config_that_cannot_be_one_is_refused(config, message) -> None:
    with pytest.raises(ValidationError, match=message):
        MirageConfig.model_validate(config)


# -- building --------------------------------------------------------------------


def test_without_resolved_folders_the_capability_contributes_nothing() -> None:
    load_builtins()
    binding = CapabilityBinding(
        capability_id=MIRAGE_CAPABILITY_ID, config={"mounts": [{"path": "/a/", "backend": "ram"}]}
    )
    assert build([binding]) == []
    assert build([binding], resources={MIRAGE_MOUNTS_RESOURCE: ResolvedTerminal(mounts=())}) == []
    assert build([binding], resources={MIRAGE_MOUNTS_RESOURCE: object()}) == []


def test_the_folders_and_the_policy_reach_the_terminal() -> None:
    load_builtins()
    terminal = ResolvedTerminal(mounts=(_ram("/a/"),), notes=("/b/ is not mounted: gone.",))
    [built] = build(
        [
            CapabilityBinding(
                capability_id=MIRAGE_CAPABILITY_ID,
                config={"mounts": [{"path": "/a/", "backend": "ram"}], "allowed_commands": ["ls"]},
            )
        ],
        resources={MIRAGE_MOUNTS_RESOURCE: terminal},
    )
    assert isinstance(built, Mirage)
    assert built.allowed_commands == ("ls",) and built.notes == terminal.notes
    assert "/b/ is not mounted" in built.get_instructions()


def test_instructions_say_what_each_folder_allows() -> None:
    text = instructions(
        (_ram("/ro/", mode="read"), _ram("/ask/", approve=True), _ram("/free/")), ("x",)
    )
    assert "/ro/: ro (read-only)" in text
    assert "/ask/: ask (writable; a person approves each write" in text
    assert "/free/: free (writable)" in text


def test_a_resolved_mount_keeps_its_credentials_out_of_its_repr() -> None:
    from pydantic import SecretStr

    mount = ResolvedMount(
        "/code/",
        "github",
        "read",
        False,
        {"token": SecretStr("s3cret"), "owner": "o", "repo": "r"},
        "code",
    )
    assert "s3cret" not in repr(mount) and "repo" not in repr(mount)
    assert mount.build().vfs is not None


# -- running -------------------------------------------------------------------


def _calls(*calls: tuple[str, dict[str, Any]]):
    """A model that makes these calls in turn, then reports every tool result."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = [
            part
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if len(returns) < len(calls):
            name, args = calls[len(returns)]
            return ModelResponse(parts=[ToolCallPart(name, args, tool_call_id=f"c{len(returns)}")])
        return ModelResponse(parts=[TextPart("\n".join(str(part.content) for part in returns))])

    return respond


def _agent(terminal: Mirage, model) -> Agent[AgentDeps, str | DeferredToolRequests]:
    return Agent(
        FunctionModel(model),
        deps_type=AgentDeps,
        capabilities=[terminal],
        output_type=[str, DeferredToolRequests],
    )


def _gate(answer):
    asked: list[ApprovalRequest] = []

    async def request(req: ApprovalRequest):
        asked.append(req)
        return answer(req)

    return request, asked


async def test_the_tools_reach_the_terminal_and_a_read_only_folder_refuses_a_write() -> None:
    terminal = Mirage(mounts=(_ram("/ro/", mode="read"), _ram("/free/")))
    run = await _agent(
        terminal,
        _calls(
            ("mirage_execute", {"command": "echo hi > /free/a.txt && cat /free/a.txt"}),
            ("mirage_write_file", {"path": "/ro/b.txt", "content": "x"}),
        ),
    ).run("go", deps=AgentDeps())
    assert "hi" in run.output
    assert "Read-only" in run.output or "read-only" in run.output.lower()


async def test_a_write_to_an_approved_folder_parks_until_a_person_answers() -> None:
    request, asked = _gate(lambda req: ApprovalPending())
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    agent = _agent(
        terminal, _calls(("mirage_execute", {"command": "echo hi > /ask/a.txt && cat /ask/a.txt"}))
    )

    parked = await agent.run("go", deps=AgentDeps(request_approval=request))
    assert isinstance(parked.output, DeferredToolRequests)
    assert asked[0].capability_id == "mirage" and asked[0].tool_name == "mirage_execute"

    granted, _ = _gate(lambda req: ApprovalGranted(tool_args=req.tool_args))
    resumed = await agent.run(
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"c0": True}),
        deps=AgentDeps(request_approval=granted),
    )
    assert "hi" in resumed.output


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (ApprovalRejected(note="not today"), "not today"),
        (ApprovalRejected(), "a reviewer rejected it"),
        (
            ApprovalGranted(tool_args={"path": "/ask/other.txt", "content": "x"}),
            "different arguments",
        ),
    ],
)
async def test_a_refused_or_altered_approval_writes_nothing(answer, said) -> None:
    request, _ = _gate(lambda req: answer)
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    run = await _agent(
        terminal,
        _calls(
            ("mirage_write_file", {"path": "/ask/a.txt", "content": "x"}),
            ("mirage_ls", {"path": "/ask"}),
        ),
    ).run("go", deps=AgentDeps(request_approval=request))
    assert said in run.output
    assert "a.txt" not in run.output.split("\n", 1)[-1]


async def test_an_approved_file_write_reaches_the_folder() -> None:
    """The file tools write through Mirage's own file calls, which ask too."""
    request, asked = _gate(lambda req: ApprovalGranted(tool_args=req.tool_args))
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    run = await _agent(
        terminal,
        _calls(
            ("mirage_write_file", {"path": "/ask/a.txt", "content": "written"}),
            ("mirage_read_file", {"path": "/ask/a.txt"}),
        ),
    ).run("go", deps=AgentDeps(request_approval=request))
    assert len(asked) == 1 and "written" in run.output


async def test_with_nobody_to_ask_a_gated_write_is_refused() -> None:
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    run = await _agent(
        terminal,
        _calls(("mirage_edit_file", {"path": "/ask/a.txt", "old_string": "a", "new_string": "b"})),
    ).run("go", deps=AgentDeps())
    assert "cannot ask anyone" in run.output


async def test_a_write_no_dry_run_could_see_is_refused_rather_than_unasked() -> None:
    """`$TARGET` is expanded only as the line runs, so `explain` sees no write;
    the backstop refuses it instead of letting it through unapproved."""
    request, asked = _gate(lambda req: ApprovalGranted(tool_args=req.tool_args))
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    run = await _agent(
        terminal,
        _calls(("mirage_execute", {"command": "T=/ask/x.txt; echo hi > $T; cat /ask/x.txt"})),
    ).run("go", deps=AgentDeps(request_approval=request))
    assert asked == []
    assert "hi" not in run.output


async def test_reads_and_unapproved_folders_ask_nobody() -> None:
    request, asked = _gate(lambda req: ApprovalPending())
    terminal = Mirage(mounts=(_ram("/ask/", approve=True), _ram("/free/")))
    run = await _agent(
        terminal,
        _calls(
            ("mirage_ls", {"path": "/ask"}),
            ("mirage_write_file", {"path": "/free/a.txt", "content": "x"}),
        ),
    ).run("go", deps=AgentDeps(request_approval=request))
    assert asked == [] and isinstance(run.output, str)


async def test_the_command_allowlist_and_hidden_paths_hold_in_the_shell() -> None:
    terminal = Mirage(
        mounts=(_ram("/a/"),), allowed_commands=("ls", "echo"), hidden_paths=("/a/secret/",)
    )
    run = await _agent(
        terminal,
        _calls(
            ("mirage_execute", {"command": "echo x > /a/visible.txt && ls /a"}),
            ("mirage_execute", {"command": "cat /a/visible.txt"}),
        ),
    ).run("go", deps=AgentDeps())
    first, second = run.output.split("\n", 1)[0], run.output
    assert "visible.txt" in first
    assert "cat" in second and ("not" in second.lower() or "denied" in second.lower())


async def test_the_terminal_is_closed_when_the_run_ends() -> None:
    terminal = Mirage(mounts=(_ram("/a/"),))
    agent = _agent(terminal, _calls(("mirage_ls", {"path": "/a"})))
    finished = await agent.run("go", deps=AgentDeps())
    # A fresh instance per run: the original never opened one.
    assert terminal._workspace is None
    workspace = await terminal.workspace()
    assert await terminal.workspace() is workspace

    async def finish() -> Any:
        return finished

    await terminal.wrap_run(SimpleNamespace(), handler=finish)  # ty: ignore[invalid-argument-type]
    assert terminal._workspace is None
    await terminal.wrap_run(SimpleNamespace(), handler=finish)  # ty: ignore[invalid-argument-type]


# -- the policy, directly ------------------------------------------------------


async def test_needs_approval_reads_the_call_it_is_given() -> None:
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    workspace = await terminal.workspace()
    gated = terminal.gated
    assert not await _policy.needs_approval(
        workspace, frozenset(), "write_file", {"path": "/ask/a"}
    )
    assert await _policy.needs_approval(workspace, gated, "write_file", {"path": "ask/a"})
    assert not await _policy.needs_approval(workspace, gated, "edit_file", {"path": "/elsewhere"})
    assert await _policy.needs_approval(
        workspace, gated, "execute", {"command": "cp /ask/a /ask/b"}
    )
    assert not await _policy.needs_approval(workspace, gated, "execute", {"command": "ls /ask"})
    assert not await _policy.needs_approval(workspace, gated, "ls", {"path": "/ask"})
    await workspace.close()


def test_an_ask_at_the_top_of_a_line_counts() -> None:
    from mirage import Ask

    top = SimpleNamespace(answers=(Ask(reason="r"),), node=SimpleNamespace(children=()))
    none = SimpleNamespace(answers=(), node=SimpleNamespace(answers=(), children=()))
    assert _policy._asks(top)  # ty: ignore[invalid-argument-type]
    assert not _policy._asks(none)  # ty: ignore[invalid-argument-type]


async def test_the_backstop_allows_only_inside_an_approved_call() -> None:
    from mirage.policy.types import Decision, Outcome

    decision = Decision(
        id="d",
        session_id="s",
        command="echo",
        argv=(),
        cwd="/",
        paths=(),
        reason="r",
        rule=None,  # ty: ignore[invalid-argument-type]
    )
    assert (await _policy.ask(decision)).outcome is Outcome.DENY
    with _policy.approved_writes(True):
        assert (await _policy.ask(decision)).outcome is Outcome.ALLOW


async def test_a_pending_answer_parks_from_outside_the_library() -> None:
    async def pending(request: ApprovalRequest):
        return ApprovalPending()

    ctx = SimpleNamespace(deps=SimpleNamespace(request_approval=pending), tool_call_id=None)
    with pytest.raises(ApprovalRequired):
        await _policy.approve(ctx, "mirage_execute", {"command": "x"})  # ty: ignore[invalid-argument-type]


async def test_a_person_who_allowed_the_call_at_the_gate_is_not_asked_again() -> None:
    """Where the whole tool asks: the second question would park the run after every yes."""
    ask = AsyncMock(return_value=ApprovalPending())
    ctx = SimpleNamespace(deps=SimpleNamespace(request_approval=ask), tool_call_id="call-1")

    with approved_by_a_person("call-1", {"command": "x"}):
        allowed = await _policy.approve(ctx, "mirage_execute", {"command": "x"})  # ty: ignore[invalid-argument-type]
        with pytest.raises(ApprovalRequired):
            await _policy.approve(ctx, "mirage_execute", {"command": "y"})  # ty: ignore[invalid-argument-type]

    assert allowed is None
    ask.assert_awaited_once()


@pytest.mark.parametrize(
    ("edited", "written"),
    [(None, "hi"), ({"command": "echo bye > /ask/a.txt && cat /ask/a.txt"}, "bye")],
    ids=["as-asked", "edited"],
)
async def test_one_yes_at_the_gate_is_enough_for_a_folder_that_asks_too(
    edited: dict[str, Any] | None, written: str
) -> None:
    def once(req: ApprovalRequest) -> ApprovalGranted | ApprovalPending:
        if len(asked) > 1:
            return ApprovalPending()
        return ApprovalGranted(tool_args=edited or req.tool_args, by_person=True)

    request, asked = _gate(once)
    about_the_terminal = {"source": "capability", "capability_id": MIRAGE_CAPABILITY_ID}
    rule = ToolRule.model_validate(
        {"decision": "ask", "tool": {**about_the_terminal, "tool": None}}
    )
    book = RuleBook([RuleInForce(rule)])
    gate = ApprovalGate(
        rules=OrganizationRules(book, read=AsyncMock(return_value=book), refused=MagicMock())
    )
    [terminal] = build(
        [
            CapabilityBinding(
                capability_id=MIRAGE_CAPABILITY_ID,
                config={"mounts": [{"path": "/ask/", "backend": "ram"}]},
            )
        ],
        resources={MIRAGE_MOUNTS_RESOURCE: ResolvedTerminal((_ram("/ask/", approve=True),), ())},
    )
    agent = Agent(
        FunctionModel(
            _calls(("mirage_execute", {"command": "echo hi > /ask/a.txt && cat /ask/a.txt"}))
        ),
        deps_type=AgentDeps,
        capabilities=[gate, terminal],
        output_type=[str, DeferredToolRequests],
    )

    run = await agent.run("go", deps=AgentDeps(request_approval=request))

    assert isinstance(run.output, str) and written in run.output
    assert len(asked) == 1


async def test_scratch_files_survive_a_serialized_approval_and_a_fresh_agent() -> None:
    from pydantic_ai.messages import ModelMessagesTypeAdapter

    from app.agents.capabilities.mirage._scratch import KEY

    mounts = (
        _ram("/scratch/"),
        _ram("/ask/", approve=True),
        ResolvedMount(
            "/code/",
            "github",
            "read",
            False,
            {"token": SecretStr("never-snapshot-token"), "owner": "vstorm-co", "repo": "agenticos"},
            "Code",
        ),
    )
    calls = _calls(
        ("mirage_write_file", {"path": "/scratch/result.txt", "content": "retained-result"}),
        ("mirage_execute", {"command": "cat /scratch/result.txt > /ask/copy.txt"}),
        ("mirage_read_file", {"path": "/ask/copy.txt"}),
    )
    pending, _ = _gate(lambda req: ApprovalPending())
    parked = await _agent(Mirage(mounts=mounts), calls).run(
        "go", deps=AgentDeps(request_approval=pending)
    )
    assert isinstance(parked.output, DeferredToolRequests)
    history = ModelMessagesTypeAdapter.validate_json(
        ModelMessagesTypeAdapter.dump_json(parked.all_messages())
    )
    assert any(KEY in (message.metadata or {}) for message in history)
    assert b"never-snapshot-token" not in ModelMessagesTypeAdapter.dump_json(history)
    granted, _ = _gate(lambda req: ApprovalGranted(tool_args=req.tool_args))
    continued = await _agent(Mirage(mounts=mounts), calls).run(
        message_history=history,
        deferred_tool_results=DeferredToolResults(approvals={"c1": True}),
        deps=AgentDeps(request_approval=granted),
    )
    assert isinstance(continued.output, str) and "retained-result" in continued.output
    assert not any(KEY in (message.metadata or {}) for message in continued.all_messages())


async def test_shell_output_is_limited_before_it_reaches_the_console() -> None:
    from app.agents.capabilities.mirage._backend import OUTPUT_BYTES, BoundedBackend

    terminal = Mirage(mounts=(_ram("/scratch/"),))
    workspace = await terminal.workspace()
    try:
        result = await BoundedBackend(workspace).run(["seq", "1", "100000"], timeout=5)
        assert len(result.stdout.encode()) <= OUTPUT_BYTES
        assert result.exit_code != 0 and "Output limit" in result.stderr
    finally:
        await workspace.close()


def test_unavailable_mounts_still_explain_why_the_terminal_is_missing() -> None:
    binding = CapabilityBinding(
        capability_id=MIRAGE_CAPABILITY_ID, config={"mounts": [{"path": "/a/", "backend": "ram"}]}
    )
    [terminal] = build(
        [binding],
        resources={
            MIRAGE_MOUNTS_RESOURCE: ResolvedTerminal(
                (), ("Connect your Google account under Vault.",)
            )
        },
    )
    assert isinstance(terminal, Mirage)
    assert "Connect your Google account" in terminal.get_instructions()


async def test_direct_filesystem_writes_cannot_skip_a_folder_approval() -> None:
    terminal = Mirage(mounts=(_ram("/ask/", approve=True),))
    workspace = await terminal.workspace()
    try:
        with pytest.raises(PermissionError):
            await workspace.vfs.write("/ask/not-approved.txt", b"refused")
    finally:
        await workspace.close()


async def test_scratch_survives_two_other_capability_approvals_without_reopening_mirage() -> None:
    from pydantic_ai.messages import ModelMessagesTypeAdapter

    mounts = (_ram("/scratch/"),)
    calls = _calls(
        ("mirage_write_file", {"path": "/scratch/result.txt", "content": "retained-result"}),
        ("review_a", {}),
        ("review_b", {}),
        ("mirage_read_file", {"path": "/scratch/result.txt"}),
    )

    def fresh() -> Agent[AgentDeps, str | DeferredToolRequests]:
        agent = _agent(Mirage(mounts=mounts), calls)

        @agent.tool_plain(requires_approval=True)
        def review_a() -> str:
            return "a approved"

        @agent.tool_plain(requires_approval=True)
        def review_b() -> str:
            return "b approved"

        return agent

    parked = await fresh().run("go", deps=AgentDeps())
    assert isinstance(parked.output, DeferredToolRequests)
    for call_id in ("c1", "c2"):
        history = ModelMessagesTypeAdapter.validate_json(
            ModelMessagesTypeAdapter.dump_json(parked.all_messages())
        )
        parked = await fresh().run(
            message_history=history,
            deferred_tool_results=DeferredToolResults(approvals={call_id: True}),
            deps=AgentDeps(),
        )
        if call_id == "c1":
            assert isinstance(parked.output, DeferredToolRequests)
    assert isinstance(parked.output, str) and "retained-result" in parked.output


async def test_a_run_parking_before_using_mirage_does_not_invent_scratch() -> None:
    from app.agents.capabilities.mirage._scratch import KEY

    agent = _agent(Mirage(mounts=(_ram("/scratch/"),)), _calls(("review", {})))

    @agent.tool_plain(requires_approval=True)
    def review() -> str:
        return "approved"

    parked = await agent.run("go", deps=AgentDeps())
    assert isinstance(parked.output, DeferredToolRequests)
    assert not any(KEY in (message.metadata or {}) for message in parked.all_messages())
