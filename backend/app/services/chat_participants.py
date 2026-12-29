"""Who takes part in a console chat: the agents a person has brought into it.

A conversation is not had with one agent. The person brings another in with
`@`, and from then on it takes part: it may answer again, and the others may
pass the turn to it. Each answers as itself - its own instructions, tools and
memory - reading what the others said as theirs (`ConversationService._voices`).

The organization caps how many agents take part in one chat, and in one room,
whichever member asks them. The cap counts the agents invited by committed
prompts and those that already answered. Replies
can run concurrently once their agents have been admitted.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.pass_turn import Participant
from app.agents.system_agents import refuse_system_agent
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.db.models.agent import Agent
from app.repositories import agent_repo, conversation_repo, organization_repo
from app.services.agent_registry import AgentRegistryService
from app.services.authz import PrincipalService
from app.services.authz.types import Principal


class ChatParticipantService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _context(self, user_id: UUID, organization_id: UUID) -> Principal:
        """The person's current standing in the organization they chat in.

        Active membership via :meth:`PrincipalService.for_member`: a deactivated
        account keeps its row, and `others` runs mid-run, after the socket
        authenticated the person.
        """
        principal = await PrincipalService(self.db).for_member(
            organization_id=organization_id, user_id=user_id
        )
        ctx = principal
        if ctx is None:
            raise AuthorizationError(message="You are no longer a member of this organization")
        return ctx

    async def admit(
        self,
        *,
        user_id: UUID,
        organization_id: UUID,
        agent_ids: Sequence[UUID],
    ) -> list[Agent]:
        """The agents this member may run, checked in the order given.

        Raises:
            AuthorizationError: If the person is no longer a member.
            NotFoundError: If the person may not run one of them.
            SystemAgentRestrictedError: If one is an agent only the platform runs.
        """
        ctx = await self._context(user_id, organization_id)
        registry = AgentRegistryService(self.db)
        agents = [
            await registry.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
            for agent_id in dict.fromkeys(agent_ids)
        ]
        for agent in agents:
            refuse_system_agent(agent, action="a chat")
        return agents

    async def reserve(
        self, *, conversation_id: UUID, organization_id: UUID, agent_ids: Sequence[UUID]
    ) -> None:
        """Reserve seats for authorized agents in the prompt's transaction.

        The caller has already authorized the agents and the prompt. A refusal
        rolls back the prompt and leaves existing participants untouched.
        """
        conversation = await conversation_repo.lock_for_agent_admission(
            self.db, conversation_id=conversation_id, organization_id=organization_id
        )
        if conversation is None:
            raise NotFoundError(message="Conversation not found")
        taking_part = await agent_repo.existing_ids_locked(
            self.db, conversation.admitted_agent_ids, organization_id=organization_id
        )
        taking_part.update(await conversation_repo.answering_agents(self.db, conversation_id))
        joining = set(agent_ids) - taking_part
        if not joining:
            return

        organization = await organization_repo.get_by_id(self.db, organization_id)
        limit = 6 if organization is None else organization.max_agents_per_chat
        if len(taking_part) + len(joining) > limit:
            # A room is not started again for a fresh set of agents, as a chat is.
            advice = (
                "Ask one of the agents already here."
                if conversation.kind == "room"
                else "Start a new chat to bring in another."
            )
            noun = "room" if conversation.kind == "room" else "chat"
            raise BadRequestError(
                message=f"This {noun} can have {limit} agents at most. {advice}",
                details={"max_agents_per_chat": limit, "taking_part": len(taking_part)},
            )
        conversation.admitted_agent_ids = sorted(taking_part | joining)
        await self.db.flush()

    async def others(
        self, *, user_id: UUID, organization_id: UUID, conversation_id: UUID, answering: UUID
    ) -> list[Participant]:
        """Who `answering` may pass the turn to: the other agents taking part.

        Those that have answered in the chat, that this person may still run. An
        agent they can no longer run is left out rather than refused: it is not
        the one answering.
        """
        taking_part = await conversation_repo.answering_agents(self.db, conversation_id)
        if not any(agent_id != answering for agent_id in taking_part):
            return []
        ctx = await self._context(user_id, organization_id)
        registry = AgentRegistryService(self.db)
        participants: list[Participant] = []
        for agent_id in taking_part:
            if agent_id == answering:
                continue
            try:
                agent = await registry.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
            except NotFoundError:
                continue
            participants.append(
                Participant(
                    agent_id=agent.id,
                    name=agent.name,
                    slug=agent.slug,
                    description=agent.description,
                )
            )
        return participants
