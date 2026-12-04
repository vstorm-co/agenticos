"""Bind Matrix identities to the configured homeserver that asserts them."""

from typing import TYPE_CHECKING, TypedDict

from app.core.matrix_ids import canonical_matrix_server as canonical_matrix_server

if TYPE_CHECKING:
    from app.db.models.channel_bot import ChannelBot


class IdentityScope(TypedDict, total=False):
    server_url: str


def identity_scope(bot: ChannelBot) -> IdentityScope:
    """Repository selectors derived from a trusted bot row, never the sender."""
    if bot.platform != "matrix":
        return {}
    return {"server_url": canonical_matrix_server(bot.api_base_url)}
