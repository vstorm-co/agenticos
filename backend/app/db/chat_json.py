"""Bind chat payloads to JSONB without PostgreSQL's unsupported NUL character."""

from sqlalchemy import Dialect, TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.operators import OperatorType
from sqlalchemy.types import TypeEngine

from app.core.exceptions import ValidationError


class ChatJsonKeyCollisionError(ValidationError):
    """Two JSON object keys would become the same key at bind time."""

    message = "Removing NUL characters would create a duplicate chat JSON key"


def _strip_nuls(value: object) -> object:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        cleaned: dict[object, object] = {}
        for key, item in value.items():
            cleaned_key = key.replace("\x00", "") if isinstance(key, str) else key
            if cleaned_key in cleaned:
                raise ChatJsonKeyCollisionError()
            cleaned[cleaned_key] = _strip_nuls(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_strip_nuls(item) for item in value]
    return value


class ChatJSONB(TypeDecorator[object]):
    """Normalize chat data before JSON serialization, leaving the input intact."""

    impl = JSONB
    cache_ok = True

    # SQLAlchemy derives cache keys from positional constructor parameters.
    def __init__(self, none_as_null: bool = False) -> None:
        self.none_as_null = none_as_null
        self.should_evaluate_none = not none_as_null
        super().__init__(none_as_null=none_as_null)

    def coerce_compared_value(self, op: OperatorType | None, value: object) -> TypeEngine[object]:
        # JSONB handles comparison values and index operands with different types.
        return self.impl_instance.coerce_compared_value(op, value)

    def process_bind_param(self, value: object, dialect: Dialect) -> object:
        return _strip_nuls(value)
