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

from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.db.session import get_db_context

STATE = json.loads(Path(__file__).with_name(".northwind.json").read_text())
ORG = uuid.UUID(STATE["org"])
AGENTS = {key: uuid.UUID(value) for key, value in STATE["agents"].items()}
NOW = datetime.now(UTC).replace(second=0, microsecond=0)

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


@dataclass
class Chat:
    title: str
    owner: str
    ago: timedelta
    turns: list[Turn]
    agents: list[str] = field(default_factory=list)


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
                "160 seats at the list price of **$45** is **$7,200 per month**. A 10% "
                "discount brings it to **$6,480**, which is over my 5% limit, so it needs "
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
            Turn("What's the monthly quote at 10% off, and what does it do to margin?", who="jon"),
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
                        "publish_app",
                        {"title": "Client quote", "share": "organization"},
                        "Published Client quote (v1), shared with the organization.",
                        6.8,
                    )
                ],
                tokens=(9100, 2400),
            ),
        ],
        agents=["sales", "finance", "apps"],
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
                "Fixed. `exportReport()` wrote the file as `report.txt` with a text MIME "
                "type; it now writes `report.csv` as `text/csv`, so Excel opens it as a "
                "table.\n\n```diff\n- download(\"report.txt\", csv)\n+ download(\"report.csv\", csv, "
                "\"text/csv\")\n```\n\nThe export tests pass (14), and I added one that checks "
                "the file name and type. The change is on branch `fix/csv-export`, ready "
                "for review.",
                agent="engineering",
                tools=[
                    Tool("grep", {"pattern": "report.txt", "path": "src/"}, "src/export.ts:42:  download(\"report.txt\", csv)", 0.4),
                    Tool("edit_file", {"path": "src/export.ts"}, "Edited src/export.ts (1 line)", 0.6),
                    Tool("run_command", {"command": "npm test -- export"}, "Tests: 14 passed, 14 total", 8.2),
                ],
                tokens=(14200, 900),
            ),
        ],
    ),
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
        titles = [chat.title for chat in CHATS]
        old = (
            await db.execute(
                select(Conversation.id).where(Conversation.organization_id == ORG, Conversation.title.in_(titles))
            )
        ).scalars().all()
        if old:
            await db.execute(delete(AgentRun).where(AgentRun.conversation_id.in_(old)))
            await db.execute(delete(Conversation).where(Conversation.id.in_(old)))
        for chat in CHATS:
            await write_chat(db, chat, people)


async def write_chat(db, chat: Chat, people: dict[str, uuid.UUID]) -> None:
    start = NOW - chat.ago
    first_agent = next(turn.agent for turn in chat.turns if turn.agent)
    conversation = Conversation(
        organization_id=ORG,
        user_id=people[chat.owner],
        title=chat.title,
        created_at=start,
        updated_at=start + timedelta(minutes=len(chat.turns)),
        admitted_agent_ids=[AGENTS[key] for key in (chat.agents or [first_agent])],
    )
    db.add(conversation)
    await db.flush()
    at = start
    for turn in chat.turns:
        at += timedelta(seconds=40)
        if turn.who:
            db.add(
                Message(
                    conversation_id=conversation.id,
                    role="user",
                    content=turn.text,
                    author_user_id=people[turn.who],
                    created_at=at,
                )
            )
            await db.flush()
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
            surface="web",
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
        clock = at
        for tool in turn.tools:
            db.add(
                ToolCall(
                    message_id=message.id,
                    tool_call_id=f"call_{uuid.uuid4().hex[:24]}",
                    tool_name=tool.name,
                    args=tool.args,
                    result=tool.result,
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
