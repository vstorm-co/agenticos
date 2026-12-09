"""Whether a member is in the console right now (#3902)."""

from typing import Literal
from uuid import UUID

from app.schemas.base import BaseSchema

MAX_PEOPLE = 100
"""How many people one `GET /presence` may ask about: a page of faces, not a directory
dump. The ids travel in the query string, and 100 of them (about 4.6 KB) stay inside
the 8 KB request line the shipped nginx accepts; 200 would be answered with a 414."""

PersonState = Literal["available", "offline"]
"""`available` while a console of theirs is open in this organization, `offline` five
minutes after the last one closed. Manual statuses (focus, away) and meetings join later."""


class PersonPresence(BaseSchema):
    user_id: UUID
    state: PersonState


class PersonPresenceList(BaseSchema):
    items: list[PersonPresence]
