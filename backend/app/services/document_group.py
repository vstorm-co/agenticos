"""Which files of a knowledge base are editions of one document: preview, save, list."""

import hashlib
import hmac
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import pairwise
from statistics import median
from typing import Self
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext
from app.core.security import create_grouping_token, verify_special_token
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.rag_document import EditionDecision
from app.repositories import knowledge_base_repo, organization_repo, rag_document_group_repo
from app.repositories.rag_document_group import EditionFile, Place
from app.schemas.document_group import (
    EditionChange,
    EditionNote,
    EditionOverview,
    EditionQuery,
    FilePreview,
    GroupChange,
    GroupingChange,
    GroupingPreview,
    GroupingSave,
    GroupingTotals,
    GroupPreview,
)
from app.services.collection_access import refuse_archived
from app.services.knowledge_base import KnowledgeBaseService
from app.services.rag.edition_names import EditionPattern, ParsedName, PatternReader
from app.services.rag.editions import (
    GroupedFile,
    default_label,
    name_key,
    older_editions,
    without_ending,
)

GROUPING_TOKEN_TTL = timedelta(minutes=30)
"""How long after a preview its change may still be saved."""

_TOKEN_TYPE = "document_grouping"
_TOKEN_PURPOSE = "kb_editions"
_UNMATCHED_SHOWN = 200
_AUDITED_NAMES = 50
_WORDS = re.compile(r"[^\W\d_]+")


@dataclass
class _Grouping:
    """Where every file of one base stands, and what its documents are called."""

    files: dict[UUID, EditionFile]
    names: dict[UUID, str]
    places: dict[UUID, Place]
    """Only the files somebody or a pattern has decided about."""

    @classmethod
    def stored(cls, files: Iterable[EditionFile], names: Mapping[UUID, str]) -> Self:
        by_id = {file.id: file for file in files}
        return cls(
            files=by_id,
            names=dict(names),
            places={
                file.id: Place(
                    file.group_id, file.label, file.position, file.decided_by, file.is_duplicate
                )
                for file in by_id.values()
                if file.decided_by is not None
            },
        )

    def members(self) -> dict[UUID, list[tuple[EditionFile, Place]]]:
        """Each document's files, oldest edition first."""
        members: dict[UUID, list[tuple[EditionFile, Place]]] = defaultdict(list)
        for file_id, place in self.places.items():
            if place.group_id is not None:
                members[place.group_id].append((self.files[file_id], place))
        for files in members.values():
            files.sort(key=lambda member: (member[1].position or 0, member[0].filename.casefold()))
        return members

    def left_out(self) -> set[str]:
        """The stored documents a normal search leaves out, decided as the search does."""
        return {
            edition.document_id
            for edition in older_editions(
                GroupedFile(
                    vector_document_id=file.vector_document_id,
                    group_id=group_id,
                    group_name=self.names[group_id],
                    label=place.label or "",
                    position=place.position or 0,
                    filename=file.filename,
                    source_path=file.source_path,
                    added_at=file.added_at,
                    is_duplicate=place.is_duplicate,
                )
                for group_id, files in self.members().items()
                for file, place in files
                if file.vector_document_id is not None
            )
        }

    def undecided(self) -> list[EditionFile]:
        """Indexed files in no document that nobody has decided about."""
        return [
            file
            for file in self.files.values()
            if file.id not in self.places and file.vector_document_id is not None
        ]


