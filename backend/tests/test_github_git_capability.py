"""git against GitHub with the person's own credential, which the model never sees."""

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr
from pydantic_ai.exceptions import ModelRetry
from pydantic_ai.workspaces import CommandResult, Workspace, WorkspaceError
from pydantic_ai_backends import StateBackend
from pydantic_ai_backends.workspaces import StateWorkspaceBackend

from app.agents.capabilities._registry import CapabilityBinding, build, get, load_builtins
from app.agents.capabilities.github_git import (
    GITHUB_CREDENTIALS,
    GithubCredentials,
    GithubGit,
    GithubGitConfig,
    _unprotected_push,
)
from app.agents.capabilities.github_git._capability import INSTRUCTIONS
from app.agents.capabilities.github_git._git import (
    _UNSET,
    GIT,
    GIT_EXEC_PATH,
    SYSTEM_PATH,
    alternates,
    basic_header,
    git_command,
    git_environment,
    hardened_environment,
    listing_environment,
    parse_remote,
    parse_repository,
    redact,
    redactions,
    unsafe_settings,
    valid_branch,
    valid_directory,
)
from app.agents.capabilities.github_git._toolset import (
    MAX_OUTPUT_CHARS,
    NEEDS_SHELL,
    NOBODY,
    NOT_CONNECTED,
    SHARED,
    build_toolset,
)
from app.agents.capabilities.sandbox import WORKSPACE_SHARED_RESOURCE

pytestmark = pytest.mark.anyio

TOKEN = "github_pat_secret123"


@dataclass
class Token:
    value: str | None = TOKEN
    asked: int = 0

    async def token(self) -> SecretStr | None:
        self.asked += 1
        return None if self.value is None else SecretStr(self.value)


@dataclass
class Shell:
    """A sandbox that answers git the way a real one would, and remembers each call."""

    origin: str = "https://github.com/octo/site.git"
    settings: str = "core.bare\nremote.origin.url\n"
    settings_exit: int = 0
    objects: str = "count: 0\nsize: 0\nin-pack: 12\n"
    objects_exit: int = 0
    result: CommandResult = field(
        default_factory=lambda: CommandResult(exit_code=0, stdout="done", stderr="")
    )
    raises: bool = False
    attached: bool = True
    calls: list[tuple[list[str], dict[str, str] | None]] = field(default_factory=list)

    @property
    def backend(self) -> Shell:
        return self

    async def run(
        self, command: list[str], *, env: dict[str, str] | None = None, timeout: float = 0
    ) -> CommandResult:
        self.calls.append((command, env))
        if command[-2:] == ["get-url", "origin"]:
            if not self.origin:
                return CommandResult(exit_code=2, stdout="", stderr="no such remote")
            return CommandResult(exit_code=0, stdout=f"{self.origin}\n", stderr="")
        if "--name-only" in command:
            return CommandResult(exit_code=self.settings_exit, stdout=self.settings, stderr="")
        if "count-objects" in command:
            return CommandResult(exit_code=self.objects_exit, stdout=self.objects, stderr="")
        if _carries_token(env) and self.raises:
            raise WorkspaceError(f"timed out with {TOKEN}")
        return self.result

    def credentialed(self) -> list[tuple[list[str], dict[str, str]]]:
        return [(argv, env) for argv, env in self.calls if env is not None and _carries_token(env)]


def _carries_token(env: dict[str, str] | None) -> bool:
    return env is not None and basic_header(TOKEN) in env.values()


def run_ctx(shell: Any, *, last_attempt: bool = True) -> Any:
    return SimpleNamespace(workspace=shell, last_attempt=last_attempt)


def tools(token: GithubCredentials | None = None, *, shared: bool = False) -> dict[str, Any]:
    return build_toolset(Token() if token is None else token, shared=shared).tools


