"""Configured identity providers; names only, never their client credentials."""

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.core.config import Settings

BrandedSignInProvider = Literal["microsoft", "github"]
SignInProvider = Literal["google", "microsoft", "github", "oidc", "ldap", "kerberos"]


def branded_sign_in_configured(config: Settings, provider: BrandedSignInProvider) -> bool:
    if provider == "microsoft":
        return (
            config.MICROSOFT_TENANT_ID is not None
            and bool(config.MICROSOFT_CLIENT_ID)
            and bool(config.MICROSOFT_CLIENT_SECRET)
        )
    return bool(config.GITHUB_CLIENT_ID) and bool(config.GITHUB_CLIENT_SECRET)


def configured_sign_in_providers(config: Settings) -> list[SignInProvider]:
    providers: list[SignInProvider] = []
    if config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET:
        providers.append("google")
    if branded_sign_in_configured(config, "microsoft"):
        providers.append("microsoft")
    if branded_sign_in_configured(config, "github"):
        providers.append("github")
    if config.OIDC_ISSUER and config.OIDC_CLIENT_ID:
        providers.append("oidc")
    if config.LDAP_URL:
        providers.append("ldap")
        if config.KERBEROS_ENABLED:
            providers.append("kerberos")
    return providers
