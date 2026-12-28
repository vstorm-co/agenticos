"""Resolve presentation independently of resource permissions and agent behavior."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator
from app.core.chat_costs import chat_cost_policy
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.organization import OnboardingStep, OrganizationMember
from app.db.models.user import User
from app.repositories import (
    deployment_settings_repo,
    member_repo,
    onboarding_repo,
    organization_repo,
    user_repo,
)
from app.schemas.console_experience import (
    ChatHomeOverrides,
    ConsoleExperienceRead,
    ConsoleExperienceUpdate,
    OnboardingReminderOverrides,
    SidebarDesktopPromotionRead,
    SidebarOnboardingPromotionRead,
    SidebarPromotionClient,
    SidebarPromotionsRead,
    resolve_chat_costs,
    resolve_chat_home,
    resolve_onboarding_reminders,
)
from app.schemas.console_presentation import (
    ConsoleNotices,
    StoredConsolePreferences,
    StoredMemberConsolePreferences,
    StoredRoleConsole,
    resolve_console_presentation,
    stored_role_defaults,
)
from app.services.authz import PrincipalService
from app.services.onboarding import OnboardingService

# The order each setup asks its steps in, named by the step the server keeps.
# The personal one is the member conversation's (name, language, role, AI,
# task); a plan that skips a question finishes before the last count. The
# deployment's setup is one screen, so it has nothing to count.
SETUP_STEPS: dict[str, tuple[OnboardingStep, ...]] = {
    "organization": (
        "admin.workspace",
        "admin.identity",
        "admin.models",
        "admin.tools",
        "admin.team",
        "admin.organization",
    ),
    "personal": (
        "member.profile",
        "preferences.language",
        "member.welcome",
        "member.models",
        "member.task",
    ),
}


def setup_progress(scope: str, current_step: OnboardingStep | None) -> tuple[int, int] | None:
    """Steps before the last visited one, and the total; `None` when not countable.

    A visited step is not a finished one, so the step being shown is not counted
    as done. An older screen outside the order (a retired personal step) has no
    place in it and gets no count rather than a guessed one.
    """
    steps = SETUP_STEPS.get(scope)
    if steps is None:
        return None
    if current_step is None:
        return 0, len(steps)
    if current_step not in steps:
        return None
    return steps.index(current_step), len(steps)


class ConsoleExperienceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def sidebar_promotions(
        self, actor: User, organization_id: UUID | None, client: SidebarPromotionClient
    ) -> SidebarPromotionsRead:
        """Read cheap completion and invitation policy, without loading agents.

        Activity is read only when the personal card would otherwise show: a
        member who already chats in the organization has started, and the card
        would send them back to a start they have outgrown. Shared stages stay
        until they are finished, whatever the activity.
        """
        if not actor.is_active or current_impersonator() is not None:
            raise AuthorizationError(message="Console invitations require your own active account")
        now = datetime.now(UTC)
        deployment = await deployment_settings_repo.get(self.db)
        organization = None
        member = None
        if organization_id is not None:
            member = await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=actor.id
            )
            organization = await organization_repo.get_by_id(self.db, organization_id)
            if member is None or organization is None:
                raise NotFoundError(message="Organization membership not found")
        reminders = resolve_onboarding_reminders(
            deployment.onboarding_reminders_available if deployment else None,
            OnboardingReminderOverrides.model_validate(
                organization.onboarding_reminders or {} if organization else {}
            ),
            OnboardingReminderOverrides.model_validate(
                member.onboarding_reminders or {} if member else {}
            ),
        )
        items: list[SidebarOnboardingPromotionRead | SidebarDesktopPromotionRead] = []
        refresh: list[datetime] = []
        if reminders.effective.enabled:
            if member is None:
                if actor.is_app_admin and (
                    deployment is None or deployment.onboarding_completed_at is None
                ):
                    items.append(
                        SidebarOnboardingPromotionRead(
                            scope="deployment", snooze_days=reminders.effective.snooze_days
                        )
                    )
            else:
                assert organization is not None
                ctx = PrincipalService(self.db).from_request(
                    user=actor, membership=member, organization_id=organization.id
                )
                completed = onboarding_repo.effective_completed_at(
                    member, actor.onboarding_completed_at
                )
                snoozed = (
                    member.onboarding_dismissed_at + timedelta(days=reminders.effective.snooze_days)
                    if member.onboarding_dismissed_at is not None and completed is None
                    else None
                )
                if snoozed is not None and snoozed > now:
                    refresh.append(snoozed)
                scopes = OnboardingService(self.db)._scopes(
                    ctx, member, actor, organization, deployment, completed
                )
                active = next(
                    (
                        scope.scope
                        for scope in scopes
                        if scope.applicable
                        and not scope.completed
                        and (scope.scope != "personal" or snoozed is None or snoozed <= now)
                    ),
                    None,
                )
                if active == "personal" and await onboarding_repo.has_activity(
                    self.db, organization_id=organization.id, user_id=actor.id
                ):
                    active = None
                if active is not None:
                    progress = setup_progress(
                        active,
                        next(scope.current_step for scope in scopes if scope.scope == active),
                    )
                    items.append(
                        SidebarOnboardingPromotionRead(
                            scope=active,
                            snooze_days=reminders.effective.snooze_days,
                            steps_done=progress[0] if progress else None,
                            steps_total=progress[1] if progress else None,
                        )
                    )
        available = StoredConsolePreferences.model_validate(
            deployment.console_availability or {} if deployment else {}
        )
        notices = ConsoleNotices.model_validate(
            organization.console_notices or {} if organization else {}
        )
        personal = StoredConsolePreferences.model_validate(
            member.console_preferences or {} if member else {}
        )
        if client == "desktop-browser" and all(
            value is not False
            for value in (
                available.desktop_install_prompt,
                notices.desktop_install_prompt,
                personal.desktop_install_prompt,
            )
        ):
            snoozed_until = actor.desktop_install_snoozed_until
            if snoozed_until is not None and snoozed_until > now:
                refresh.append(snoozed_until)
            else:
                items.append(SidebarDesktopPromotionRead())
        return SidebarPromotionsRead(
            user_id=actor.id,
            organization_id=organization_id,
            server_time=now,
            refresh_at=min(refresh) if refresh else None,
            items=items,
        )

    async def dismiss_sidebar_desktop(
        self, actor: User, organization_id: UUID | None, client: SidebarPromotionClient
    ) -> SidebarPromotionsRead:
        """Snooze the account-wide invitation for fourteen server-clock days."""
        await self.sidebar_promotions(actor, organization_id, client)
        updated = await user_repo.set_desktop_install_snooze(
            self.db, user_id=actor.id, until=datetime.now(UTC) + timedelta(days=14)
        )
        if updated is None:
            raise NotFoundError(message="User not found")
        return await self.sidebar_promotions(updated, organization_id, client)

    async def _member(self, ctx: AuthContext) -> OrganizationMember:
        if ctx.is_anonymous or ctx.subject_is_publisher_fallback:
            raise AuthorizationError(
                message="Console preferences require a personal account", details={}
            )
        member = await member_repo.get_active(
            self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
        )
        if member is None:
            raise NotFoundError(message="Organization membership not found", details={})
        return member

    async def read(self, ctx: AuthContext) -> ConsoleExperienceRead:
        member = await self._member(ctx)
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None:
            raise NotFoundError(message="Organization not found", details={})
        deployment = await deployment_settings_repo.get(self.db)
        available = ChatHomeOverrides.model_validate(
            deployment.chat_home_available or {} if deployment else {}
        )
        defaults = ChatHomeOverrides.model_validate(organization.chat_home_defaults or {})
        preferences = ChatHomeOverrides.model_validate(member.chat_home_preferences or {})
        return ConsoleExperienceRead(
            presentation=resolve_console_presentation(
                StoredConsolePreferences.model_validate(
                    deployment.console_availability or {} if deployment else {}
                ),
                stored_role_defaults(organization.console_role_defaults).get(
                    member.role, StoredRoleConsole()
                ),
                ConsoleNotices.model_validate(organization.console_notices or {}),
                StoredMemberConsolePreferences.model_validate(member.console_preferences or {}),
            ),
            costs=resolve_chat_costs(
                deployment.chat_costs_available if deployment else None,
                chat_cost_policy(organization.chat_cost_visibility),
                member.chat_costs_visible,
                eligible=True,
                spend_privileged=PrincipalService.holds(ctx, Perm.BUDGETS_MANAGE)
                or PrincipalService.holds(ctx, Perm.RUNS_VIEW),
            ),
            reminders=resolve_onboarding_reminders(
                deployment.onboarding_reminders_available if deployment else None,
                OnboardingReminderOverrides.model_validate(organization.onboarding_reminders or {}),
                OnboardingReminderOverrides.model_validate(member.onboarding_reminders or {}),
            ),
            availability=resolve_chat_home(available, ChatHomeOverrides(), ChatHomeOverrides()),
            organization_defaults=defaults,
            preferences=preferences,
            effective=resolve_chat_home(available, defaults, preferences),
        )

    async def update(
        self, ctx: AuthContext, data: ConsoleExperienceUpdate
    ) -> ConsoleExperienceRead:
        member = await self._member(ctx)
        if not data.model_fields_set:
            raise BadRequestError(message="Nothing to change", details={})
        if "console" in data.model_fields_set:
            updated = await member_repo.set_console_presentation(
                self.db,
                organization_id=ctx.organization_id,
                user_id=member.user_id,
                changes=data.console.changes() if data.console is not None else None,
            )
            if updated is None:
                raise NotFoundError(message="Organization membership not found", details={})
        if "chat_costs" in data.model_fields_set:
            updated_member = await member_repo.set_chat_cost_preference(
                self.db,
                organization_id=ctx.organization_id,
                user_id=member.user_id,
                visible=data.chat_costs,
            )
            if updated_member is None:
                raise NotFoundError(message="Organization membership not found", details={})
        if "preferences" in data.model_fields_set:
            await member_repo.set_console_preferences(
                self.db,
                organization_id=ctx.organization_id,
                user_id=member.user_id,
                changes=data.preferences.changes() if data.preferences is not None else None,
            )
        if "reminders" in data.model_fields_set:
            await member_repo.set_onboarding_reminders(
                self.db,
                organization_id=ctx.organization_id,
                user_id=member.user_id,
                changes=data.reminders.changes() if data.reminders is not None else None,
            )
        return await self.read(ctx)
