"""Northwind's conversations, as finished agent runs would have left them.

    cd backend && uv run python ../docs/assets/readme/seed/transcripts.py

Written straight to the database, because only an agent run writes a transcript:
the people, the chats, each answer with its tool calls and the run behind it,
priced as the model would have been. Run after `northwind.py`, which leaves the
organization's ids in `.northwind.json`. Running it again replaces what it wrote.
"""

import asyncio
import json
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, select

from app.db.models.agent_run import AgentRun, ToolApproval
from app.db.models.artifact import Artifact, ArtifactMediaType
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import OrganizationMember
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.rag_document import RAGDocument
from app.db.models.suggestion import Suggestion
from app.db.models.user import User
from app.db.session import get_db_context
from app.services.artifact import publish_with

STATE = json.loads(Path(__file__).with_name(".northwind.json").read_text())
ORG = uuid.UUID(STATE["org"])
AGENTS = {key: uuid.UUID(value) for key, value in STATE["agents"].items()}
PROJECT = uuid.UUID(STATE["project"])
NOW = datetime.now(UTC).replace(second=0, microsecond=0)
APPS_DIR = Path(__file__).with_name("apps")

# The apps agents built: (file name, title, the agent that published it)
APPS = [
    ("client-quote", "Client quote", "apps"),
    ("revenue-pulse", "Revenue pulse", "finance"),
    ("yard-operations", "Yard operations", "operations"),
]

# Who else works at Northwind: (key, name, email, role, colour slot)
PEOPLE = [
    ("anna", "Anna Reed", None, "owner", 4),
    ("jon", "Jon Lee", "jon.lee@northwind.example", "admin", 2),
    ("mia", "Mia Chen", "mia.chen@northwind.example", "member", 5),
    ("maya", "Maya Lewis", "maya.lewis@northwind.example", "member", 3),
    ("peter", "Peter Collins", "peter.collins@northwind.example", "admin", 7),
]

MODELS = {
    "sonnet": ("Claude Sonnet 5.5", "anthropic", Decimal("0.000003"), Decimal("0.000015")),
    "opus": ("Claude Opus 5.5", "anthropic", Decimal("0.000005"), Decimal("0.000025")),
    "gpt": ("GPT-6.3", "openai", Decimal("0.0000025"), Decimal("0.00001")),
    "kimi": ("Kimi K3", "openrouter", Decimal("0.0000006"), Decimal("0.0000025")),
}
AGENT_MODEL = {
    "legal": "sonnet",
    "staffing": "kimi",
    "production": "sonnet",
    "finance": "opus",
    "sales": "sonnet",
    "apps": "opus",
    "logistics": "kimi",
    "engineering": "gpt",
    "guests": "kimi",
    "operations": "sonnet",
    "construction": "sonnet",
    "chief": "opus",
}


@dataclass
class Tool:
    name: str
    args: dict
    result: str
    seconds: float = 1.2
    kind: str | None = None


@dataclass
class Turn:
    """One message: a person's (`who`) or an agent's (`agent`, with its tools)."""

    text: str
    who: str | None = None
    agent: str | None = None
    tools: list[Tool] = field(default_factory=list)
    tokens: tuple[int, int] = (2400, 380)
    reply_to: int | None = None
    """The index, in its chat, of the message this one answers."""


@dataclass
class Chat:
    title: str
    owner: str
    ago: timedelta
    turns: list[Turn]
    agents: list[str] = field(default_factory=list)
    surface: str = "web"
    in_project: bool = False
    """Whether it is a chat in the Aster renewal project."""


def coding_report(**fields: object) -> str:
    return json.dumps({"kind": "coding_agent", **fields})


VISUAL = (APPS_DIR / "tonnage-visual.html").read_text()

