"""Only usable deployment identity providers belong on the public sign-in page."""

from uuid import uuid4

import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.core.sign_in_methods import configured_sign_in_providers


@pytest.mark.parametrize(
    ("google_id", "google_secret", "oidc_issuer", "oidc_id", "ldap_url", "kerberos", "expected"),
    [
        ("", "", "", "", "", False, []),
        ("client", "", "", "", "", False, []),
        ("", "secret", "", "", "", False, []),
        ("client", "secret", "", "", "", False, ["google"]),
        ("", "", "https://id.example", "", "", False, []),
        ("", "", "", "client", "", False, []),
        ("", "", "https://id.example", "client", "", False, ["oidc"]),
        ("", "", "", "", "", True, []),
        ("", "", "", "", "ldaps://directory.example", False, ["ldap"]),
        (
            "client",
            "secret",
            "https://id.example",
            "oidc",
            "ldaps://directory.example",
            True,
            ["google", "oidc", "ldap", "kerberos"],
        ),
    ],
)
def test_only_configured_providers_are_offered(
    google_id: str,
    google_secret: str,
    oidc_issuer: str,
    oidc_id: str,
    ldap_url: str,
    kerberos: bool,
    expected: list[str],
) -> None:
    config = settings.model_copy(
        update={
            "GOOGLE_CLIENT_ID": google_id,
            "GOOGLE_CLIENT_SECRET": google_secret,
            "OIDC_ISSUER": oidc_issuer,
            "OIDC_CLIENT_ID": oidc_id,
            "LDAP_URL": ldap_url,
            "KERBEROS_ENABLED": kerberos,
            "MICROSOFT_TENANT_ID": None,
            "GITHUB_CLIENT_ID": "",
        }
    )
    assert configured_sign_in_providers(config) == expected


@pytest.mark.parametrize(
    ("has_tenant", "microsoft_id", "microsoft_secret", "github_id", "github_secret", "expected"),
    [
        (False, "ms-client", "ms-secret", "", "", []),
        (True, "", "ms-secret", "", "", []),
        (True, "ms-client", "", "", "", []),
        (True, "ms-client", "ms-secret", "", "", ["microsoft"]),
        (False, "", "", "gh-client", "", []),
        (False, "", "", "", "gh-secret", []),
        (False, "", "", "gh-client", "gh-secret", ["github"]),
        (True, "ms-client", "ms-secret", "gh-client", "gh-secret", ["microsoft", "github"]),
    ],
)
def test_branded_sign_in_requires_each_providers_configuration(
    has_tenant: bool,
    microsoft_id: str,
    microsoft_secret: str,
    github_id: str,
    github_secret: str,
    expected: list[str],
) -> None:
    config = settings.model_copy(
        update={
            "GOOGLE_CLIENT_ID": "",
            "OIDC_ISSUER": "",
            "LDAP_URL": "",
            "MICROSOFT_TENANT_ID": uuid4() if has_tenant else None,
            "MICROSOFT_CLIENT_ID": microsoft_id,
            "MICROSOFT_CLIENT_SECRET": SecretStr(microsoft_secret),
            "GITHUB_CLIENT_ID": github_id,
            "GITHUB_CLIENT_SECRET": SecretStr(github_secret),
        }
    )
    assert configured_sign_in_providers(config) == expected
