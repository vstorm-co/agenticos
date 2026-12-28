"""This deployment's own identity, access policy and notices.

One row for the whole installation, administered by whoever holds `is_app_admin`.
The service is thin on purpose - there is no tenant to scope and no grant to
resolve, because the subject of every method is the deployment itself - but three
of its decisions are load-bearing:

**A read never writes.** No row means "every built-in default", which is the state
of a deployment nobody has configured, so `branding()` answers from defaults rather
than creating a row to hold them. That matters because the public branding endpoint
is unauthenticated and reached on every cold page load: a read-through that created
a row would let a stranger provoke an `INSERT`.

**The API answers overrides, not effective values.** A null crosses the wire as a
null and the renderer resolves it against its own built-in - the frontend against
`APP_NAME` and `SITE`, this side against `settings.PROJECT_NAME`. One default per
renderer beats an effective value computed here and a second copy of the same
constant on the other side, and `effective_app_name` is the one place this side
resolves it.

**An image's bytes are ours and its path is never a caller's.** `set_image` writes
the storage key itself, from a filename it mints out of the validated content type.
The reasoning is `AgentEmbedService.set_page_logo`'s, whole: this file is served
from the origin the app runs on, and a stored name is what decides whether a
browser treats it as a picture or as a script.
"""

import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.field_errors import refused_field
from app.core.maintenance import publish as publish_maintenance
from app.core.permissions import CUSTOM_ROLE
from app.core.sign_in_methods import configured_sign_in_providers
from app.core.vault import VaultScope, current_key_version, seal
from app.db.models.deployment_settings import (
    DEFAULT_FILE_TOTAL_MB,
    DEFAULT_SINGLE_FILE_MB,
    DeploymentSettings,
)
from app.db.updates import writable
from app.repositories import (
    custom_role_repo,
    deployment_settings_repo,
    organization_repo,
    user_repo,
)
from app.schemas.console_experience import ChatHomeOverrides
from app.schemas.console_presentation import StoredConsolePreferences
from app.schemas.deployment_settings import (
    BrandingRead,
    DefaultOrganizationRole,
    DeploymentLimits,
    DeploymentSettingsRead,
    DeploymentSettingsUpdate,
    NoticeLevel,
    NoticeRead,
    SignupMode,
)
from app.schemas.push import ApnsKeyUpdate, ApnsRead
from app.services.apns import ApnsService, check_key
from app.services.currency import CurrencyService
from app.services.email.service import get_email_service
from app.services.file_storage import IMAGE_MIME_TYPES, MAX_AVATAR_SIZE, get_file_storage
from app.services.mfa import require_policy_editor
from app.services.notifications import NotificationService

logger = logging.getLogger(__name__)

ImageKind = Literal["logo", "favicon"]

_IMAGE_COLUMN: dict[ImageKind, str] = {"logo": "logo_path", "favicon": "favicon_path"}

# The organization's APNs key and whose it is, set and cleared together.
APNS_COLUMNS = (
    "apns_private_key",
    "apns_key_version",
    "apns_key_id",
    "apns_team_id",
    "apns_topic",
    "apns_sandbox",
)

_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
"""The extension minted for each accepted type. Keyed identically to
`IMAGE_MIME_TYPES`, which `set_image` checks against before reaching this - so the
lookup cannot miss, and there is one definition of "an image this platform accepts"
rather than a second one for branding.

SVG and ICO are deliberately absent. An SVG is a document that may carry script and
this file is served from the app's own origin; an ICO buys nothing a PNG favicon does
not already do in every browser this product supports.
"""

_STORAGE_KEY = "deployment"
"""The directory these two files live under.

A constant rather than an id, because there is one deployment. `save` keeps only
the last component of the name it is given, so this is the whole of the layout.
"""


