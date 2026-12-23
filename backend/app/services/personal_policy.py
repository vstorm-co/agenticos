"""In-person and personal-consent conditions owned by the authorization engine.

Roles and grants alone cannot express these: standing consent to personal sources,
page data-sharing consent, and personal MCP delegation each need a person deciding
for themselves - a session, an explicit key scope, or neither.
"""

from typing import Literal
from uuid import UUID

from app.core.permissions import Perm, Scope
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Principal


def in_person(
    *,
    user_id: UUID | None,
    subject_is_publisher_fallback: bool,
    fired_as_creator: Literal["schedule", "event"] | None,
    routine_id: UUID | None,
    source_conversation_id: UUID | None,
    api_key_id: UUID | None,
    key_scopes: frozenset[Perm] | None,
    key_internal: bool,
    holds_personal_consent: bool,
) -> bool:
    """Whether the caller is the person themselves, deciding for themselves.

    A signed-in session, a key or MCP token issued for `personal:consent`, or the
    run credential of their own private chat. Not a background turn, publisher
    fallback, or ordinary key. Impersonation is checked separately
    (:func:`consenting`).
    """
    if (
        user_id is None
        or subject_is_publisher_fallback
        or fired_as_creator is not None
        or routine_id is not None
    ):
        return False
    if source_conversation_id is not None:
        return True
    if api_key_id is None:
        return key_scopes is None
    return not key_internal and key_scopes is not None and holds_personal_consent


def session_as_themselves(
    *,
    user_id: UUID | None,
    api_key_id: UUID | None,
    impersonator_id: UUID | None,
) -> bool:
    """Whether a person is signed in as themselves with no key and no impersonation.

    Page data-sharing consent and similar standing decisions refuse every key -
    even one issued for `personal:consent`. A key carries its issuer for access
    and audit, but cannot give that consent.
    """
    return user_id is not None and api_key_id is None and impersonator_id is None


def delegates_personal_mcp(
    *,
    user_id: UUID | None,
    api_key_id: UUID | None,
    key_scopes: frozenset[Perm] | None,
    key_internal: bool,
    subject_is_publisher_fallback: bool,
    fired_as_creator: Literal["schedule", "event"] | None,
    routine_id: UUID | None,
    source_conversation_id: UUID | None,
    holds_mcp_personal_use: bool,
    key_allows_agents_run: bool,
) -> bool:
    """Whether an external credential explicitly delegates the issuer's MCP accounts.

    Opens no other personal state; never inherited by a platform run credential,
    publisher fallback, routine, or private-chat hint.
    """
    return (
        user_id is not None
        and api_key_id is not None
        and key_scopes is not None
        and not key_internal
        and not subject_is_publisher_fallback
        and fired_as_creator is None
        and routine_id is None
        and source_conversation_id is None
        and holds_mcp_personal_use
        and key_allows_agents_run
    )


def consenting(*, acts_in_person: bool, impersonator_id: UUID | None) -> bool:
    """Whether the caller may give standing personal consent right now.

    `acts_in_person` plus nobody impersonating them.
    """
    return acts_in_person and impersonator_id is None


def is_person(
    *,
    user_id: UUID | None,
    person_id: UUID | None,
    acts_in_person: bool,
    impersonator_id: UUID | None,
) -> bool:
    """Whether this caller is `person_id`, in person, and not impersonated.

    Used when letting a trigger run as its creator, or keeping that consent on
    publish (#2027).
    """
    return (
        person_id is not None
        and user_id == person_id
        and consenting(acts_in_person=acts_in_person, impersonator_id=impersonator_id)
    )


def may_confirm_page_data(
    *,
    as_themselves: bool,
    user_id: UUID | None,
    owner_user_id: UUID | None,
    artifacts_edit_scope: Scope,
) -> bool:
    """Whether the caller may confirm a page version's data (or grant `edit_data`).

    The owner, or `artifacts:edit` at scope `ALL` - each as themselves. A grant to
    edit the page is not enough.
    """
    if not as_themselves or user_id is None:
        return False
    return user_id == owner_user_id or artifacts_edit_scope is Scope.ALL


def in_person_for(ctx: Principal) -> bool:
    """Whether `ctx` is the person themselves, deciding for themselves."""
    return in_person(
        user_id=ctx.user_id,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        fired_as_creator=ctx.fired_as_creator,
        routine_id=ctx.routine_id,
        source_conversation_id=ctx.source_conversation_id,
        api_key_id=ctx.api_key_id,
        key_scopes=ctx.key_scopes,
        key_internal=ctx.key_internal,
        holds_personal_consent=PrincipalService.holds(ctx, Perm.PERSONAL_CONSENT),
    )


def as_themselves(ctx: Principal, *, impersonator_id: UUID | None = None) -> bool:
    """Whether `ctx` is a session the named person themselves may act in."""
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return session_as_themselves(
        user_id=ctx.user_id,
        api_key_id=ctx.api_key_id,
        impersonator_id=impersonator_id,
    )


def delegates_personal_mcp_for(ctx: Principal) -> bool:
    """Whether `ctx` may use delegated personal MCP."""
    return delegates_personal_mcp(
        user_id=ctx.user_id,
        api_key_id=ctx.api_key_id,
        key_scopes=ctx.key_scopes,
        key_internal=ctx.key_internal,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        fired_as_creator=ctx.fired_as_creator,
        routine_id=ctx.routine_id,
        source_conversation_id=ctx.source_conversation_id,
        holds_mcp_personal_use=PrincipalService.holds(ctx, Perm.MCP_PERSONAL_USE),
        key_allows_agents_run=PrincipalService.key_allows(ctx, Perm.AGENTS_RUN),
    )


def consenting_for(ctx: Principal, *, impersonator_id: UUID | None = None) -> bool:
    """Whether `ctx` may give standing personal consent."""
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return consenting(acts_in_person=in_person_for(ctx), impersonator_id=impersonator_id)


def is_person_for(
    ctx: Principal,
    person_id: UUID | None,
    *,
    impersonator_id: UUID | None = None,
) -> bool:
    """Whether `ctx` is `person_id` acting in person."""
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return is_person(
        user_id=ctx.user_id,
        person_id=person_id,
        acts_in_person=in_person_for(ctx),
        impersonator_id=impersonator_id,
    )


def may_confirm_page_data_for(ctx: Principal, *, owner_user_id: UUID | None) -> bool:
    """Whether `ctx` may confirm page data sharing for `owner_user_id`."""
    return may_confirm_page_data(
        as_themselves=as_themselves(ctx),
        user_id=ctx.user_id,
        owner_user_id=owner_user_id,
        artifacts_edit_scope=PrincipalService.scope_for(ctx, Perm.ARTIFACTS_EDIT),
    )
