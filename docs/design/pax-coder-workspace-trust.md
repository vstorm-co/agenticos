# Pax and Coder workspace trust compared with AgenticOS

This page compares how Pax and `Coder` decide what a workspace's files may say and
when an agent's edits count as checked, with the controls AgenticOS already has.
It is research for issue #3586. It changes no behaviour.

## Scope and versions

Upstream is read at the version the backend installs: `pydantic-ai-slim` 2.81.0 and
`pydantic-ai-harness` 0.81.0 (`backend/uv.lock`). The issue cites v2.77.0, and both
pages changed between the two tags, so every upstream link below pins `v2.81.0`.
AgenticOS is read on `main` at release 1.127.0.

Upstream sources:

- [Pax](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/pax.md)
- [Pax reference](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md)
- [Coder](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/coder.md)

## Who the instructions speak for today

AgenticOS sends each source of a run's instructions at a fixed level, through
Pydantic AI's `with_authority`. The published spec and the platform's own text are
the operator. The levels below operator are set in two places:
`_LEVELS` in `backend/app/agents/instruction_authority.py:60-67`, for text the runner
attaches, and each capability's `lowered()`, for text a capability contributes.

| Source | Level | Where |
|---|---|---|
| Project instructions, the person's briefing | `user` | `backend/app/agents/instruction_authority.py:61-62` |
| Local context from the person's computer (`local_instructions`) | `user` | `backend/app/agents/instruction_authority.py:63`, attached at `backend/app/services/agent_runner.py:6566-6568` |
| Dynamic specialist instructions | `user` | `backend/app/agents/instruction_authority.py:66` |
| AgenticOS skills and the skill catalog | `user` | `backend/app/agents/capabilities/skills/_capability.py:232`, `backend/app/agents/capabilities/skills/_loader.py:137` |
| Context files | `user` | `backend/app/agents/capabilities/context/_capability.py:120` |
| Channel details and members, account labels | `none` | `backend/app/agents/instruction_authority.py:64-65` |
| An MCP server's instructions | `none` | `backend/app/agents/mcp.py:1298` |
| Delegates other publishers described | `none` | `backend/app/agents/capabilities/subagents/_capability.py:674` |
| Integration account names | `none` | `backend/app/agents/capabilities/_integration.py:47` |

The `local_instructions` row is one block built by `_briefing` in
`backend/app/services/device_hub/local_context.py:199-233`. It holds three things,
all at `user`:

- the names and descriptions of the person's own skills in `~/.agents/skills`,
  `~/.claude/skills` and `~/.codex/skills`, when the chat enabled them;
- the newest enabled global `AGENTS.md` or `CLAUDE.md` from the person's home folder;
- the approved folder's own `AGENTS.md` and `CLAUDE.md`, from the folder's top level
  only. The desktop reader starts at the granted root and reads no subfolder for the
  briefing (`desktop/src-tauri/src/local_skills.rs:329-367`, `:369-395`).

Everything else from the computer reaches the model as tool output, not as
instructions. `load_local_skill` returns one skill's text, and
`load_local_instructions` returns the `AGENTS.md` and `CLAUDE.md` files from the
root down to a subfolder the model names
(`backend/app/services/device_hub/local_context.py:122-171`). The reader refuses
paths that leave the approved folder and does not follow symbolic links. It does not
skip `node_modules`, `vendor` or submodule paths: if the model asks for one, the files
there come back, as tool output.

The platform reads no skill folder inside the approved folder, such as a
repository's `.claude/skills`, and no instruction file from a cloud sandbox
workspace. Coding harnesses started by `run_coding_agent` discover instruction files
on their own, outside these levels.

## Comparison