class DeploymentSettingsService:
    """Read and write the installation's identity, in one row."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def branding(self) -> BrandingRead:
        """What any caller, signed in or not, may know about this deployment.

        Deliberately excludes the announcement: a banner is written for the people
        using the deployment - an upgrade window, an ops contact - and a stranger on
        the sign-in page has no part in it. `notice()` is that half, behind a session.
        """
        return _branding(await deployment_settings_repo.get(self.db))

    async def require_password_sign_in(self) -> None:
        """Refuse local account admission, including old recovery/email tokens."""
        if settings.AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED:
            return
        row = await deployment_settings_repo.get(self.db)
        if row is not None and row.password_sign_in_enabled is False:
            raise AuthorizationError(
                message="Use this deployment's identity provider to sign in",
                details={"reason": "password_sign_in_disabled"},
            )

    async def notice(self) -> NoticeRead:
        """What an open page has to keep asking: the banner, and whether we are shut.

        One read for both, because a client polling for an announcement is a client
        that also needs to hear about a maintenance window opened after its page
        was rendered - and two endpoints on two intervals would be two answers that
        can disagree about the same row.

        No row, or no announcement, still answers the maintenance half: the
        defaults are "nothing to say" rather than "nothing to report".
        """
        row = await deployment_settings_repo.get(self.db)
        if row is None:
            return NoticeRead()
        expired = (
            row.announcement_expires_at is not None
            and row.announcement_expires_at <= datetime.now(UTC)
        )
        return NoticeRead(
            message=None if expired else row.announcement or None,
            announcement_expires_at=None if expired else row.announcement_expires_at,
            level=_notice_level(row.announcement_level),
            maintenance_mode=row.maintenance_mode,
            maintenance_message=row.maintenance_message,
            maintenance_planned_end_at=row.maintenance_planned_end_at,
        )

    async def read(self) -> DeploymentSettingsRead:
        """The administrator's whole view, so one request fills one form."""
        row = await deployment_settings_repo.get(self.db)
        branding = _branding(row)
        branding.password_sign_in_enabled = row.password_sign_in_enabled if row else True
        return DeploymentSettingsRead(
            require_mfa=row.require_mfa is True if row else False,
            currency_settings=row.currency_settings if row else None,
            effective_currency_settings=CurrencyService.effective(row),
            environment_currency_settings=CurrencyService.environment(),
            **branding.model_dump(),
            password_sign_in_forced=settings.AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED,
            chat_costs_available=row.chat_costs_available if row else None,
            console_availability=StoredConsolePreferences.model_validate(row.console_availability)
            if row and row.console_availability is not None
            else None,
            chat_home_available=ChatHomeOverrides.model_validate(row.chat_home_available)
            if row and row.chat_home_available is not None
            else None,
            onboarding_reminders_available=row.onboarding_reminders_available if row else None,
            announcement_expires_at=row.announcement_expires_at if row else None,
            announcement=row.announcement if row else None,
            announcement_level=_notice_level(row.announcement_level) if row else "info",
            max_organizations_per_user=row.max_organizations_per_user if row else None,
            max_agents_per_organization=row.max_agents_per_organization if row else None,
            max_single_file_mb=row.max_single_file_mb
            if row and row.max_single_file_mb is not None
            else DEFAULT_SINGLE_FILE_MB,
            upload_ceiling_mb=settings.MAX_UPLOAD_SIZE_MB,
            chat_upload_ceiling_mb=settings.CHAT_MAX_UPLOAD_SIZE_MB,
            stored_workspace_bytes=settings.SANDBOX_STATE_MAX_BYTES,
            max_project_files_mb=row.max_project_files_mb
            if row and row.max_project_files_mb is not None
            else DEFAULT_FILE_TOTAL_MB,
            max_chat_files_mb=row.max_chat_files_mb if row else None,
            max_knowledge_base_files_mb=row.max_knowledge_base_files_mb
            if row and row.max_knowledge_base_files_mb is not None
            else DEFAULT_FILE_TOTAL_MB,
            notify_impersonated_users=row.notify_impersonated_users if row else False,
            email_confirmation_required=row.email_confirmation_required if row else False,
            personal_organizations=row.personal_organizations if row else True,
            default_organization_id=row.default_organization_id if row else None,
            default_organization_role=(
                _default_role(row.default_organization_role) if row else "member"
            ),
            default_organization_custom_role_id=(
                row.default_organization_custom_role_id if row else None
            ),
            dictation_compressed_audio=row.dictation_compressed_audio if row else False,
            updated_at=row.updated_at if row else None,
        )

    async def notifies_impersonated_users(self) -> bool:
        """Whether an impersonation emails its target, as whatever starts one reads it.

        No row is the unconfigured deployment, and the unconfigured answer is no:
        an upgrade must not start mailing people about a thing nobody turned on.
        """
        row = await deployment_settings_repo.get(self.db)
        return bool(row and row.notify_impersonated_users)

    async def accepts_compressed_dictation(self) -> bool:
        """Whether a dictation may be WebM, Ogg or MP4 rather than raw PCM alone (#1797).

        No row is the unconfigured deployment, and the unconfigured answer is
        no: raw PCM is the format whose length cannot lie, and accepting the
        others is a risk somebody has to have taken on the settings page.
        """
        row = await deployment_settings_repo.get(self.db)
        return bool(row and row.dictation_compressed_audio)

    async def limits(self) -> DeploymentLimits:
        """The two ceilings, as whatever creates the thing they bound reads them.

        Null for either is no ceiling, and an installation with no row at all is
        uncapped on both - which is what a self-hosted deployment for one company
        wants without opening the page.
        """
        row = await deployment_settings_repo.get(self.db)
        return DeploymentLimits(
            organizations_per_user=row.max_organizations_per_user if row else None,
            agents_per_organization=row.max_agents_per_organization if row else None,
        )

    async def _place_default_role(self, update_data: dict[str, Any]) -> None:
        """Keep the default role consistent with the default organization.

        A custom role belongs to one organization, so it is checked against the
        organization new accounts will join - the one this request names, or the
        stored one. Choosing a built-in role clears the custom one, and moving the
        default organization returns a custom default role to `member` unless the
        request names one of the new organization's roles.
        """
        touched = {
            "default_organization_id",
            "default_organization_role",
            "default_organization_custom_role_id",
        } & update_data.keys()
        if not touched:
            return
        # A concurrent PATCH can move the default organization while a role is chosen.
        row = await deployment_settings_repo.get(self.db, for_update=True)
        organization_id = update_data.get(
            "default_organization_id", row.default_organization_id if row else None
        )
        role = update_data.get(
            "default_organization_role", row.default_organization_role if row else "member"
        )
        custom_role_id = update_data.get(
            "default_organization_custom_role_id",
            row.default_organization_custom_role_id if row else None,
        )
        if role != CUSTOM_ROLE:
            if custom_role_id is not None:
                update_data["default_organization_custom_role_id"] = None
            return
        moved = (
            row is not None
            and organization_id != row.default_organization_id
            and "default_organization_custom_role_id" not in update_data
        )
        if moved or organization_id is None or custom_role_id is None:
            if "default_organization_role" in update_data and not moved:
                raise refused_field(
                    "default_organization_custom_role_id",
                    "Choose one of the default organization's custom roles.",
                )
            update_data["default_organization_role"] = "member"
            update_data["default_organization_custom_role_id"] = None
            return
        custom = await custom_role_repo.get(
            self.db, custom_role_id, organization_id=organization_id
        )
        if custom is None:
            raise refused_field(
                "default_organization_custom_role_id",
                "Choose one of the default organization's custom roles.",
            )
        # PostgreSQL checks the proposed INSERT before ON CONFLICT updates the row.
        # Even a partial change must supply both halves of the custom-role constraint.
        update_data["default_organization_role"] = CUSTOM_ROLE
        update_data["default_organization_custom_role_id"] = custom.id

    async def new_account_placement(self) -> NewAccountPlacement:
        """Where an account created now starts: its own organization, the default one, or both.

        No row is the unconfigured deployment, which gives every account a
        personal organization and joins it to nothing else - what it did before
        either setting existed.
        """
        row = await deployment_settings_repo.get(self.db)
        if row is None:
            return NewAccountPlacement(personal=True, default_organization_id=None, role="member")
        return NewAccountPlacement(
            personal=row.personal_organizations,
            default_organization_id=row.default_organization_id,
            role=_default_role(row.default_organization_role),
            custom_role_id=row.default_organization_custom_role_id,
        )

    async def update(
        self, *, actor_user_id: UUID, data: DeploymentSettingsUpdate, mfa_verified: bool = False
    ) -> DeploymentSettingsRead:
        """Write the fields this request named, creating the row if there is none.

        `writable` is what decides which explicit `null` reaches the row: one for a
        nullable identity column is "give me the built-in back" and is kept, and one
        for `signup_mode` or `maintenance_mode` is the schema's "not provided"
        sentinel and is dropped rather than arriving as a `NOT NULL` violation (#637).

        Currency replacements, including a reset to environment defaults, cannot
        remove a rate used by a custom-priced profile. Existing USD receipts and
        persisted organization reporting quotes are never repriced by a rate edit.

        The audit entry names the fields, never their values: an announcement and a
        domain list are both operator text, and an audit row outlives the body it
        came from.
        """
        if data.require_mfa is not None:
            require_policy_editor(mfa_verified)
        update_data = writable(data, over=DeploymentSettings)
        if data.currency_settings is not None:
            update_data["currency_settings"] = data.currency_settings.model_dump(mode="json")
        if not update_data:
            raise BadRequestError(message="Nothing to change")
        if update_data.get("default_organization_id") is not None:
            await self._check_default_organization(update_data["default_organization_id"])
        await self._place_default_role(update_data)
        disables_local_sign_in = update_data.get("password_sign_in_enabled") is False
        if disables_local_sign_in and not configured_sign_in_providers(settings):
            raise refused_field(
                "password_sign_in_enabled",
                "Configure an identity provider before disabling local sign-in",
            )
        if "currency_settings" in data.model_fields_set:
            await CurrencyService(self.db).validate_settings(
                data.currency_settings or CurrencyService.environment()
            )
        enables_confirmation = data.email_confirmation_required is True
        # Compare with the policy that this transaction can actually replace.
        current = (
            await deployment_settings_repo.get(self.db, for_update=True)
            if enables_confirmation
            else None
        )
        needs_mail_check = enables_confirmation and (
            current is None or not current.email_confirmation_required
        )
        row = await deployment_settings_repo.upsert(self.db, update_data=update_data)
        # Check the resulting row under the upsert's lock. Two concurrent
        # requests may separately enable MFA and turn off local sign-in.
        if (
            (data.require_mfa is True or disables_local_sign_in)
            and row.require_mfa is True
            and row.password_sign_in_enabled is False
            and (
                "oidc" not in configured_sign_in_providers(settings)
                or not settings.OIDC_REQUIRED_ACR_VALUES.split()
            )
        ):
            raise refused_field(
                "password_sign_in_enabled" if disables_local_sign_in else "require_mfa",
                "Keep local sign-in enabled or configure verified OIDC MFA.",
            )
        if (
            (enables_confirmation or disables_local_sign_in)
            and row.email_confirmation_required
            and not row.password_sign_in_enabled
        ):
            raise refused_field(
                "email_confirmation_required"
                if enables_confirmation
                else "password_sign_in_enabled",
                "Keep local sign-in available so people can use the emailed sign-in link",
            )
        if needs_mail_check:
            await self._check_confirmation_mail(acting_admin_id=actor_user_id)
        # The middleware reads its verdict from a cache with a TTL, so a saved
        # change would otherwise take up to half a minute to close or reopen the
        # deployment - which an administrator experiences as a switch that did
        # nothing. Pushed from the row rather than from the request, because a
        # PATCH that touched only the name must not publish a stale `None`.
        #
        # After the commit, not before it: published eagerly, a request that then
        # failed - on the audit write, or on the commit itself - left Redis
        # advertising a state the database rolled back, for up to the TTL. A
        # failed disable reopened the deployment; a failed enable closed it while
        # answering an error. `spawn_after_commit` is what makes the cache unable
        # to run ahead of the truth, and the values are scalars, so nothing here
        # holds the session it waits on.
        spawn_after_commit(
            self.db,
            publish_maintenance(on=row.maintenance_mode, message=row.maintenance_message),
            name="deployment_maintenance_publish",
        )
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for the app admins' rows - the set `admin_delete`
        # takes first and the chain second (#1763).
        audience = await notifications.hold_configuration_audience()
        if "currency_settings" in data.model_fields_set:
            await CurrencyService(self.db).inherited_quotes(settings=CurrencyService.effective(row))
        entry = await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="deployment.settings_updated",
            target_type="deployment",
            details={"fields": sorted(update_data)},
        )
        await notifications.configuration_changed(entry, recipients=audience)
        return await self.read()

    async def set_apns_key(self, *, actor_user_id: UUID, data: ApnsKeyUpdate) -> ApnsRead:
        """Keep the organization's APNs key (#2097), sealed under the
        deployment's scope, replacing any before it. The audit entry says the
        push key changed, never what it is."""
        pem = data.private_key.get_secret_value().strip()
        check_key(pem)
        sealed = seal(pem, scope=VaultScope.deployment(), key_version=current_key_version())
        await deployment_settings_repo.upsert(
            self.db,
            update_data={
                "apns_private_key": sealed.ciphertext,
                "apns_key_version": sealed.key_version,
                "apns_key_id": data.key_id,
                "apns_team_id": data.team_id,
                "apns_topic": data.topic,
                "apns_sandbox": data.environment == "sandbox",
            },
        )
        await self._audit_fields(actor_user_id, ["apns"])
        return await ApnsService(self.db).read()

    async def clear_apns_key(self, *, actor_user_id: UUID) -> ApnsRead:
        """Stop pushing to iPhones. Their tokens stay, for a key set again."""
        await deployment_settings_repo.upsert(self.db, update_data=dict.fromkeys(APNS_COLUMNS))
        await self._audit_fields(actor_user_id, ["apns"])
        return ApnsRead(configured=False)

    async def _audit_fields(self, actor_user_id: UUID, fields: list[str]) -> None:
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it, as in `update`.
        audience = await notifications.hold_configuration_audience()
        entry = await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="deployment.settings_updated",
            target_type="deployment",
            details={"fields": fields},
        )
        await notifications.configuration_changed(entry, recipients=audience)

    async def _check_default_organization(self, organization_id: UUID) -> None:
        """Refuse an organization that does not exist, or one that is somebody's own.

        A personal organization belongs to the person who signed up with it, and
        joining every newcomer to it would make one colleague's private space the
        company's front door.
        """
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            raise BadRequestError(
                message="That organization does not exist",
                details={"default_organization_id": str(organization_id)},
            )
        if organization.is_personal:
            raise BadRequestError(
                message="A personal organization cannot be the default for new accounts",
                details={"default_organization_id": str(organization_id)},
            )

    async def set_image(
        self,
        *,
        actor_user_id: UUID,
        kind: ImageKind,
        file_data: bytes,
        content_type: str | None,
    ) -> DeploymentSettingsRead:
        """Store the wordmark or the favicon, and point the deployment at it.

        Raises:
            BadRequestError: For a file that is not an image this platform accepts,
                or one over the size limit.
        """
        if content_type not in IMAGE_MIME_TYPES:
            raise BadRequestError(message="Only JPEG, PNG, WebP, and GIF images are allowed")
        if len(file_data) > MAX_AVATAR_SIZE:
            raise BadRequestError(message="Image too large. Maximum 2MB.")

        column = _IMAGE_COLUMN[kind]
        row = await deployment_settings_repo.get(self.db)
        storage = get_file_storage()
        previous = getattr(row, column) if row else None
        # The name is minted from the type checked above, never taken from the
        # caller: `save` keeps whatever extension it is handed, and this file is
        # served from the origin the app itself runs on.
        path = await storage.save(_STORAGE_KEY, f"{kind}{_SUFFIX[content_type]}", file_data)
        await deployment_settings_repo.upsert(self.db, update_data={column: path})
        if previous:
            # After the commit, because a delete cannot be rolled back with the
            # row that authorised it: deleted eagerly, an audit write or a commit
            # that then failed restored `previous` as the active image and the
            # bytes it names were already gone - an error answered, and a
            # deployment pointing at a missing file. The replacement is left an
            # orphan on rollback instead, which is the harmless half of the trade.
            spawn_after_commit(self.db, _delete_quietly(previous), name="deployment_image_replaced")
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for the app admins' rows - the set `admin_delete`
        # takes first and the chain second (#1763).
        audience = await notifications.hold_configuration_audience()
        entry = await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="deployment.settings_updated",
            target_type="deployment",
            details={"fields": [column]},
        )
        await notifications.configuration_changed(entry, recipients=audience)
        return await self.read()

    async def clear_image(self, *, actor_user_id: UUID, kind: ImageKind) -> DeploymentSettingsRead:
        """Drop the uploaded image, returning the deployment to the built-in mark.

        Idempotent: clearing when nothing is stored is the end state already, so it
        answers the current settings rather than reporting a missing file the caller
        does not care about.
        """
        column = _IMAGE_COLUMN[kind]
        row = await deployment_settings_repo.get(self.db)
        previous = getattr(row, column) if row else None
        if previous is None:
            return await self.read()
        await deployment_settings_repo.upsert(self.db, update_data={column: None})
        spawn_after_commit(self.db, _delete_quietly(previous), name="deployment_image_cleared")
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for the app admins' rows - the set `admin_delete`
        # takes first and the chain second (#1763).
        audience = await notifications.hold_configuration_audience()
        entry = await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="deployment.settings_updated",
            target_type="deployment",
            details={"fields": [column]},
        )
        await notifications.configuration_changed(entry, recipients=audience)
        return await self.read()

    async def image_path(self, kind: ImageKind) -> str | None:
        """The storage key of the stored image, for the route that serves it."""
        row = await deployment_settings_repo.get(self.db)
        if row is None:
            return None
        path: str | None = getattr(row, _IMAGE_COLUMN[kind])
        return path

    async def _check_confirmation_mail(self, *, acting_admin_id: UUID) -> None:
        """Require the configured relay to accept a test before enabling the policy."""
        mail = get_email_service()
        if not mail.delivers:
            raise refused_field(
                "email_confirmation_required",
                "Configure email delivery before requiring confirmed addresses",
            )
        admin = await user_repo.get_by_id(self.db, acting_admin_id)
        if admin is None:
            raise AuthorizationError(message="The administrator account no longer exists")
        sent = await mail.send_security_notice(
            to=admin.email,
            name=admin.full_name or admin.email,
            headline="Test email for address confirmation",
            what_happened=(
                "This message checks the deployment's mail relay before it requires confirmed "
                "addresses. It does not contain a sign-in link."
            ),
            settings_url=f"{settings.FRONTEND_URL.rstrip('/')}/admin/settings",
            app_name=await self.effective_app_name(),
        )
        if not sent.accepted:
            raise refused_field(
                "email_confirmation_required",
                "The mail relay did not accept the test message. Check the email configuration",
            )

    async def effective_app_name(self) -> str:
        """What this deployment calls itself, for the text the backend sends itself.

        The one place this side resolves the default, so an email cannot greet
        somebody in the name of a product the console stopped showing. Its built-in
        is `settings.PROJECT_NAME`, and `tests/test_deployment_branding.py` pins that
        equal to the frontend's `APP_NAME`.
        """
        return await self.app_name_or(settings.PROJECT_NAME)

    async def app_name_or(self, built_in: str) -> str:
        """The name an operator gave this deployment, or `built_in` when none was given.

        For a place that names the product with its own built-in rather than the
        lowercase `PROJECT_NAME` - the starter agent, the platform's MCP server, a
        channel's approval prompt - so a deployment that never set a name keeps
        reading exactly as it did, and a renamed one reads as itself everywhere.
        """
        row = await deployment_settings_repo.get(self.db)
        return (row.app_name if row else None) or built_in