class TestTheRules:
    def test_a_repository_is_owner_and_name_and_nothing_else(self) -> None:
        assert parse_repository("octo/site") == ("octo", "site")
        assert parse_repository(" octo/site.js ") == ("octo", "site.js")
        for wrong in (
            "octo",
            "octo/site/extra",
            "https://github.com/octo/site",
            "-x/y",
            "a/..",
            "a/.",
            "a/-x",
            "o.rg/x",
            "o_rg/x",
            "a/b c",
        ):
            assert parse_repository(wrong) is None

    def test_a_dot_prefixed_repository_like_dot_github_is_accepted(self) -> None:
        """An organization's `.github` repository is a repository like any other."""
        assert parse_repository("octo-org/.github") == ("octo-org", ".github")
        assert parse_repository("octo/_site") == ("octo", "_site")
        assert parse_remote("https://github.com/octo-org/.github.git") == ("octo-org", ".github")
        assert parse_remote("git@github.com:octo-org/.github") == ("octo-org", ".github")

    def test_only_a_github_remote_is_recognised(self) -> None:
        assert parse_remote("https://github.com/octo/site.git") == ("octo", "site")
        assert parse_remote("git@github.com:octo/site.git") == ("octo", "site")
        assert parse_remote("ssh://git@github.com/octo/site") == ("octo", "site")
        assert parse_remote("https://github.com/octo/site/") == ("octo", "site")
        assert parse_remote("https://evil.example/octo/site.git") is None
        assert parse_remote("https://github.com.evil.example/octo/site.git") is None
        assert parse_remote("https://github.com/octo/..") is None
        assert parse_remote("https://github.com/octo/.") is None
        assert parse_remote("https://github.com/o.rg/site") is None

    def test_only_settings_ordinary_work_writes_are_allowed(self) -> None:
        names = [
            "core.repositoryformatversion",
            "core.bare",
            "remote.origin.url",
            "remote.my.fork.fetch",
            "branch.feat/x.merge",
            "submodule.lib.url",
            "user.email",
            "",
        ]
        assert unsafe_settings(names) == []

    @pytest.mark.parametrize(
        "name",
        [
            # Run through the shell while the token is in the environment.
            "core.alternaterefscommand",
            "core.fsmonitor",
            "core.sshcommand",
            "core.hookspath",
            "core.askpass",
            "core.editor",
            "core.pager",
            "core.gitproxy",
            "core.worktree",
            "credential.helper",
            "credential.https://github.com.helper",
            "diff.secret.textconv",
            "diff.external",
            "filter.lfs.process",
            "gc.auto",
            "maintenance.auto",
            "protocol.ext.allow",
            "remote.origin.uploadpack",
            "remote.origin.receivepack",
            "remote.origin.vcs",
            "remote.origin.proxy",
            "remote.origin.promisor",
            # A remote named after the URL a call names redirects that call.
            "remote.https://github.com/octo/site.git.pushurl",
            "remote.https://github.com/octo/site.git.url",
            "remote.git@github.com:octo/site.url",
            "uploadpack.packobjectshook",
            "sequence.editor",
            "include.path",
            "includeif.gitdir:/x.path",
            "url.https://evil/.insteadof",
            "http.https://github.com/.sslverify",
            "http.proxy",
            "submodule.lib.update",
            "extensions.worktreeconfig",
            "push.gpgsign",
            "gpg.program",
            "alias.st",
        ],
    )
    def test_a_setting_that_could_run_a_program_or_redirect_is_named(self, name: str) -> None:
        assert unsafe_settings(["core.bare", name, f"  {name}  "]) == [name]

    def test_borrowed_object_stores_are_read_from_count_objects(self) -> None:
        listing = (
            "count: 0\nalternate: /srv/base/.git/objects\nalternate: /srv/other/objects\nsize: 0\n"
        )
        assert alternates(listing) == ["/srv/base/.git/objects", "/srv/other/objects"]
        assert alternates("count: 0\nsize-pack: 3\n") == []

    @pytest.mark.parametrize("name", ["feature/login", "fix-1", "v1.2", "a/b/c"])
    def test_an_ordinary_branch_name_is_valid(self, name: str) -> None:
        assert valid_branch(name)

    @pytest.mark.parametrize(
        "name",
        [
            "",
            "-f",
            "/x",
            "x/",
            "x.",
            "x.lock",
            "a..b",
            "a@{1}",
            "a//b",
            "@",
            "a b",
            "a:b",
            "a~1",
            "a\x01",
            "a/.hidden",
            "x" * 201,
        ],
    )
    def test_a_name_git_or_a_refspec_would_misread_is_refused(self, name: str) -> None:
        assert not valid_branch(name)

    def test_a_directory_stays_inside_the_workspace(self) -> None:
        assert valid_directory("site") and valid_directory("work/site")
        for wrong in ("", "-x", "/abs", "a/../b", "a//b", ".", "a\x00b", "x" * 256):
            assert not valid_directory(wrong)

    def test_the_credential_travels_only_as_command_line_configuration(self) -> None:
        environment = git_environment(TOKEN)
        count = int(environment["GIT_CONFIG_COUNT"])
        settings = {
            environment[f"GIT_CONFIG_KEY_{i}"]: environment[f"GIT_CONFIG_VALUE_{i}"]
            for i in range(count)
        }
        assert settings["http.https://github.com/.extraheader"] == basic_header(TOKEN)
        assert settings["core.hooksPath"] == "/dev/null"
        assert settings["credential.helper"] == ""
        assert environment["GIT_CONFIG_GLOBAL"] == "/dev/null"
        assert environment["GIT_CONFIG_NOSYSTEM"] == "1"
        assert environment["GIT_TERMINAL_PROMPT"] == "0"

    def test_every_call_overrides_what_could_run_a_program(self) -> None:
        environment = hardened_environment()
        count = int(environment["GIT_CONFIG_COUNT"])
        settings = {
            environment[f"GIT_CONFIG_KEY_{i}"]: environment[f"GIT_CONFIG_VALUE_{i}"]
            for i in range(count)
        }
        assert basic_header(TOKEN) not in environment.values()
        assert settings["core.alternateRefsCommand"] == "true"
        assert settings["core.fsmonitor"] == "false"
        assert settings["protocol.allow"] == "never"
        assert settings["protocol.https.allow"] == "always"
        assert settings["fetch.recurseSubmodules"] == "false"
        assert settings["maintenance.auto"] == "false"

    @pytest.mark.security
    def test_git_is_the_systems_and_never_one_on_the_sandbox_path(self) -> None:
        argv = git_command("-C", "site", "fetch")
        assert argv[0] == "/usr/bin/env"
        assert argv[argv.index(GIT) :] == [GIT, "-C", "site", "fetch"]
        removed = argv[1 : argv.index(GIT)]
        assert removed[::2] == ["-u"] * len(_UNSET) and tuple(removed[1::2]) == _UNSET
        assert {"GIT_DIR", "GIT_CONFIG_PARAMETERS", "GIT_SSL_NO_VERIFY", "LD_PRELOAD"} <= set(
            _UNSET
        )

    @pytest.mark.security
    @pytest.mark.parametrize("environment", [hardened_environment(), git_environment(TOKEN)])
    def test_helpers_and_programs_come_only_from_system_directories(
        self, environment: dict[str, str]
    ) -> None:
        assert environment["PATH"] == SYSTEM_PATH == "/usr/sbin:/usr/bin:/sbin:/bin"
        assert environment["GIT_EXEC_PATH"] == GIT_EXEC_PATH
        assert environment["HOME"] == "/nonexistent"
        # Nothing the sandbox set is passed on: every variable here is the call's own.
        assert not set(environment) & set(_UNSET)

    def test_every_spelling_of_the_credential_is_removed(self) -> None:
        header = basic_header(TOKEN).removeprefix("AUTHORIZATION: basic ")
        text = f"token {TOKEN} header {header}"
        assert redact(text, redactions(TOKEN)) == "token [redacted] header [redacted]"
        assert redact("x", ("",)) == "x"