class _Shelf:
    """A base's documents, and where a name pattern puts one more file among them.

    The one rule a preview proposes by and a new file is placed by. It only ever
    adds: no file it finds is moved past another, renamed or taken out. What it
    cannot place without a guess it leaves where it is, which is searched.
    """

    def __init__(self, grouping: _Grouping, patterns: Sequence[EditionPattern]) -> None:
        self.grouping = grouping
        self.names = PatternReader(patterns)
        self.touched: set[UUID] = set()
        self._members: dict[UUID, set[UUID]] = defaultdict(set)
        self._by_key: dict[tuple[str, ...], set[UUID]] = defaultdict(set)
        self._names = {name_key(name) for name in grouping.names.values()}
        for file_id, place in grouping.places.items():
            if place.group_id is not None:
                self._join(place.group_id, grouping.files[file_id])

    def _join(self, group_id: UUID, file: EditionFile) -> None:
        self._members[group_id].add(file.id)
        if (parsed := self.names.parse(file.filename)) is not None:
            self._by_key[parsed.key].add(group_id)

    def add_all(self, files: Iterable[EditionFile]) -> None:
        """Place what can be placed, the newest first, so it is what names a document."""
        fitting = [(p, file) for file in files if (p := self.names.parse(file.filename))]
        fitting.sort(key=lambda each: (each[0].key, each[0].rank, each[1].filename), reverse=True)
        for parsed, file in fitting:
            self._add(file, parsed)

    def _add(self, file: EditionFile, parsed: ParsedName) -> None:
        """Place one file, or leave it for a person.

        Left: a document found twice, a name another document has, or a place that
        is not clear.
        """
        found = self._by_key.get(parsed.key, set())
        if len(found) > 1:
            return
        if found:
            (group_id,) = found
            position = self._position(group_id, parsed)
            if position is None:
                return
        else:
            if name_key(parsed.name) in self._names:
                return
            group_id, position = uuid4(), 1
            self.grouping.names[group_id] = parsed.name
            self._names.add(name_key(parsed.name))
        self.grouping.places[file.id] = Place(
            group_id, parsed.label, position, EditionDecision.PATTERN
        )
        self._join(group_id, file)
        self.touched.add(group_id)

    def _position(self, group_id: UUID, new: ParsedName) -> int | None:
        """Where the file goes, making room for it, or nothing when that is not clear.

        Clear is an order that rises with the names' own from first to last, with
        every file whose name says no edition before the last one lower than this:
        after "B final" nobody but a person knows whether C comes next.
        """
        places = {file_id: self.grouping.places[file_id] for file_id in self._members[group_id]}
        ranked: dict[int, set[tuple[int, ...]]] = defaultdict(set)
        unranked: list[int] = []
        # A duplicate repeats another file, whatever edition its own name says. Where
        # the files it repeated are gone, it is what is left to go by.
        only_duplicates = all(place.is_duplicate for place in places.values())
        for file_id, place in places.items():
            if place.is_duplicate and not only_duplicates:
                continue
            parsed = self.names.parse(self.grouping.files[file_id].filename)
            at = place.position or 0
            if parsed is not None and parsed.key == new.key:
                ranked[at].add(parsed.rank)
            else:
                unranked.append(at)
        if any(len(ranks) > 1 for ranks in ranked.values()):
            return None
        order = [(at, *ranks) for at, ranks in sorted(ranked.items())]
        if any(later[1] <= earlier[1] for earlier, later in pairwise(order)):
            return None
        lower = [at for at, rank in order if rank < new.rank]
        if unranked and (not lower or max(unranked) >= lower[-1]):
            return None
        for at, rank in order:
            if rank == new.rank:
                return at
            if rank > new.rank:
                for file_id, place in places.items():
                    if (place.position or 0) >= at:
                        self.grouping.places[file_id] = replace(
                            place, position=(place.position or 0) + 1
                        )
                return at
        return max(at for at, _ in order) + 1