CHATS = [
    Chat(
        "Notice period in the Aster agreement",
        "anna",
        timedelta(hours=3),
        [
            Turn("What's the notice period in our service agreement with Aster?", who="anna"),
            Turn(
                "**Sixty days.** Either party must give at least 60 days' written notice to "
                "end the agreement (Service agreement, §8 *Term and termination*).\n\n"
                "Two things worth knowing before you act on it:\n\n"
                "- Notice has to go to Aster's legal contact in writing - email counts, "
                "per §14.\n- The current term renews on **March 1, 2027**, so notice for "
                "that date is due by **December 31, 2026**.",
                agent="legal",
                tools=[
                    Tool(
                        "search_knowledge",
                        {"query": "Aster service agreement notice period termination"},
                        "1. Aster - Service agreement (signed 2025-03-01), §8 Term and "
                        "termination: \"Either party must give at least sixty (60) days' "
                        "written notice...\"\n2. Aster - Service agreement, §14 Notices",
                        0.9,
                    )
                ],
            ),
        ],
    ),
    Chat(
        "Who's free Friday?",
        "anna",
        timedelta(hours=5),
        [
            Turn("Who's free for the Friday day shift?", who="anna"),
            Turn(
                "**Maya's free.** Maya Lewis has no shift on Friday and holds the ward "
                "certification the day shift needs.\n\nAlex Wright is free too, but isn't "
                "certified yet, so he can't cover it alone. Want me to offer the shift to "
                "Maya?",
                agent="staffing",
                tools=[
                    Tool(
                        "query_table_records",
                        {"table": "Staff roster", "filters": [{"column": "Friday", "op": "eq", "value": "Free"}]},
                        "2 records: Maya Lewis (Nurse, certified), Alex Wright (Technician, not certified)",
                        0.6,
                    )
                ],
            ),
        ],
    ),
    Chat(
        "Is drawing NW-4410 current?",
        "anna",
        timedelta(hours=7),
        [
            Turn("Is the NW-4410 bracket drawing on the floor current?", who="peter"),
            Turn(
                "The current one is **Revision C**, released November 18. Revision B "
                "(August 2) is superseded - if the floor copy says B, swap it before the "
                "next run.\n\nThe change in C moves the two mounting holes 4 mm inwards.",
                agent="production",
                tools=[
                    Tool(
                        "query_table_records",
                        {"table": "Drawing index", "filters": [{"column": "Drawing", "op": "eq", "value": "NW-4410"}]},
                        "2 records: NW-4410 rev C (Current, 2026-11-18), NW-4410 rev B (Superseded, 2026-08-02)",
                        0.5,
                    )
                ],
            ),
        ],
    ),
    Chat(
        "Aster invoice INV-0087",
        "anna",
        timedelta(hours=2),
        [
            Turn(
                "Aster sent INV-0087 for $7,600 - equipment rental against PO-2608. Ready to pay?",
                who="jon",
            ),
            Turn(
                "**Wait - you already paid it.** The same invoice is in last month's "
                "payments:\n\n| | April inbox | March payments |\n|---|---|---|\n"
                "| Supplier | Aster Rentals | Aster Rentals |\n| Invoice | INV-0087 | "
                "INV-0087 |\n| PO | PO-2608 | PO-2608 |\n| Amount | $7,600.00 | $7,600.00 |\n"
                "| Status | To review | **Paid Mar 17** |\n\nSupplier, invoice ID and total "
                "all match, so I've marked it *Possible duplicate* in Invoices and held it "
                "out of Friday's payment run. If Aster re-sent it by mistake, nothing else "
                "is needed; if it's a second rental, ask them for a new invoice number.",
                agent="finance",
                tools=[
                    Tool(
                        "read_skill",
                        {"id": "match-invoices"},
                        "Skill 'match-invoices' loaded: check the supplier, invoice ID and total.",
                        0.3,
                    ),
                    Tool(
                        "query_table_records",
                        {"table": "Invoices", "search": "INV-0087"},
                        "1 record: INV-0087, Aster Rentals, PO-2608, $7,600.00, To review",
                        0.5,
                    ),
                    Tool(
                        "ledger_find_payments",
                        {"supplier": "Aster Rentals", "invoice": "INV-0087", "since": "2026-03-01"},
                        "1 payment: 2026-03-17, Aster Rentals, INV-0087 / PO-2608, $7,600.00, cleared",
                        1.4,
                    ),
                    Tool(
                        "update_table_record",
                        {"table": "Invoices", "record": "INV-0087", "values": {"Status": "Possible duplicate"}},
                        "Updated INV-0087: Status -> Possible duplicate",
                        0.4,
                    ),
                ],
                tokens=(5200, 610),
            ),
        ],
    ),
    Chat(
        "Aster quote - 160 seats",
        "anna",
        timedelta(minutes=40),
        [
            Turn("Aster requested a quote for 160 seats. Could we do 10% off?", who="mia"),
            Turn(
                "160 seats at the list price of $45 is $7,200 per month. A 10% "
                "discount brings it to $6,480, which is over my 5% limit, so it needs "
                "Finance. I've asked Jon to approve it.",
                agent="sales",
                tools=[
                    Tool(
                        "query_table_records",
                        {"table": "Sales pipeline", "search": "Aster Retail"},
                        "1 record: Aster Retail, Negotiation, 160 seats",
                        0.5,
                    )
                ],
            ),
            Turn(
                "What's the monthly quote at 10% off, and what does it do to margin?",
                who="jon",
                reply_to=1,
            ),
            Turn(
                "160 seats at $45 is **$7,200 per month**; at 10% off it's **$6,480**.\n\n"
                "Margin goes from 71% to 68% - still above the 60% floor in the price book "
                "for an annual commitment. I'd approve it if Aster signs for 12 months.",
                agent="finance",
                tools=[
                    Tool(
                        "read_context",
                        {"name": "Price book"},
                        "Team plan: $45 per seat per month. Discounts over 5% need Finance. "
                        "Margin floor: 60% on annual commitments.",
                        0.3,
                    )
                ],
            ),
            Turn("Approved for a 12-month term. Build Mia a quote calculator.", who="jon"),
            Turn(
                "Here's **Client quote**: seats on a slider, the per-seat price and the "
                "monthly total, with a *Request 10% off* button that starts the Quote "
                "approval workflow. Shared with everyone at Northwind.",
                agent="apps",
                tools=[
                    Tool(
                        "publish_artifact",
                        {"name": "client-quote", "title": "Client quote"},
                        "@app:client-quote",
                        6.8,
                    )
                ],
                tokens=(9100, 2400),
            ),
        ],
        agents=["sales", "finance", "apps"],
        in_project=True,
    ),
    Chat(
        "Earlier pickup for order #4821",
        "anna",
        timedelta(hours=9),
        [
            Turn("Can we get an earlier pickup for order #4821? 16:30 is too late.", who="anna"),
            Turn(
                "Done - **12:30 today**, same carrier, no extra charge. The driver gets the "
                "dock number with the booking.",
                agent="logistics",
                tools=[
                    Tool(
                        "carrier_find_slots",
                        {"order": "4821", "before": "16:30"},
                        "Slots: 12:30 (available), 14:00 (available)",
                        1.1,
                    ),
                    Tool(
                        "carrier_book_slot",
                        {"order": "4821", "slot": "12:30"},
                        "Booked pickup #4821 at 12:30, dock 3",
                        0.9,
                    ),
                ],
            ),
        ],
    ),
    Chat(
        "Fix the CSV export",
        "anna",
        timedelta(hours=26),
        [
            Turn("The order portal's report export downloads report.txt instead of a CSV. Fix it?", who="peter"),
            Turn(
                "Codex fixed it. `exportReport()` wrote the file as `report.txt` with a text MIME "
                "type; it now writes `report.csv` as `text/csv`, so Excel opens it as a "
                "table.\n\n```diff\n- download(\"report.txt\", csv)\n+ download(\"report.csv\", csv, "
                "\"text/csv\")\n```\n\nThe export tests pass (14), and I added one that checks "
                "the file name and type. The change is on branch `fix/csv-export`, ready "
                "for review.",
                agent="engineering",
                tools=[
                    Tool(
                        "run_coding_agent",
                        {
                            "harness": "codex",
                            "task": "The order portal's report export downloads report.txt. "
                            "Make it download report.csv as text/csv, and add a test.",
                        },
                        coding_report(
                            harness="codex",
                            access="edit",
                            outcome="completed",
                            answer="`exportReport()` now downloads **report.csv** as "
                            "`text/csv`. Added `export.test.ts › names the file report.csv`; "
                            "the export suite passes (14 tests).",
                            session_name="csv-export",
                            steps=[
                                {"kind": "search", "title": "Searched src/ for report.txt"},
                                {"kind": "read", "title": "Read src/export.ts"},
                                {"kind": "edit", "title": "Edited src/export.ts"},
                                {"kind": "edit", "title": "Edited src/export.test.ts"},
                                {"kind": "command", "title": "npm test -- export"},
                            ],
                            files_changed=["src/export.ts", "src/export.test.ts"],
                            account_label="Peter's ChatGPT",
                        ),
                        84.0,
                    ),
                ],
                tokens=(14200, 900),
            ),
        ],
    ),
    Chat(
        "Monday brief: Aster renewal",
        "anna",
        timedelta(minutes=25),
        [
            Turn("Prepare Monday's brief on the Aster renewal. Ask whoever you need.", who="anna"),
            Turn(
                "## Aster renewal - Monday brief\n\n**Where it stands.** Aster wants 160 "
                "seats at 10% off. Jon approved **$6,480/month** on a 12-month term; the "
                "quote went out this morning.\n\n**Money.** Margin moves from 71% to 68%, "
                "above the 60% floor. Their April invoice INV-0087 was a duplicate of one "
                "paid on March 17 and is held, so don't let it come up as an open debt.\n\n"
                "**Delivery.** Their next pickup is moved to 12:30 today; all December "
                "shipments are on time.\n\n**For the meeting**\n- Ask for the signed term "
                "by Dec 31 - that's also the notice date in §8.\n- Offer onboarding for the "
                "80 new seats in January.\n- Mention the duplicate invoice only if they do.",
                agent="chief",
                tools=[
                    Tool(
                        "task",
                        {"subagent_type": "sales-desk", "description": "Where is the Aster deal, and what did we quote?"},
                        "Aster Retail is in Negotiation for 160 seats. Quote sent: $6,480/month "
                        "after 10% off, approved by Jon Lee for a 12-month term.",
                        9.4,
                    ),
                    Tool(
                        "task",
                        {"subagent_type": "finance-analyst", "description": "Margin on the Aster quote, and anything open on their account?"},
                        "Margin 68% (floor 60%). Nothing owed: INV-0087 duplicates the March 17 "
                        "payment and is held out of Friday's run.",
                        11.2,
                    ),
                    Tool(
                        "task",
                        {"subagent_type": "logistics", "description": "Any delivery issues with Aster this month?"},
                        "None. 6 of 6 December pickups on time; today's moved to 12:30 at their request.",
                        6.1,
                    ),
                ],
                tokens=(11800, 1150),
            ),
        ],
        agents=["chief"],
        in_project=True,
    ),
    Chat(
        "Where did this week's tonnage go?",
        "anna",
        timedelta(hours=4),
        [
            Turn("Show me where this week's tonnage went, by yard and customer.", who="anna"),
            Turn(
                "**840 tonnes** left the three yards this week. North yard carried half of "
                "it, mostly to Kestrel Foods; Riverside was the slowest after its crane was "
                "down for two hours on Wednesday. Hover a lane to pick it out.",
                agent="operations",
                tools=[
                    Tool(
                        "query_table_records",
                        {"table": "Shipments", "filters": [{"column": "Week", "op": "eq", "value": "2026-W50"}]},
                        "61 records, 840 t: North yard 412 t, Harbor yard 286 t, Riverside 142 t",
                        0.7,
                    ),
                    Tool(
                        "draw",
                        {"kind": "html", "title": "Where this week's 840 tonnes went", "height": 520, "content": VISUAL},
                        "Drew 'Where this week's 840 tonnes went' as a visual. It rendered without errors.",
                        4.2,
                    ),
                ],
                tokens=(6400, 2900),
            ),
        ],
    ),
    Chat(
        "Revenue for the board pack",
        "anna",
        timedelta(days=1, hours=2),
        [
            Turn("Build me a revenue page I can open every morning.", who="anna"),
            Turn(
                "Here's **Revenue pulse**: recurring revenue for 12 months, the pipeline by "
                "stage and the four deals to watch, refreshed from Sales pipeline at 07:00.",
                agent="finance",
                tools=[
                    Tool("query_table_records", {"table": "Sales pipeline"}, "12 records", 0.6),
                    Tool("publish_artifact", {"name": "revenue-pulse", "title": "Revenue pulse"}, "@app:revenue-pulse", 7.4),
                ],
                tokens=(8200, 3100),
            ),
        ],
    ),
    Chat(
        "Morning yard report",
        "anna",
        timedelta(days=1, hours=5),
        [
            Turn("Turn the morning yard report into a page the crew leads can open.", who="anna"),
            Turn(
                "Done - **Yard operations** shows the week's tonnage, overdue jobs, each "
                "yard's state and today's pickups. It updates when the 06:59 report runs.",
                agent="operations",
                tools=[
                    Tool("publish_artifact", {"name": "yard-operations", "title": "Yard operations"}, "@app:yard-operations", 6.9),
                ],
                tokens=(7600, 2800),
            ),
        ],
    ),
    Chat(
        "When is breakfast?",
        "anna",
        timedelta(hours=1, minutes=10),
        [
            Turn("When is breakfast?", who="anna"),
            Turn(
                "Breakfast is served **from 7 to 10 every morning** in the garden room on "
                "the ground floor. On Sundays it runs until 11.",
                agent="guests",
                tools=[Tool("search_knowledge", {"query": "breakfast hours"}, "Guest guide, p. 2: Breakfast 7:00-10:00, Sundays until 11:00", 0.5)],
            ),
        ],
        surface="embed",
    ),
    Chat(
        "Site survey on Harbor St. is late",
        "anna",
        timedelta(days=2, hours=1),
        [
            Turn("Which jobs are overdue, and who owns them?", who="peter"),
            Turn(
                "Two jobs are late:\n\n| Job | Due | Owner | Late by |\n|---|---|---|---|\n| Site survey, "
                "Harbor St. | Dec 10 | Dan Ortiz | 3 days |\n| Roof inspection, Unit 7 | Dec 12 "
                "| Lena Park | 1 day |\n\nI've asked both for a new date by 10:00.",
                agent="construction",
                tools=[Tool("query_table_records", {"table": "Site jobs", "filters": [{"column": "Status", "op": "eq", "value": "Overdue"}]}, "2 records", 0.5)],
            ),
        ],
    ),
    Chat(
        "Draft the Q1 hiring post",
        "anna",
        timedelta(days=3),
        [
            Turn("Draft a short post for the two warehouse lead roles.", who="maya"),
            Turn(
                "Here's a draft for both roles - same pay band, North yard and Harbor yard, "
                "starting in February. I kept it under 120 words for the job boards.",
                agent="staffing",
            ),
        ],
    ),
    Chat(
        "Haulage rates around Riverside",
        "anna",
        timedelta(hours=2),
        [
            Turn(
                "Riverside's crane is down again. What would it cost to send bulk loads "
                "with someone else this week? Take your time, I'm in meetings until four.",
                who="anna",
            ),
            Turn(
                "Four firms take bulk loads from Riverside this week. Ridgeway is the cheapest "
                "that can start tomorrow; Harbor Line is cheaper per tonne but only from Monday.\n\n"
                "| Firm | Per tonne | Minimum load | Earliest start | Source |\n"
                "|---|---|---|---|---|\n"
                "| Ridgeway Haulage | $34 | 20 t | Tomorrow 06:00 | [rates](https://ridgeway-haulage.example/rates) |\n"
                "| Harbor Line Freight | $31 | 40 t | Monday | [price list](https://harborline.example/bulk) |\n"
                "| Kestrel Transport | $39 | 10 t | Today 14:00 | [tariff](https://kestrel-transport.example/tariff) |\n"
                "| Maple & Stone | $42 | 5 t | Tomorrow | [quote form](https://maplestone.example/quote) |\n\n"
                "Our own cost from Riverside is $36 per tonne, so Ridgeway saves about $2 a tonne "
                "on the 142 t left this week, roughly $280. Kestrel is the fallback if the two "
                "pickups at 16:30 cannot wait until tomorrow.",
                agent="logistics",
                tools=[
                    Tool(
                        "web_search",
                        {"query": "bulk haulage rates per tonne Riverside this week"},
                        json.dumps(
                            {
                                "kind": "web_search",
                                "query": "bulk haulage rates per tonne Riverside this week",
                                "results": [
                                    {"title": "Bulk rates - Ridgeway Haulage", "url": "https://ridgeway-haulage.example/rates", "content": "Bulk loads from 20 t, $34 per tonne, next-day starts."},
                                    {"title": "Bulk price list - Harbor Line Freight", "url": "https://harborline.example/bulk", "content": "From $31 per tonne on loads over 40 t, weekly slots."},
                                    {"title": "Tariff 2026 - Kestrel Transport", "url": "https://kestrel-transport.example/tariff", "content": "Same-day collection, $39 per tonne, 10 t minimum."},
                                    {"title": "Request a quote - Maple & Stone", "url": "https://maplestone.example/quote", "content": "Small loads from 5 t, priced per job."},
                                ],
                            }
                        ),
                        3.1,
                    ),
                    Tool("browser_open", {"url": "https://ridgeway-haulage.example/rates"}, "PAGE: Bulk rates - Ridgeway Haulage - https://ridgeway-haulage.example/rates", 4.2),
                    Tool("browser_click", {"target": "Check availability"}, "Clicked Check availability: next free slot tomorrow 06:00", 2.6),
                    Tool("browser_open", {"url": "https://harborline.example/bulk"}, "PAGE: Bulk price list - Harbor Line Freight - https://harborline.example/bulk", 3.8),
                    Tool("browser_read", {}, "Weekly slots: Monday and Thursday. Loads over 40 t: $31 per tonne.", 1.9),
                    Tool("browser_open", {"url": "https://kestrel-transport.example/tariff"}, "PAGE: Tariff 2026 - Kestrel Transport - https://kestrel-transport.example/tariff", 3.4),
                    Tool("query_table_records", {"table": "Invoices", "search": "Riverside haulage"}, "Riverside own cost: $36 per tonne (last 30 days)", 0.9),
                ],
            ),
        ],
    ),
    Chat(
        "Late fee clause for suppliers",
        "anna",
        timedelta(days=4),
        [
            Turn("Do we charge suppliers anything for late deliveries?", who="anna"),
            Turn(
                "Only where the contract says so: 4 of our 11 supplier agreements carry a "
                "late-delivery credit, 2% per day up to 10%. Aster Rentals' doesn't.",
                agent="legal",
                tools=[Tool("search_knowledge", {"query": "late delivery credit supplier agreement"}, "4 matching agreements", 0.8)],
            ),
        ],
    ),
]