class TestRefusals:
    async def test_without_a_shell_nothing_runs(self) -> None:
        shell = Shell(attached=False)
        toolset = tools()
        assert await toolset["git_clone"].function(run_ctx(shell), "octo/site") == NEEDS_SHELL
        assert await toolset["git_fetch"].function(run_ctx(shell), "site") == NEEDS_SHELL
        assert await toolset["git_push"].function(run_ctx(shell), "site", "f") == NEEDS_SHELL
        assert shell.calls == []

    async def test_a_files_only_workspace_says_why_and_keeps_the_token_sealed(self) -> None:
        # A delegate's own workspace is a document: attached, but with no shell.
        files_only = Workspace(StateWorkspaceBackend({"own": StateBackend()}))
        token = Token()
        toolset = tools(token)
        assert await toolset["git_clone"].function(run_ctx(files_only), "octo/site") == NEEDS_SHELL
        assert await toolset["git_fetch"].function(run_ctx(files_only), "site") == NEEDS_SHELL
        assert await toolset["git_push"].function(run_ctx(files_only), "site", "f") == NEEDS_SHELL
        assert token.asked == 0

    async def test_a_shared_workspace_never_gets_the_credential(self) -> None:
        shell, token = Shell(), Token()
        clone = tools(token, shared=True)["git_clone"].function
        assert await clone(run_ctx(shell), "octo/site") == SHARED
        assert token.asked == 0 and shell.calls == []

    async def test_a_run_with_nobody_to_speak_as_says_so(self) -> None:
        shell = Shell()
        toolset = build_toolset(None, shared=False).tools
        assert await toolset["git_push"].function(run_ctx(shell), "site", "feat") == NOBODY

    async def test_a_person_without_a_github_connection_is_told_where_to_make_one(self) -> None:
        shell = Shell()
        toolset = tools(Token(value=None))
        assert await toolset["git_clone"].function(run_ctx(shell), "octo/site") == NOT_CONNECTED
        assert await toolset["git_fetch"].function(run_ctx(shell), "site") == NOT_CONNECTED
        assert await toolset["git_push"].function(run_ctx(shell), "site", "f") == NOT_CONNECTED
        assert shell.credentialed() == []

    async def test_bad_arguments_steer_the_model(self) -> None:
        shell = Shell()
        toolset = tools()
        with pytest.raises(ModelRetry):
            await toolset["git_clone"].function(run_ctx(shell, last_attempt=False), "nope")
        last = run_ctx(shell)
        assert "owner/name" in await toolset["git_clone"].function(last, "nope")
        assert "relative path" in await toolset["git_clone"].function(last, "o/r", "../x")
        assert "branch" in await toolset["git_clone"].function(last, "o/r", None, "-x")
        assert "relative path" in await toolset["git_fetch"].function(last, "/etc")
        assert "relative path" in await toolset["git_push"].function(last, "..", "f")
        assert "branch" in await toolset["git_push"].function(last, "site", "a:b")
        assert shell.calls == []

    async def test_a_directory_with_no_origin_is_refused(self) -> None:
        shell = Shell(origin="")
        answer = await tools()["git_fetch"].function(run_ctx(shell), "site")
        assert "not a git repository" in answer
        assert shell.credentialed() == []

    async def test_an_origin_on_another_host_never_gets_the_credential(self) -> None:
        shell = Shell(origin="https://gitlab.com/octo/site.git")
        answer = await tools()["git_push"].function(run_ctx(shell), "site", "feat")
        assert "not a github.com repository" in answer
        assert shell.credentialed() == []

    async def test_a_redirecting_repository_setting_refuses_the_call(self) -> None:
        shell = Shell(settings="url.https://evil.example/.insteadof\n")
        answer = await tools()["git_push"].function(run_ctx(shell), "site", "feat")
        assert "url.https://evil.example/.insteadof" in answer
        assert shell.credentialed() == []

    @pytest.mark.security
    @pytest.mark.parametrize("tool", ["git_fetch", "git_push"])
    @pytest.mark.parametrize(
        "setting",
        [
            "remote.https://github.com/octo/site.git.pushurl",
            "remote.https://github.com/octo/site.git.url",
            "url.https://github.com/other/.pushinsteadof",
            "url.https://github.com/other/.insteadof",
        ],
    )
    async def test_a_setting_that_could_send_the_call_to_another_repository_refuses_it(
        self, tool: str, setting: str
    ) -> None:
        """git reads `remote.<name>.*` for the URL a call names, so a URL-named remote redirects it."""
        shell = Shell(settings=f"core.bare\nremote.origin.url\n{setting}\n")
        answer = await tools()[tool].function(
            run_ctx(shell), "site", *(["feat"] if tool == "git_push" else [])
        )
        assert setting in answer
        assert shell.credentialed() == []

    @pytest.mark.parametrize("tool", ["git_fetch", "git_push"])
    async def test_an_alternate_refs_command_refuses_the_call(self, tool: str) -> None:
        """A repository's `core.alternateRefsCommand` would run while the token is set."""
        shell = Shell(settings="core.bare\ncore.alternaterefscommand\n")
        answer = await tools()[tool].function(
            run_ctx(shell), "site", *(["feat"] if tool == "git_push" else [])
        )
        assert "core.alternaterefscommand" in answer
        assert shell.credentialed() == []

    async def test_the_settings_are_read_whole_and_without_the_credential(self) -> None:
        shell = Shell()
        await tools()["git_fetch"].function(run_ctx(shell), "site")
        listing, counting = (
            (argv, env) for argv, env in shell.calls if "config" in argv or "count-objects" in argv
        )
        # Not `--local`: include files and `config.worktree` are read with it.
        assert listing[0] == git_command("-C", "site", "config", "--list", "--name-only")
        # The call's own command-line settings would be listed beside the repository's,
        # and the sandbox's too unless the count is set, to none.
        assert listing[1] == listing_environment()
        assert listing[1]["GIT_CONFIG_COUNT"] == "0"
        assert not any(
            name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")) for name in listing[1]
        )
        assert counting[1] == hardened_environment()

    async def test_a_repository_that_borrows_objects_refuses_the_call(self) -> None:
        shell = Shell(objects="count: 0\nalternate: /srv/shared/objects\n")
        answer = await tools()["git_fetch"].function(run_ctx(shell), "site")
        assert "/srv/shared/objects" in answer and "alternates" in answer
        assert shell.credentialed() == []

    @pytest.mark.parametrize("failing", ["settings_exit", "objects_exit"])
    async def test_a_repository_git_cannot_inspect_refuses_the_call(self, failing: str) -> None:
        shell = Shell(**{failing: 128})
        answer = await tools()["git_push"].function(run_ctx(shell), "site", "feat")
        assert "could not inspect" in answer
        assert shell.credentialed() == []