class DocumentGroupService:
    """Groups the files of a knowledge base as editions of documents.

    Nothing is saved that was not previewed: a preview answers a token for exactly
    that change and for the files and documents as they stood, and a save is
    refused once one of them has moved. Every write holds the base's row first
    (`knowledge_base_repo.hold_for_editions`), then the documents'.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def overview(self, ctx: AuthContext, kb_id: UUID, query: EditionQuery) -> EditionOverview:
        """A page of the base's documents, and a page of the files nobody has decided about."""
        kb = await KnowledgeBaseService(self.db).get(kb_id, ctx=ctx)
        now = await self._stored(kb.id)
        left_out = now.left_out()
        wanted = (query.name_contains or "").casefold()
        groups = [
            (now.names[group_id], group_id, files)
            for group_id, files in now.members().items()
            if query.group_id in (None, group_id)
            and (
                wanted in now.names[group_id].casefold()
                or any(wanted in file.filename.casefold() for file, _ in files)
            )
        ]
        groups.sort(key=lambda group: (group[0].casefold(), group[1]))
        waiting = [file for file in now.undecided() if wanted in file.filename.casefold()]
        waiting.reverse()
        return EditionOverview(
            groups=[
                _group_preview(group_id, name, files, now, left_out, left_out, key=group_id)
                for name, group_id, files in groups[query.skip : query.skip + query.limit]
            ],
            groups_total=len(groups),
            patterns=await self._patterns(kb.id),
            waiting=[
                _file_preview(file, None, left_out, left_out)
                for file in waiting[query.waiting_skip : query.waiting_skip + query.waiting_limit]
            ],
            waiting_total=len(waiting),
        )

    async def preview(
        self, ctx: AuthContext, kb_id: UUID, change: GroupingChange
    ) -> GroupingPreview:
        """What saving this change would do, and the token that lets it be saved.

        With a pattern in the change, the files that fit it and that nobody has
        decided about are added to what the change says about the others.

        Raises:
            NotFoundError: If a file or a document is not this base's.
            BadRequestError: If a file is named twice or two documents share a name.
        """
        kb = await self._writable(ctx, kb_id)
        now = await self._stored(kb.id)
        planned = _plan(_proposed(change, now), now)
        left_out, will_be_left_out = now.left_out(), planned.after.left_out()
        members = planned.after.members()
        shown = [
            _group_preview(
                group.id, group.name, members[key], now, left_out, will_be_left_out, key=key
            )
            for key, group in planned.groups.items()
        ]
        shown.sort(
            key=lambda group: (not any(file.notes for file in group.files), group.name.casefold())
        )
        unmatched = sorted(planned.after.undecided(), key=lambda file: file.filename.casefold())
        return GroupingPreview(
            preview_token=create_grouping_token(
                subject=ctx.subject_id,
                organization_id=ctx.organization_id,
                purpose=_TOKEN_PURPOSE,
                fingerprint=_fingerprint(kb.id, planned, now),
                expires_in=GROUPING_TOKEN_TTL,
            ),
            groups=shown,
            unmatched=[
                _file_preview(file, None, left_out, will_be_left_out)
                for file in unmatched[:_UNMATCHED_SHOWN]
            ],
            totals=GroupingTotals(
                documents=len(shown),
                files=sum(len(group.files) for group in shown),
                leaving_search=len(will_be_left_out - left_out),
                returning_to_search=len(left_out - will_be_left_out),
                unmatched=len(unmatched),
            ),
        )

    async def save(self, ctx: AuthContext, kb_id: UUID, data: GroupingSave) -> EditionOverview:
        """Save a previewed change, all of it or nothing, and answer the base's documents.

        Files that arrived since the preview are no reason to refuse: they are
        answered as waiting for a decision, or placed if the pattern is automatic.

        Raises:
            BadRequestError: If the token is not this caller's, or has expired.
            ConflictError: If something the preview showed has changed since.
        """
        kb = await self._writable(ctx, kb_id)
        fingerprint = _read_token(data.preview_token, ctx)
        if kb.organization_id is not None:
            # What the audit entry and an eval suite's job take anyway, only
            # earlier: an organization's purge holds it before the base.
            await organization_repo.hold_key_share(self.db, kb.organization_id)
        await knowledge_base_repo.hold_for_editions(self.db, kb.id)
        await rag_document_group_repo.lock_files(self.db, list(_mentioned(data)))
        now = await self._stored(kb.id)
        try:
            planned = _plan(data, now)
        except NotFoundError as gone:
            raise _changed_since(kb.id) from gone
        if not hmac.compare_digest(fingerprint, _fingerprint(kb.id, planned, now)):
            raise _changed_since(kb.id)
        await self._write(kb.id, planned.after, now)
        if data.patterns is not None:
            kb.edition_patterns = [p.model_dump(mode="json") for p in data.patterns] or None
            await self.db.flush()
        await self._content_changed(kb)
        await self._record(ctx, kb, planned, now)
        if data.patterns is not None:
            # Those that arrived after the preview, which no indexing will place any more.
            await self.place_new(kb.id, [file.id for file in planned.after.undecided()])
        return await self.overview(ctx, kb.id, EditionQuery())

    async def place_new(
        self, kb_id: UUID, document_ids: Sequence[UUID], *, renamed: bool = False
    ) -> None:
        """Place files by those of the base's name patterns that are automatic.

        Only files nobody has decided about; and `renamed`, those the pattern itself
        placed under the name they had, which are placed again or let go. The caller
        holds the base (`knowledge_base_repo.hold_for_editions`), so two files that
        finish at once cannot start one document twice, and has locked no document
        row before it. The audit chain is locked here: whatever else the
        transaction locks comes first.

        The eval suites are told of a rename here, before that lock. Of a new file
        the caller has told them.
        """
        patterns = await self._patterns(kb_id)
        if not any(pattern.automatic for pattern in patterns):
            return
        if not await knowledge_base_repo.editions_enabled(self.db, kb_id):
            return
        now = await self._stored(kb_id)
        after = _Grouping(files=now.files, names=dict(now.names), places=dict(now.places))
        files = [now.files[file_id] for file_id in document_ids if file_id in now.files]
        if renamed:
            for file in files:
                if file.decided_by == EditionDecision.PATTERN:
                    del after.places[file.id]
            holding = {place.group_id for place in after.places.values()}
            after.names = {key: name for key, name in after.names.items() if key in holding}
        shelf = _Shelf(after, patterns)
        shelf.add_all(
            file
            for file in files
            if file.id not in after.places
            and file.vector_document_id is not None
            and shelf.names.automatic(file.filename)
        )
        moved = [file for file in files if after.places.get(file.id) != now.places.get(file.id)]
        if not moved:
            return
        await self._write(kb_id, after, now)
        kb = await knowledge_base_repo.get_by_id(self.db, kb_id)
        assert kb is not None, "the caller holds the base"
        if renamed:
            await self._content_changed(kb)
        await self._record_placed(kb, moved, after, now)

    async def _record_placed(
        self, kb: KnowledgeBase, moved: list[EditionFile], after: _Grouping, now: _Grouping
    ) -> None:
        """One entry per file, with nobody as the actor: what it is an edition of now, and
        which files stopped being searched for it."""
        leaving = after.left_out() - now.left_out()
        for file in moved:
            place = after.places.get(file.id)
            group_id = None if place is None else place.group_id
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=kb.organization_id,
                action="knowledge_base.edition_placed",
                target_type="knowledge_base",
                target_id=str(kb.id),
                details={
                    "file": file.filename,
                    "document": None if group_id is None else after.names[group_id],
                    "label": None if place is None else place.label,
                    "no_longer_searched": sorted(
                        other.filename
                        for other_id, held in after.places.items()
                        if held.group_id == group_id
                        and (other := after.files[other_id]).vector_document_id in leaving
                    )[:_AUDITED_NAMES],
                },
            )

    async def _writable(self, ctx: AuthContext, kb_id: UUID) -> KnowledgeBase:
        """The base, if this caller may group its files.

        Raises:
            BadRequestError: If it is archived, or editions are switched off for it.
        """
        kb = await KnowledgeBaseService(self.db).get_for_write(kb_id, ctx=ctx)
        refuse_archived(kb)
        if not kb.editions_enabled:
            raise BadRequestError(
                message="Versions are switched off for this knowledge base. "
                "Switch them on in its settings first.",
                code="EDITIONS_OFF",
            )
        return kb

    async def _patterns(self, kb_id: UUID) -> list[EditionPattern]:
        stored = await knowledge_base_repo.edition_patterns(self.db, kb_id)
        return [EditionPattern.model_validate(pattern) for pattern in stored]

    async def _stored(self, kb_id: UUID) -> _Grouping:
        return _Grouping.stored(
            await rag_document_group_repo.files_of(self.db, kb_id),
            await rag_document_group_repo.names_of(self.db, kb_id),
        )

    async def _write(self, kb_id: UUID, after: _Grouping, now: _Grouping) -> None:
        """Store a grouping, with the base and its files held.

        A document nothing is left in goes first and lets go of its files (`SET
        NULL`), which frees its name; the files are placed last, once every
        document they are placed in exists.
        """
        await rag_document_group_repo.delete(self.db, list(set(now.names) - set(after.names)))
        await rag_document_group_repo.rename(
            self.db,
            {
                group_id: name
                for group_id, name in after.names.items()
                if now.names.get(group_id, name) != name
            },
        )
        for group_id in after.names.keys() - now.names.keys():
            await rag_document_group_repo.create(
                self.db,
                group_id=group_id,
                knowledge_base_id=kb_id,
                name=after.names[group_id],
            )
        await rag_document_group_repo.place(
            self.db,
            {
                file_id: place
                for file_id, place in after.places.items()
                if place != now.places.get(file_id)
            }
            | dict.fromkeys(now.places.keys() - after.places, Place(None, None, None, None)),
        )

    async def _content_changed(self, kb: KnowledgeBase) -> None:
        """Queue the eval suites of the agents that search this base: its answers change now."""
        if kb.organization_id is None:
            return
        from app.services.eval_suite import EvalSuiteService

        await EvalSuiteService(self.db).dependency_changed(
            organization_id=kb.organization_id, kind="knowledge_base", resource_id=kb.id
        )

    async def _record(
        self, ctx: AuthContext, kb: KnowledgeBase, planned: _Planned, now: _Grouping
    ) -> None:
        left_out, after = now.left_out(), planned.after
        leaving = after.left_out() - left_out
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=kb.organization_id,
            action="knowledge_base.editions_changed",
            target_type="knowledge_base",
            target_id=str(kb.id),
            details={
                "documents": [group.name for group in planned.groups.values()][:_AUDITED_NAMES],
                "document_count": len(planned.groups),
                "ungrouped": sorted(now.names[gone] for gone in now.names.keys() - after.names)[
                    :_AUDITED_NAMES
                ],
                "no_longer_searched": sorted(
                    file.filename
                    for file in after.files.values()
                    if file.vector_document_id in leaving
                )[:_AUDITED_NAMES],
                "no_longer_searched_count": len(leaving),
            }
            | (
                {"patterns": [pattern.model_dump() for pattern in planned.patterns]}
                if planned.patterns is not None
                else {}
            ),
        )


