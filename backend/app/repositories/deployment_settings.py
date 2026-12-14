"""Data access for the deployment's single settings row (PostgreSQL async).

There is no tenant predicate here and deliberately no way to add one: the row
describes the installation, not an organization, and every caller is the same
caller. What the queries do carry is the singleton guarantee - the write is one
atomic `INSERT ... ON CONFLICT DO UPDATE` on the unique constraint, because a
read-then-insert races itself the moment two administrators save from two tabs
and the loser gets an `IntegrityError` no handler translates.
"""

from collections.abc import Collection
from typing import Any, Literal

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.credential import ModelProfile
from app.db.models.deployment_settings import (
    DEFAULT_FILE_TOTAL_MB,
    DEFAULT_SINGLE_FILE_MB,
    SIGNUP_CONSTRAINT,
    DeploymentSettings,
)


async def get(db: AsyncSession, *, for_update: bool = False) -> DeploymentSettings | None:
    """The settings row, or `None` when nothing has ever been configured.

    `None` is not an error. It is the state of every deployment before an
    administrator first saves, and it means "every built-in default" - which is
    why no read path here creates a row.
    """
    statement = select(DeploymentSettings).execution_options(populate_existing=True)
    if for_update:
        statement = statement.with_for_update()
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def file_limit_mb(
    db: AsyncSession, resource: Literal["project", "chat", "knowledge_base", "single"]
) -> int | None:
    """Resolve the same limits as the admin form, even before its first save.

    A chat inherits the project quota until explicitly overridden. Zero
    disables an aggregate quota and must survive the default resolution.
    """
    column = {
        "single": DeploymentSettings.max_single_file_mb,
        "project": DeploymentSettings.max_project_files_mb,
        "chat": func.coalesce(
            DeploymentSettings.max_chat_files_mb, DeploymentSettings.max_project_files_mb
        ),
        "knowledge_base": DeploymentSettings.max_knowledge_base_files_mb,
    }[resource]
    default = DEFAULT_SINGLE_FILE_MB if resource == "single" else DEFAULT_FILE_TOTAL_MB
    value = select(column).scalar_subquery()
    return await db.scalar(select(func.nullif(func.coalesce(value, default), 0)))


async def mfa_required(db: AsyncSession) -> bool:
    """Read the live policy without loading branding and other settings."""
    return (await db.scalar(select(DeploymentSettings.require_mfa))) is True


async def used_model_pricing_currencies(
    db: AsyncSession,
    currencies: Collection[str],
) -> set[str]:
    """Which candidate rates price models anywhere in this deployment.

    This administrator-level reference check deliberately crosses tenant
    boundaries: removing one deployment rate must not unprice another tenant.
    Legacy custom prices without a currency retain their USD meaning.
    """
    currency = func.coalesce(ModelProfile.custom_pricing["currency"].astext, "USD")
    result = await db.scalars(
        select(currency)
        .where(
            ModelProfile.custom_pricing.is_not(None),
            currency.in_(currencies),
        )
        .distinct()
    )
    return set(result.all())


async def upsert(db: AsyncSession, *, update_data: dict[str, Any]) -> DeploymentSettings:
    """Write the given columns, creating the row when there is none.

    `updated_at` is set explicitly: the model's `onupdate` fires on an ORM flush
    and this is a Core upsert, so without it a replaced logo would keep the
    version token its cache-busting URL is built from.

    `populate_existing` is load-bearing, and its absence was a real defect. When
    the session has already loaded this row - which `set_image` and `clear_image`
    both do, to find the file they are replacing - the identity map wins:
    `RETURNING` yields that same instance carrying its *old* attribute values, and
    so does any later `select` in the same session. The upload then answered
    `logo_version: null` for a logo it had just stored and was already serving the
    bytes of. No unit test could see it, because they all mock this module;
    `tests/integration/test_deployment_settings_row.py` is what holds it shut.
    """
    changes = dict(update_data)
    for column in ("chat_home_available", "console_availability"):
        if column in changes and changes[column] is not None:
            changes[column] = func.jsonb_strip_nulls(
                func.coalesce(getattr(DeploymentSettings, column), cast({}, JSONB)).op("||")(
                    cast(changes[column], JSONB)
                )
            )
    stmt = (
        insert(DeploymentSettings)
        .values(singleton=True, **update_data)
        .on_conflict_do_update(
            constraint=SIGNUP_CONSTRAINT,
            set_={**changes, "updated_at": func.now()},
        )
        .returning(DeploymentSettings)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one()


async def claim_vapid_key(
    db: AsyncSession, *, private_key: str, public_key: str, key_version: int
) -> DeploymentSettings:
    """Store a freshly made Web Push key unless one is already there, and
    answer with whichever key the row holds now.

    Two workers making the first push at once each generate a key; only the
    first write may land, because every browser subscription is bound to the
    public half and a second key would end all of them. Hence the condition on
    the update, and the read after it rather than trusting either caller's key.
    """
    values = {
        "vapid_private_key": private_key,
        "vapid_public_key": public_key,
        "vapid_key_version": key_version,
    }
    await db.execute(
        insert(DeploymentSettings)
        .values(singleton=True, **values)
        .on_conflict_do_update(
            constraint=SIGNUP_CONSTRAINT,
            set_=values,
            where=DeploymentSettings.vapid_private_key.is_(None),
        )
    )
    await db.flush()
    result = await db.execute(select(DeploymentSettings).execution_options(populate_existing=True))
    return result.scalar_one()
