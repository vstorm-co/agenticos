"""Bind Matrix identities to the configured homeserver that asserts them."""

from typing import TYPE_CHECKING, TypedDict

from app.core.config import settings
from app.core.matrix_ids import canonical_matrix_server as canonical_matrix_server
from app.core.matrix_ids import split_user_id

if TYPE_CHECKING:
    from app.db.models.channel_bot import ChannelBot
    from app.db.models.channel_identity import ChannelIdentity


class IdentityScope(TypedDict, total=False):
    server_url: str


def identity_scope(bot: ChannelBot) -> IdentityScope:
    """Repository selectors derived from a trusted bot row, never the sender."""
    if bot.platform != "matrix":
        return {}
    return {"server_url": canonical_matrix_server(bot.api_base_url)}


def unlink_holds_everywhere(identity: ChannelIdentity) -> bool:
    """Whether unlinking this identity also declines the account's vouch under other homeserver URLs.

    Only where the row belongs to the homeserver the operator maps for the
    account's server (`MATRIX_OIDC_HOMESERVERS`): any other homeserver can
    claim the same user id, and its unlink must not stop the real account's
    vouch.
    """
    if identity.platform != "matrix":
        return False
    sender = split_user_id(identity.platform_user_id)
    return (
        sender is not None
        and settings.MATRIX_OIDC_HOMESERVERS.get(sender[1]) == identity.server_url
    )