@dataclass(frozen=True)
class _Planned:
    """A change in full - every file of every document in it - and what it leads to."""

    groups: dict[UUID, GroupChange]
    """By the id each document has or will be stored under."""

    delete: tuple[UUID, ...]
    not_editions: tuple[UUID, ...]
    after: _Grouping
    patterns: list[EditionPattern] | None
    """The base's patterns from now on, or nothing when they stay as they are."""


def _proposed(change: GroupingChange, now: _Grouping) -> GroupingChange:
    """The change with every other file that fits its patterns, as a person would send it."""
    if not change.patterns:
        return change
    planned = _plan(change, now)
    shelf = _Shelf(planned.after, change.patterns)
    shelf.add_all(planned.after.undecided())
    members = shelf.grouping.members()
    return change.model_copy(
        update={
            "groups": [
                GroupChange(
                    id=group_id if group_id in now.names else None,
                    name=shelf.grouping.names[group_id],
                    files=[
                        EditionChange(
                            document_id=file.id,
                            label=place.label or "",
                            position=place.position or 1,
                            is_duplicate=place.is_duplicate,
                        )
                        for file, place in members[group_id]
                    ],
                )
                for group_id in dict.fromkeys([*planned.groups, *shelf.touched])
            ]
        }
    )


def _plan(change: GroupingChange, now: _Grouping) -> _Planned:
    """Check a change against what is stored and work out where every file ends up."""
    mentioned = _mentioned(change)
    _refuse_unknown(change, now, mentioned)
    stored_members = now.members()
    groups: dict[UUID, GroupChange] = {}
    for group in change.groups:
        unmentioned = [
            (file, place)
            for file, place in (stored_members.get(group.id, []) if group.id else [])
            if file.id not in mentioned
        ]
        groups[group.id or uuid4()] = _in_order(group, unmentioned, now)

    places = dict(now.places)
    ungrouped = Place(None, None, None, EditionDecision.PERSON)
    for group_id in change.delete:
        places.update({file.id: ungrouped for file, _ in stored_members.get(group_id, [])})
    places.update(dict.fromkeys(change.not_editions, ungrouped))
    deciders = _deciders(change, now, groups)
    for group_id, group in groups.items():
        for file in group.files:
            places[file.document_id] = Place(
                group_id,
                file.label,
                file.position,
                deciders[file.document_id],
                file.is_duplicate,
            )

    holding = {place.group_id for place in places.values()}
    names = {group_id: name for group_id, name in now.names.items() if group_id in holding}
    names |= {group_id: group.name for group_id, group in groups.items()}
    _refuse_shared_names(names, groups)
    return _Planned(
        groups=groups,
        delete=tuple(change.delete),
        not_editions=tuple(change.not_editions),
        after=_Grouping(files=now.files, names=names, places=places),
        patterns=change.patterns,
    )