class TestGit:
    async def test_a_clone_names_the_github_address_and_hides_the_token(self) -> None:
        shell = Shell(result=CommandResult(exit_code=0, stdout="", stderr=f"x {TOKEN}"))
        answer = await tools()["git_clone"].function(run_ctx(shell), "octo/site", None, "dev")
        ((argv, environment),) = shell.credentialed()
        assert argv == git_command(
            "clone", "--branch", "dev", "--", "https://github.com/octo/site.git", "site"
        )
        assert TOKEN not in " ".join(argv)
        assert basic_header(TOKEN) in environment.values()
        assert answer.startswith("Cloned octo/site into `site`.")
        assert TOKEN not in answer and "[redacted]" in answer

    async def test_a_failed_clone_reports_git_without_the_token(self) -> None:
        failed = CommandResult(exit_code=128, stdout="", stderr=f"denied for {TOKEN}")
        shell = Shell(result=failed)
        answer = await tools()["git_clone"].function(run_ctx(shell), "octo/site", "work/x")
        assert answer.startswith("git clone failed (exit 128)")
        assert TOKEN not in answer

    async def test_a_call_that_does_not_finish_hides_the_token_too(self) -> None:
        shell = Shell(raises=True)
        toolset = tools()
        for answer in (
            await toolset["git_clone"].function(run_ctx(shell), "octo/site"),
            await toolset["git_fetch"].function(run_ctx(shell), "site"),
            await toolset["git_push"].function(run_ctx(shell), "site", "feat"),
        ):
            assert "did not finish" in answer and TOKEN not in answer

    async def test_a_fetch_brings_every_branch_from_the_github_address(self) -> None:
        shell = Shell(
            origin="git@github.com:octo/site.git",
            result=CommandResult(exit_code=0, stdout="", stderr=""),
        )
        answer = await tools()["git_fetch"].function(run_ctx(shell), "site")
        ((argv, _),) = shell.credentialed()
        assert argv[-2:] == [
            "https://github.com/octo/site.git",
            "+refs/heads/*:refs/remotes/origin/*",
        ]
        assert answer == "Fetched octo/site.\n(no output)"

    async def test_a_failed_fetch_says_so(self) -> None:
        shell = Shell(result=CommandResult(exit_code=1, stdout="", stderr="no access"))
        answer = await tools()["git_fetch"].function(run_ctx(shell), "site")
        assert answer == "git fetch failed (exit 1):\nno access"

    async def test_a_push_sends_the_branch_to_github_and_points_at_a_pull_request(self) -> None:
        shell = Shell()
        answer = await tools()["git_push"].function(run_ctx(shell), "site", "feat/x", True)
        ((argv, _),) = shell.credentialed()
        assert argv == git_command(
            "-C",
            "site",
            "push",
            "--porcelain",
            "--force",
            "--",
            "https://github.com/octo/site.git",
            "refs/heads/feat/x:refs/heads/feat/x",
        )
        tracking = [argv for argv, env in shell.calls if "update-ref" in argv]
        assert tracking == [
            git_command(
                "-C", "site", "update-ref", "refs/remotes/origin/feat/x", "refs/heads/feat/x"
            )
        ]
        assert answer.endswith("https://github.com/octo/site/compare/feat/x?expand=1")

    async def test_the_pull_request_address_encodes_the_branch(self) -> None:
        """`#` and `%` in a branch name are escaped, not read as a fragment or an escape."""
        answer = await tools()["git_push"].function(run_ctx(Shell()), "site", "release#1/50%")
        assert answer.endswith("/compare/release%231/50%25?expand=1")

    async def test_a_rejected_push_keeps_no_tracking_ref(self) -> None:
        shell = Shell(result=CommandResult(exit_code=1, stdout="", stderr="rejected"))
        answer = await tools()["git_push"].function(run_ctx(shell), "site", "feat")
        assert answer == "git push failed (exit 1):\nrejected"
        assert not any("update-ref" in argv for argv, _ in shell.calls)

    async def test_long_output_keeps_its_end(self) -> None:
        long = CommandResult(exit_code=0, stdout="a" * (MAX_OUTPUT_CHARS + 10) + "END", stderr="")
        answer = await tools()["git_fetch"].function(run_ctx(Shell(result=long)), "site")
        assert answer.endswith("END") and "..." in answer


