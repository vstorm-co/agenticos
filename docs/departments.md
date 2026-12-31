# Departments and groups

Companies are organized in departments: sales, finance, HR, support. In
AgenticOS a department is a [group](directory.md#groups), and a group decides
who can use what. Finance can have its own agents, skills, context files,
knowledge bases and MCP servers that sales never sees, while the things everyone
needs stay open to the whole organization.

## Adding your departments

**Groups** in the main navigation lists the organization's groups. A member
with `members:manage` adds them one at a time with **New group**, or several at
once with **Add departments**, which offers Sales, Finance, HR, Support,
Engineering, Marketing, Legal and Operations, each with an icon and a short
description. Rename them, change their icons or delete them afterwards like any
other group.

Browse departments as cards with their icon, description and member count, or
search by name or description. In **New group**, choose the icon beside the name;
the optional monthly cap is under **Budget limit**.

People are added to a group from its page, by hand, or by a
[directory group mapping](directory.md#directory-group-mappings) when your
company already keeps its teams in a directory.

### A group's lead

An administrator can make a member the group's **lead** - the crown beside them
in the members list. A lead adds people to their group and takes them out
without administering the organization, so a department head can bring in a new
hire without asking IT. Only someone with `members:manage` names or removes a
lead, since a lead hands out access to everything shared with the group.

## Who can use a new thing

Creating an agent, a skill, a knowledge base, a context file or a shared MCP
server asks one question: **who can use it**.

| Choice | Who reaches it | Stored as |
|---|---|---|
| **Everyone** - the default | Every member of the organization | Visibility `org` |
| **Only me** | You, and whoever you share it with later | Visibility `private` (a knowledge base becomes a personal one) |
| **Some people** | The members of the groups you pick, and the people you name | Visibility `private`, shared with each at `use` |

Groups are offered as soon as you choose the third option; people are found by
typing a name or an email address. Each one picked stays as a chip until you
remove it.

A group's members find what was shared with it, use it and attach it to their
own agents. People outside the group do not see it in lists, in search, in the
Builder's pickers, through the API or through the Architect, which acts with
the permissions of whoever asks. Members whose role reaches every resource -
an owner, an admin, a builder by default - still see everything; see
[Permissions](permissions.md).

Apps are published by agents and start private to the person the run was for;
share one with a group from its **Share** panel. Every resource's **Sharing**
panel also adds or removes groups after creation.

## A department's MCP servers

An organization's MCP server - one shared account, connected once - can be
narrowed the same way, so Finance's ledger server is Finance's. Members who
manage MCP servers see the organization's servers, the ones they connected, and
those shared with their groups or with them; owners and admins see all of them.
A builder outside Finance does not find its server in the list, cannot open it
by its id, and cannot publish an agent bound to it. See
[MCP](mcp.md#personal-or-organization-wide).

An agent already bound to one keeps working for everyone who may run the agent.
The choice decides who may pick the server, not who is answered through it - see
[where an agent's knowledge comes from](#where-an-agents-knowledge-comes-from).

## A group's page

Opening a group shows its agents as cards, and a published one you may run starts
a chat from its card. Everything else shared with the group is listed by kind -
knowledge bases, skills, context, apps and MCP servers - with the level each was
shared at. The members button in the header names its people.

Shared resources appear before usage and answer-quality panels. **Edit group** is
under the header's **More actions**. While a membership or sharing change
saves, its controls and dismissal are locked; a refusal keeps your selections
so you can retry.

**Add to this group** shares several things at once: it lists everything the
reader may edit that the group does not have yet, with a search, a tick each and
the level to share at. Each is the same grant the Share panel writes, so it
needs the same right to edit.

Members are told when something is shared with their group - in the inbox and,
if they want it, by email; *Shared with you or your group* in notification settings
turns it off. Cards across the console say who each thing is for: *Everyone*,
its departments by name, both when it is for everyone and belongs to a
department, or *Private*. A reader sees only the items they could open anyway, so a
member of Sales reading Finance's page does not learn what Finance keeps.

## Grouping a list by department

The Apps, Skills, Context and Knowledge bases pages each have a **group**
filter. Choosing Finance narrows the list to what is shared with Finance, and the
choice stays in the address, so the view is a link somebody can send. A group is
the only grouping there is - there are no folders - because a group already
decides who a resource reaches, and a second hierarchy would be a second answer
to the same question. The Skills page can also be
[arranged by agent, origin or category](skills.md#finding-a-skill); that orders
what a reader already sees and grants nothing.

The filter never widens a list: what the reader cannot
open is not shown. The Builder's pickers name each resource's departments beside
it, and the four list endpoints take `group_id` for the same narrowing over the
API.

Datasets are not grouped by department. The Datasets list has no group filter
and no department badges, and a dataset has no Add to an agent action or
`used_by` list: an agent's test set is reached from the agent - its Evals tab
and Improve - or from the dataset's Settings. A dataset is still shared like any other
resource, so a department reaches it through a grant on the dataset itself; see
[Datasets](datasets.md#access).

Department grouping is not used to select a dataset's judge. Configure grading
in the dataset's **Settings**. A dataset-specific judge is an agent of kind
`judge`; otherwise the platform's default eval judge applies. Creating a
dataset-specific judge also requires `agents:edit`. See [The judge](datasets.md#judge).

## A department's budget

An administrator can give a department a **monthly budget** when creating or
editing it. It meters what the department's members run - every agent, this
calendar month - and stops a member's run once the department has reached it,
with a refusal that names the department. A person in two departments is under
both caps. See [the budget levels](governance.md#budgets).

When a department passes 80% of its month, its lead and the administrators are
told once - in the inbox, and by email unless they turn *Department budget at
80%* off. When the cap stops a run, the same people hear.

The group's page shows the month against the cap and exports it as CSV, a row
per member and agent. The dashboard's **Spend by department** card lists every
department's month. Both need `runs:view`; a department's lead can also download
its CSV from `GET /orgs/{org_id}/groups/{group_id}/spend.csv`.

The number of runs, on the page and in the file, leaves out [platform
work](governance.md#what-the-dashboards-aggregates-show). The amount holds the cost of
proposing follow-up questions, because the budget counts it. The rest of platform work,
routines and watches are in neither, because the budget does not limit them. A link under
the month opens the group's dashboard, which counts all of it.

To see what its people spent in another period, by agent, provider, key, person or day,
choose the department in the group filter of [**Activity →
Spend**](console.md#activity). The same filter on **Runs** lists what they ran. That
total covers everything that ran in their names, including routines, watches, all
platform work and visitors of their widgets, so for the same month it can be higher than
the month here.

## How well its people are answered

Beside the budget, the group's page shows how the department's people rated
answers over the last 30 days: the helpful share, the agents they used most and
the latest answers they rated not helpful, each with its comment and a link to
its run. A rating counts for the department of whoever gave it, and for every
department that person is in. The dashboard's **Answer quality by department**
card ranks the departments, least helpful first, over the dashboard's period.

The list of agents counts only runs people
[started themselves](governance.md#what-the-dashboards-aggregates-show). The budget
also holds work done in their name, such as filling a table column.

The page's card is for anyone with `runs:view` and for the department's lead;
an ordinary member, or a member of another department, sees none of it. The
dashboard card needs `runs:view`. API: `GET /orgs/{org_id}/groups/quality` and
`GET /orgs/{org_id}/groups/{group_id}/quality`, both taking `from` and `to`.

## Where an agent's knowledge comes from

An agent can be bound to a knowledge base, skill, context file or MCP server that
is shared more narrowly than the agent itself, and nothing refuses it. Everyone the agent
reaches is then answered from that source, including people who could not open
it themselves.

`GET /agents/{agent_id}/knowledge-reach` answers where the agent's knowledge
comes from: who the agent reaches, and for each source, whether it is the whole
organization's or which groups it belongs to, with the sources shared more
narrowly than the agent flagged. Narrow the agent to the same groups, or widen
the source, if that is not what you meant.

## The person's groups in instructions

Instructions can name the groups of the person the agent is talking to with
`{{groups}}` - for example, *"You are helping someone from {{groups}}."* It
becomes their group names, separated by commas, or nothing for a visitor. See
[Variables](reference/spec.md#variables).

## What is not covered yet

A run nobody in the organization started - a schedule, a visitor in a channel -
counts towards no department's budget, since a department's month is what its
members ran.
