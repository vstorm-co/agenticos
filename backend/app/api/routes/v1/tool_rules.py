"""Rules an organization sets for single tools, over all of its agents."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.deps import Auth, ToolRuleSvc, require
from app.core.permissions import Perm
from app.schemas.tool_rules import (
    OrganizationToolRuleSpec,
    ToolRuleList,
    ToolRuleRead,
    ToolRuleUpdate,
)

router = APIRouter(dependencies=[Depends(require(Perm.TOOL_RULES_MANAGE))])


@router.get("", response_model=ToolRuleList)
async def list_tool_rules(service: ToolRuleSvc, ctx: Auth) -> Any:
    """Every rule of the organization, with what could not be checked about each."""
    return await service.list(ctx)


@router.post("", response_model=ToolRuleRead, status_code=status.HTTP_201_CREATED)
async def create_tool_rule(data: OrganizationToolRuleSpec, service: ToolRuleSvc, ctx: Auth) -> Any:
    """Ask a person about a tool's calls, or refuse them, in every agent."""
    return await service.create(ctx, data)


@router.patch("/{rule_id}", response_model=ToolRuleRead)
async def update_tool_rule(
    rule_id: UUID, data: ToolRuleUpdate, service: ToolRuleSvc, ctx: Auth
) -> Any:
    """Change a rule. Every standing consent to it ends."""
    return await service.update(ctx, rule_id, data)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_tool_rule(rule_id: UUID, service: ToolRuleSvc, ctx: Auth) -> None:
    """Lift a rule, and the standing consents to it."""
    await service.delete(ctx, rule_id)