# Work nobody chatted for, by day: (agent, surface, runs a day, model tokens per run)
HISTORY = [
    ("finance", "schedule", 3, (5200, 700)),
    ("operations", "schedule", 2, (4100, 600)),
    ("construction", "schedule", 1, (3600, 500)),
    ("guests", "embed", 14, (1800, 220)),
    ("sales", "slack", 5, (2600, 400)),
    ("logistics", "api", 9, (1500, 180)),
    ("legal", "teams", 2, (3900, 520)),
    ("chief", "web", 2, (9000, 1100)),
]


async def seed() -> None:
    async with get_db_context() as db:
        owner = (
            await db.execute(select(User).where(User.email == "admin@example.com"))
        ).scalar_one()
        people: dict[str, uuid.UUID] = {}
        for key, name, email, role, colour in PEOPLE:
            if email is None:
                owner.full_name = name
                owner.avatar_color = colour
                people[key] = owner.id
                continue
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                user = User(email=email, full_name=name, is_active=True, is_app_admin=False, avatar_color=colour)
                db.add(user)
                await db.flush()
            people[key] = user.id
            member = (
                await db.execute(
                    select(OrganizationMember).where(
                        OrganizationMember.organization_id == ORG, OrganizationMember.user_id == user.id
                    )
                )
            ).scalar_one_or_none()
            if member is None:
                db.add(OrganizationMember(organization_id=ORG, user_id=user.id, role=role))
        # The organization holds only what these scripts write, so start clean.
        await db.execute(delete(AgentRun).where(AgentRun.organization_id == ORG))
        await db.execute(delete(Conversation).where(Conversation.organization_id == ORG))
        apps = await publish_apps(db, people["anna"])
        for chat in CHATS:
            await write_chat(db, chat, people, apps)
        write_history(db, people["anna"])
        await write_briefing(db, people["anna"])
        await write_waiting(db, people["anna"])
        await write_handbook(db, people["anna"])


