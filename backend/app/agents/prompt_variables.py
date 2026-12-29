"""Variables in an agent's instructions, filled in when each run starts (#2065).

An author writes `Today is {{current_date}}. You are helping {{user_name}}.` and
the run reads the date and the person it is talking to. Two kinds:

- **System variables**, which only the platform knows - the clock, who is
  signed in, the organization, where the conversation happens. Listed in
  :data:`SYSTEM_VARIABLES`, which is also what the Builder offers after `{{`.
- **State variables**, four system variables that read the platform rather than
  the request: the agent's automations, what waits for the person, their
  connections and their role. Each costs queries, so a run reads only the ones
  its own agent's instructions name (:func:`state_names`), and only in a
  conversation the person alone reads (`app.services.run_state`).
- **Custom variables**, defined on the agent itself (`AgentSpec.variables`): a
  name and the text it stands for, so a value used in several places is written
  once and changed once.

Double braces, unlike a channel binding's `{channel_name}`, so JSON, code and set
literals in a prompt are never mistaken for one. A name the agent does not define
is refused at publish (:func:`unknown_variables`), never left for a run to find.

The person's own values are other people's writing - anybody chooses their own
display name - so they are flattened before they reach the instructions: no
braces to open another variable, no line breaks to start a section of their own.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from app.agents.spec import AgentSpec
from app.core.config import PRODUCT_NAME, settings

VARIABLE = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
"""A variable as written in instructions. Lower case, digits and underscores."""

SYSTEM_TIME_ZONE = "system"
PERSON_TIME_ZONE = "user"

LANGUAGE_NAMES = {
    "en": "English",
    "pl": "Polish",
    "de": "German",
    "tr": "Turkish",
    "fr": "French",
    "nl": "Dutch",
    "pt": "Brazilian Portuguese",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh-hans": "Simplified Chinese",
    "zh-hant": "Traditional Chinese",
    "bg": "Bulgarian",
    "it": "Italian",
    "ro": "Romanian",
}
"""The account's console locales, rendered as language names for instructions."""


def preferred_language(locale: str | None) -> str:
    """The account's language, or English when no supported preference is known."""
    return LANGUAGE_NAMES.get(locale or "", "English")


@dataclass(frozen=True)
class SystemVariable:
    name: str
    description: str
    """What it becomes, in the words the Builder shows beside it."""
    example: str
    yields: bool = False
    """Whether an agent's own variable of this name wins over it.

    For a name added after agents could define their own: a published spec that
    already defined one renders its own value as it did, and may be republished
    unchanged. A spec without one gets the system value.
    """


SYSTEM_VARIABLES: tuple[SystemVariable, ...] = (
    SystemVariable("current_date", "Today's date when the run starts", "2026-10-10"),
    SystemVariable(
        "current_time", "The time the run starts, with its time zone", "14:05 (Europe/Warsaw)"
    ),
    SystemVariable("weekday", "Today's day of the week", "Saturday"),
    SystemVariable("user_name", "The signed-in person's name, or 'a visitor'", "Ada Lovelace"),
    SystemVariable("user_email", "The signed-in person's email, or empty", "ada@example.com"),
    SystemVariable("language", "The person's account language, or English when unknown", "Polish"),
    SystemVariable("organization_name", "The organization the agent runs in", "Acme"),
    SystemVariable("platform_name", "The name this deployment goes by", PRODUCT_NAME, yields=True),
    SystemVariable(
        "groups", "The groups - departments - the signed-in person is in, or empty", "Finance"
    ),
    SystemVariable("agent_name", "This agent's name", "HR leave"),
    SystemVariable("channel", "Where the conversation happens", "Slack"),
    SystemVariable(
        "automations",
        "This agent's routines and watches the person set up: schedule, next run, state, last error",
        '- Routine "Morning report": cron 0 9 * * 1-5 (Europe/Warsaw), next run 2026-10-12 09:00, on',
        yields=True,
    ),
    SystemVariable(
        "waiting_for_user",
        "What waits for the person: approvals, unread Inbox cards, tasks due or overdue",
        'Approvals waiting: 1. Tasks due: - "Send the offer" overdue since 2026-10-09',
        yields=True,
    ),
    SystemVariable(
        "user_connections",
        "The person's own and the organization's connected accounts and servers, with their state",
        "- Gmail (ada@example.com), personal: connected",
        yields=True,
    ),
    SystemVariable(
        "user_role",
        "The person's role in the organization and the permissions it gives them",
        "Role: member. Permissions: agents:run (all), ...",
        yields=True,
    ),
)
"""Every system variable, in the order the Builder lists them."""

SYSTEM_NAMES = frozenset(variable.name for variable in SYSTEM_VARIABLES)

STATE_NAMES = frozenset(("automations", "waiting_for_user", "user_connections", "user_role"))
"""The system variables read from the platform's state, each only when named."""

RESERVED_NAMES = frozenset(variable.name for variable in SYSTEM_VARIABLES if not variable.yields)
"""The system variables an agent's own variable may not redefine."""

_CHANNELS = {
    "embed": "a chat widget on a website",
    "api": "the API",
    "slack": "Slack",
    "telegram": "Telegram",
    "mattermost": "Mattermost",
    "teams": "Microsoft Teams",
    "google_chat": "Google Chat",
    "feishu": "Feishu / Lark",
    "sms": "SMS",
    "email": "e-mail",
    "whatsapp": "WhatsApp",
    "zalo": "Zalo",
    "discord": "Discord",
    "matrix": "Matrix",
    "schedule": "a scheduled run",
}


def channel_name(surface: str, *, platform_name: str = PRODUCT_NAME) -> str:
    """What a run's surface is called to a person: "Slack", "WhatsApp", "the API".

    The web console carries the deployment's own name, `platform_name`, since an
    operator may have renamed it from the product's.
    """
    if surface == "web":
        return f"the {platform_name} console"
    return _CHANNELS.get(surface, surface)


