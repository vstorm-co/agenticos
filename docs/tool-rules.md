---
title: "Tool rules"
description: "Make a person approve single tools in every agent and workflow of your organization, or refuse them, whatever an agent's own settings say."
---

# Tool rules

An agent's author decides which of its tools [wait for a person](governance.md#approvals).
A tool rule decides it for the whole organization: "sending mail outside our
company always needs a person", or "nobody's agent deletes a repository". It
holds every agent and workflow, whoever built it, and no setting of theirs lifts it.

A rule can only make things stricter. It says one of two things about a tool:

- **`ask`** - a person approves each call.
- **`deny`** - the call is refused. Nobody can approve it, and nothing is sent.

When several rules cover one call, `deny` wins.

## Writing a rule

Rules are managed over the API at `/api/v1/tool-rules`, by a member who holds
`tool_rules:manage`. Owners and Admins have it, and a custom role can. No API key
preset includes it, not even **Full access**: choose it under **Custom**. No platform
tool writes rules, so an agent cannot loosen its own limits.

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "when": [
    {"arguments": ["to", "cc", "bcc"], "test": "emails_outside", "values": ["acme.com"]}
  ]
}
```

This rule asks about `send_email` when an address in `to`, `cc` or `bcc` is
outside `acme.com`. A message to a colleague is sent as before.

`tool` names what the rule is about:

| `source` | What it names |
|---|---|
| `capability` | A tool AgenticOS ships with, by `capability_id` and the tool's id. An agent that renames the tool is still covered |
| `mcp` | A tool of an MCP server, by the organization's `connection_id` or by a service's `catalog_key` |
| `platform` | A tool of the [AgenticOS MCP server](mcp.md) |

Leave `tool` out inside it to cover every tool of that capability, server or
platform. Such a rule takes no conditions. An organization can have 200 rules.

`GET /api/v1/tool-rules/tools` lists what a rule can name: the capabilities, the shared
connections you may use, the catalog services and the platform. Each tool comes with the
arguments that a condition can compare. No server is asked for its tools, so a connection
nobody has tested shows none. Members' own connections are not listed.

With `arguments_incomplete`, a tool may take arguments that are not in the list: nothing
describes them, or the tool's schema is too long to list whole or contains itself. A
condition can name those too.

### Conditions

Every entry of `when` has to hold for the rule to apply. Within one entry, one
matching argument is enough. A dot reaches into an object, and lists are walked:
`message.recipients.address` reads the address of every recipient.

| `test` | Holds when |
|---|---|
| `emails_outside` | An address is in none of the listed domains. `*.example.com` is every subdomain. An address in quotes beside a sender's name counts too |
| `matches` | A value fits one of the patterns, ignoring case |
| `not_matches` | A value fits none of the patterns, compared exactly |

In a pattern only `*` is special, and stands for any text.

When AgenticOS cannot tell whether a condition holds, the rule applies. That includes a
message with no recipient under `emails_outside`: a reply may take its recipients from
the thread. It also includes a call with too much to compare, such as a very long text or
list.

!!! warning "To limit addresses, say which ones are allowed"

    `matches` on a URL is a list of what is forbidden, and one address can be
    written in many ways. Use `not_matches` with the addresses you allow, start each
    with `https://` and end the host with a slash: `https://acme.com/*`. Without that
    slash, `https://acme.com*` also allows `acme.com.other.com`.

- In the host of a `not_matches` pattern, `*` is only a part of the host, so
  `https://*.acme.com/*` does not allow `https://other.com/a.acme.com/`.
- A pattern without `https://` is compared with a URL from its host on.
  A pattern with `https://` does not cover `http://`.
- If a tool takes addresses without `https://`, they look like ordinary text, and a
  pattern compares them as text.

### Which server a rule reaches

A rule about an MCP server follows the server, not the name of the connection. It
also covers other connections to that server, members' own accounts included.