BRIEFING = [
    ("finding", True, "Aster asked for 10% off at 02:04", "Their request is over the 5% limit, so it waits for Finance. Jon has the quote."),
    ("finding", False, "Riverside crane was down for 2 hours", "Two pickups slipped by an hour; both customers were told and none cancelled."),
    ("routine", False, "Check new invoices every evening", "Invoice checks found a duplicate this week. Run it at 22:00 each day?"),
]


async def write_briefing(db, owner: uuid.UUID) -> None:
    await db.execute(delete(Suggestion).where(Suggestion.organization_id == ORG))
    for n, (kind, urgent, title, detail) in enumerate(BRIEFING):
        db.add(
            Suggestion(
                organization_id=ORG,
                user_id=owner,
                kind=kind,
                title=title,
                detail=detail,
                payload={},
                dedupe_key=f"northwind-{n}",
                status="open",
                urgent=urgent,
                created_at=NOW - timedelta(hours=3 + n * 4),
            )
        )


HANDBOOK = [
    ("Yard safety rules.pdf", "pdf", 412_000, 38),
    ("Pickup windows and slots.md", "md", 9_800, 6),
    ("Crane maintenance log 2026.xlsx", "xlsx", 88_000, 14),
    ("Price book.pdf", "pdf", 221_000, 19),
    ("Supplier agreements - summary.docx", "docx", 64_000, 11),
]


