"""The Dropbox app secret: its shapes, its refusals and what it never shows."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import (
    DropboxAppSecret,
    SecretKind,
    describe_kinds,
    seal_secret,
    unseal_kind,
)
from app.core.vault import VaultScope

pytestmark = pytest.mark.security

REFRESH_TOKEN = "r" * 64
APP_SECRET = "s3cretvalue12345"


def _secret(**overrides: object) -> DropboxAppSecret:
    fields: dict[str, object] = {
        "app_key": "abcd1234efgh567",
        "app_secret": APP_SECRET,
        "refresh_token": REFRESH_TOKEN,
    }
    fields.update(overrides)
    return DropboxAppSecret.model_validate(fields)


def test_a_pasted_secret_has_no_account_id_and_hints_the_app_key_tail() -> None:
    value = _secret()

    assert value.kind is SecretKind.DROPBOX_APP
    assert value.account_id is None
    assert value.hint == "h567"


def test_the_round_trip_seals_every_field_and_binds_the_organization() -> None:
    scope = VaultScope.organization(uuid4())
    value = _secret(account_id="dbid:AAH4f99T0taONIb-OurWxbNQ6ywGRopQngc")

    sealed = seal_secret(value, scope=scope)

    assert REFRESH_TOKEN not in sealed.ciphertext
    assert APP_SECRET not in sealed.ciphertext
    assert sealed.hint == "h567"
    restored = unseal_kind(sealed.ciphertext, model=DropboxAppSecret, scope=scope)
    assert restored.refresh_token.get_secret_value() == REFRESH_TOKEN
    assert restored.account_id == value.account_id
    with pytest.raises(BadRequestError):
        unseal_kind(
            sealed.ciphertext, model=DropboxAppSecret, scope=VaultScope.organization(uuid4())
        )


def test_a_repr_and_a_dump_mask_both_secrets() -> None:
    value = _secret()

    text = repr(value) + str(value) + str(value.model_dump())
    assert REFRESH_TOKEN not in text
    assert APP_SECRET not in text


def test_an_access_token_is_refused_without_echoing_it() -> None:
    access_token = "sl.DISTINCTIVE-TOKEN-9876"

    with pytest.raises(ValidationError) as raised:
        _secret(refresh_token=access_token)

    # `str(ValidationError)` prints the offending input by design; what this
    # kind controls, and what reaches a response, is the error's own message.
    errors = raised.value.errors(include_input=False, include_url=False)
    assert "access token" in str(errors)
    assert "DISTINCTIVE-TOKEN" not in str(errors)


def test_no_token_has_a_maximum_length() -> None:
    value = _secret(app_secret="x" * 4000, refresh_token="y" * 4000)

    assert len(value.refresh_token.get_secret_value()) == 4000


@pytest.mark.parametrize(
    "field,value",
    [
        ("app_key", ""),
        ("app_key", "has space"),
        ("app_key", "a" * 65),
        ("app_secret", ""),
        ("refresh_token", ""),
        ("account_id", "AAH4f99T"),
        ("account_id", "dbid:"),
        ("account_id", "dbid:has space"),
    ],
)
def test_malformed_fields_are_refused(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        _secret(**{field: value})


def test_the_kind_is_offered_with_a_form_schema() -> None:
    info = next(entry for entry in describe_kinds() if entry.kind is SecretKind.DROPBOX_APP)

    assert info.name == "Dropbox app"
    assert set(info.json_schema["required"]) == {"app_key", "app_secret", "refresh_token"}
