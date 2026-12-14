"""The refusals a table operation can end in, each with its own code.

A client building on these (the public API, a workflow node) branches on `code`,
so every outcome the issue names has one: a revision conflict, an invalid value,
an archived column or table, a schema conflict, a reused idempotency key. The
messages are written for the person reading them; `details` carries the ids and
numbers a program needs and never a row or the caller's own values.
"""

from collections.abc import Mapping
from typing import Any, Literal
from uuid import UUID

from app.core.exceptions import AppException, ValidationError
from app.core.field_errors import field_details, named_field_problems


class InvalidRecordError(ValidationError):
    """A value does not fit its column: wrong type, unknown column, null where forbidden (422)."""

    message = "The record does not match the table's schema"
    code = "INVALID_RECORD"

    def __init__(
        self, problems: list[tuple[str, str]], *, names: Mapping[str, str] | None = None
    ) -> None:
        """`names` reads a problem's field as its column's label in the message, the
        sentence a person sees; `details` keeps the field paths a program reads."""
        known = names or {}
        super().__init__(
            message="; ".join(
                f"{known.get(field, field)}: {message}" for field, message in problems
            ),
            details={"fields": named_field_problems(problems, root="")},
        )


class ArchivedColumnError(ValidationError):
    """A write named a column that has been archived (422)."""

    message = "The column is archived and cannot be written"
    code = "ARCHIVED_COLUMN"

    def __init__(self, column_id: str) -> None:
        text = "This column is archived, so it can no longer be written"
        super().__init__(
            message=text, details=field_details(f"values.{column_id}", text, column_id=column_id)
        )


class InvalidQueryError(ValidationError):
    """A filter, sort or page parameter cannot be answered (422)."""

    message = "The query is not valid for this table"
    code = "INVALID_QUERY"

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message=message, details=field_details(field, message))


class InvalidSchemaError(ValidationError):
    """A schema change is inconsistent: duplicate labels, a bad default, a changed type (422)."""

    message = "The schema change is not valid"
    code = "INVALID_SCHEMA"

    def __init__(self, field: str, message: str, **context: object) -> None:
        super().__init__(message=message, details=field_details(field, message, **context))


class RevisionConflictError(AppException):
    """The record changed since the caller read it (409). Nothing was written."""

    message = "The record was changed by someone else. Read it again and retry."
    code = "REVISION_CONFLICT"
    status_code = 409

    def __init__(self, *, record_id: UUID, expected_revision: int, current_revision: int) -> None:
        super().__init__(
            details={
                "record_id": record_id,
                "expected_revision": expected_revision,
                "current_revision": current_revision,
            }
        )


class RevisionRequiredError(AppException):
    """An upsert found the record but was not told which revision it is replacing (428)."""

    message = "The record already exists. Send expected_revision to update it."
    code = "REVISION_REQUIRED"
    status_code = 428

    def __init__(self, *, record_id: UUID, current_revision: int) -> None:
        super().__init__(
            details={"record_id": record_id, "current_revision": current_revision},
        )
        self.current_revision = current_revision
        """Typed, for a caller that retries against it rather than reading `details`."""


class SchemaVersionConflictError(AppException):
    """The schema changed since the caller read it (409). Nothing was written."""

    message = "The table's schema was changed by someone else. Read it again and retry."
    code = "SCHEMA_VERSION_CONFLICT"
    status_code = 409

    def __init__(self, *, expected_version: int, current_version: int) -> None:
        super().__init__(
            details={"expected_version": expected_version, "current_version": current_version}
        )


class LossesChangedError(AppException):
    """The values a type change would empty are not the ones its preview showed (409).

    Nothing was written. Someone wrote the column since the preview, so emptying
    what is there now would take values the person never saw; preview again.
    """

    message = (
        "The values this change would empty changed since you previewed it. "
        "Check the preview again before confirming."
    )
    code = "TYPE_CHANGE_LOSSES_CHANGED"
    status_code = 409

    def __init__(self, column_ids: list[str]) -> None:
        super().__init__(details={"columns": column_ids})


class SchemaDependencyError(AppException):
    """Something still depends on what the change would remove (409)."""

    message = "Other resources depend on this and must be changed first"
    code = "SCHEMA_DEPENDENCY"
    status_code = 409

    def __init__(self, dependents: list[dict[str, Any]]) -> None:
        super().__init__(details={"dependents": dependents})


class TableArchivedError(AppException):
    """A write was attempted on an archived table (409)."""

    message = "The table is archived and cannot be written to"
    code = "TABLE_ARCHIVED"
    status_code = 409

    def __init__(self, *, table_id: UUID) -> None:
        super().__init__(details={"table_id": table_id})


class IdempotencyKeyReuseError(ValidationError):
    """An operation key was reused for a different request (422)."""

    message = "This operation key was already used for a different request"
    code = "IDEMPOTENCY_KEY_REUSED"

    def __init__(self, *, operation: str) -> None:
        super().__init__(details={"operation": operation})


class IdempotencyResultPurgedError(AppException):
    """A legacy receipt's result was erased; its key still prevents a repeated write (409)."""

    code = "IDEMPOTENCY_RESULT_PURGED"
    status_code = 409

    def __init__(self, *, operation: str) -> None:
        super().__init__(
            message="The previous result was erased during an upgrade. Check the table before starting a new write.",
            details={"operation": operation},
        )


Quota = Literal["tables", "records", "record_bytes", "storage_bytes", "import_bytes"]
"""Which ceiling a write ran into. Stable: a client branches on it."""


class QuotaExceededError(AppException):
    """A write would take the organization past a storage limit (402).

    402 because this codebase already reads it as "a usage limit was reached"
    (`PaymentRequiredError`, and a spent budget): the caller cannot fix the request,
    only raise the deployment's setting or free something up. Nothing was written.
    `details` names the quota and its ceiling and never the content that was refused.
    """

    message = "This would exceed a storage limit"
    code = "QUOTA_EXCEEDED"
    status_code = 402

    def __init__(self, *, quota: Quota, limit: int, message: str) -> None:
        super().__init__(message=message, details={"quota": quota, "limit": limit})


class DeadlineReached(AppException):
    """A read ran out of the time its caller gave it before its next statement (503).

    Raised instead of starting a statement, never by cancelling one: with under a
    millisecond left there is no statement timeout worth setting, and `0` would mean
    none at all. Nothing was read past that point.
    """

    message = "The read ran out of time"
    code = "DEADLINE_REACHED"
    status_code = 503

    def __init__(self, *, remaining_ms: int) -> None:
        super().__init__(details={"remaining_ms": remaining_ms})