async def write_handbook(db, owner: uuid.UUID) -> None:
    """The Yard handbook's documents as read: the demo's model keys cannot embed them."""
    kb = await db.get(KnowledgeBase, uuid.UUID(STATE["collection"]))
    await db.execute(delete(RAGDocument).where(RAGDocument.knowledge_base_id == kb.id))
    for n, (name, kind, size, chunks) in enumerate(HANDBOOK):
        done = NOW - timedelta(days=9 - n, hours=3)
        db.add(
            RAGDocument(
                collection_name=kb.collection_name,
                filename=name,
                filesize=size,
                filetype=kind,
                status="done",
                chunk_count=chunks,
                organization_id=ORG,
                knowledge_base_id=kb.id,
                initiated_by_user_id=owner,
                writer_kind="document",
                started_at=done - timedelta(seconds=40),
                completed_at=done,
                created_at=done - timedelta(seconds=40),
            )
        )


async def write_waiting(db, owner: uuid.UUID) -> None:
    """One send that waits on Anna's click: what Needs your review counts."""
    conversation = Conversation(
        organization_id=ORG,
        user_id=owner,
        title="Send Aster the signed quote",
        project_id=PROJECT,
        created_at=NOW - timedelta(minutes=12),
        admitted_agent_ids=[AGENTS["sales"]],
    )
    db.add(conversation)
    await db.flush()
    db.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content="Send Aster the quote Jon approved.",
            author_user_id=owner,
            created_at=NOW - timedelta(minutes=12),
        )
    )
    run = AgentRun(
        organization_id=ORG,
        agent_id=AGENTS["sales"],
        user_id=owner,
        conversation_id=conversation.id,
        surface="web",
        status="awaiting_approval",
        model_label=MODELS["sonnet"][0],
        provider="anthropic",
        input_tokens=3100,
        output_tokens=240,
        cost_usd=Decimal("0.0129"),
        cost_is_partial=False,
        started_at=NOW - timedelta(minutes=11),
        created_at=NOW - timedelta(minutes=11),
    )
    db.add(run)
    await db.flush()
    args = {
        "to": "procurement@aster.example",
        "subject": "Your quote: 160 seats, 12 months",
        "body": "Hello, as discussed: 160 seats at $40.50 per seat, $6,480 per month on a 12-month term.",
    }
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="I've written the email to Aster's procurement team with Jon's approved price. It goes out when you approve it.",
        run_id=run.id,
        model_name=MODELS["sonnet"][0],
        input_tokens=3100,
        output_tokens=240,
        tokens_used=3340,
        cost_usd=Decimal("0.0129"),
        created_at=NOW - timedelta(minutes=11),
    )
    db.add(message)
    await db.flush()
    db.add(
        ToolCall(
            message_id=message.id,
            tool_call_id=f"call_{uuid.uuid4().hex[:24]}",
            tool_name="gmail_send_message",
            args=args,
            status="awaiting_approval",
            started_at=NOW - timedelta(minutes=11),
        )
    )
    db.add(
        ToolApproval(
            organization_id=ORG,
            run_id=run.id,
            agent_id=AGENTS["sales"],
            tool_id="gmail_send_message",
            tool_args=args,
            status="pending",
            created_at=NOW - timedelta(minutes=11),
        )
    )


