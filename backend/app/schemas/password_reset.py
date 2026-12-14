"""Password-reset and magic-link request/confirm schemas."""

import re
from typing import Literal

from pydantic import EmailStr, Field, field_validator

from app.schemas.base import BaseSchema

# Where a magic link may land: a path on this deployment, and nothing else. A
# value with a scheme ("https://evil.example"), a protocol-relative one
# ("//evil.example"), a backslash variant ("/\evil.example", which browsers
# normalise to "//") or a control character ("/\t/evil.example", which the URL
# parser strips before parsing) would each turn the link into an open redirect -
# and this one is *signed into a token* and followed from an email, so it must
# not be storable in the first place. `frontend/src/lib/auth-landing.ts` refuses
# the same shapes again at the landing; this is what keeps them out of the token.
_SAFE_RETURN_PATH = re.compile(r"^/(?![/\\])[^\s\\\x00-\x1f\x7f]*$")


class PasswordResetRequest(BaseSchema):
    """Step 1 - user submits their email; we email a reset link.

    `return_to` is where the visitor was headed when they found they had forgotten
    the password - an invitation's pending landing, typically. The reset link
    carries it on, so signing in with the new password still ends there rather
    than on the default page with the invitation left behind.
    """

    email: EmailStr
    return_to: str | None = Field(default=None, max_length=512)

    @field_validator("return_to")
    @classmethod
    def _only_a_path_on_this_deployment(cls, value: str | None) -> str | None:
        if value is not None and not _SAFE_RETURN_PATH.match(value):
            raise ValueError("must be a path on this deployment, beginning with a single '/'")
        return value


class AdminPasswordResetRequest(BaseSchema):
    delivery: Literal["email", "link"]


class AdminPasswordResetRead(BaseSchema):
    reset_url: str | None = None


class PasswordResetConfirm(BaseSchema):
    """Step 2 - user clicks link, posts new password with token."""

    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)
    revoke_credentials: bool = Field(
        default=False,
        description=(
            "Also revoke everything that acts as the person without a session, in every "
            "organization, in the same request"
        ),
    )


class PasswordChangeRequest(BaseSchema):
    """A signed-in user changing their own password, proving the current one.

    `current_password` only has to be present; whether it is right is decided
    against the stored hash, not by its length. `new_password` takes the same
    bounds every other password field does.
    """

    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)
    revoke_credentials: bool = Field(
        default=False,
        description=(
            "Also revoke everything that acts as the person without a session, in every "
            "organization, in the same request"
        ),
    )


class StepUpRequest(BaseSchema):
    """A signed-in person typing their password again before a sensitive action."""

    password: str = Field(..., min_length=1, max_length=128)


class PasswordResetResponse(BaseSchema):
    """Symmetric response for both request + confirm to avoid email enumeration."""

    sent: bool = True
    message: str = "If an account exists for that email, you'll get a reset link shortly."


class PasswordResetConfirmResponse(BaseSchema):
    """Returned after a successful confirm - front-end then redirects to login."""

    success: bool = True
    message: str = "Password updated. You can now sign in."


class MagicLinkRequest(BaseSchema):
    """Email, and where the link should land.

    `return_to` is the path the visitor was headed to when they were asked to
    sign in. It travels *in the token* rather than in a session store, because a
    magic link is followed from an email: a different tab, often a different
    application, sometimes a different browser, where `sessionStorage` is empty
    by construction (#1214).
    """

    email: EmailStr
    return_to: str | None = Field(default=None, max_length=512)

    @field_validator("return_to")
    @classmethod
    def _only_a_path_on_this_deployment(cls, value: str | None) -> str | None:
        if value is not None and not _SAFE_RETURN_PATH.match(value):
            raise ValueError("must be a path on this deployment, beginning with a single '/'")
        return value


class MagicLinkVerifyRequest(BaseSchema):
    """Step 2 - user clicked email link, exchange token for session."""

    token: str = Field(..., min_length=10)
    current_refresh_token: str | None = Field(
        default=None,
        max_length=4096,
        description=(
            "The refresh token of a session already open in this browser, if any. A link "
            "that confirms the account's address keeps its password only when this names "
            "a live session of the same account signed in with that password"
        ),
    )


class EmailChangeConfirm(BaseSchema):
    """The link sent to an address a change was requested for (#1772).

    Unauthenticated, like the reset confirm beside it: the link is followed from
    the new address, which is routinely a different browser from the one that
    asked for the change. The token is the whole of the proof.
    """

    token: str = Field(..., min_length=10)


class EmailChangeCancel(BaseSchema):
    """The link the account's current address was sent to cancel a requested change.

    Unauthenticated, like the confirm: whoever asked for the change may hold the
    session, and the person reading the old address must still be able to stop it.
    """

    token: str = Field(..., min_length=10)


class EmailChangeCancelResponse(BaseSchema):
    """Returned once the requested change is cancelled."""

    success: bool = True
    message: str = "The email change was cancelled. The account keeps its current address."


class EmailChangeConfirmResponse(BaseSchema):
    """Returned after a successful confirm - the address is now the account's."""

    success: bool = True
    message: str = "Email address confirmed. It is now the address for this account."
