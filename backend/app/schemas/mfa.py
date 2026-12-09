"""Account MFA and a pending first-factor sign-in."""

from typing import Annotated, Literal

from pydantic import Field, SecretStr, StringConstraints, field_serializer

from app.schemas.base import BaseSchema
from app.schemas.token import Token

MfaMethod = Literal["totp", "oidc"]
MfaFactor = Literal["totp", "recovery"]
MFA_METHODS: frozenset[str] = frozenset({"totp", "oidc"})

Handle = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
Code = Annotated[SecretStr, Field(min_length=6, max_length=36)]


class MfaStatus(BaseSchema):
    available: bool
    enabled: bool


class MfaPassword(BaseSchema):
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class TotpEnrollment(BaseSchema):
    enrollment: Handle
    provisioning_uri: SecretStr
    manual_key: SecretStr

    @field_serializer("provisioning_uri", "manual_key", when_used="json")
    def reveal_enrollment(self, value: SecretStr) -> str:
        return value.get_secret_value()


class TotpConfirm(BaseSchema):
    enrollment: Handle
    code: Code


class TotpDisable(MfaPassword):
    code: Code


class MfaRequired(BaseSchema):
    mfa_required: Literal[True] = True
    challenge: Handle


class MfaVerify(BaseSchema):
    challenge: Handle
    code: Code


class TotpRecoveryCodes(BaseSchema):
    recovery_codes: list[SecretStr]

    @field_serializer("recovery_codes", when_used="json")
    def reveal_codes(self, value: list[SecretStr]) -> list[str]:
        return [code.get_secret_value() for code in value]


class TotpEnabled(Token, TotpRecoveryCodes):
    """A bearer session and the recovery codes issued during enrollment."""