def _deciders(
    change: GroupingChange, now: _Grouping, groups: Mapping[UUID, GroupChange]
) -> dict[UUID, str | None]:
    """Who decided about each file of these documents: whoever did, or the person asking.

    Looking at a document is not deciding about its files. One that is where it
    stood - or where the change's own patterns put it - under the same label and
    in the same order among the files it stood with keeps who put it there. One
    that was moved, relabelled or added by hand is the person's.
    """
    stood = _Grouping(files=now.files, names=dict(now.names), places=dict(now.places))
    if change.patterns:
        _Shelf(stood, change.patterns).add_all(
            now.files[file_id]
            for file_id in _mentioned(change)
            if file_id not in now.places and now.files[file_id].vector_document_id is not None
        )
    deciders: dict[UUID, str | None] = {}
    for group_id, group in groups.items():
        before = {
            file.document_id: place
            for file in group.files
            if (place := stood.places.get(file.document_id)) is not None
            and place.group_id is not None
        }
        same: UUID | None = group_id
        if group.id is None:
            # A new document is the one the pattern made of most of its files.
            made = Counter(
                place.group_id for place in before.values() if place.group_id not in now.names
            )
            same = made.most_common(1)[0][0] if made else None
        kept = {file_id: place for file_id, place in before.items() if place.group_id == same}
        old_order = _dense({file_id: place.position or 0 for file_id, place in kept.items()})
        new_order = _dense(
            {file.document_id: file.position for file in group.files if file.document_id in kept}
        )
        for file in group.files:
            place = kept.get(file.document_id)
            deciders[file.document_id] = (
                place.decided_by
                if place is not None
                and place.label == file.label
                and place.is_duplicate == file.is_duplicate
                and old_order[file.document_id] == new_order[file.document_id]
                else EditionDecision.PERSON
            )
    return deciders


