"""What a person hears about a column an agent fills, through the real runner (#3900).

Only the model is stood in for. Each cell is a run of its own, so the notices are
counted where they are stored: the column reports once, and no cell reports itself.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.model_resolver import ModelRequestSpec
from app.agents.spec import AgentSpec
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.credential import ModelProfile
from app.db.models.notification import Notification
from app.db.models.organization import Organization
from app.db.models.table_column_fill import TableColumnFill
from app.schemas.virtual_table import ColumnInput, FillStart, RecordCreate, SchemaUpdate
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.fills import fill_batch
from app.worker.jobs import FillColumn
from tests.integration._keys import provider_key
from tests.integration.virtual_table_support import (
    cid,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio


async def _published(db: AsyncSession, org: Organization, owner_id: uuid.UUID) -> Agent:
    profile = ModelProfile(
        organization_id=org.id,
        label="Main",
        provider="openai",
        model="gpt-4.1",
        secret_id=await provider_key(db, org.id),
    )
    agent = Agent(
        organization_id=org.id,
        owner_user_id=owner_id,
        name="Researcher",
        slug=f"researcher-{uuid.uuid4().hex[:8]}",
        status="published",
    )
    db.add_all([profile, agent])
    await db.flush()
    spec = AgentSpec(name="Researcher", instructions="Answer.", model_profile_id=profile.id)
    version = AgentVersion(
        agent_id=agent.id, organization_id=org.id, version=1, spec=spec.model_dump(mode="json")
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


async def _started_fill(
    db: AsyncSession, customers: list[str]
) -> tuple[Organization, Agent, FillColumn]:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _published(db, org, owner.id)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer = cid(table, "Customer")
    fill = {"agent_id": str(agent.id), "instruction": "How many units?", "reads": [customer]}
    table = await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=table.schema_version,
            columns=[
                ColumnInput.model_validate(
                    {
                        **item.model_dump(mode="json", exclude={"revision"}),
                        **({"fill": fill} if item.label == "Quantity" else {}),
                    }
                )
                for item in table.columns
            ],
        ),
    )
    for name in customers:
        await service.create_record(ctx, table.id, RecordCreate(values={customer: name}))
    started = await service.start_fill(
        ctx, table.id, uuid.UUID(cid(table, "Quantity")), FillStart()
    )
    assert started.fill is not None and started.fill.queued == len(customers)
    await db.commit()
    return org, agent, FillColumn(organization_id=org.id, fill_id=started.fill.id)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answers a cell, unsure of an "Unsure" customer and failing on a "Broken" one."""
    asked: list[str] = []

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        prompt = str(messages)
        asked.append(prompt)
        if "Customer: Broken" in prompt:
            raise RuntimeError("provider down")
        answer = {"value": 3, "unsure": "Customer: Unsure" in prompt, "sources": []}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, answer)])

    monkeypatch.setattr(ModelRequestSpec, "build", lambda self: FunctionModel(respond))
    return asked


async def _notices(db: AsyncSession) -> list[tuple[str, str]]:
    rows = (await db.scalars(select(Notification))).all()
    return [(row.event_type, row.summary) for row in rows]


async def test_a_column_with_cells_to_look_at_sends_one_notice_for_all_of_them(
    db: AsyncSession, model: list[str]
) -> None:
    org, _agent, payload = await _started_fill(
        db, ["Acme", "Unsure Ltd", "Broken One", "Broken Two", "Globex"]
    )

    await fill_batch(payload)

    runs = (await db.scalars(select(AgentRun).where(AgentRun.organization_id == org.id))).all()
    assert sorted(run.status for run in runs) == ["completed"] * 3 + ["failed"] * 2
    assert await _notices(db) == [
        ("table_cells_review", "3 cells of 'Quantity' in 'Orders' need your review.")
    ]


async def test_a_column_filled_without_a_problem_sends_nothing(
    db: AsyncSession, model: list[str]
) -> None:
    _org, _agent, payload = await _started_fill(db, ["Acme", "Globex", "Initech"])

    await fill_batch(payload)

    assert len(model) == 3
    assert await _notices(db) == []


async def test_a_column_its_budget_stops_sends_the_budget_notice_alone(
    db: AsyncSession, model: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cells a spent budget leaves stay queued: they did not fail, and none asks for a review."""
    monkeypatch.setattr("app.services.virtual_tables.fills.CELLS_PER_JOB", 1)
    org, agent, payload = await _started_fill(db, ["Broken One", "Acme", "Globex"])
    await fill_batch(payload)
    org.monthly_budget_usd = Decimal("1")
    db.add(
        AgentRun(
            organization_id=org.id,
            agent_id=agent.id,
            status=RunStatus.COMPLETED.value,
            surface=RunSurface.API.value,
            started_at=datetime.now(UTC),
            cost_usd=Decimal("5"),
        )
    )
    await db.commit()

    await fill_batch(payload)
    await fill_batch(payload)

    fill = await db.get_one(TableColumnFill, payload.fill_id, populate_existing=True)
    assert (fill.stop_reason, fill.failed, len(fill.pending)) == ("budget", 1, 2)
    assert len(model) == 1
    assert [event for event, _summary in await _notices(db)] == ["budget_exceeded"]
