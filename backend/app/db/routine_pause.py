"""When a routine stopped running, kept by the database rather than by each writer.

A routine or watch is turned off by a person, by its failure policy, by a source
change, by a withdrawn consent, by a lost creator and by bulk statements that never
load the row - about a dozen writers, several of them plain `UPDATE`s. A
`paused_at` each of them had to remember would drift the first time somebody added
another, so a row trigger sets it whenever `is_active` changes: to `now()` when the
row stops, to null when it runs again. Coming back from the archive restarts it as
well, since a restored routine is paused from that moment and not from before it
was put away. Housekeeping reads it as "paused since".

`0432_routine_archive.py` creates the same function and triggers for a migrated
database; the listeners below create them for a schema built from the models.
"""

from sqlalchemy import DDL, FromClause, event

_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION agenticos_track_paused_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_active THEN
        NEW.paused_at := NULL;
    ELSIF TG_OP = 'INSERT' OR OLD.is_active
        OR (OLD.archived_at IS NOT NULL AND NEW.archived_at IS NULL) THEN
        NEW.paused_at := now();
    END IF;
    RETURN NEW;
END
$$
"""
)


def track_paused_at(table: FromClause, name: str) -> None:
    """Keep `paused_at` in step with `is_active` on `name`, in a schema built from the models."""
    event.listen(table, "before_create", _FUNCTION)
    event.listen(
        table,
        "after_create",
        DDL(
            f"CREATE TRIGGER {name}_paused_at BEFORE INSERT OR UPDATE OF is_active, archived_at "
            f"ON {name} FOR EACH ROW EXECUTE FUNCTION agenticos_track_paused_at()"
        ),
    )


_SOURCE_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION agenticos_track_source_paused_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_active THEN
        NEW.paused_at := NULL;
    ELSIF TG_OP = 'INSERT' OR OLD.is_active THEN
        NEW.paused_at := now();
    END IF;
    RETURN NEW;
END
$$
"""
)


def track_source_paused_at(table: FromClause, name: str) -> None:
    """The same for a sync source, which has no archive to come back from."""
    event.listen(table, "before_create", _SOURCE_FUNCTION)
    event.listen(
        table,
        "after_create",
        DDL(
            f"CREATE TRIGGER {name}_paused_at BEFORE INSERT OR UPDATE OF is_active "
            f"ON {name} FOR EACH ROW EXECUTE FUNCTION agenticos_track_source_paused_at()"
        ),
    )