def _dense(positions: Mapping[UUID, int]) -> dict[UUID, int]:
    """The same order as 1, 2, 3..., so that a file taken out moves no other."""
    index = {at: n for n, at in enumerate(sorted(set(positions.values())), start=1)}
    return {file_id: index[at] for file_id, at in positions.items()}


def _mentioned(change: GroupingChange) -> set[UUID]:
    """Every file the change says something about.

    Raises:
        BadRequestError: If it says two things about one.
    """
    listed = Counter(change.not_editions)
    listed.update(file.document_id for group in change.groups for file in group.files)
    if any(count > 1 for count in listed.values()):
        raise refused_field("groups", "Each file can be in one document only.")
    return set(listed)


def _refuse_unknown(change: GroupingChange, now: _Grouping, mentioned: set[UUID]) -> None:
    named = Counter(change.delete)
    named.update(group.id for group in change.groups if group.id is not None)
    if any(count > 1 for count in named.values()):
        raise refused_field("groups", "Each document can be changed once.")
    if missing := mentioned - now.files.keys():
        raise NotFoundError(
            message="A file is not in this knowledge base",
            details={"document_ids": sorted(missing)},
        )
    if gone := named.keys() - now.names.keys():
        raise NotFoundError(
            message="A document is not in this knowledge base", details={"group_ids": sorted(gone)}
        )