def write_history(db, owner: uuid.UUID) -> None:
    """Two weeks of finished runs, so Activity and the dashboard have a past."""
    for day in range(1, 15):
        for agent, surface, per_day, (tokens_in, tokens_out) in HISTORY:
            label, provider, per_in, per_out = MODELS[AGENT_MODEL[agent]]
            for n in range(per_day + (day * 7 + n_shift(agent)) % 3):
                at = NOW - timedelta(days=day) + timedelta(minutes=37 * n + 17 * len(agent))
                if surface == "schedule":
                    at = (NOW - timedelta(days=day)).replace(hour=6, minute=59) + timedelta(minutes=n)
                spread = 0.7 + ((day * 13 + n * 7) % 9) / 10
                tin, tout = int(tokens_in * spread), int(tokens_out * spread)
                db.add(
                    AgentRun(
                        organization_id=ORG,
                        agent_id=AGENTS[agent],
                        user_id=None if surface in ("schedule", "embed", "api") else owner,
                        surface=surface,
                        status="failed" if (day, n) in ((3, 1), (9, 0)) and agent == "logistics" else "completed",
                        model_label=label,
                        provider=provider,
                        input_tokens=tin,
                        output_tokens=tout,
                        cost_usd=per_in * tin + per_out * tout,
                        cost_is_partial=False,
                        started_at=at,
                        ended_at=at + timedelta(seconds=6 + n % 5 * 3),
                        created_at=at,
                    )
                )