async def _delete_quietly(path: str) -> None:
    """Remove a file the settings row no longer points at, failing quietly.

    A replaced or cleared picture is unreachable the moment the row stops naming
    it, so the delete is housekeeping: worth attempting, never worth turning into
    an error somebody has to act on. It runs after the commit, where there is no
    response left to fail.
    """
    with contextlib.suppress(Exception):
        await get_file_storage().delete(path)


def _branding(row: DeploymentSettings | None) -> BrandingRead:
    """The public shape of a row, or of no row at all.

    No row means every default, so the empty model *is* the answer - there is
    nothing to create and nothing to fall back through.
    """
    if row is None:
        return BrandingRead(sign_in_providers=configured_sign_in_providers(settings))
    return BrandingRead(
        app_name=row.app_name,
        tagline=row.tagline,
        description=row.description,
        logo_version=_image_version("logo", row),
        favicon_version=_image_version("favicon", row),
        footer_text=row.footer_text,
        terms_url=row.terms_url,
        privacy_url=row.privacy_url,
        password_sign_in_enabled=settings.AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED
        or row.password_sign_in_enabled,
        sign_in_providers=configured_sign_in_providers(settings),
        signup_mode=_signup_mode(row.signup_mode),
        allowed_email_domains=list(row.allowed_email_domains),
        maintenance_mode=row.maintenance_mode,
        maintenance_message=row.maintenance_message,
        maintenance_planned_end_at=row.maintenance_planned_end_at,
    )