def _refuse_shared_names(names: Mapping[UUID, str], groups: Mapping[UUID, GroupChange]) -> None:
    """Two names a reader would take for one cannot both be asked for."""
    taken = Counter(name_key(name) for name in names.values())
    for group in groups.values():
        if taken[name_key(group.name)] > 1:
            raise refused_field(
                "groups", f"This knowledge base already has a document named '{group.name}'."
            )


def _in_order(
    group: GroupChange, unmentioned: list[tuple[EditionFile, Place]], now: _Grouping
) -> GroupChange:
    """The group with every file it holds, labelled, at places 1, 2, 3...

    A stored file the change does not mention - one that arrived after the screen
    was loaded - goes back where it stood: at the same place as a file it shared
    one with, or right after the last file that stood before it.
    """
    places: dict[UUID, tuple[int, int]] = {
        file.document_id: (file.position, 0) for file in group.files
    }
    stood = {
        file_id: place.position or 0
        for file_id in places
        if (place := now.places.get(file_id)) is not None
        and group.id is not None
        and place.group_id == group.id
    }
    files = list(group.files)
    for file, place in unmentioned:
        position = place.position or 0
        beside = next((places[other] for other, at in stood.items() if at == position), None)
        before = max((places[other][0] for other, at in stood.items() if at < position), default=0)
        places[file.id] = beside or (before, position)
        files.append(
            EditionChange(
                document_id=file.id,
                label=place.label or "",
                position=position,
                is_duplicate=place.is_duplicate,
            )
        )
    dense = {at: index for index, at in enumerate(sorted(set(places.values())), start=1)}
    return GroupChange(
        id=group.id,
        name=group.name,
        files=sorted(
            (
                EditionChange(
                    document_id=file.document_id,
                    label=file.label or default_label(now.files[file.document_id].filename),
                    position=dense[places[file.document_id]],
                    is_duplicate=file.is_duplicate,
                )
                for file in files
            ),
            key=lambda file: (file.position, file.document_id),
        ),
    )


def _fingerprint(kb_id: UUID, planned: _Planned, now: _Grouping) -> str:
    """A digest of the change and of every file and document in it, as they stand."""
    members = now.members()
    touched = [
        *planned.delete,
        *(group.id for group in planned.groups.values() if group.id is not None),
    ]
    shown = {file.document_id for group in planned.groups.values() for file in group.files}
    shown.update(planned.not_editions)
    shown.update(file.id for group_id in planned.delete for file, _ in members.get(group_id, []))
    canonical: dict[str, object] = {
        "knowledge_base": str(kb_id),
        "groups": sorted(
            json.dumps(group.model_dump(mode="json"), sort_keys=True)
            for group in planned.groups.values()
        ),
        "delete": sorted(map(str, planned.delete)),
        "not_editions": sorted(map(str, planned.not_editions)),
        "documents": sorted(
            [str(group_id), now.names[group_id], *(str(file.id) for file, _ in members[group_id])]
            for group_id in touched
            if group_id in members
        ),
        "files": sorted(
            [
                str(file.id),
                file.filename,
                file.vector_document_id or "",
                str(file.group_id),
                file.label or "",
                str(file.position),
                file.decided_by or "",
                str(file.is_duplicate),
            ]
            for file in (now.files[file_id] for file_id in shown)
        ),
    }
    if planned.patterns is not None:
        canonical["patterns"] = [pattern.model_dump_json() for pattern in planned.patterns]
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _read_token(token: str, ctx: AuthContext) -> str:
    """The fingerprint a token was minted for, when it is this caller's and still good."""
    payload = verify_special_token(token, _TOKEN_TYPE, audience=(_TOKEN_PURPOSE,))
    organization = None if ctx.organization_id is None else str(ctx.organization_id)
    if (
        payload is None
        or payload.get("sub") != str(ctx.subject_id)
        or payload.get("org") != organization
    ):
        raise refused_field(
            "preview_token",
            "This preview has expired or belongs to someone else. Preview it again.",
        )
    return str(payload["fp"])