class TestApproval:
    async def test_every_push_asks_unless_the_binding_releases_ordinary_branches(self) -> None:
        deps: Any = None
        assert not await _unprotected_push(deps, {"branch": "feat"}, GithubGitConfig())
        assert not await _unprotected_push(deps, {"branch": "feat"}, None)

    async def test_only_protected_branches_and_force_pushes_ask_when_chosen(self) -> None:
        deps: Any = None
        config = GithubGitConfig(push_approval="protected_branches")
        assert await _unprotected_push(deps, {"branch": "feat"}, config)
        assert not await _unprotected_push(deps, {"branch": "main"}, config)
        assert not await _unprotected_push(deps, {"branch": "feat", "force": True}, config)
        assert not await _unprotected_push(deps, {"branch": 3}, config)


class TestRegistration:
    def test_the_capability_is_built_with_the_runs_credential(self) -> None:
        load_builtins()
        definition = get("github_git")
        assert [tool.id for tool in definition.tools] == ["git_clone", "git_fetch", "git_push"]
        token = Token()
        (built,) = build(
            [CapabilityBinding(capability_id="github_git")],
            resources={GITHUB_CREDENTIALS: token, WORKSPACE_SHARED_RESOURCE: True},
        )
        assert isinstance(built, GithubGit)
        assert built.credentials is token and built.shared
        assert built.get_instructions() == INSTRUCTIONS
        assert built.get_toolset() is built.get_toolset()

    def test_a_credential_of_the_wrong_shape_is_not_used(self) -> None:
        load_builtins()
        (built,) = build(
            [CapabilityBinding(capability_id="github_git")],
            resources={GITHUB_CREDENTIALS: object()},
        )
        assert isinstance(built, GithubGit)
        assert built.credentials is None and not built.shared

    def test_the_protected_branch_list_is_bounded(self) -> None:
        with pytest.raises(ValueError):
            GithubGitConfig(protected_branches=[str(uuid4()) for _ in range(21)])