def n_shift(agent: str) -> int:
    return sum(map(ord, agent)) % 3


async def publish_apps(db, owner: uuid.UUID) -> dict[str, str]:
    """Each app as its agent's publication, shared with the organization; its tool result."""
    results = {}
    for name, title, agent in APPS:
        published = await publish_with(
            db,
            organization_id=ORG,
            agent_id=AGENTS[agent],
            owner_user_id=owner,
            run_id=None,
            name=name,
            title=title,
            media_type=ArtifactMediaType.HTML,
            data=(APPS_DIR / f"{name}.html").read_bytes(),
        )
        artifact = await db.get(Artifact, published.artifact_id)
        artifact.visibility = "org"
        results[name] = json.dumps(
            {
                "kind": "artifact",
                "artifact_id": str(published.artifact_id),
                "version_id": str(published.version_id),
                "version": published.version_number,
                "title": title,
                "unchanged": False,
            }
        )
    await db.flush()
    return results


async def write_chat(db, chat: Chat, people: dict[str, uuid.UUID], apps: dict[str, str]) -> None:
    start = NOW - chat.ago
    first_agent = next(turn.agent for turn in chat.turns if turn.agent)
    conversation = Conversation(
        organization_id=ORG,
        # A website visitor is nobody's member, so the widget's chat has no owner.
        user_id=None if chat.surface == "embed" else people[chat.owner],
        title=chat.title,
        project_id=PROJECT if chat.in_project else None,
        created_at=start,
        updated_at=start + timedelta(minutes=len(chat.turns)),
        admitted_agent_ids=[AGENTS[key] for key in (chat.agents or [first_agent])],
    )
    db.add(conversation)
    await db.flush()
    at = start
    written: list[uuid.UUID] = []
    for turn in chat.turns:
        at += timedelta(seconds=40)
        if turn.who:
            asked = Message(
                conversation_id=conversation.id,
                role="user",
                content=turn.text,
                author_user_id=people[turn.who],
                reply_to_message_id=None if turn.reply_to is None else written[turn.reply_to],
                created_at=at,
            )
            db.add(asked)
            await db.flush()
            written.append(asked.id)
            continue
        label, provider, per_in, per_out = MODELS[AGENT_MODEL[turn.agent]]
        tokens_in, tokens_out = turn.tokens
        cost = per_in * tokens_in + per_out * tokens_out
        took = sum(tool.seconds for tool in turn.tools) + 3.5
        run = AgentRun(
            organization_id=ORG,
            agent_id=AGENTS[turn.agent],
            user_id=people[chat.owner],
            conversation_id=conversation.id,
            surface=chat.surface,
            status="completed",
            model_label=label,
            provider=provider,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_usd=cost,
            cost_is_partial=False,
            started_at=at,
            ended_at=at + timedelta(seconds=took),
            created_at=at,
        )
        db.add(run)
        await db.flush()
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=turn.text,
            agent_id=AGENTS[turn.agent],
            run_id=run.id,
            model_name=label,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            tokens_used=tokens_in + tokens_out,
            cost_usd=cost,
            created_at=at + timedelta(seconds=took),
        )
        db.add(message)
        await db.flush()
        written.append(message.id)
        clock = at
        for tool in turn.tools:
            db.add(
                ToolCall(
                    message_id=message.id,
                    tool_call_id=f"call_{uuid.uuid4().hex[:24]}",
                    tool_name=tool.name,
                    args=tool.args,
                    result=apps[tool.result[5:]] if tool.result.startswith("@app:") else tool.result,
                    status="completed",
                    started_at=clock,
                    completed_at=clock + timedelta(seconds=tool.seconds),
                    duration_ms=int(tool.seconds * 1000),
                    presentation_kind=tool.kind,
                )
            )
            clock += timedelta(seconds=tool.seconds)
        at = message.created_at
    await db.flush()


if __name__ == "__main__":
    sys.exit(asyncio.run(seed()))