def _image_version(kind: ImageKind, row: DeploymentSettings) -> int | None:
    """When the stored image was last written, or `None` when there is none.

    The row's `updated_at`, falling back to `created_at`: a Core upsert that inserts
    leaves `updated_at` null, so without the fallback every image on a freshly
    created row would be served under the same token. That token is the only reason
    a replaced image ever appears - the address is constant and the bytes carry a
    year of `immutable` - so one that does not move is an upload that looks failed.

    In **microseconds**, which is the column's own resolution and not decoration:
    truncated to a second, replacing a logo twice within the same second minted the
    same token for both, and a client holding the first went on showing it for a
    year against a replacement that had certainly succeeded. `now()` is the
    transaction's timestamp and these are separate transactions, so the two differ.
    """
    if getattr(row, _IMAGE_COLUMN[kind]) is None:
        return None
    written = row.updated_at or row.created_at
    return int(written.timestamp() * 1_000_000)


_SIGNUP_MODES: dict[str, SignupMode] = {
    "open": "open",
    "invite_only": "invite_only",
    "closed": "closed",
}

_NOTICE_LEVELS: dict[str, NoticeLevel] = {
    "info": "info",
    "warning": "warning",
    "critical": "critical",
}


_DEFAULT_ROLES: dict[str, DefaultOrganizationRole] = {
    "admin": "admin",
    "builder": "builder",
    "operator": "operator",
    "member": "member",
    "viewer": "viewer",
    "custom": "custom",
}


@dataclass(frozen=True, slots=True)
class NewAccountPlacement:
    """Where a new account starts. See `DeploymentSettingsService.new_account_placement`."""

    personal: bool
    default_organization_id: UUID | None
    role: DefaultOrganizationRole
    custom_role_id: UUID | None = None


def _signup_mode(stored: str) -> SignupMode:
    """The stored mode, narrowed to the three the API publishes.

    A column holds text and a `Literal` is a promise about it, so an unrecognised
    value - a hand-edited row, a mode removed in a later version - reads as `open`
    rather than failing the response model. `open` is the safe direction: the
    alternative refuses every registration on a deployment whose administrator never
    asked for that, and that refusal has no page to explain itself on.
    """
    return _SIGNUP_MODES.get(stored, "open")


def _notice_level(stored: str) -> NoticeLevel:
    """The stored level, narrowed the same way. An unknown level draws as `info`."""
    return _NOTICE_LEVELS.get(stored, "info")


def _default_role(stored: str) -> DefaultOrganizationRole:
    """The stored role, narrowed. An unknown one - `owner` written by hand - joins as `member`."""
    return _DEFAULT_ROLES.get(stored, "member")