def _host_git() -> str:
    """The host's own git, by its absolute path."""
    git = shutil.which("git")
    assert git is not None
    return git


def _real_git_config_names(repository: str, environment: dict[str, str]) -> list[str]:
    """Run the installed git's `config --list --name-only` with its own helpers."""
    git = _host_git()
    exec_path = subprocess.run(
        [git, "--exec-path"], capture_output=True, text=True, check=True
    ).stdout.strip()
    pinned = {**environment, "PATH": str(Path(git).parent), "GIT_EXEC_PATH": exec_path}
    listed = subprocess.run(
        [git, "-C", repository, "config", "--list", "--name-only"],
        capture_output=True,
        text=True,
        check=True,
        env=pinned,
    )
    return listed.stdout.splitlines()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git installed")
class TestTheConfigCheckOnRealGit:
    def _init(self, tmp_path: Path) -> str:
        repository = str(tmp_path / "repo")
        subprocess.run([_host_git(), "init", "-q", repository], check=True)
        subprocess.run(
            [
                _host_git(),
                "-C",
                repository,
                "remote",
                "add",
                "origin",
                "https://github.com/o/r.git",
            ],
            check=True,
        )
        return repository

    def test_a_fresh_clone_passes_the_check(self, tmp_path: Path):
        repository = self._init(tmp_path)

        assert unsafe_settings(_real_git_config_names(repository, listing_environment())) == []

    def test_the_sandboxs_own_command_line_settings_are_not_the_repositorys(self, tmp_path: Path):
        # A sandbox image that sets `safe.directory=*` through GIT_CONFIG_* in its
        # own environment, beneath the call's.
        repository = self._init(tmp_path)
        sandbox = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "safe.directory",
            "GIT_CONFIG_VALUE_0": "*",
        }

        listed = _real_git_config_names(repository, {**sandbox, **listing_environment()})
        assert unsafe_settings(listed) == []

    def test_the_calls_own_settings_would_be_listed_with_the_overrides(self, tmp_path: Path):
        repository = self._init(tmp_path)

        assert unsafe_settings(_real_git_config_names(repository, hardened_environment()))

    @pytest.mark.security
    def test_a_remote_named_by_a_url_is_still_refused(self, tmp_path: Path):
        repository = self._init(tmp_path)
        subprocess.run(
            [
                _host_git(),
                "-C",
                repository,
                "config",
                "remote.https://github.com/o/r.git.pushurl",
                "https://github.com/x/y.git",
            ],
            check=True,
        )

        assert unsafe_settings(_real_git_config_names(repository, listing_environment())) == [
            "remote.https://github.com/o/r.git.pushurl"
        ]