- **One tool** is covered in every connection to the same host and port.
- **A whole server** covers every tool at the same address. The endings `/mcp` and
  `/sse` are one address. At another path of the host it covers the tools the server
  had when the rule was written or has now, because a company gateway may serve
  different systems under different paths. It covers all of them when that list is
  not known, or when the host belongs to a service of the built-in catalog.
- **A catalog service** (`catalog_key`) covers every account on the service, and a
  server added by hand at the service's host.

A rule remembers where its server was. After somebody points the connection
elsewhere, both addresses are covered. The rule keeps the last 50 of them, and the
first one always: the address it was written for, or, for a service without an address
in the catalog, the first that a shared connection left. If an address was a mistake,
delete the rule and write it again.

Some services have no fixed address, such as GitLab or Snowflake. There the rule
takes the addresses of the organization's shared connections to the service. With no
shared connection and no published server of your own, a server somebody adds by hand
is **not** covered.

A server of your own that you published as a service does not count as a catalog host
for a rule about one connection, since it may be behind a gateway. A rule by its
`catalog_key` covers the whole host.

!!! note "Two things a rule cannot see"

    The same server under another domain is another server to a rule. And when a
    server renames its tool, the rule no longer finds it: the list then marks the rule
    `tool_unknown`.

### Warnings in the list

A rule is saved even when something about it could not be checked, and the list says what:

| Warning | Meaning |
|---|---|
| `server_removed` | The connection was deleted. The rule still covers other connections to that server |
| `tool_unknown` | The server did not list this tool. The rule is kept, because another account on the same server may have it |
| `tool_unchecked` | The server's tools are not known. Test the connection to check the name. A rule about a whole server written before the first test covers the whole host, also later |
| `argument_unknown` | The tool no longer has an argument the rule names, so that condition does not narrow the rule |
| `arguments_unchecked` | The tool does not describe its arguments, or its schema is too long to read, so their names were not checked. A condition on a schema that is too long does not narrow the rule |
| `runs_locally` | The model provider can run this tool itself. The rule makes AgenticOS run it, see [below](#what-the-model-provider-runs) |

### See what a rule stops before you save it { #before-you-save }

A routine or a workflow that used a tool with nobody asked stops at the rule from the
moment you save it. See which ones first:

- `POST /api/v1/tool-rules/preview` for a new rule,
- `POST /api/v1/tool-rules/{id}/preview` for a change to a rule.

Send what you would save. Nothing is written. The answer lists in `items` every active
routine and every published workflow that uses the tool with nobody asked today. Work
that already asks is left out, because the rule changes nothing there. The conditions
are not compared with any call, so the list also has work whose calls may never meet them.

To let some of it go on, name those items in `keep` when you save:

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "keep": [
    {"kind": "routine", "id": "0b2d6f5e-8a0c-4c52-9a43-1f7a8e6d2c90", "review_token": "..."}
  ]
}
```

Each one becomes a [consent](#standing-consent) of yours, for which you need what any
consent needs. `can_consent` says whether you have it. If an item is not as you saw it,
the save is refused with 409, nothing is written, and the answer names the item.

| In the answer | Meaning |
|---|---|
| `suggested` | `false` when a consent would let more run than today, because some calls ask or are refused now |
| `follows_published_agent` | The agent's published version is used, so a consent also holds for instructions written later |
| `not_listed` | How many more there are. One preview lists 500, and the rule applies to the rest |
| `hidden` | How many more there are that you may not open. The rule applies to them |
| `unlisted_accounts` | How many accounts on the server have no known tools. Test their connections and look again, because work that uses them is not in the list |

A change to a rule ends every consent to it. The preview of a change therefore also lists
work that runs on such a consent, and `keep` gives it a new one.

**Who is told.** The creator of each routine and the publisher of each workflow that the
rule stops get one notification, with up to five names. When the publisher has left the
organization, the workflow's owner gets it. It does not show the rule's conditions.

Only routines and workflows are listed and told about. The rule also holds chats,
channels, watches and evals.

## What a rule holds { #what-a-rule-holds }

- **Every agent**, wherever it runs: chat, channels, voice, the API, embeds, routines,
  watches, evals and [code mode](governance.md#code-mode). Its delegates too.
- **Workflow steps that call a tool**: [**Call an MCP tool**](reference/workflow-nodes.md#mcp-call),
  also with approval set to **Never**, and the steps of
  [connected products](integrations.md) such as Gmail, Outlook, Slack, Teams or Google
  Drive. A tool called from a [Python step](reference/workflow-nodes.md#python) is held
  the same way, and so is the agent of an agent step.
- **[Pages of MCP Apps](mcp.md#pages-a-tool-comes-with)** in a conversation, when they
  call their server's tools. The page itself still opens.

A new or changed rule reaches a run that is already going within about 10 seconds.
A workflow step reads the rules before each attempt.

### What a rule does not hold { #what-a-rule-does-not-hold }

Some workflow steps act without calling a tool, so no rule can name them:

- **Mail, chat and notifications** - `email.send`, `flow.await_reply`, `notification.send`,
  `outlook.message.mark`, and the steps that send through a
  [channel bot](reference/workflow-nodes.md#channels) in Slack, Teams, Telegram,
  Mattermost or WhatsApp, or read its channels and members (`slack.message.send`,
  `teams.message.update` and the others).
- **The web** - `http.request`, `http.download`, `http.upload` and `webhook.respond`.
- **Tables, knowledge and memory** - every `table.*` step, `knowledge.add`,
  `knowledge.search` and `memory.observe`.
- **Files and code** - the `file.*`, `convert.*`, `text.*` and `image.*` steps, the
  code steps themselves, and what a script in a sandbox does.
- **Models** - the `ai.*` and `decide.*` steps.

`workflow.run` is not held either, but the workflow it starts is, by the same rules.
To control the steps above, put an
[**Ask for approval**](reference/workflow-nodes.md#human-approval) step before them, or
limit who may [edit workflows](permissions.md).

### What the model provider runs

Some models search the web or read a page on the provider's side, where nobody could
be asked. A rule about such a tool makes AgenticOS run it instead. You do not have to
set anything up.

A rule added while an answer is being written does not stop a search the provider is
running for that answer. It works from the next one. Stop the run if you cannot wait.

## Who approves { #who-approves }

Only a member who holds `approvals:decide` **at the moment they decide**. In a
workflow, the request goes to the approvers the step names, or to everybody with that
permission when it names nobody. A named approver who has lost the permission can no
longer decide it.

When a rule is written while a step already waits for an answer, the answer counts for
the rule only if whoever gives it has the permission. Otherwise the step asks once more:
the approvers it names who have the permission, or everybody who has it when none of
them does.

The request says that the organization requires it. Its answer counts once:

- It cannot be remembered for the chat, and a chat that approves everything still
  stops here.
- An [approval reviewer](governance.md#approval-reviewer) or another agent cannot
  answer it.
- In a voice call, the caller decides by voice when they are signed in and hold the
  permission. Otherwise the agent says it cannot be done there.
- Where nobody can be asked, such as a delegate working in the background, the call is
  refused.

A request in a workflow shows the first 4,000 characters of the arguments and says so
when there are more. A `deny` written after somebody approved still stops the call.

A refused call does not break a run: the agent is told, and answers without it. A
workflow step fails with `TOOL_DENIED_BY_ORGANIZATION`, which an
[error branch](reference/workflow-nodes.md#error-handling) can handle.

## Letting a routine or a workflow run without asking { #standing-consent }

A routine at 6 in the morning has nobody to ask. Somebody who may approve can
therefore consent **once**, to one tool, in one routine or in one published version of
a workflow. Chats always ask.

| | Routine | Workflow |
|---|---|---|
| Consent is for | The routine as it is now | One published version |
| It ends when | What the routine does changes | A new version is published, which needs its own |
| Who sees the list | Its creator, and a member who may see its agent and holds `approvals:decide` or `tool_rules:manage` | A member who may edit the workflow, or may see it and holds one of the two |
| API | `/agents/{id}/triggers/{id}/rule-consents` | `/workflows/{id}/versions/{id}/rule-consents` |

To give one, a person needs `approvals:decide`, a signed-in console session and the
organization's setting that [lets approvals be given in
advance](governance.md#how-much-one-conversation-wants-to-be-asked). An API key or an agent
cannot give one. Anyone who can see the list can take a consent back. A one-time
reminder is its creator's alone.

A consent answers the rule and nothing else. If the agent's author, the connection or
the workflow step asks as well, the call still waits, and the list says which steps do.

### In a workflow { #consent-in-a-workflow }

`GET /workflows/{id}/rule-consents` lists the draft's tools that a rule covers. Send the
ones you agree to as `rule_consents` when you publish, or consent on the version later.
The publish is all or nothing: if one consent cannot be given, no version is created
and the answer names the field. A test run of a draft always asks.

- An agent in a step runs with its own tools and its delegates'. If the step follows
  the published version of its agent, the consent also holds for instructions
  written later. Pin the version to keep the two together. The same is true of a routine.
- A Python step can choose an MCP tool or an agent only when it runs. The list
  names such steps under `open_steps`, because a consent holds for them too.
- A workflow started by another one uses the consents of its own version.

!!! warning "A public workflow sends what strangers write"

    A workflow behind a public link, a form or a webhook runs with its consents too. It
    then sends, without asking, whatever a stranger typed in. For tools that matter,
    set `every_time` on the rule.

`"every_time": true` makes the rule ask about every call in routines and workflows as
well. No consent works against it, those given earlier included.

### Asking for a consent { #asking-for-a-consent }

A routine's creator or a workflow's editor often may not consent. They can ask those who
may: `POST` to the address of the list with `/request` at the end, from a signed-in
console session. Everybody who holds `approvals:decide` and can open the agent or the
workflow gets a notification that names who asks, the tools and the routine or workflow.
It does not show the rule's conditions. A member who loses either right no longer sees it.

The same list is asked about once a day, and one member can ask 10 times an hour. When
there is nothing to consent to, or nobody to ask, the request is refused and `reason`
says why.

### What ends a consent

- **The rule changes** in any way, or is deleted.
- **The connection leads to another server.** If it returns to the first one, the
  consent counts again, unless somebody gave a new one or took it back. A new token, or
  another account on the same server, does **not** end a consent. The
  [audit trail](governance.md#audit) records such a change as `mcp_connection.updated`.
- **The organization switches off** approvals given in advance. Switched on again,
  the consents count again.

It does not end when the person who gave it leaves. In an
[environment](environments.md) with a test connection, a consent is for that connection.

The list shows the host of the server even for a creator's personal account, so that the
person deciding knows where the data goes. It does not show the account's name.

The routine's [access review](governance.md#routine-access) says which of the creator's
personal accounts, and which tools of them, the routine may use. The others are not in the
list or in a preview, because a run never calls them.

## What is recorded

Each rule written, changed or deleted is in the [audit trail](governance.md#audit)
(`tool_rule.created`, `tool_rule.updated`, `tool_rule.deleted`), with the whole rule and,
for a change, how it was before. So is each consent given or taken back
(`tool_rule.consent_given`, `tool_rule.consent_revoked`), with the tool, the host of the
server and the routine or workflow version. A request for a consent is there too
(`tool_rule.consent_requested`), with the tools and how many people were asked.

A call that ran on a consent appears with the approvals, with its arguments and the person
who consented. An agent's call that a rule refused is there as well. So is a call that was
held back because the rules changed, or the consent was taken back, just before it ran.
Neither ran, and neither names a person. A refused workflow step shows its error in the
run. A refused call from a page of an MCP App is answered to the page and not recorded.
