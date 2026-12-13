"""What the platform proposed to the signed-in person, and their answers (#2301).

Under `/me` because a suggestion is always one person's: there is no view of
anybody else's. Console only - a card in the chat is the one place they are read.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import Auth, OutcomeSvc, SuggestionSvc
from app.api.public_api import ASSISTANT
from app.schemas.routine_notifications import RoutineFindingPublish, RoutineFindingReceipt
from app.schemas.suggestion import (
    BriefingAgentUpdate,
    BriefingPreferences,
    BriefingTableUpdate,
    PersonalStarters,
    SuggestionList,
    SuggestionRead,
    YourDay,
)

router = APIRouter()


@router.get("", response_model=SuggestionList)
async def list_my_suggestions(
    service: SuggestionSvc,
    ctx: Auth,
    decided: bool = Query(
        False, description="Include the ones already accepted or dismissed, newest first."
    ),
) -> Any:
    """The person's open suggestions in this organization, newest first."""
    items = await service.list_mine(ctx, decided=decided)
    return SuggestionList(
        items=[SuggestionRead.model_validate(item) for item in items], total=len(items)
    )


@router.get("/starters", response_model=PersonalStarters)
async def my_personal_starters(service: SuggestionSvc, ctx: Auth) -> Any:
    """The first messages the nightly look wrote for the person in this organization."""
    return PersonalStarters(items=await service.starters(ctx))


@router.get("/your-day", response_model=YourDay | None)
async def my_day(service: SuggestionSvc, ctx: Auth) -> Any:
    """The latest private briefing with live source links. Reading never calls a model."""
    return await service.proactive.your_day(ctx)


@router.post("/your-day/read", status_code=204, response_model=None)
async def mark_day_read(generated_at: datetime, service: SuggestionSvc, ctx: Auth) -> Any:
    """Acknowledge this edition only. Leave its tasks and decisions untouched."""
    await service.proactive.read_day(ctx, generated_at)


@router.get("/briefing-preferences", response_model=BriefingPreferences)
async def my_briefing_preferences(service: SuggestionSvc, ctx: Auth) -> Any:
    """This person's table and discussion preferences in the current organization."""
    return await service.proactive.briefing_preferences(ctx)


@router.put("/briefing-preferences/tables/{table_id}", response_model=BriefingPreferences)
async def set_briefing_table(
    table_id: UUID, data: BriefingTableUpdate, service: SuggestionSvc, ctx: Auth
) -> Any:
    """Include or mute one table. This does not create, change or charge for a watch."""
    return await service.proactive.configure_briefing(ctx, table=(table_id, data.included))


@router.put("/briefing-preferences/agent", response_model=BriefingPreferences)
async def set_briefing_agent(data: BriefingAgentUpdate, service: SuggestionSvc, ctx: Auth) -> Any:
    """Choose a runnable agent for private replies. Null restores the starter agent."""
    return await service.proactive.configure_briefing(ctx, agent_id=data.agent_id)


@router.post("/{suggestion_id}/accept", response_model=SuggestionRead)
async def accept_suggestion(suggestion_id: UUID, service: SuggestionSvc, ctx: Auth) -> Any:
    """Take a suggestion: a profile update is saved, a role pack starts installing."""
    return await service.accept(ctx, suggestion_id)


@router.post("/{suggestion_id}/dismiss", response_model=SuggestionRead)
async def dismiss_suggestion(suggestion_id: UUID, service: SuggestionSvc, ctx: Auth) -> Any:
    """Decline a suggestion; the same one is not proposed again."""
    return await service.dismiss(ctx, suggestion_id)


@router.post("/{suggestion_id}/restore", response_model=SuggestionRead)
async def restore_suggestion(suggestion_id: UUID, service: SuggestionSvc, ctx: Auth) -> Any:
    """Bring back a dismissed suggestion, to answer again."""
    return await service.restore(ctx, suggestion_id)


@router.post("/findings", response_model=RoutineFindingReceipt, dependencies=[ASSISTANT])
async def publish_routine_finding(
    data: RoutineFindingPublish, service: OutcomeSvc, ctx: Auth
) -> Any:
    """Publish a finding for the owner of the caller's live routine run."""
    return await service.publish_finding(ctx, data)
