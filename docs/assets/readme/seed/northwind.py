"""Seed Northwind, the demo organization the README and the decks are captured from.

    cd backend && uv run python ../docs/assets/readme/seed/northwind.py [stage ...]

Runs against the local stack (API on :8059, its database from backend/.env), as
the seeded owner. The stories are the launch film's ("After Hours"): Legal's
notice period, Staffing's Friday roster, Production's drawing revision, the
Aster invoice Finance catches as already paid, the Client quote calculator and
the 10% discount Jon approves, Logistics' earlier pickup, Engineering's CSV
export fix, the Haven guest-services widget and the 7 AM reports.

Everything is synthetic. Configuration goes through the API, so it is validated
as a person's would be; what only an agent run writes - transcripts, tool calls,
run history, apps - is written straight to the database by `transcripts.py`.
Model keys are placeholders and never called: the screenshots show a configured
organization, not a live one.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from api import Api  # noqa: E402

STATE = Path(__file__).with_name(".northwind.json")


def load() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2))


def organization(api: Api, state: dict) -> None:
    orgs = api.get("/orgs")
    items = orgs["items"] if isinstance(orgs, dict) else orgs
    found = next((org for org in items if org.get("slug") == "northwind"), None)
    org = found or api.post("/orgs", {"name": "Northwind", "slug": "northwind"})
    state["org"] = org["id"]


PROVIDERS = [
    ("anthropic", "Anthropic", "sk-ant-demo-northwind-0000000000"),
    ("openai", "OpenAI", "sk-demo-northwind-0000000000000000"),
    ("openrouter", "OpenRouter", "sk-or-demo-northwind-000000000000"),
]
PROFILES = [
    ("sonnet", "Claude Sonnet 5.5", "anthropic", "claude-sonnet-5-5"),
    ("opus", "Claude Opus 5.5", "anthropic", "claude-opus-5-5"),
    ("gpt", "GPT-6.3", "openai", "gpt-6.3"),
    ("kimi", "Kimi K3", "openrouter", "moonshotai/kimi-k3"),
]


def models(api: Api, state: dict) -> None:
    secrets = {s["purpose"]: s["id"] for s in api.get("/secrets")["items"]}
    for purpose, name, value in PROVIDERS:
        if purpose not in secrets:
            secrets[purpose] = api.post(
                "/secrets",
                {"name": name, "purpose": purpose, "value": {"kind": "api_key", "api_key": value}},
            )["id"]
    existing = {p["label"]: p["id"] for p in api.get("/providers/model-profiles")["items"]}
    state["profiles"] = {}
    for key, label, provider, model in PROFILES:
        state["profiles"][key] = existing.get(label) or api.post(
            "/providers/model-profiles",
            {"label": label, "provider": provider, "model": model, "secret_id": secrets[provider]},
        )["id"]


# key, name, colour slot, model, description, instructions, capabilities
AGENTS = [
    (
        "legal",
        "Legal",
        6,
        "sonnet",
        "Answers contract questions from the signed agreements, quoting the clause.",
        "You answer questions about Northwind's customer and supplier contracts. Quote the "
        "clause and section you rely on, and say when an agreement is unsigned or superseded.",
        ["clock", "drafts", "ask_user"],
    ),
    (
        "staffing",
        "Staffing",
        3,
        "kimi",
        "Knows the staff roster, shifts and who is free when.",
        "You plan shifts from the staff roster. Name the person, the shift and why they fit.",
        ["clock", "ask_user"],
    ),
    (
        "production",
        "Production",
        8,
        "sonnet",
        "Finds the current revision of a drawing, part or work instruction.",
        "You answer from the drawing index and work instructions. Always give the revision "
        "letter and the date it was released.",
        ["clock", "drafts"],
    ),
    (
        "finance",
        "Finance Analyst",
        2,
        "opus",
        "Matches invoices to payments, flags duplicates and prices quotes.",
        "You check supplier invoices against the ledger and the payments run, and price "
        "customer quotes from the price book. Flag an exact match as a possible duplicate "
        "and never approve a payment yourself.",
        ["clock", "drafts", "ask_user", "charts"],
    ),
    (
        "sales",
        "Sales Desk",
        5,
        "sonnet",
        "Prepares quotes and proposals for customers like Aster.",
        "You prepare quotes and proposals. Bring Finance in for pricing and approvals.",
        ["clock", "drafts", "ask_user"],
    ),
    (
        "apps",
        "App Builder",
        7,
        "opus",
        "Turns an answer into a small app the whole team can use.",
        "You build small, focused apps from what the conversation worked out.",
        ["clock", "artifacts", "visuals"],
    ),
    (
        "logistics",
        "Logistics",
        4,
        "kimi",
        "Books pickups and finds earlier slots with the carriers.",
        "You manage pickups and deliveries. Offer the earliest slot that fits and confirm it.",
        ["clock", "ask_user"],
    ),
    (
        "engineering",
        "Engineering",
        1,
        "gpt",
        "Fixes bugs in the order portal with a coding agent, tests included.",
        "You fix bugs in Northwind's order portal. Reproduce, change the code, run the tests.",
        ["clock", "drafts"],
    ),
    (
        "guests",
        "Guest services",
        9,
        "kimi",
        "Answers Haven hotel guests on the website: breakfast, check-in, transfers.",
        "You answer Haven's guests from the guest guide. Be brief and friendly.",
        ["clock"],
    ),
    (
        "operations",
        "Operations",
        10,
        "sonnet",
        "Writes the 7 AM operations report: yards, tonnage, overdue jobs.",
        "You write the morning operations report from the yard and job tables.",
        ["clock", "charts"],
    ),
    (
        "construction",
        "Construction",
        3,
        "sonnet",
        "Tracks site surveys, inspections and what is overdue.",
        "You track Northwind's construction jobs and say plainly what is late and why.",
        ["clock", "drafts"],
    ),
    (
        "chief",
        "Chief of Staff",
        6,
        "opus",
        "Routes work to the right agent and keeps the morning brief.",
        "You hand work to the right specialist and keep a short brief of what needs people.",
        ["clock", "drafts", "ask_user"],
    ),
]


def agents(api: Api, state: dict) -> None:
    existing = {a["slug"]: a for a in api.get("/agents", params={"limit": 100})["items"]}
    state["agents"] = {}
    for key, name, colour, model, description, instructions, capabilities in AGENTS:
        slug = name.lower().replace(" ", "-")
        agent = existing.get(slug) or api.post(
            "/agents",
            {
                "spec": {
                    "name": name,
                    "description": description,
                    "instructions": instructions,
                    "model_profile_id": state["profiles"][model],
                    "capabilities": [{"id": cap} for cap in capabilities],
                }
            },
        )
        if agent.get("status") != "published":
            api.post(f"/agents/{agent['id']}/publish", {"note": "First version"})
        api.patch(f"/agents/{agent['id']}/avatar-color", {"color": colour})
        state["agents"][key] = agent["id"]


def _opts(*labels: tuple[str, str]) -> list[dict]:
    return [{"label": label, "color": colour} for label, colour in labels]


# name, icon, description, columns, rows (label -> value; options by label)
TABLES = [
    (
        "Sales pipeline",
        "Every open deal, by stage. Finance prices the quotes; Sales Desk keeps it current.",
        [
            {"label": "Company", "type": "text"},
            {
                "label": "Stage",
                "type": "single_select",
                "options": _opts(
                    ("Lead", "gray"),
                    ("Qualified", "blue"),
                    ("Proposal", "purple"),
                    ("Negotiation", "yellow"),
                    ("Won", "green"),
                ),
            },
            {"label": "Seats", "type": "integer"},
            {"label": "Monthly value", "type": "number"},
            {"label": "Owner", "type": "user"},
            {"label": "Agent", "type": "agent"},
            {"label": "Close date", "type": "date"},
            {"label": "Next step", "type": "text"},
        ],
        [
            ("Aster Retail", "Negotiation", 160, 6480, "me", "sales", "2026-12-19", "Jon approved 10% off - send the quote"),
            ("Harbor Freight Co.", "Proposal", 80, 3600, "me", "sales", "2026-12-22", "Proposal sent, follow up Tuesday"),
            ("Kestrel Foods", "Qualified", 45, 2025, "me", "sales", "2027-01-09", "Discovery call booked"),
            ("Bluegate Clinics", "Proposal", 120, 5400, "me", "finance", "2026-12-30", "Waiting on security review"),
            ("Orbit Logistics", "Lead", 30, 1350, "me", "sales", "2027-01-20", "Inbound from the website widget"),
            ("Maple & Stone", "Won", 64, 2880, "me", "sales", "2026-12-04", "Onboarding starts Monday"),
            ("Polar Outfitters", "Qualified", 95, 4275, "me", "finance", "2027-01-14", "Price book check by Finance"),
            ("Riverside Hotels", "Won", 210, 9450, "me", "sales", "2026-11-28", "Haven widget live on 3 sites"),
            ("Cobalt Works", "Lead", 18, 810, "me", "sales", "2027-02-03", "Asked for a demo"),
            ("Summit Dental", "Negotiation", 72, 3240, "me", "sales", "2026-12-23", "Legal reviewing the DPA"),
            ("Fernwood Schools", "Proposal", 140, 6300, "me", "finance", "2027-01-06", "Board meets Jan 6"),
            ("Tidewater Marine", "Lead", 24, 1080, "me", "sales", "2027-01-28", "Referral from Riverside"),
        ],
    ),
    (
        "Invoices",
        "Supplier invoices as they arrive. Finance Analyst matches each one to the ledger and the payments run.",
        [
            {"label": "Invoice", "type": "text"},
            {"label": "Supplier", "type": "text"},
            {"label": "PO", "type": "text"},
            {"label": "Amount", "type": "number"},
            {
                "label": "Status",
                "type": "single_select",
                "options": _opts(
                    ("To review", "blue"),
                    ("Matched", "green"),
                    ("Paid", "green"),
                    ("Possible duplicate", "red"),
                    ("On hold", "yellow"),
                ),
            },
            {"label": "Received", "type": "date"},
            {"label": "Finding", "type": "long_text"},
        ],
        [
            ("INV-0087", "Aster Rentals", "PO-2608", 7600, "Possible duplicate", "2026-12-12", "Same supplier, invoice ID and total as the March payment run - paid on Mar 17."),
            ("INV-0091", "Northline Steel", "PO-2611", 18420, "Matched", "2026-12-12", "Matches PO-2611 and the goods receipt."),
            ("INV-0093", "Kestrel Foods", "PO-2604", 1240, "Matched", "2026-12-11", "Matches the PO; due Dec 26."),
            ("INV-0094", "Polar Gas", "PO-2599", 3315, "On hold", "2026-12-11", "Quantity is 15 cylinders over the goods receipt."),
            ("INV-0095", "Bluegate Print", "PO-2613", 640, "Paid", "2026-12-10", "Paid in the Dec 10 run."),
            ("INV-0096", "Cobalt Tools", "PO-2615", 2210, "Matched", "2026-12-10", "Matches the PO and the receipt."),
            ("INV-0097", "Harbor Freight Co.", "PO-2617", 5980, "To review", "2026-12-13", "Arrived overnight; queued for the 22:00 check."),
            ("INV-0098", "Summit Electrical", "PO-2618", 12750, "To review", "2026-12-13", "Arrived overnight; queued for the 22:00 check."),
        ],
    ),
    (
        "Staff roster",
        "Who works which shift. Staffing answers from it.",
        [
            {"label": "Name", "type": "text"},
            {"label": "Role", "type": "single_select", "options": _opts(("Nurse", "blue"), ("Technician", "purple"), ("Driver", "yellow"), ("Supervisor", "green"))},
            {"label": "Friday", "type": "single_select", "options": _opts(("Free", "green"), ("Day shift", "blue"), ("Night shift", "purple"), ("Leave", "gray"))},
            {"label": "Certified", "type": "boolean"},
        ],
        [
            ("Maya Lewis", "Nurse", "Free", True),
            ("Peter Collins", "Technician", "Day shift", True),
            ("Julia Mason", "Nurse", "Night shift", True),
            ("Thomas Cole", "Driver", "Day shift", False),
            ("Eva Carter", "Supervisor", "Leave", True),
            ("Alex Wright", "Technician", "Free", False),
        ],
    ),
    (
        "Drawing index",
        "Every released drawing and its current revision. Production answers from it.",
        [
            {"label": "Drawing", "type": "text"},
            {"label": "Part", "type": "text"},
            {"label": "Revision", "type": "single_select", "options": _opts(("A", "gray"), ("B", "gray"), ("C", "green"), ("D", "green"))},
            {"label": "Released", "type": "date"},
            {"label": "Status", "type": "single_select", "options": _opts(("Current", "green"), ("Superseded", "gray"), ("In review", "yellow"))},
        ],
        [
            ("NW-4410", "Bracket, mounting", "C", "2026-11-18", "Current"),
            ("NW-4410", "Bracket, mounting", "B", "2026-08-02", "Superseded"),
            ("NW-4415", "Housing, pump", "D", "2026-12-01", "Current"),
            ("NW-4420", "Shaft, drive", "B", "2026-10-21", "In review"),
            ("NW-4422", "Cover, access", "C", "2026-09-30", "Current"),
        ],
    ),
]


def _owner(api: Api) -> str:
    return api.get("/auth/me")["id"]


def tables(api: Api, state: dict) -> None:
    existing = {t["name"]: t for t in api.get("/tables", params={"limit": 100})["items"]}
    owner = _owner(api)
    state["tables"] = {}
    for name, description, columns, rows in TABLES:
        table = existing.get(name) or api.post(
            "/tables", {"name": name, "description": description, "columns": columns, "visibility": "org"}
        )
        table = api.get(f"/tables/{table['id']}")
        state["tables"][name] = table["id"]
        if api.post(f"/tables/{table['id']}/records/count", {})["count"]:
            continue
        cols = table["columns"]
        records = []
        for row in rows:
            values = {}
            for column, value in zip(cols, row, strict=False):
                if column["type"] == "single_select":
                    value = next(o["id"] for o in column["options"] if o["label"] == value)
                elif column["type"] == "user":
                    value = owner
                elif column["type"] == "agent":
                    value = state["agents"][value]
                values[column["id"]] = value
            records.append({"values": values})
        api.post(f"/tables/{table['id']}/records/batch", {"records": records})
    pipeline = api.get(f"/tables/{state['tables']['Sales pipeline']}")
    stage = next(c for c in pipeline["columns"] if c["label"] == "Stage")
    value = next(c for c in pipeline["columns"] if c["label"] == "Monthly value")
    views = api.get(f"/tables/{pipeline['id']}/views")["items"]
    if not any(v["name"] == "Pipeline board" for v in views):
        view = api.post(
            f"/tables/{pipeline['id']}/views",
            {
                "name": "Pipeline board",
                "kind": "kanban",
                "visibility": "shared",
                "config": {"group_by": stage["id"], "kanban": {"card_sum_field": value["id"]}},
            },
        )
        api.patch(f"/tables/{pipeline['id']}", {"default_view_id": view["id"]})


STAGES = {
    "organization": organization,
    "models": models,
    "agents": agents,
    "tables": tables,
}


def main() -> None:
    wanted = sys.argv[1:] or list(STAGES)
    api = Api()
    state = load()
    for name in wanted:
        if name != "organization":
            api.org = state["org"]
        STAGES[name](api, state)
        save(state)
        print(f"done: {name}")


if __name__ == "__main__":
    main()