| Upstream behaviour | AgenticOS counterpart | Where | Difference |
|---|---|---|---|
| [Folder trust](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md#L316-L400): the first start in a folder asks whether its files are yours. The default, **No**, gives the folder's files `authority='none'`. **Yes** makes them the operator's | No per-folder trust. The approved folder's top-level `AGENTS.md` and `CLAUDE.md` reach the model at `user` in every folder | `backend/app/services/device_hub/local_context.py:228-233`, `backend/app/agents/instruction_authority.py:63` | Pax's untrusted default is lower than ours. Its trusted level is higher than ours: we never send a folder's files as the operator |
| [Code in a trusted folder that is not yours](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md#L402-L421): `node_modules`, `vendor`, `third_party`, virtual environments and submodule paths stay at `none`, plus `workspace.untrusted_paths` | No equivalent. Those paths are never in the briefing, and `load_local_instructions` reads them as tool output when asked | `desktop/src-tauri/src/local_skills.rs:329-367` | Ours is limited by what is read, not by path. Nothing reaches `user` from them today |
| The decision is kept in Pax's settings, never in the repository, so a repository cannot trust itself | Folder grants and modes are kept in the desktop app's settings, and the app checks every operation against them | [`docs/desktop.md`](../desktop.md#work-on-this-computer), lines 410-416 | Same principle: the computer decides, not the folder or the server |
| [`/permissions`](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md#L2862-L2900) `auto` (default), `read-only`, `full`. `auto` holds deleting, pushing, network and install commands by pattern: "The command patterns are a convenience, not a sandbox." | Folder modes Read only, Write in the folder and Full access. Write in the folder runs commands under Seatbelt or bubblewrap, writable only in the folder. Full access shows every command in a native dialog | [`docs/desktop.md`](../desktop.md#work-on-this-computer), lines 393-397 | Our middle mode is enforced by the operating system, Pax's by command patterns. Our widest mode still asks per command, while Pax's `full` asks nothing |
| [Per-call approval](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md#L2873-L2879): Approve, Approve for this session, Deny | Tool approvals from the agent's spec. A coding harness gets one approval per task, and its own prompts are answered from the binding's `access` | `backend/app/agents/capabilities/coding_agent/README.md:45-57`, `:197-201` | Deliberate: nobody sits at a harness's terminal here, and a parked run cannot keep an ACP session open |
| [`/workspace`](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/pax.md#L395-L413): a micro-VM or a hosted sandbox. Its files take the launch folder's trust, and trust never rises after the first turn | The organization sandbox, and a private personal container for personal cloud coding, which refuses source workspaces collaborators control before loading the person's credentials | `backend/app/agents/capabilities/coding_agent/README.md:215-219` | We refuse shared executable source outright instead of carrying a trust level into the copy |
| [Where the token sits](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/pax.md#L421-L425): some providers add the `gh` token through a proxy outside the sandbox, others save it inside | A vault credential reaches the harness command through its environment for one task, never on its command line. A Codex sign-in is written outside the workspace and read back afterwards | `backend/app/agents/capabilities/coding_agent/README.md:72-88` | Ours is per task and sealed in the vault between tasks. No variant keeps a proxy-held stand-in |
| [Coder file tools](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/coder.md#L18) stay in the workspace root, while `shell` runs unrestricted on the host | Local file operations stay relative to an open handle on the approved folder. Commands are confined by the folder mode | [`docs/desktop.md`](../desktop.md#work-on-this-computer), lines 369 and 393-397 | Our shell is confined in the middle mode, where Coder's never is |
| [`ReadOnlyWorkspace`](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/coder.md#L151) for a reviewer | `read_only` access on a coding binding, and the Read only folder mode | `backend/app/agents/capabilities/coding_agent/README.md:9-12` | Equivalent intent. Ours is a binding or folder setting, not a workspace wrapper |
| [Verifying edits](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_pax/docs/reference.md#L243-L268): `require_verification` adds harness `RequireVerification`, at most two reminders a turn | The `require_verification` capability around the same harness capability, with tool kinds and an exit-code trailer for the sandbox's tools. A run that ends unchecked is recorded as partial (`unverified`) | `backend/app/agents/capabilities/require_verification/_capability.py:1-19`, [`docs/reference/capabilities.md`](../reference/capabilities.md#require-verification) | Same mechanism, adopted in #3579. Neither side sees edits a coding harness makes inside its own task |

## What is portable, and where we differ

Pax trusts one person on one machine. Its folder trust is a single question to that
person, and its permission mode a single setting they change. AgenticOS splits the
same decisions three ways:

- **The organization** publishes the agent: its instructions, its tool approvals and
  its coding binding's `access`.
- **The person** grants a folder and its mode, gives native consent for a coding
  agent per agent, folder, adapter version and connection, and chooses which of
  their own skills and instructions a chat may use.
- **The computer** enforces the grant. The server cannot widen it.

Deployment differs too: a run may work in a cloud sandbox nobody's computer holds, in
a personal cloud container, or on the person's computer. Pax's folder trust only
applies to the last.

Portable without change:

- Keeping the trust decision outside the repository. We already do, for grants.
- Verifying edits before a run ends. Adopted in #3579.
- Treating dependency folders as somebody else's text. This applies only if we ever
  put a folder's files above tool output, which today only the top-level instruction
  files reach.

Not portable, or deliberately different:

- Per-call approval of a harness's edits. One approval per task is the design.
- Pax's `full` mode running commands with no prompt. Our widest folder mode still asks
  per command.
- Carrying trust into a sandbox copy. Personal cloud coding refuses shared source
  instead.

## Gap and bounded experiment

The one clear gap is the top-level instruction files of an approved folder. They reach
the model at `user`, the person's own level, whoever wrote the repository. Pax would
send them at `none` until the person says the folder is theirs. Our briefing already
tells the model the files belong to the folder and cannot widen what the run may do
(`backend/app/services/device_hub/local_context.py:9-12`), but the level is unchanged.

The experiment is tracked in
[#4242](https://github.com/vstorm-co/agenticos/issues/4242):

- **What:** a per-folder "these files are mine" decision kept in the desktop app,
  defaulting to not mine. In an untrusted folder, the folder's files go in the briefing
  at `none`. Dependency folders stay below `user` either way.
- **How to measure:** an evaluation on recorded fixtures, with no live provider calls,
  where repository instruction text conflicts with the person's request. Compare how
  often the run follows the repository over the person at each level, and how often
  it ignores legitimate repository conventions.
- **Success:** fewer runs follow conflicting repository text, with no measurable rise
  in ignored conventions.

Nothing else in the comparison is a gap that needs an experiment.