@dataclass(frozen=True)
class RunFacts:
    """What a run knows that its instructions may name."""

    now: datetime
    user_name: str | None
    user_email: str | None
    organization_name: str | None
    surface: str
    groups: tuple[str, ...] = ()
    """The person's groups in the run's organization (#2072), so one agent can answer
    each department in its own terms."""
    user_locale: str | None = None
    """The actual run subject's saved account locale, never a publisher fallback's."""
    platform_name: str = PRODUCT_NAME
    """The deployment's own name, which an operator may have changed from the product's."""
    state: Mapping[str, str] = field(default_factory=dict)
    """The state variables this run read (:func:`state_names`), already written out.

    A state variable the run did not read renders empty: a delegate's instructions
    may name one its parent's do not.
    """


def referenced(text: str) -> list[str]:
    """The variable names `text` uses, each once, in order of first use."""
    return list(dict.fromkeys(match.group(1) for match in VARIABLE.finditer(text)))


def state_names(spec: AgentSpec) -> frozenset[str]:
    """The state variables `spec`'s instructions use and its own variables do not replace."""
    own = {variable.name for variable in spec.variables}
    return frozenset(
        name for name in referenced(spec.instructions) if name in STATE_NAMES and name not in own
    )


def unknown_variables(spec: AgentSpec) -> list[str]:
    """Names the instructions use that are neither a system nor a custom variable."""
    defined = SYSTEM_NAMES | {variable.name for variable in spec.variables}
    return [name for name in referenced(spec.instructions) if name not in defined]


def is_time_zone(name: str) -> bool:
    """Whether `name` is an IANA zone this deployment knows."""
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return False
    return True


def time_zone(setting: str, person_zone: str | None) -> ZoneInfo:
    """The zone `{{current_time}}` is told in.

    `user` is the person's own zone when the surface reported one, and the
    deployment's otherwise; `system` is the deployment's `TIMEZONE`; an unknown
    zone name falls back the same way rather than failing a run over a clock.
    """
    deployment = settings.TIMEZONE if is_time_zone(settings.TIMEZONE) else "UTC"
    name = person_zone if setting == PERSON_TIME_ZONE else setting
    if name is None or name == SYSTEM_TIME_ZONE or not is_time_zone(name):
        return ZoneInfo(deployment)
    return ZoneInfo(name)


@cache
def _zone_names() -> frozenset[str]:
    return frozenset(available_timezones())


def is_zone_name(name: str) -> bool:
    """Whether `name` is an IANA zone spelled exactly as the tz database spells it.

    Stricter than :func:`is_time_zone`: `ZoneInfo` finds `europe/warsaw` on a
    case-insensitive disk, but a container's zone files are case-sensitive, and a
    `TZ` they do not have reads as UTC without a word.
    """
    return name in _zone_names()


def run_time_zone(setting: str, person_zone: str | None) -> str:
    """The zone a run's sandboxes keep their clock in, and its browser reports.

    The agent's own when its `time_zone` names one; otherwise the person's - as
    their surface reported it, or as their account says - and the deployment's
    `TIMEZONE` when neither is known. `system`, the field's default, cannot tell
    "the deployment's, on purpose" from "nobody chose", so here it defers to the
    person: a command run for somebody in Hanoi should print Hanoi's time. A name
    that is not a zone is passed over rather than failing a run over a clock, and
    UTC is what is left, which is what a sandbox image keeps anyway.
    """
    named = None if setting in (SYSTEM_TIME_ZONE, PERSON_TIME_ZONE) else setting
    for candidate in (named, person_zone, settings.TIMEZONE):
        if candidate is not None and is_zone_name(candidate):
            return candidate
    return "UTC"


def flattened(value: str) -> str:
    """Somebody else's text, unable to open a variable or a section of its own."""
    return " ".join(value.replace("{", "(").replace("}", ")").split())


def _system_values(facts: RunFacts, zone: ZoneInfo, agent_name: str) -> dict[str, str]:
    local = facts.now.astimezone(zone)
    return {
        "current_date": local.date().isoformat(),
        "current_time": f"{local:%H:%M} ({zone.key})",
        "weekday": f"{local:%A}",
        "user_name": flattened(facts.user_name) if facts.user_name else "a visitor",
        "user_email": flattened(facts.user_email) if facts.user_email else "",
        "language": preferred_language(facts.user_locale),
        "organization_name": flattened(facts.organization_name or ""),
        "groups": ", ".join(flattened(name) for name in facts.groups),
        "agent_name": flattened(agent_name),
        "platform_name": flattened(facts.platform_name),
        "channel": channel_name(facts.surface, platform_name=flattened(facts.platform_name)),
        **{name: facts.state.get(name, "") for name in STATE_NAMES},
    }


def render(spec: AgentSpec, facts: RunFacts, *, person_zone: str | None = None) -> AgentSpec:
    """The spec with its instructions' variables filled in for this run.

    One pass: a value that itself contains `{{…}}` is not expanded again, so a
    custom variable cannot be made to recurse. A spec that names no variable is
    returned as it is - the common case costs one regex scan.
    """
    if not VARIABLE.search(spec.instructions):
        return spec
    values = {variable.name: variable.value for variable in spec.variables}
    system = _system_values(facts, time_zone(spec.time_zone, person_zone), spec.name)
    values.update(
        {
            name: value
            for name, value in system.items()
            if name in RESERVED_NAMES or name not in values
        }
    )

    def fill(match: re.Match[str]) -> str:
        return values.get(match.group(1), match.group(0))

    return spec.model_copy(update={"instructions": VARIABLE.sub(fill, spec.instructions)})
