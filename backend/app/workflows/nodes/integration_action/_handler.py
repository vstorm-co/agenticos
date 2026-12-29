"""Native product nodes call the capability's operation service as the run principal.

The operation is also a tool an agent may have, with the same arguments, so the
organization's rules about that tool hold here too: see `app.workflows.nodes._tool_rules`.
"""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tool_rules import RuleTarget, ToolSource
from app.core.exceptions import AppException
from app.core.permissions import AuthContext
from app.db.session import get_worker_db_context
from app.services.capability_contracts import tool_contracts
from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError
from app.workflows.nodes._tool_rules import Cleared, StepCall, clear, record, request


class IntegrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_name: str | None = Field(default=None, max_length=320, title="Account name")
    parameters: dict[str, str] = Field(default_factory=dict, title="Identifiers")
    query: dict[str, str] = Field(default_factory=dict, title="Query")
    body: dict[str, JsonValue] | None = Field(default=None, title="Request body")


class IntegrationOutput(BaseModel):
    result: dict[str, JsonValue]


def handler_for(
    product_id: str, operation_id: str
) -> Callable[[BaseModel | None, BaseModel | None], Awaitable[NodeResult]]:
    async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
        if not isinstance(config, AccountSelection) or not isinstance(node_input, IntegrationInput):
            return Failed(
                error=WorkflowError(
                    code="INTEGRATION_NOT_CONFIGURED",
                    message="Choose an account and operation input",
                )
            )
        current = context.current()
        if config.account == "personal" and current.public_origin:
            return Failed(
                error=WorkflowError(
                    code="INTEGRATION_NO_PERSON",
                    message="A public workflow cannot borrow its publisher's personal account",
                    bypassable=False,
                )
            )
        async with get_worker_db_context() as db:
            call = await _step_call(product_id, operation_id, node_input)
            cleared = await clear(
                db, call, ask=lambda ruled: request(db, call, required_by_org=ruled)
            )
            if not isinstance(cleared, Cleared):
                return cleared
            await record(db, call, cleared)
        try:
            async with get_worker_db_context() as db:
                result = await IntegrationService(db).run(
                    product_id,
                    operation_id,
                    config,
                    organization_id=current.auth.organization_id,
                    person_id=current.auth.user_id,
                    parameters=node_input.parameters,
                    query=node_input.query,
                    body=node_input.body,
                    workflow_run_id=current.workflow_run_id,
                    account_name=node_input.account_name,
                )
            return Completed(output=IntegrationOutput(result=result))
        except AppException as exc:
            return Failed(error=WorkflowError(code=exc.code, message=exc.message, bypassable=False))

    return handle


async def _step_call(product_id: str, operation_id: str, node_input: IntegrationInput) -> StepCall:
    tool = f"{product_id}_{operation_id}"
    contract = (await tool_contracts()).get(product_id, {}).get(tool)
    arguments = node_input.model_dump(mode="json", exclude_defaults=True)
    return StepCall(
        target=RuleTarget(ToolSource("capability", capability_id=product_id), tool),
        title=f"Call {operation_id} on {PRODUCTS[product_id].name}?"[:200],
        shown=arguments,
        sent=arguments,
        parameters=None if contract is None else contract.parameters,
        rejected="INTEGRATION_CALL_REJECTED",
    )


def check_for(
    product_id: str,
    operation_id: str,
) -> Callable[[AsyncSession, AuthContext, BaseModel], Awaitable[list[tuple[str, str]]]]:
    async def check(
        db: AsyncSession, auth: AuthContext, config: BaseModel
    ) -> list[tuple[str, str]]:
        if not isinstance(config, AccountSelection):
            return [("account", "Choose an integration account")]
        try:
            product = PRODUCTS[product_id]
            accounts = await IntegrationService(db).binding_accounts(product, config, auth)
            operation = next(op for op in product.operations if op.id == operation_id)
            for account in accounts:
                IntegrationService.check_operation_scopes(account, product, operation)
        except AppException as exc:
            return [("account", exc.message)]
        return []

    return check
