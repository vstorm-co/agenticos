"""Provider credentials and model profiles - per organization.

Two tables because "which model" and "which key" are separate decisions that
change at different times. An organization rotates a key without touching the
agents that use it; it points an agent at a cheaper model without re-entering a
secret. Agent specs therefore reference a **model profile**, never a raw model
string or a global environment key.
"""

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ModelProfile(Base, TimestampMixin):
    """A selectable "model" in the UI: a provider, a model id and a key.

    This is the unit an agent spec references. Naming it ("Claude Sonnet (prod)")
    rather than storing `anthropic:claude-sonnet-4-6` in every spec means the
    organization can repoint or rekey every agent at once, and that a spec
    exported to git carries no secret and no infrastructure detail.
    """

    __tablename__ = "model_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    # The vault secret this model is keyed by. The newer of two paths: a
    # `credential` is the template's own store, and a `secret` is the one
    # people actually manage - picking "OpenRouter" in the vault is what makes
    # OpenRouter's models selectable. Exactly one of the two is set; the
    # resolver reads whichever it finds.
    secret_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organization_secrets.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Whether this profile runs with no key *on purpose*: a self-hosted model,
    # or an OpenAI-compatible gateway that authenticates nothing, saved with no
    # key. Stored because the key column cannot say it - `secret_id` is
    # `ON DELETE SET NULL`, so a profile whose key was deleted from the vault
    # and one that never had a key look the same there, and only the first is
    # broken (#2478). Written true when the profile is saved with no key and
    # false when it is saved with one; a deleted key leaves it false.
    runs_without_key: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Where to send the request, when it is not the provider's public API: a
    # gateway, a LiteLLM proxy, or a model server on the deployment's own
    # network. On the profile rather than on the secret because a secret says
    # what authenticates and this says where it is sent - the same key in front
    # of a staging proxy and a production one is two profiles, one secret.
    #
    # Only stored for providers whose SDK names an endpoint parameter
    # (`ProviderSpec.base_url_param`); the service refuses one for the rest
    # rather than accepting a value it would silently drop.
    base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Which API the requests go to, for a provider that serves more than one:
    # `chat` or `responses` on OpenAI's, `interactions` on Google's
    # (`ProviderSpec.apis`). Stored rather than
    # derived from `base_url` because the endpoint does not decide it - a
    # regional OpenAI endpoint serves Responses, a vLLM serves Chat - and
    # because a stored choice cannot move under a profile when the default does.
    # Null for every provider that serves one API.
    api: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Where the requests may run, for a provider that takes a region (Stav):
    # `eu`, `eea` or `global` (`ProviderSpec.regions`). Stored for the same
    # reason as `api`: a later change of default must not move a profile out of
    # the region it was saved in. Null for every provider without the choice.
    region: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # How many tokens this model accepts, as the provider's own listing said when
    # the profile was created. Recorded rather than resolved at run time because
    # the request path may not call a provider, and the alternative source is
    # wrong in the direction that breaks a run: `genai-prices` records 1M for
    # `anthropic:claude-sonnet-4-5` against a real 200K, and a `FallbackModel`'s
    # composite id resolves to nothing at all (#773).
    #
    # Null for a profile created before this existed, for a provider that
    # publishes no length, and for one whose listing could not be reached - all
    # three mean "not recorded", and the compaction capability falls back to
    # resolving the window itself.
    context_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_pricing: Mapped[dict[str, str | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # Model settings (temperature, max_tokens...) applied on every run.
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Ordered profile ids tried when the primary fails - becomes a FallbackModel.
    fallback_profile_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    # How each request tells the organization's own gateway which member it is
    # for (`app.schemas.model_profile.MemberAssertion`): the header, issuer,
    # subject, lifetime, what a run for nobody sends, and the vault id of the key
    # it is signed with - never the key. Null for a profile that asserts nobody,
    # which is every profile until one opts in.
    member_assertion: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "label", name="uq_model_profile_org_label"),
        CheckConstraint(
            "api IN ('chat', 'responses', 'decisions', 'interactions')",
            name="ck_model_profile_api",
        ),
        CheckConstraint("region IN ('eu', 'eea', 'global')", name="ck_model_profile_region"),
    )

    def __repr__(self) -> str:
        return f"<ModelProfile(org={self.organization_id}, {self.label} -> {self.model})>"
