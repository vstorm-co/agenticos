"""Rules an organization sets for single tools, over all of its agents."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.deps import Auth, ToolRuleChoiceSvc, ToolRuleReachSvc, ToolRuleSvc, require
from app.core.permissions import Perm
from app.schemas.tool_rules import (
    OrganizationToolRuleSpec,
    RuleToolSourceList,
    ToolRuleChange,
    ToolRuleCreate,
    ToolRuleList,
    ToolRulePreview,
    ToolRuleRead,
    ToolRuleUpdate,
)

router = APIRouter(dependencies=[Depends(require(Perm.TOOL_RULES_MANAGE))])


@router.get("", response_model=ToolRuleList)
async def list_tool_rules(service: ToolRuleSvc, ctx: Auth) -> Any:
    """Every rule of the organization, with what could not be checked about each."""
    return await service.list(ctx)


@router.get("/tools", response_model=RuleToolSourceList)
async def list_rule_tools(service: ToolRuleChoiceSvc, ctx: Auth) -> Any:
    """Every tool that a new rule can name, with the arguments its conditions can compare.

    The tools of an MCP server are those its connection listed when it was last tested. No
    server is asked now. Members' own connections are not in the list: a rule names their
    server by its catalog service.
    """
    return await service.list(ctx)


@router.post("", response_model=ToolRuleRead, status_code=status.HTTP_201_CREATED)
async def create_tool_rule(data: ToolRuleCreate, service: ToolRuleReachSvc, ctx: Auth) -> Any:
    """Ask a person about a tool's calls, or refuse them, in every agent.

    Work named in `keep` goes on without asking.
    """
    return await service.create(ctx, data)


@router.post("/preview", response_model=ToolRulePreview)
async def preview_new_tool_rule(
    data: OrganizationToolRuleSpec, service: ToolRuleReachSvc, ctx: Auth
) -> Any:
    """What runs with nobody asked today and a new rule would make ask, or refuse.

    Checks the rule as its save does, and writes nothing.
    """
    return await service.preview_new(ctx, data)


@router.post("/{rule_id}/preview", response_model=ToolRulePreview)
async def preview_tool_rule_change(
    rule_id: UUID, data: ToolRuleChange, service: ToolRuleReachSvc, ctx: Auth
) -> Any:
    """What runs with nobody asked today and a changed rule would make ask, or refuse.

    Checks the change as its save does, and writes nothing.
    """
    return await service.preview_change(ctx, rule_id, data)


@router.patch("/{rule_id}", response_model=ToolRuleRead)
async def update_tool_rule(
    rule_id: UUID, data: ToolRuleUpdate, service: ToolRuleReachSvc, ctx: Auth
) -> Any:
    """Change a rule. Every standing consent to it ends, and work named in `keep` gets new ones."""
    return await service.update(ctx, rule_id, data)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_tool_rule(rule_id: UUID, service: ToolRuleSvc, ctx: Auth) -> None:
    """Lift a rule, and the standing consents to it."""
    await service.delete(ctx, rule_id)
