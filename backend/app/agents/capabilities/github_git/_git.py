"""What a git call against GitHub may name, and how the credential reaches it.

Pure functions, so the rules that keep a person's token on its way to GitHub can
be read and tested without a sandbox.
"""

import base64
import re
from collections.abc import Iterable

GITHUB = "https://github.com/"

_OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
"""A GitHub account or organization: letters, digits and inner hyphens."""
_REPO = r"[A-Za-z0-9._][A-Za-z0-9._-]{0,99}"
"""A GitHub repository name, which may start with a dot, as `org/.github` does."""

REPOSITORY = re.compile(rf"^(?P<owner>{_OWNER})/(?P<repo>{_REPO})$")
"""`owner/repo`, as GitHub spells them: no slashes, no path, no scheme."""

_REMOTE = re.compile(
    rf"^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    rf"(?P<owner>{_OWNER})/(?P<repo>[A-Za-z0-9._][A-Za-z0-9._-]{{0,99}}?)(?:\.git)?/?$"
)

_SAFE_CONFIG = re.compile(
    r"^(?:"
    r"core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
    r"|precomposeunicode|symlinks|autocrlf|eol|safecrlf|quotepath|checkstat|trustctime"
    r"|sparsecheckout|sparsecheckoutcone|untrackedcache|abbrev)"
    r"|extensions\.objectformat"
    r"|remote\.[A-Za-z0-9._-]+\.(?:url|pushurl|fetch|tagopt|prune|prunetags|mirror)"
    r"|branch\.[^\s]+\.(?:remote|pushremote|merge|rebase|description)"
    r"|submodule\.[^\s]+\.(?:url|active|branch)"
    r"|user\.(?:name|email)"
    r"|init\.defaultbranch|pull\.(?:rebase|ff)|push\.(?:default|autosetupremote|followtags)"
    r"|fetch\.(?:prune|prunetags)|merge\.ff|rebase\.(?:autostash|autosquash)"
    r"|advice\.[a-z]+|color\.ui|index\.version"
    r")$",
    re.IGNORECASE,
)
"""The repository settings a git call that carries the credential may meet.

An allowlist of what `git clone`, `git init`, `git remote`, `git branch` and a
person's ordinary choices write, rather than a list of the dangerous ones,
because git keeps adding settings that run a program: `core.alternateRefsCommand`,
`core.fsmonitor`, `core.sshCommand`, `diff.*.textconv`, `filter.*`, `gc.*`,
`maintenance.*`, `remote.*.uploadpack`, `remote.*.vcs`, `sequence.editor`. Others
send the credential elsewhere: `url.*.insteadOf`, `http.*` proxies and TLS,
`credential.*`, `include*`, a promisor remote. Anything else refuses the call
rather than being overridden, because an override has to win for every
URL-scoped variant of the key, and a refusal does not.

A remote's name is letters, digits, `.`, `_` and `-` only. git reads
`remote.<name>.*` for whatever string a push or a fetch names, so a remote named
`https://github.com/owner/name.git` would let its `url` or `pushurl` send the
call, and the credential, to another repository.
"""


GIT = "/usr/bin/git"
"""git as the shipped runtimes install it from Debian's package, never looked up on `PATH`."""

GIT_EXEC_PATH = "/usr/lib/git-core"
"""Where that package keeps the helpers git starts, `git-remote-https` among them."""

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
"""The only directories a git call looks in for a program: none the sandbox user owns."""

_UNSET = (
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG",
    "GIT_CONFIG_SYSTEM",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_TEMPLATE_DIR",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
    "GIT_PROXY_COMMAND",
    "GIT_ALLOW_PROTOCOL",
    "GIT_SSL_NO_VERIFY",
    "GIT_SSL_CAINFO",
    "GIT_SSL_CAPATH",
    "GIT_CURL_VERBOSE",
    "GIT_TRACE",
    "GIT_TRACE_CURL",
    "GIT_TRACE_PACKET",
    "GIT_TRACE_SETUP",
    "GIT_TRACE2",
    "GIT_TRACE2_EVENT",
    "GIT_TRACE2_PERF",
    "GIT_TRACE_REDACT",
    "CURL_CA_BUNDLE",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "LD_AUDIT",
    "BASH_ENV",
    "ENV",
)
"""Variables the sandbox's own environment may carry that git or the loader honour.

Each picks the repository, a program to run, where a trace of the traffic is
written, or which certificates are trusted. An empty value is not the same as
none for several of them (`GIT_DIR`, `GIT_SSL_NO_VERIFY`), so they are removed
by `env -u` rather than overridden.
"""


def git_command(*arguments: str) -> list[str]:
    """The argument list of one git call: the system's git, without what the sandbox set.

    Started through `/usr/bin/env`, which removes :data:`_UNSET` and then runs
    :data:`GIT` by its absolute path, so a `git` the agent wrote into a directory on
    its `PATH` is never the one that receives the credential.
    """
    removed = [part for name in _UNSET for part in ("-u", name)]
    return ["/usr/bin/env", *removed, GIT, *arguments]


def repository_url(owner: str, repo: str) -> str:
    """The HTTPS address the credential is scoped to."""
    return f"{GITHUB}{owner}/{repo}.git"


def parse_repository(value: str) -> tuple[str, str] | None:
    """`owner/repo`, or None when it is anything else."""
    match = REPOSITORY.fullmatch(value.strip())
    if match is None or match["repo"] in {"", ".", ".."}:
        return None
    return match["owner"], match["repo"]