def _changed_since(kb_id: UUID) -> ConflictError:
    return ConflictError(
        message="A file or document in the preview has changed since. Preview it again.",
        code="GROUPING_CHANGED",
        details={"knowledge_base_id": kb_id},
    )


def _group_preview(
    group_id: UUID | None,
    name: str,
    members: list[tuple[EditionFile, Place]],
    now: _Grouping,
    left_out: set[str],
    will_be_left_out: set[str],
    *,
    key: UUID,
) -> GroupPreview:
    """One document's files, oldest first, each with what deserves a look."""
    notes = _notes(members, now, key)
    return GroupPreview(
        id=group_id,
        name=name,
        files=[
            _file_preview(file, place, left_out, will_be_left_out, notes=notes[file.id])
            for file, place in members
        ],
    )


def _file_preview(
    file: EditionFile,
    place: Place | None,
    left_out: set[str],
    will_be_left_out: set[str],
    *,
    notes: list[EditionNote] | None = None,
) -> FilePreview:
    indexed = file.vector_document_id
    return FilePreview(
        document_id=file.id,
        filename=file.filename,
        label=None if place is None else place.label,
        position=None if place is None else place.position,
        is_duplicate=place is not None and place.is_duplicate,
        added_at=file.added_at,
        chunk_count=file.chunk_count,
        indexed=indexed is not None,
        decided_by=None if place is None else EditionDecision(place.decided_by).value,
        searched_now=indexed is not None and indexed not in left_out,
        searched_after=indexed is not None and indexed not in will_be_left_out,
        notes=notes or [],
    )


def _notes(
    members: list[tuple[EditionFile, Place]], now: _Grouping, key: UUID
) -> dict[UUID, list[EditionNote]]:
    """What about each file of one document deserves a look before saving."""
    titles = {file.id: _title(file, place) for file, place in members}
    # The most common title, and among equals the newest file's.
    counted = Counter(titles[file.id] for file, _ in reversed(members))
    usual_title = counted.most_common(1)[0][0]
    at = Counter(place.position for _, place in members if not place.is_duplicate)
    sizes = [file.chunk_count for file, _ in members if file.vector_document_id is not None]
    usual_size = median(sizes) if sizes else 0
    notes: dict[UUID, list[EditionNote]] = {}
    for file, place in members:
        found: list[EditionNote] = []
        if titles[file.id] != usual_title:
            found.append("title_differs")
        if at[place.position] > 1 and not place.is_duplicate:
            found.append("shares_place")
        if file.vector_document_id is None:
            found.append("not_indexed")
        elif file.chunk_count * 3 < usual_size or file.chunk_count > usual_size * 3:
            found.append("size_differs")
        before = now.places.get(file.id)
        if before is not None and before.group_id not in (None, key):
            found.append("leaves_group")
        notes[file.id] = found
    return notes


def _title(file: EditionFile, place: Place) -> tuple[str, ...]:
    """The words of a file's name, without numbers and without its label's."""
    words = _WORDS.findall(without_ending(file.filename).casefold())
    if place.label != default_label(file.filename):
        label = set(_WORDS.findall((place.label or "").casefold()))
        words = [word for word in words if word not in label]
    return tuple(words)