def parse_remote(url: str) -> tuple[str, str] | None:
    """A GitHub remote's owner and repository, or None for any other host."""
    match = _REMOTE.fullmatch(url.strip())
    if match is None or match["repo"] in {"", ".", ".."}:
        return None
    return match["owner"], match["repo"]


def unsafe_settings(names: Iterable[str]) -> list[str]:
    """The settings, from `git config --list --name-only`, that refuse a credentialed call."""
    listed = {line.strip() for line in names}
    return sorted(name for name in listed if name and not _SAFE_CONFIG.match(name))


def alternates(count_objects: str) -> list[str]:
    """The object stores, from `git count-objects -v`, a repository borrows from.

    git runs in each of them while it negotiates a fetch or a push, reading
    configuration nobody checked, so a repository that has any is refused.
    """
    prefix = "alternate:"
    lines = count_objects.splitlines()
    return [line.removeprefix(prefix).strip() for line in lines if line.startswith(prefix)]


def valid_branch(name: str) -> bool:
    """A branch name git accepts and that cannot be read as an option or a refspec.

    The rules of `git check-ref-format --branch`, minus the ones a model could only
    meet by trying to: no leading dash, no `:` or whitespace, no `..`, `@{`, `\\`,
    or the characters git reserves for revision syntax.
    """
    if not name or len(name) > 200 or name.startswith(("-", "/")) or name.endswith((".", "/")):
        return False
    if name.endswith(".lock") or ".." in name or "@{" in name or "//" in name or name == "@":
        return False
    if any(char in name for char in " ~^:?*[\\\t\n\r") or any(ord(char) < 32 for char in name):
        return False
    return all(part and not part.startswith(".") for part in name.split("/"))


def valid_directory(path: str) -> bool:
    """A relative path inside the workspace that git cannot take for an option."""
    parts = path.split("/")
    return (
        bool(path)
        and len(path) <= 255
        and not path.startswith(("-", "/"))
        and "\x00" not in path
        and all(part not in {"", ".", ".."} for part in parts)
    )


def basic_header(token: str) -> str:
    """The header value GitHub takes for a token over HTTPS."""
    pair = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return f"AUTHORIZATION: basic {pair}"


_HARDENING = (
    ("credential.helper", ""),
    ("core.askPass", ""),
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    # Run in place of any alternate-refs command the repository gains after the
    # check: a shell no-op that lists no borrowed refs.
    ("core.alternateRefsCommand", "true"),
    ("protocol.allow", "never"),
    ("protocol.https.allow", "always"),
    ("fetch.recurseSubmodules", "false"),
    ("push.recurseSubmodules", "no"),
    ("submodule.recurse", "false"),
    ("push.gpgSign", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    ("http.sslVerify", "true"),
)
"""Command-line settings that win over the repository's on every git call.

They switch off what could run a program or ask a question while the credential
is in the environment: hooks, credential helpers, prompts, the filesystem
monitor, an alternate-refs command, submodule recursion (a submodule has a
configuration of its own that was never checked), signing, automatic
maintenance, and every transport but HTTPS - so neither an `ext::` remote nor a
`git-remote-*` helper on the `PATH` can be reached.
"""


def hardened_environment(settings: Iterable[tuple[str, str]] = ()) -> dict[str, str]:
    """The environment of a git call in the sandbox.

    The person's and the system's configuration are switched off, git's helpers
    come from :data:`GIT_EXEC_PATH` and any other program from :data:`SYSTEM_PATH`,
    and :data:`_HARDENING`, after `settings`, is given as command-line configuration.
    `HOME` points nowhere, so no file the agent left in its home is read.
    """
    entries = [*settings, *_HARDENING]
    environment = {
        "PATH": SYSTEM_PATH,
        "GIT_EXEC_PATH": GIT_EXEC_PATH,
        "HOME": "/nonexistent",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "GIT_CONFIG_COUNT": str(len(entries)),
    }
    for index, (key, value) in enumerate(entries):
        environment[f"GIT_CONFIG_KEY_{index}"] = key
        environment[f"GIT_CONFIG_VALUE_{index}"] = value
    return environment


def listing_environment() -> dict[str, str]:
    """The environment that lists the repository's own git configuration.

    It is :func:`hardened_environment` without the command-line settings, which
    `git config --list` would print beside the repository's and which no
    repository could have set. `GIT_CONFIG_COUNT` stays, at zero: the command
    runs with the sandbox's own environment beneath this one, and a sandbox image
    may set command-line configuration of its own (`safe.directory=*` is common),
    which a missing count would let git read and the check refuse.
    """
    environment = {
        name: value
        for name, value in hardened_environment().items()
        if not name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }
    environment["GIT_CONFIG_COUNT"] = "0"
    return environment


def git_environment(token: str) -> dict[str, str]:
    """The environment of one git call that carries the credential.

    The token travels as an extra header scoped to `https://github.com/`, set
    through `GIT_CONFIG_*` - command-line configuration, never written to a file,
    never on an argument list a recorder or `ps` would show. Git sends it to that
    address alone, so a clone of another host gets nothing.
    """
    return hardened_environment([(f"http.{GITHUB}.extraheader", basic_header(token))])


def redactions(token: str) -> tuple[str, ...]:
    """Every spelling of the credential that git could print back."""
    return (token, basic_header(token).removeprefix("AUTHORIZATION: basic "))


def redact(text: str, values: tuple[str, ...]) -> str:
    """`text` with every spelling of the credential replaced."""
    for value in values:
        if value:
            text = text.replace(value, "[redacted]")
    return text
