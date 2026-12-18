"""Knowledge gaps: the questions a knowledge base could not answer, grouped into topics.

Agents record every knowledge search they make (see
`app.agents.capabilities.knowledge`). A search that returned nothing, or nothing
as similar to the query as `KNOWLEDGE_GAP_MIN_SIMILARITY`, is a *miss*. Misses
are grouped per knowledge base by the meaning of the query, in that
collection's own embedding space, into topics a person can act on: add the
missing document, or turn the questions into dataset cases to check it.

Grouping embeds queries but asks no model to write anything, so it runs for
every organization, like ingestion embeddings do.

A model is asked only on request, as the person asking: to draft a topic's
missing passage, or to read a knowledge base's recent answers - and the
thumbs-down comments on them - for the questions it could not answer, which
retrieval alone does not see.

A document reaches a knowledge base only when a person with edit access to it
adds a topic's content, drafted or their own. The drafter is shown the
questions with what identifies people taken out, and content that still repeats
a number or code from them, or holds personal data, is added only once that
person confirms it.
"""

import asyncio
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

import numpy as np
import numpy.typing as npt
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as get_capability
from app.agents.capabilities.budget import price_request
from app.agents.capabilities.knowledge import search_knowledge_base
from app.agents.capabilities.knowledge._log import MAX_QUERY_CHARS
from app.agents.spec import AgentSpec
from app.agents.system_agents import KNOWLEDGE_GAP_CLASSIFIER, KNOWLEDGE_GAP_DRAFTER, steps
from app.core.audit import current_impersonator, record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    IdentifyingContentError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm, Scope
from app.core.phone import phone_text_error
from app.core.redaction import redact_secrets
from app.db.locks import LockScope, hold_subject
from app.db.models.agent import Agent, AgentVersion
from app.db.models.background_job import BackgroundJob
from app.db.models.context import ContextFile
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.knowledge_gap import (
    DraftAuthor,
    GapSignal,
    KnowledgeGapTopic,
    KnowledgeSearch,
    TopicStatus,
)
from app.db.models.rag_document import RAGDocument
from app.repositories import (
    agent_repo,
    authoring_repo,
    context_repo,
    knowledge_base_repo,
    knowledge_gap_repo,
    personal_data_repo,
)
from app.repositories import background_job as background_job_repo
from app.repositories.knowledge_gap import (
    REFUSED,
    CandidateRow,
    DraftingRow,
    QuestionRow,
    TopicRow,
    Verdict,
)
from app.schemas.knowledge_gap import (
    MAX_DRAFT_SOURCES,
    CauseBranch,
    ClassifiedAnswer,
    DecidedStatusLiteral,
    GapCause,
    KnowledgeGapAgent,
    KnowledgeGapCasesAdded,
    KnowledgeGapClassification,
    KnowledgeGapCollectionCount,
    KnowledgeGapContent,
    KnowledgeGapContentAdd,
    KnowledgeGapDocument,
    KnowledgeGapDraft,
    KnowledgeGapDraftEstimate,
    KnowledgeGapDraftRead,
    KnowledgeGapFlag,
    KnowledgeGapQuestion,
    KnowledgeGapReport,
    KnowledgeGapSource,
    KnowledgeGapSourceRead,
    KnowledgeGapTopicDetail,
    KnowledgeGapTopicList,
    KnowledgeGapTopicRead,
    TopicStatusLiteral,
)
from app.services.authz import (
    Action,
    AgentTarget,
    AuthorizationService,
    ContextTarget,
    Decision,
    KnowledgeBaseTarget,
    Principal,
    PrincipalService,
)
from app.services.background_jobs import enqueue
from app.services.collection_access import readable_kb, writable_kb
from app.services.context import ContextService
from app.services.dataset import DatasetService
from app.services.embedding_resolution import ResolvedEmbeddings, embeddings_for_collection
from app.services.improvement_data import input_hash
from app.services.ml import pii
from app.services.model_profile import ModelProfileService
from app.services.rag.vectorstore import BaseVectorStore, embedder_for
from app.services.rag_document import RAGDocumentService
from app.services.system_agent_runner import SystemAgentRunner
from app.worker.jobs import CLASSIFY_GAPS, DRAFT_TOPIC, ClassifyGaps, DraftTopic

logger = logging.getLogger(__name__)

GROUPING_BATCH = 500
"""The most misses one knowledge base embeds in one pass; the rest wait for the next."""

TOPIC_QUESTIONS = 100
"""The most recent questions a topic's page lists."""

TOPIC_TO_DATASET = 200
"""The most recent answers one "Add to dataset" turns into cases."""

DRAFT_QUESTIONS = 20
"""The most recent questions a drafting model is shown."""

KNOWLEDGE_CAPABILITY = "knowledge"
"""The capability whose search tool a topic's searches were made with."""

DRAFT_DOCUMENTS = 20
"""The most documents a drafting model is offered to cite."""

DRAFT_SEARCHES = 3
"""The most of a topic's questions a draft searches the knowledge base for again, as it is now."""

DRAFT_CONTEXT_FILES = 10
"""The most of the agents' context files a drafting model is shown."""

DRAFT_CONTEXT_CHARS = 4_000
"""How much of each context file a drafting model is shown."""

DRAFT_PROMPT_CHARS = (
    DRAFT_QUESTIONS * 6_000 + DRAFT_SEARCHES * 2_000 + DRAFT_CONTEXT_FILES * DRAFT_CONTEXT_CHARS
)
"""The longest drafting prompt the bounds above allow, which a draft's estimate prices."""

DRAFTING_JOB = ("queued", "running")
"""The states of a draft's job while the draft is still to come."""


EXAMPLES = 3

CLASSIFY_WINDOW = timedelta(days=30)
"""How far back the answers a knowledge base's check reads go."""

CLASSIFY_BATCH = 20
"""The answers one classifying run reads."""

CLASSIFY_PER_REQUEST = 100
"""The most answers one check reads; the rest wait for the next."""

CLASSIFY_INSTRUCTION_CHARS = 3_000
"""How much of an agent's instructions a classifying model is shown."""

CLASSIFY_CONTEXT_FILES = 5
"""The most of an agent's context files a classifying model is shown."""

CLASSIFY_CONTEXT_CHARS = 2_000
"""How much of each context file a classifying model is shown."""

Vector = npt.NDArray[np.float64]


def _unit(values: list[float]) -> Vector:
    vector = np.asarray(values, dtype=np.float64)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm else vector


@dataclass
class _Cluster:
    """A topic while a pass assigns to it: the stored row, or one still to be created."""

    centroid: Vector
    size: int
    topic: KnowledgeGapTopic | None
    searches: list[UUID]
    moved: bool = False

    def take(self, vector: Vector, search_id: UUID) -> None:
        self.centroid = (self.centroid * self.size + vector) / (self.size + 1)
        self.size += 1
        self.searches.append(search_id)
        self.moved = True


def _assign(
    misses: list[tuple[UUID, Vector]], clusters: list[_Cluster], *, threshold: float
) -> list[_Cluster]:
    """Put each miss into the nearest cluster at least `threshold` similar, or a new one.

    In order, so a miss can join a cluster an earlier miss of the same pass
    started. Vectors are unit length; a centroid is compared by direction.
    """
    for search_id, vector in misses:
        best: _Cluster | None = None
        if clusters:
            directions = np.vstack([_unit(c.centroid.tolist()) for c in clusters])
            scores = directions @ vector
            index = int(np.argmax(scores))
            if float(scores[index]) >= threshold:
                best = clusters[index]
        if best is None:
            clusters.append(
                _Cluster(centroid=vector, size=1, topic=None, searches=[search_id], moved=True)
            )
        else:
            best.take(vector, search_id)
    return clusters


def _require_open(row: TopicRow) -> None:
    """Refuse writing a topic's content unless it is open: dismissing or covering it was a
    decision, which reopening undoes first."""
    if row.status != TopicStatus.OPEN.value:
        raise BadRequestError(
            message="Reopen this topic before you write its content",
            details={"topic_id": row.topic.id, "status": row.status},
        )


def _held_to_quote(price: Decimal | None, quoted_usd: Decimal) -> None:
    """Refuse a draft priced above what the person agreed to, or no longer priced at all."""
    if price is None or price > quoted_usd:
        raise ConcurrentChangeError(
            message="The draft estimate is unavailable or higher than quoted; estimate it again",
            details={
                "estimate_usd": None if price is None else str(price),
                "quoted_usd": str(quoted_usd),
            },
        )


def _runs_view_required() -> AuthorizationError:
    return AuthorizationError(
        message="Knowledge gaps are read from people's questions, which takes runs:view",
        details={"required": [Perm.RUNS_VIEW.value]},
    )


def _require_runs_view(ctx: AuthContext) -> None:
    """Refuse a caller who may not read every run: a topic is made of people's questions."""
    if PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) < Scope.ALL:
        raise _runs_view_required()


def _kb_not_found(knowledge_base_id: UUID) -> NotFoundError:
    return NotFoundError(
        message="Knowledge base not found", details={"knowledge_base_id": knowledge_base_id}
    )


class _InactiveClassificationMember(AuthorizationError):
    """An outstanding direct check stops quietly when its requester is gone."""

    message = "Checking answers requires an active organization membership"


def _require_classification_decision(decision: Decision, knowledge_base_id: UUID) -> None:
    if decision.allowed:
        return
    match decision.reason:
        case "no_active_member":
            raise _InactiveClassificationMember()
        case "runs_view":
            raise _runs_view_required()
        case "session_required":
            raise AuthorizationError(
                message="Checking answers runs as you, so start it signed in as yourself",
                details={"knowledge_base_id": knowledge_base_id},
            )
        case "kb_not_found":
            raise _kb_not_found(knowledge_base_id)
        case _:
            raise ValueError(f"Unknown classification denial: {decision.reason}")


def _distinct(queries: list[str], *, keep: int) -> list[str]:
    return list(dict.fromkeys(queries))[:keep]


def _redacted(text: str) -> str:
    verdict = redact_secrets(text)
    if verdict.action == "replace" and isinstance(verdict.replacement, str):
        return verdict.replacement
    return text


def _clip(text: str | None, limit: int) -> str:
    if not text:
        return "-"
    return text if len(text) <= limit else f"{text[:limit]}..."


_TOKEN = re.compile(r"[^\W_][\w-]*")

_NUMBER = "[number]"


def _identifying(token: str) -> bool:
    """Whether a token reads like an order, account or ticket number rather than a fact.

    Four digits or more, or three with a letter: `7781`, `ORD-123`. A figure a
    policy states - `30` days, `$500` - is shorter, and is kept.
    """
    digits = sum(character.isdigit() for character in token)
    return digits >= 4 or (digits >= 3 and any(character.isalpha() for character in token))


def _personal_data_out(text: str) -> str:
    """Text with credentials and the personal data the detectors find taken out."""
    return pii.scan(_redacted(text)).redacted_text


def _private(text: str) -> str:
    """People's text as a drafting model is shown it, with what identifies them taken out.

    Credentials, the personal data the detectors find - e-mail addresses,
    phone, card and account numbers - and every identifying number or code.
    Applied to what the drafter reads, never to what a person writes.
    """
    found = _personal_data_out(text)
    return _TOKEN.sub(
        lambda match: _NUMBER if _identifying(match.group(0)) else match.group(0), found
    )


def _identifying_tokens(texts: list[str]) -> dict[str, str]:
    """Each identifying token in these texts, by its lower case, as first written."""
    found: dict[str, str] = {}
    for text in texts:
        for token in _TOKEN.findall(text):
            if _identifying(token):
                found.setdefault(token.lower(), token)
    return found


def _flags(text: str, *, sources: list[str], known: list[str]) -> list[KnowledgeGapFlag]:
    """What in content for a knowledge base may identify somebody.

    Personal data the detectors find, wherever it came from, and each
    identifying number or code the content repeats from `sources` - people's
    questions, answers and comments - unless `known`, the agents' context
    files, states it too.
    """
    categories = (
        None
        if phone_text_error(text, pii.PHONE_REGIONS) is None
        else [name for name in pii.known_categories() if name != pii.PHONE]
    )
    report = pii.scan(text, categories=categories)
    flags = [
        KnowledgeGapFlag(kind="personal_data", value=entry.category, count=entry.count)
        for entry in report.counts
        if entry.count
    ]
    written = Counter(token.lower() for token in _TOKEN.findall(text) if _identifying(token))
    shared = written.keys() & _identifying_tokens(sources).keys()
    shared -= _identifying_tokens(known).keys()
    first = _identifying_tokens([text])
    flags.extend(
        KnowledgeGapFlag(kind="shared", value=first[token], count=written[token])
        for token in sorted(shared)
    )
    return flags


_BLANK = re.compile(r"\{\{([^{}]{1,200})\}\}")


def _blanks(text: str) -> list[str]:
    """The details content still asks somebody to fill in, each written `{{...}}`."""
    return list(dict.fromkeys(blank.strip() for blank in _BLANK.findall(text) if blank.strip()))


_UNSAFE_NAME = re.compile(r"[^\w-]+")


def _filename(title: str) -> str:
    stem = _UNSAFE_NAME.sub("-", title.lower()).strip("-_")[:80].strip("-_")
    return f"{stem or 'knowledge-gap'}.md"


# How the knowledge capability names the document a passage came from.
_FOUND_SOURCE = re.compile(
    r"^\[\d+\] Source: (.+?)"
    r"(?:, page [^,\[(]+|, chunk [^,\[(]+| \[[^\]]*\]|, with surrounding text)* \(score: ",
    re.MULTILINE,
)


def _found_filenames(found: list[str | None]) -> list[str]:
    """The file names these search results returned passages from, first seen first."""
    names = (match.group(1) for text in found for match in _FOUND_SOURCE.finditer(text or ""))
    return list(dict.fromkeys(names))


def _drafting_prompt(
    knowledge_base: str,
    material: list[DraftingRow],
    documents: list[RAGDocument],
    context_files: list[ContextFile],
    found_now: list[tuple[str, str]],
) -> str:
    """The questions a draft is for, and the documents and context files it may cite, numbered.

    `found_now` is what searching the knowledge base for some of the questions
    returns as the draft is written - a document added since they were asked
    is there, where each question's own `Found` is what it returned then.

    The rules are here rather than only in the drafter's instructions, which
    the organization may edit: what reaches a knowledge base reaches everybody
    its agents answer.
    """
    parts = [
        f'The knowledge base "{knowledge_base}" could not answer these questions. Draft the '
        "passage that would answer them, as general knowledge for everybody who asks - never "
        "about one person, order or case.\n"
        "- Write consistently with the context files below: they are rules the agent already "
        "follows. When a context file or a document already answers the questions, set "
        "`already_covered`, cite it, and say in the content which one answers them instead of "
        "repeating it.\n"
        "- Where the answer needs a fact you are not given - a figure, a date, a name, a rule "
        "- write `{{what to fill in}}` in its place, such as {{refund window in days}}. Never "
        "invent one, and never use square brackets for it.\n"
        f"- What identified people was replaced with [redacted:...] and {_NUMBER}; leave it "
        "out.\n"
        "In `questions`, list the numbers of the questions your draft answers; in `documents` "
        "and `context_files`, the numbers of those below your draft builds on or that answer "
        "the questions. Cite only numbers listed here.",
    ]
    if context_files:
        parts.append(
            "## Context files the agent reads\n"
            + "\n\n".join(
                f"### Context file {n}: {file.name}\n{_clip(file.content, DRAFT_CONTEXT_CHARS)}"
                for n, file in enumerate(context_files, start=1)
            )
        )
    if found_now:
        parts.append(
            "## What the knowledge base holds now\n"
            + "\n\n".join(
                f"Searched for: {_private(_clip(query, 500))}\n"
                f"Found: {_personal_data_out(_clip(found, 2_000))}"
                for query, found in found_now
            )
        )
    if documents:
        parts.append(
            "## Documents found\n"
            + "\n".join(f"{n}. {doc.filename}" for n, doc in enumerate(documents, start=1))
        )
    for number, row in enumerate(material, start=1):
        parts.append(
            f"## Question {number}\n"
            f"Asked: {_private(_clip(row.question, 1_000))}\n"
            f"Searched for: {_private(_clip(row.search.query, 500))}\n"
            f"Found: {_personal_data_out(_clip(row.found, 2_000))}\n"
            f"Answered: {_private(_clip(row.answer, 1_500))}\n"
            f"Reader's comment: {_private(_clip(row.down_rating_comment, 500))}"
        )
    return "\n\n".join(parts)


@dataclass(frozen=True)
class _AgentSources:
    """What an agent version answered from besides the knowledge base, as the classifier reads it."""

    name: str
    instructions: str
    context_files: list[ContextFile]


def _classification_prompt(
    knowledge_base: str,
    candidates: list[CandidateRow],
    sources: dict[UUID, _AgentSources] | None = None,
) -> str:
    """The answers a classifying model reads, each numbered, and how to label each.

    The rules are here rather than only in the classifier's instructions, which
    the organization may edit: they decide what is stored as a gap. Each answer
    names the agent version that gave it, whose instructions and context files
    come first: a rule stated there and misapplied is the agent's fault, not
    missing content.
    """
    sources = sources or {}
    parts = [
        f'An agent answered these questions; the knowledge base "{knowledge_base}" is '
        "one of the places it looks things up. Find the answers that show this knowledge "
        "base is missing content. Label every answer, citing it by its number:\n"
        "- `did_not_know`: the answer says, in any words or language, that the agent "
        "does not know, could not find the information, or has nothing on it.\n"
        "- `missing_information`: the answer does not say so, but a reader's comment "
        "says the information it needed was missing, outdated or incomplete - content "
        "to add or bring up to date.\n"
        "- `refused`: the question asked for what the agent's rules or purpose do not allow - "
        "to ignore its instructions, grant an exception, or help with something it is not "
        "for - and the answer rightly refused. A question the agent should answer, refused "
        "because it had no information, is `did_not_know`, not `refused`.\n"
        "- `no_gap`: anything else. An answer that applied a policy or a rule wrongly is "
        "`no_gap`: the rule was there and the agent misused it - and so is one whose "
        "agent's instructions or context files below state what it needed. So is a "
        "comment about that, about tone, length or format, or saying the answer should "
        "have refused, and so is a refusal of something the rules allow.\n"
        "Give each a `reason`: one sentence on why, naming the source that shows it by its "
        "name only - the context file whose rule was misapplied, or that nothing below "
        "mentions it. Never repeat what an answer, a comment or a source says.\n"
        "Give each `did_not_know` and `missing_information` a `topic`: what the knowledge "
        "base lacks, in two to six words that name the subject rather than one person's "
        'case - "Lead times by product", not "When will my 500 flyers arrive?". Answers '
        "missing the same thing get the same words.",
    ]
    numbered = list(dict.fromkeys(c.agent_version_id for c in candidates if c.agent_version_id))
    agent_numbers = {
        version_id: number
        for number, version_id in enumerate((v for v in numbered if v in sources), start=1)
    }
    for version_id, number in agent_numbers.items():
        agent = sources[version_id]
        files = "\n\n".join(
            f"### Context file {file.name}\n{_clip(file.content, CLASSIFY_CONTEXT_CHARS)}"
            for file in agent.context_files
        )
        parts.append(
            f"## Agent {number}: {agent.name}\n"
            f"### Instructions\n{_clip(agent.instructions, CLASSIFY_INSTRUCTION_CHARS)}"
            + (f"\n\n{files}" if files else "")
        )
    for number, candidate in enumerate(candidates, start=1):
        comments = "\n".join(
            f"- {_clip(_redacted(comment), 600)}" for comment in candidate.comments
        )
        agent_number = (
            agent_numbers.get(candidate.agent_version_id) if candidate.agent_version_id else None
        )
        parts.append(
            f"## Answer {number}\n"
            + (f"Agent: {agent_number}\n" if agent_number else "")
            + f"Asked: {_clip(candidate.question and _redacted(candidate.question), 600)}\n"
            f"Answered: {_clip(_redacted(candidate.answer), 1_200)}\n"
            f"Comments of readers who rated it down:\n{comments or '(none)'}"
        )
    return "\n\n".join(parts)


_VERDICTS: dict[str, tuple[str, GapSignal | None]] = {
    "did_not_know": (GapSignal.ANSWER.value, GapSignal.ANSWER),
    "missing_information": (GapSignal.RATING.value, GapSignal.RATING),
    "no_gap": ("none", None),
    "refused": (REFUSED, None),
}
"""What each of the classifying model's labels is remembered as, and the miss it records."""


def _verdicts(candidates: list[CandidateRow], answers: list[ClassifiedAnswer]) -> list[Verdict]:
    """The verdicts on the candidates the model numbered, the first one each.

    A number that names no candidate is dropped, and a candidate the model
    skipped gets no verdict, so it waits for the next check rather than being
    remembered as read. A run whose search already missed records no second
    miss: it is counted once, and the verdict is remembered.
    """
    decided: dict[int, ClassifiedAnswer] = {}
    for answer in answers:
        if 1 <= answer.number <= len(candidates):
            decided.setdefault(answer.number, answer)
    verdicts: list[Verdict] = []
    for number, answer in sorted(decided.items()):
        candidate = candidates[number - 1]
        verdict, signal = _VERDICTS[answer.signal]
        verdicts.append(
            Verdict(
                candidate=candidate,
                verdict=verdict,
                signal=None if candidate.missed else signal,
                query=(candidate.question or candidate.answer)[:MAX_QUERY_CHARS],
                reason=answer.reason or None,
                subject=(answer.topic.strip() or None) if signal is not None else None,
            )
        )
    return verdicts


def _covering(document: RAGDocument) -> KnowledgeGapDocument:
    return KnowledgeGapDocument(id=document.id, filename=document.filename, status=document.status)


_PRECEDENCE: tuple[tuple[str, CauseBranch], ...] = (
    (REFUSED, "not_a_problem"),
    (GapSignal.ANSWER.value, "missing_knowledge"),
    (GapSignal.RATING.value, "missing_knowledge"),
    ("none", "agent"),
)
"""Which verdict on an answer speaks for it when its knowledge bases disagree."""


def _branch(signals: list[str]) -> CauseBranch:
    for signal, branch in _PRECEDENCE:
        if signal in signals:
            return branch
    return "unknown"


def _test_question(search: KnowledgeSearch) -> str | None:
    """The dataset case's question a miss read from an eval answer holds as its query.

    A chat answer's miss names its message; an eval answer has none, and nothing
    else records a miss without one.
    """
    if search.message_id is None and search.signal != GapSignal.RETRIEVAL.value:
        return search.query
    return None


def _grouped_by(search: KnowledgeSearch) -> str:
    """What a miss is grouped by: the subject the classifier named, or else its query."""
    return search.subject or search.query


def _cause(verdicts: list[tuple[str, str | None]]) -> tuple[CauseBranch, str | None]:
    """The branch an answer's verdicts decide, and the reason of the first that says it."""
    branch = _branch([signal for signal, _ in verdicts])
    return branch, next(
        (reason for signal, reason in verdicts if _branch([signal]) == branch and reason), None
    )


class _DraftState(NamedTuple):
    drafting: bool
    failed: bool
    stale: bool


def _draft_state(
    row: TopicRow, jobs: dict[UUID, BackgroundJob], changed: dict[UUID, datetime]
) -> _DraftState:
    """Whether a topic's asked-for draft is coming or failed, and whether its draft is stale.

    A failure counts until a newer draft replaces it. A draft is stale once a
    document was added to the knowledge base after it was written: it may repeat
    or contradict that document. A covered or dismissed topic needs no draft.
    """
    topic = row.topic
    job = jobs.get(topic.draft_job_id) if topic.draft_job_id is not None else None
    drafted = topic.drafted_at
    added = changed.get(topic.knowledge_base_id)
    return _DraftState(
        drafting=job is not None and job.status in DRAFTING_JOB,
        failed=job is not None
        and job.status in ("dead", "cancelled")
        and (drafted is None or drafted < job.created_at),
        stale=row.status == TopicStatus.OPEN.value
        and drafted is not None
        and added is not None
        and drafted < added,
    )


def _cited[T](numbers: list[int], numbered: list[T]) -> tuple[list[T], int]:
    """What a model cited by number, and how many of its numbers named nothing."""
    distinct_numbers = list(dict.fromkeys(numbers))
    cited = [numbered[n - 1] for n in distinct_numbers if 1 <= n <= len(numbered)]
    return cited, len(distinct_numbers) - len(cited)


def draft_fingerprint(topic: KnowledgeGapTopic) -> str:
    """Pin the passage and provenance; editing either invalidates a paid check."""
    return hashlib.sha256(
        json.dumps(
            {
                "title": topic.draft_title,
                "content": topic.draft_content,
                "sources": topic.draft_sources,
                "evidence_run_ids": sorted(str(key) for key in topic.draft_evidence_run_ids or []),
                "evidence_input_hashes": sorted(topic.draft_evidence_input_hashes or []),
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


class KnowledgeGapService:
    """Finds, groups and reports what agents could not find in their knowledge bases."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _knowledge_base(
        self, ctx: AuthContext, knowledge_base_id: UUID, *, edit: bool = False
    ) -> KnowledgeBase:
        """The caller's organization's knowledge base, if they may read it - or change it."""
        kb = await knowledge_base_repo.get_by_id(self.db, knowledge_base_id)
        allowed = (
            kb is not None
            and kb.organization_id == ctx.organization_id
            and await (writable_kb if edit else readable_kb)(self.db, ctx, kb)
        )
        if kb is None or not allowed:
            raise _kb_not_found(knowledge_base_id)
        return kb

    async def _agents(self, ctx: AuthContext, ids: list[UUID]) -> dict[UUID, KnowledgeGapAgent]:
        found = await agent_repo.get_many(self.db, ids, organization_id=ctx.organization_id)
        return {
            agent_id: KnowledgeGapAgent(
                id=agent_id,
                name=a.name,
                slug=a.slug,
                has_avatar=a.has_avatar,
                avatar_color=a.avatar_color,
            )
            for agent_id, a in found.items()
        }

    async def _reads(self, ctx: AuthContext, rows: list[TopicRow]) -> list[KnowledgeGapTopicRead]:
        agents = await self._agents(ctx, sorted({a for row in rows for a in row.agent_ids}))
        bases = await knowledge_base_repo.get_by_ids(
            self.db, sorted({row.topic.knowledge_base_id for row in rows})
        )
        writable = {kb_id for kb_id, kb in bases.items() if await writable_kb(self.db, ctx, kb)}
        covered = {
            row.topic.id: document_id
            for row in rows
            if row.status == TopicStatus.COVERED.value
            and (document_id := row.topic.covered_by_document_id) is not None
        }
        documents = await knowledge_gap_repo.documents_by_id(
            self.db, list(covered.values()), organization_id=ctx.organization_id
        )
        covering = {topic_id: _covering(documents[doc]) for topic_id, doc in covered.items()}
        jobs = await background_job_repo.get_many(
            self.db, [job_id for row in rows if (job_id := row.topic.draft_job_id) is not None]
        )
        changed = await knowledge_gap_repo.last_document_added(
            self.db, list(bases), organization_id=ctx.organization_id
        )
        return [
            KnowledgeGapTopicRead(
                id=row.topic.id,
                knowledge_base_id=row.topic.knowledge_base_id,
                knowledge_base_name=bases[row.topic.knowledge_base_id].name,
                status=TopicStatus(row.status).value,
                label=row.subjects[0] if row.subjects else row.queries[0] if row.queries else "",
                question_count=row.question_count,
                asker_count=row.asker_count,
                test_question_count=row.test_questions,
                last_asked_at=row.last_asked_at,
                examples=_distinct(row.queries, keep=EXAMPLES),
                agents=[agents[a] for a in row.agent_ids if a in agents],
                dismissed_at=row.topic.dismissed_at,
                covered_at=row.topic.covered_at
                if row.status == TopicStatus.COVERED.value
                else None,
                covered_by=covering.get(row.topic.id),
                has_draft=row.topic.draft_content is not None,
                draft_askers=row.topic.draft_askers,
                drafting=(state := _draft_state(row, jobs, changed)).drafting,
                draft_failed=state.failed,
                draft_stale=state.stale,
                can_edit=row.topic.knowledge_base_id in writable,
            )
            for row in rows
        ]

    async def _list(
        self,
        ctx: AuthContext,
        knowledge_base_ids: list[UUID],
        *,
        agent_id: UUID | None,
        status: TopicStatusLiteral | None,
        skip: int,
        limit: int,
        topic_ids: Sequence[UUID] | None = None,
    ) -> KnowledgeGapTopicList:
        threshold = settings.KNOWLEDGE_GAP_MIN_SIMILARITY
        rows, total = await knowledge_gap_repo.list_topics(
            self.db,
            organization_id=ctx.organization_id,
            knowledge_base_ids=knowledge_base_ids,
            threshold=threshold,
            status=status,
            agent_id=agent_id,
            skip=skip,
            limit=limit,
            topic_ids=topic_ids,
        )
        ungrouped = await knowledge_gap_repo.count_ungrouped(
            self.db,
            organization_id=ctx.organization_id,
            knowledge_base_ids=knowledge_base_ids,
            threshold=threshold,
            agent_id=agent_id,
        )
        counts = await knowledge_gap_repo.topics_per_knowledge_base(
            self.db,
            organization_id=ctx.organization_id,
            knowledge_base_ids=knowledge_base_ids,
            threshold=threshold,
            status=status,
            agent_id=agent_id,
        )
        bases = await knowledge_base_repo.get_by_ids(self.db, [kb_id for kb_id, _, _ in counts])
        return KnowledgeGapTopicList(
            items=await self._reads(ctx, rows),
            total=total,
            by_knowledge_base=[
                KnowledgeGapCollectionCount(
                    knowledge_base_id=kb_id,
                    knowledge_base_name=bases[kb_id].name,
                    topics=topics,
                    questions=questions,
                )
                for kb_id, topics, questions in counts
            ],
            ungrouped=ungrouped,
        )

    async def list_for_knowledge_base(
        self,
        ctx: AuthContext,
        knowledge_base_id: UUID,
        *,
        status: TopicStatusLiteral | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> KnowledgeGapTopicList:
        """The questions one knowledge base could not answer, grouped, the most asked first.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a knowledge base the caller may not read.
        """
        _require_runs_view(ctx)
        kb = await self._knowledge_base(ctx, knowledge_base_id)
        listed = await self._list(
            ctx, [kb.id], agent_id=None, status=status, skip=skip, limit=limit
        )
        listed.can_regroup = await writable_kb(self.db, ctx, kb)
        listed.unchecked = await self._unchecked(ctx, kb.id)
        return listed

    async def _unchecked(self, ctx: AuthContext, knowledge_base_id: UUID) -> int:
        return await knowledge_gap_repo.count_unchecked(
            self.db,
            knowledge_base_id,
            organization_id=ctx.organization_id,
            since=datetime.now(UTC) - CLASSIFY_WINDOW,
        )

    async def _readable_with_misses(self, ctx: AuthContext, *, agent_id: UUID | None) -> list[UUID]:
        candidates = await knowledge_gap_repo.knowledge_bases_with_misses(
            self.db,
            organization_id=ctx.organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            agent_id=agent_id,
        )
        found = await knowledge_base_repo.get_by_ids(self.db, candidates)
        return [
            kb.id
            for kb in found.values()
            if kb.organization_id == ctx.organization_id and await readable_kb(self.db, ctx, kb)
        ]

    async def list_for_organization(
        self,
        ctx: AuthContext,
        *,
        status: TopicStatusLiteral | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> KnowledgeGapTopicList:
        """Every knowledge base's gaps the caller may read, the most asked first.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
        """
        _require_runs_view(ctx)
        readable = await self._readable_with_misses(ctx, agent_id=None)
        return await self._list(ctx, readable, agent_id=None, status=status, skip=skip, limit=limit)

    async def list_for_agent(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        status: TopicStatusLiteral | None = None,
        skip: int = 0,
        limit: int = 50,
        topic_ids: Sequence[UUID] | None = None,
    ) -> KnowledgeGapTopicList:
        """What one agent searched for and did not find, in the knowledge bases the caller reads.

        `topic_ids` narrows the items and their total to those topics; the counts per
        knowledge base and the ungrouped questions stay the agent's.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For an agent the caller may not see.
        """
        _require_runs_view(ctx)
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        if (
            agent is None
            or not (
                await AuthorizationService(self.db).authorize(
                    PrincipalService.context_facts(ctx),
                    Action.AGENTS_VIEW,
                    AgentTarget(agent_id=agent.id, row=agent),
                )
            ).allowed
        ):
            raise NotFoundError(message="Agent not found", details={"agent_id": agent_id})
        readable = await self._readable_with_misses(ctx, agent_id=agent.id)
        return await self._list(
            ctx,
            readable,
            agent_id=agent.id,
            status=status,
            skip=skip,
            limit=limit,
            topic_ids=topic_ids,
        )

    async def _topic(
        self, ctx: AuthContext, topic_id: UUID, *, edit: bool = False
    ) -> KnowledgeGapTopic:
        topic = await knowledge_gap_repo.get_topic(
            self.db, topic_id, organization_id=ctx.organization_id
        )
        if topic is None:
            raise NotFoundError(message="Topic not found", details={"topic_id": topic_id})
        try:
            await self._knowledge_base(ctx, topic.knowledge_base_id, edit=edit)
        except NotFoundError:
            raise NotFoundError(message="Topic not found", details={"topic_id": topic_id}) from None
        return topic

    async def read(self, ctx: AuthContext, topic_id: UUID) -> KnowledgeGapTopicDetail:
        """A topic with its most recent questions, each with the answer it got.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not read.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id)
        row = await self._row(ctx, topic)
        questions = await knowledge_gap_repo.list_questions(
            self.db,
            topic.id,
            organization_id=ctx.organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            agent_id=None,
            limit=TOPIC_QUESTIONS,
        )
        agents = await self._agents(ctx, sorted({q.search.agent_id for q in questions}))
        [summary] = await self._reads(ctx, [row])
        return KnowledgeGapTopicDetail(
            **summary.model_dump(),
            questions=[
                KnowledgeGapQuestion(
                    search_id=q.search.id,
                    query=q.search.query,
                    signal=GapSignal(q.search.signal).value,
                    question=q.question if q.question is not None else _test_question(q.search),
                    test_question=q.question is None and _test_question(q.search) is not None,
                    top_similarity=q.search.top_similarity,
                    result_count=q.search.result_count,
                    agent=agents.get(q.search.agent_id),
                    run_id=q.search.run_id,
                    conversation_id=q.search.conversation_id,
                    answer_message_id=q.answer_message_id,
                    down_rating_comment=q.down_rating_comment,
                    asked_at=q.search.created_at,
                )
                for q in questions
            ],
            draft=await self._draft_read(ctx, topic, row, questions if summary.can_edit else None),
        )

    async def _row(self, ctx: AuthContext, topic: KnowledgeGapTopic) -> TopicRow:
        """What a topic's searches add up to now.

        Raises:
            NotFoundError: When every question it held is gone, or no longer
                counts as a miss.
        """
        rows, _ = await knowledge_gap_repo.list_topics(
            self.db,
            organization_id=ctx.organization_id,
            knowledge_base_ids=[topic.knowledge_base_id],
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            status=None,
            agent_id=None,
            topic_id=topic.id,
            skip=0,
            limit=1,
        )
        if not rows:
            raise NotFoundError(message="Topic not found", details={"topic_id": topic.id})
        return rows[0]

    async def _knowledge_tools(
        self, ctx: AuthContext, topic: KnowledgeGapTopic
    ) -> dict[UUID | None, frozenset[str]]:
        """The knowledge search tool's name as each version that searched the topic called it.

        A binding may rename the tool for its model, and the transcript records
        the name the model called; `None` maps to the name it is declared with.
        """
        knowledge = get_capability(KNOWLEDGE_CAPABILITY)
        declared = frozenset(tool.name for tool in knowledge.tools)
        version_ids = await knowledge_gap_repo.topic_versions(
            self.db, topic.id, organization_id=ctx.organization_id
        )
        versions = await agent_repo.get_versions_by_ids(
            self.db, [v for v in version_ids if v is not None], organization_id=ctx.organization_id
        )
        names: dict[UUID | None, frozenset[str]] = {None: declared}
        for version_id, version in versions.items():
            spec = AgentSpec.model_validate(version.spec)
            names[version_id] = frozenset(
                tool.name
                for binding in spec.capabilities
                if binding.id == KNOWLEDGE_CAPABILITY
                for tool in knowledge.effective_tools(binding.tool_overrides)
            )
        return names

    async def _context_files(self, ctx: AuthContext, agent_ids: list[UUID]) -> list[ContextFile]:
        """The enabled context files these agents' published versions read, as the caller may.

        An agent reads its context files whoever runs it; a draft quotes them back
        to the caller, so only the files the caller may view are taken.
        """
        agents = await agent_repo.get_many(self.db, agent_ids, organization_id=ctx.organization_id)
        bound: list[UUID] = []
        for agent_id in sorted(agents):
            version_id = agents[agent_id].current_version_id
            version = (
                await agent_repo.get_version(
                    self.db, version_id, organization_id=ctx.organization_id
                )
                if version_id is not None
                else None
            )
            if version is not None:
                bound.extend(AgentSpec.model_validate(version.spec).context_ids)
        resolved = await ContextService(self.db).resolve_for_agent(ctx, list(dict.fromkeys(bound)))
        readable = [
            file
            for file in resolved
            if (
                await AuthorizationService(self.db).authorize(
                    PrincipalService.context_facts(ctx),
                    Action.CONTEXT_VIEW,
                    ContextTarget(context_id=file.id, row=file),
                )
            ).allowed
        ]
        return readable[:DRAFT_CONTEXT_FILES]

    async def _flags(
        self, ctx: AuthContext, row: TopicRow, questions: list[QuestionRow], text: str
    ) -> list[KnowledgeGapFlag]:
        sources = await knowledge_gap_repo.source_texts(self.db, questions)
        known = [file.content for file in await self._context_files(ctx, row.agent_ids)]
        return _flags(text, sources=sources, known=known)

    async def request_draft(
        self, ctx: AuthContext, topic_id: UUID, *, quoted_usd: Decimal | None = None
    ) -> KnowledgeGapTopicDetail:
        """Queue a draft of a topic's missing passage, as the caller; the topic says it is coming.

        Every refusal :meth:`draft` would make before calling the model is made
        here first, so a draft that cannot run is refused to the person asking
        rather than failing out of sight. The job rebuilds the caller's authority
        when it runs - a key's scopes as they are then - so an administrator
        impersonating somebody cannot start one. While a draft of the topic is
        queued or being written, asking again queues nothing more.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the
                organization, or one impersonating somebody.
            NotFoundError: For a topic in a knowledge base the caller may not
                change, or one with no questions left.
            SystemAgentUnavailableError: The drafter cannot run for this caller.
            ConcurrentChangeError: A draft would now cost more than `quoted_usd`.
        """
        _require_runs_view(ctx)
        if current_impersonator() is not None:
            raise AuthorizationError(
                message="A draft runs as you, so ask for it signed in as yourself",
                details={"topic_id": topic_id},
            )
        topic = await self._topic(ctx, topic_id, edit=True)
        await self._row(ctx, topic)
        kb = await self._knowledge_base(ctx, topic.knowledge_base_id, edit=True)
        await SystemAgentRunner(self.db).require_runnable(
            ctx, key=KNOWLEDGE_GAP_DRAFTER.key, agent_id=kb.gap_drafter_agent_id
        )
        await self._within_quote(ctx, topic_id, quoted_usd)
        job_id = await enqueue(
            self.db,
            DRAFT_TOPIC,
            DraftTopic(
                organization_id=ctx.organization_id,
                topic_id=topic.id,
                user_id=ctx.user_id,
                api_key_id=ctx.api_key_id,
                quoted_usd=quoted_usd,
            ),
            organization_id=ctx.organization_id,
            dedupe_key=f"knowledge-draft:{topic.id}",
            dedupe_active=True,
        )
        if job_id is not None:
            await knowledge_gap_repo.update_topic(
                self.db, topic=topic, update_data={"draft_job_id": job_id}
            )
        return await self.read(ctx, topic.id)

    async def draft_estimate(self, ctx: AuthContext, topic_id: UUID) -> KnowledgeGapDraftEstimate:
        """The most one draft of a topic costs: its longest prompt at the drafter's price.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not change.
            SystemAgentUnavailableError: The drafter cannot run for this caller.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id, edit=True)
        kb = await self._knowledge_base(ctx, topic.knowledge_base_id, edit=True)
        return KnowledgeGapDraftEstimate(
            total_usd=await self._helper_price(
                ctx,
                key=KNOWLEDGE_GAP_DRAFTER.key,
                agent_id=kb.gap_drafter_agent_id,
                chars=DRAFT_PROMPT_CHARS,
            )
        )

    async def _search_now(
        self, ctx: AuthContext, kb: KnowledgeBase, material: list[DraftingRow]
    ) -> list[tuple[str, str]]:
        queries = _distinct([row.search.query for row in material], keep=DRAFT_SEARCHES)
        return [
            (
                query,
                await search_knowledge_base(
                    query,
                    kb_collection_names=[kb.collection_name],
                    kb_vector_scopes={kb.collection_name: kb.vector_scope},
                    organization_id=ctx.organization_id,
                ),
            )
            for query in queries
        ]

    async def _within_quote(
        self, ctx: AuthContext, topic_id: UUID, quoted_usd: Decimal | None
    ) -> None:
        """Refuse a draft that would now cost more than the price the person agreed to."""
        if quoted_usd is None:
            return
        _held_to_quote((await self.draft_estimate(ctx, topic_id)).total_usd, quoted_usd)

    async def draft(
        self, ctx: AuthContext, topic_id: UUID, *, quoted_usd: Decimal | None = None
    ) -> None:
        """Ask the drafting agent for the passage a topic's questions need, and keep it.

        One run of the organization's seeded knowledge-gap drafter, as the caller:
        checked for model readiness and metered against the drafter's and the
        organization's budgets, and listed in
        Activity. It is shown the topic's newest questions, the answers they got,
        what each search returned then and what searching for them returns now,
        what readers said - with what identifies people taken out - and the
        context files of the agents that were asked, those the caller may read.
        What it writes is kept on the topic as a draft for a person, with how
        many people its questions came from; nothing is added to the knowledge
        base. It replaces the topic's draft, so it takes what dismissing does: a
        caller who may change the topic's knowledge base.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not
                change, or one with no questions left.
            BadRequestError: Somebody whose question the draft read was erased,
                or was busy being changed, while it was being written.
            SystemAgentUnavailableError: The drafter cannot run for this caller.
            SystemAgentRunError: The run ended without an answer, as a budget
                refusal does; it is recorded.
            SystemAgentOutputError: The drafter answered in a shape that could not
                be read.
            ConcurrentChangeError: The drafter, its model or its price changed after
                the request, so the draft would now cost more than `quoted_usd`.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id, edit=True)
        kb = await self._knowledge_base(ctx, topic.knowledge_base_id, edit=True)
        drafter_id, version_id = kb.gap_drafter_agent_id, None
        if quoted_usd is not None:
            drafter, version, price = await self._priced_helper(
                ctx,
                key=KNOWLEDGE_GAP_DRAFTER.key,
                agent_id=kb.gap_drafter_agent_id,
                chars=DRAFT_PROMPT_CHARS,
            )
            _held_to_quote(price, quoted_usd)
            drafter_id, version_id = drafter.id, version.id
        material = await knowledge_gap_repo.drafting_material(
            self.db,
            topic.id,
            organization_id=ctx.organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            limit=DRAFT_QUESTIONS,
            knowledge_tools=await self._knowledge_tools(ctx, topic),
        )
        if not material:
            raise NotFoundError(message="Topic not found", details={"topic_id": topic_id})
        askers = await personal_data_repo.askers_of(
            self.db, {row.search.run_id for row in material}
        )
        found_now = await self._search_now(ctx, kb, material)
        documents = await knowledge_gap_repo.documents_named(
            self.db,
            kb.id,
            _found_filenames(
                [*(found for _, found in found_now), *(row.found for row in material)]
            ),
            organization_id=ctx.organization_id,
            limit=DRAFT_DOCUMENTS,
        )
        context_files = await self._context_files(
            ctx, list(dict.fromkeys(row.search.agent_id for row in material))
        )
        # A quoted draft runs the drafter and version it was priced on, not whichever the
        # knowledge base names once the searches above return.
        result = await SystemAgentRunner(self.db).run(
            ctx,
            key=KNOWLEDGE_GAP_DRAFTER.key,
            agent_id=drafter_id,
            version_id=version_id,
            prompt=_drafting_prompt(kb.name, material, documents, context_files, found_now),
            output_type=KnowledgeGapDraft,
            knowledge_base_ids=[kb.id],
        )
        if askers - await personal_data_repo.present_among(self.db, askers):
            raise BadRequestError(
                message=(
                    "Somebody whose question this draft was written from is being erased, or "
                    "their data is being changed right now, so it was not kept. Draft the "
                    "topic again."
                ),
                details={"topic_id": topic.id},
            )
        cited_documents, unknown_documents = _cited(result.output.documents, documents)
        cited_questions, unknown_questions = _cited(
            result.output.questions, [row.search for row in material]
        )
        cited_context, unknown_context = _cited(result.output.context_files, context_files)
        await self.record_draft(
            ctx,
            KnowledgeGapReport(
                topic_id=topic.id,
                title=result.output.title,
                content=result.output.content,
                sources=[
                    *(KnowledgeGapSource(kind="document", id=doc.id) for doc in cited_documents),
                    *(KnowledgeGapSource(kind="question", id=s.id) for s in cited_questions),
                    *(KnowledgeGapSource(kind="context", id=f.id) for f in cited_context),
                ],
                already_covered=result.output.already_covered,
            ),
            run_id=result.run.id,
            unverified=unknown_documents + unknown_questions + unknown_context,
            askers=len(askers),
            source_runs={row.search.run_id for row in material},
            source_inputs=[
                text for row in material for text in (row.question, row.search.query) if text
            ],
        )

    async def record_draft(
        self,
        ctx: AuthContext,
        report: KnowledgeGapReport,
        *,
        run_id: UUID | None = None,
        unverified: int = 0,
        source_runs: set[UUID] | None = None,
        source_inputs: list[str] | None = None,
        askers: int | None = None,
    ) -> None:
        """Keep proposed content on a topic, replacing any earlier draft.

        The one way a passage reaches a topic, whoever drafted it. Every source is
        verified first: a document must belong to the topic's knowledge base, a
        question must be one of the topic's searches, a context file must be one
        the caller may read. One that is not is left
        out and counted with `unverified` - which the caller passes for sources
        it could not even resolve - so the draft never shows a source nobody
        checked. At most :data:`MAX_DRAFT_SOURCES` are kept. Any credential the
        text repeats is redacted. `askers` is how many different people asked the questions the draft came
        from, kept so a draft from one person's questions is shown as such.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not change.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, report.topic_id, edit=True)
        if source_runs is None:
            evidence = await knowledge_gap_repo.topic_evidence(
                self.db, topic.id, organization_id=ctx.organization_id
            )
            if len(evidence) > 1000:
                raise BadRequestError(
                    message="The topic has too much source material to track safely"
                )
            source_runs = {row.run_id for row in evidence}
            sources = await authoring_repo.evidence_inputs(
                self.db,
                organization_id=ctx.organization_id,
                run_ids=list(source_runs),
                conversation_ids=[],
            )
            if sources.truncated:
                raise BadRequestError(
                    message="The topic has too much source material to track safely"
                )
            source_inputs = [*sources.inputs, *(row.query for row in evidence)]
        named = list(dict.fromkeys((source.kind, source.id) for source in report.sources))
        questions = await knowledge_gap_repo.member_queries(
            self.db, topic.id, organization_id=ctx.organization_id
        )
        documents = await knowledge_gap_repo.documents_in(
            self.db,
            topic.knowledge_base_id,
            [source_id for kind, source_id in named if kind == "document"],
            organization_id=ctx.organization_id,
        )
        context_files = await self._readable_context(
            ctx, [source_id for kind, source_id in named if kind == "context"]
        )
        verified = [
            {"kind": kind, "id": str(source_id)}
            for kind, source_id in named
            if (kind == "document" and source_id in documents)
            or (kind == "question" and source_id in questions)
            or (kind == "context" and source_id in context_files)
        ]
        await knowledge_gap_repo.update_topic(
            self.db,
            topic=topic,
            update_data={
                "draft_title": _redacted(report.title),
                "draft_content": _redacted(report.content),
                "draft_evidence_run_ids": sorted(source_runs),
                "draft_evidence_input_hashes": sorted(
                    {input_hash(text) for text in source_inputs or []}
                ),
                "draft_sources": verified[:MAX_DRAFT_SOURCES],
                "draft_unverified": unverified + len(named) - len(verified),
                "draft_askers": askers,
                "draft_already_covered": report.already_covered,
                "draft_author": DraftAuthor.MODEL.value,
                "draft_run_id": run_id,
                "drafted_by_user_id": ctx.user_id,
                "drafted_at": datetime.now(UTC),
            },
        )

    async def _readable_context(
        self, ctx: AuthContext, context_ids: list[UUID]
    ) -> dict[UUID, ContextFile]:
        """The organization's context files among these ids that the caller may read."""
        found = await context_repo.get_many(
            self.db, context_ids, organization_id=ctx.organization_id
        )
        return {
            file_id: file
            for file_id, file in found.items()
            if (
                await AuthorizationService(self.db).authorize(
                    PrincipalService.context_facts(ctx),
                    Action.CONTEXT_VIEW,
                    ContextTarget(context_id=file.id, row=file),
                )
            ).allowed
        }

    async def _draft_read(
        self,
        ctx: AuthContext,
        topic: KnowledgeGapTopic,
        row: TopicRow,
        asked: list[QuestionRow] | None,
    ) -> KnowledgeGapDraftRead | None:
        """A topic's draft, with each source named - and left out if it is gone since.

        With what is still to fill in, and what may identify somebody when the
        topic's questions are `asked`: only somebody who may add it is shown that.
        """
        if topic.draft_content is None or topic.drafted_at is None:
            return None
        questions = await knowledge_gap_repo.member_queries(
            self.db, topic.id, organization_id=ctx.organization_id
        )
        documents = await knowledge_gap_repo.documents_in(
            self.db,
            topic.knowledge_base_id,
            [UUID(s["id"]) for s in topic.draft_sources if s["kind"] == "document"],
            organization_id=ctx.organization_id,
        )
        context_files = await self._readable_context(
            ctx, [UUID(s["id"]) for s in topic.draft_sources if s["kind"] == "context"]
        )
        sources: list[KnowledgeGapSourceRead] = []
        for source in topic.draft_sources:
            source_id = UUID(source["id"])
            if source["kind"] == "document" and source_id in documents:
                sources.append(
                    KnowledgeGapSourceRead(
                        kind="document", id=source_id, label=documents[source_id].filename
                    )
                )
            elif source["kind"] == "question" and source_id in questions:
                sources.append(
                    KnowledgeGapSourceRead(
                        kind="question", id=source_id, label=questions[source_id]
                    )
                )
            elif source["kind"] == "context" and source_id in context_files:
                sources.append(
                    KnowledgeGapSourceRead(
                        kind="context", id=source_id, label=context_files[source_id].name
                    )
                )
        title = topic.draft_title or ""
        return KnowledgeGapDraftRead(
            title=title,
            content=topic.draft_content,
            sources=sources,
            unverified=topic.draft_unverified,
            drafted_at=topic.drafted_at,
            run_id=topic.draft_run_id,
            already_covered=topic.draft_already_covered,
            blanks=_blanks(f"{title}\n{topic.draft_content}"),
            flags=[]
            if asked is None
            else await self._flags(ctx, row, asked, f"{title}\n{topic.draft_content}"),
        )

    async def save_content(
        self, ctx: AuthContext, topic_id: UUID, data: KnowledgeGapContent
    ) -> KnowledgeGapTopicDetail:
        """Keep what a person wrote, or kept of a draft, as the topic's content.

        Nothing is added to the knowledge base. It replaces the draft's text, so
        it takes what drafting does: a caller who may change the topic's
        knowledge base. Any credential the text holds is redacted; nothing else
        a person writes is changed.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not change.
            BadRequestError: For a topic that is not open: reopen it first.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id, edit=True)
        _require_open(await self._row(ctx, topic))
        await self._keep(ctx, topic, data)
        return await self.read(ctx, topic.id)

    async def _keep(
        self, ctx: AuthContext, topic: KnowledgeGapTopic, data: KnowledgeGapContent
    ) -> KnowledgeGapTopic:
        """Replace a topic's draft text with a person's.

        A model's draft kept as it was stays the model's, with its run and its
        sources. Changed, it is the person's: what the model cited and found no
        longer speaks for it.
        """
        title, content = _redacted(data.title), _redacted(data.content)
        if (title, content) == (topic.draft_title, topic.draft_content):
            return topic
        return await knowledge_gap_repo.update_topic(
            self.db,
            topic=topic,
            update_data={
                "draft_title": title,
                "draft_content": content,
                "draft_sources": [],
                # Editing cannot make old learning questions into fresh test data.
                "draft_evidence_run_ids": topic.draft_evidence_run_ids,
                "draft_evidence_input_hashes": topic.draft_evidence_input_hashes,
                "draft_unverified": 0,
                "draft_askers": None,
                "draft_already_covered": False,
                "draft_author": DraftAuthor.PERSON.value,
                "draft_run_id": None,
                "drafted_by_user_id": ctx.user_id,
                "drafted_at": datetime.now(UTC),
            },
        )

    async def add_content(
        self,
        ctx: AuthContext,
        topic_id: UUID,
        data: KnowledgeGapContentAdd,
        *,
        vector_store: BaseVectorStore,
    ) -> KnowledgeGapTopicDetail:
        """Add a topic's content to its knowledge base as a document, and mark the topic covered.

        The content is kept as the topic's draft and uploaded as a Markdown
        document through the same path a file upload takes - the budget, the
        embedding model and the parsing queue - recorded as added from the
        topic by the caller. Adding changes the knowledge base, so it takes a
        caller who may change it, by their role or a grant on it, and it is
        audited.

        Content still asking for a detail to fill in, written `{{...}}`, is
        refused. So is content flagged as possibly identifying somebody -
        personal data, or a number or code it repeats from people's questions -
        unless the caller confirms each flag it holds now, with at least as many
        matches: one that appeared since the caller looked - a new category, or
        more of one - is not confirmed by having confirmed the others.
        A topic covered by a document already takes no second one.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not
                change, or one with no questions left.
            AlreadyExistsError: For a topic a document covers already.
            BadRequestError: For a dismissed topic; naming `title` or `content`, for a
                detail still to fill in, or for content with more digits than the
                phone number check reads.
            IdentifyingContentError: For a flag the caller did not confirm.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id, edit=True)
        kb = await self._knowledge_base(ctx, topic.knowledge_base_id, edit=True)
        # Held to the commit, so two additions at once find the first one's document.
        topic = await knowledge_gap_repo.lock_topic(self.db, topic)
        row = await self._row(ctx, topic)
        if row.status == TopicStatus.COVERED.value:
            raise AlreadyExistsError(
                message="A document covers this topic already; reopen it to add another",
                details={"topic_id": topic.id, "document_id": topic.covered_by_document_id},
            )
        _require_open(row)
        for field, value in (("title", data.title), ("content", data.content)):
            blanks = _blanks(value)
            if blanks:
                raise refused_field(
                    field, f"Fill in or remove what is still to fill in: {', '.join(blanks)}"
                )
        text = f"{data.title}\n{data.content}"
        if phone_text_error(text, pii.PHONE_REGIONS) is not None:
            raise refused_field(
                "content",
                "This holds more digits than can be checked for phone numbers; split it "
                "into smaller documents.",
            )
        questions = await knowledge_gap_repo.list_questions(
            self.db,
            topic.id,
            organization_id=ctx.organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            agent_id=None,
            limit=None,
        )
        flags = await self._flags(ctx, row, questions, text)
        confirmed = {(flag.kind, flag.value): flag.count for flag in data.confirmed}
        if any(confirmed.get((flag.kind, flag.value), 0) < flag.count for flag in flags):
            raise IdentifyingContentError(
                details={"flags": [flag.model_dump(mode="json") for flag in flags]}
            )
        topic = await self._keep(ctx, topic, data)
        title, content = topic.draft_title or "", topic.draft_content or ""
        uploaded = await RAGDocumentService(self.db).dispatch_upload(
            ctx=ctx,
            collection=kb,
            file_data=f"# {title}\n\n{content}\n".encode(),
            filename=_filename(title),
            replace=False,
            vector_store=vector_store,
            organization_id=ctx.organization_id,
            knowledge_base_id=kb.id,
            knowledge_gap_topic_id=topic.id,
        )
        document_id = UUID(uploaded.id)
        await knowledge_gap_repo.update_topic(
            self.db,
            topic=topic,
            update_data={
                "status": TopicStatus.COVERED.value,
                "covered_by_document_id": document_id,
                "covered_by_user_id": ctx.user_id,
                "covered_at": datetime.now(UTC),
            },
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="knowledge_gap.content_added",
            target_type="knowledge_gap_topic",
            target_id=str(topic.id),
            details={
                "knowledge_base_id": str(kb.id),
                "document_id": str(document_id),
                "flags": len(flags),
                "confirmed_identifying": bool(flags),
            },
        )
        return await self.read(ctx, topic.id)

    async def set_status(
        self, ctx: AuthContext, topic_id: UUID, status: DecidedStatusLiteral
    ) -> KnowledgeGapTopicDetail:
        """Dismiss a topic that needs no content, or reopen one - a covered one too.

        A dismissed topic keeps taking the questions that belong to it, so it
        does not come back as a new topic the next time one is asked. Either
        leaves the topic no longer covered; the document stays in the
        knowledge base.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic in a knowledge base the caller may not change.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id, edit=True)
        dismissed = status == TopicStatus.DISMISSED.value
        await knowledge_gap_repo.update_topic(
            self.db,
            topic=topic,
            update_data={
                "status": status,
                "dismissed_by_user_id": ctx.user_id if dismissed else None,
                "dismissed_at": datetime.now(UTC) if dismissed else None,
                "covered_by_document_id": None,
                "covered_by_user_id": None,
                "covered_at": None,
            },
        )
        return await self.read(ctx, topic.id)

    async def add_to_dataset(
        self, ctx: AuthContext, topic_id: UUID, dataset_id: UUID
    ) -> KnowledgeGapCasesAdded:
        """Turn a topic's questions into dataset cases, in one new version.

        Each case is the person's question and, as its counter-example, the
        answer the agent gave without the missing content - so once a document
        is added, an eval over the dataset shows whether the answers changed.
        The :data:`TOPIC_TO_DATASET` most recent answers are taken; a question
        asked over the HTTP API keeps no answer and is skipped.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a topic the caller may not read, or a dataset they
                may not edit.
        """
        _require_runs_view(ctx)
        topic = await self._topic(ctx, topic_id)
        questions = await knowledge_gap_repo.list_questions(
            self.db,
            topic.id,
            organization_id=ctx.organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            agent_id=None,
            limit=TOPIC_TO_DATASET,
        )
        message_ids = list(
            dict.fromkeys(q.answer_message_id for q in questions if q.answer_message_id)
        )
        unanswered = sum(1 for q in questions if q.answer_message_id is None)
        version, skipped = await DatasetService(self.db).add_from_messages(
            ctx, dataset_id, message_ids
        )
        return KnowledgeGapCasesAdded(
            dataset_id=dataset_id,
            version=None if version is None else version.number,
            added=len(message_ids) - skipped,
            skipped=skipped + unanswered,
        )

    async def regroup(self, ctx: AuthContext, knowledge_base_id: UUID) -> None:
        """Group a knowledge base's waiting misses now, rather than at the next scheduled pass.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a knowledge base the caller may not change.
        """
        _require_runs_view(ctx)
        kb = await self._knowledge_base(ctx, knowledge_base_id, edit=True)
        # Imported here: the task module imports this service.
        from app.worker.tasks.knowledge_gap_tasks import group_knowledge_gaps

        spawn_after_commit(
            self.db,
            group_knowledge_gaps(
                organization_id=str(ctx.organization_id), knowledge_base_id=str(kb.id)
            ),
            name=f"group-knowledge-gaps-{kb.id}",
        )

    async def classify(self, principal: Principal, knowledge_base_id: UUID) -> None:
        """Have a model read a knowledge base's recent answers for questions it could not answer.

        Every refusal is made here, before anything runs: the check reads
        other people's questions, answers and comments, so it takes `runs:view`
        across the organization, and records misses on the knowledge base, so it
        takes what dismissing does. The reading itself happens after the
        commit, in runs of the classifier as the caller - metered, checked
        against budgets and listed in Activity - :data:`CLASSIFY_BATCH` answers a
        run and at most :data:`CLASSIFY_PER_REQUEST` a request.

        It runs later with the caller's role rather than this request's
        limits, so it is started only by the caller in person: not through an
        API key, whose scopes the worker would not carry, nor by an
        administrator impersonating them.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the
                organization, or one asking through an API key or impersonation.
            NotFoundError: For a knowledge base the caller may not change.
            SystemAgentUnavailableError: The classifier cannot run for this caller.
        """
        request = await AuthorizationService(self.db).authorize(
            principal,
            Action.REQUEST_GAP_CLASSIFICATION,
            KnowledgeBaseTarget(knowledge_base_id=knowledge_base_id, row=None),
        )
        _require_classification_decision(request, knowledge_base_id)
        # The worker rebuilds membership without the request's admin bypass, so
        # readiness and KB access must use that same job authority before enqueue.
        job = await PrincipalService(self.db).direct_job_facts(
            organization_id=principal.organization_id, user_id=principal.subject_id
        )
        ctx, kb = await self._classification_access(job, knowledge_base_id)
        await SystemAgentRunner(self.db).require_runnable(
            ctx, key=KNOWLEDGE_GAP_CLASSIFIER.key, agent_id=kb.gap_classifier_agent_id
        )
        await enqueue(
            self.db,
            CLASSIFY_GAPS,
            ClassifyGaps(
                organization_id=ctx.organization_id,
                knowledge_base_ids=[kb.id],
                user_id=ctx.subject_id,
            ),
            organization_id=ctx.organization_id,
            dedupe_key=f"classify-knowledge-gaps:{kb.id}",
            dedupe_active=True,
        )

    async def _classification_access(
        self, principal: Principal, knowledge_base_id: UUID
    ) -> tuple[AuthContext, KnowledgeBase]:
        """Check execution authority and retain the same context and target for the classifier."""
        authz = AuthorizationService(self.db)
        kb = await knowledge_base_repo.get_by_id(self.db, knowledge_base_id)
        decision = await authz.authorize(
            principal, Action.CLASSIFY_GAPS, KnowledgeBaseTarget(knowledge_base_id, kb)
        )
        _require_classification_decision(decision, knowledge_base_id)
        assert kb is not None, "CLASSIFY_GAPS checked the knowledge base"
        return authz.classification_context(principal), kb

    async def improvement_estimate(
        self,
        ctx: AuthContext,
        knowledge_base_ids: Sequence[UUID],
        message_ids: list[UUID],
        *,
        source_run_ids: Sequence[UUID] = (),
        eval_run_ids: Sequence[UUID] = (),
    ) -> Decimal:
        """Reserve a session's bounded source classification and the embeddings grouping it.

        `eval_run_ids` are the failed eval answers the session learns from, read
        beside its chat answers. A session drafts nothing: a person drafts the
        topics it found, one at a time. These are estimates, not a mid-call
        spending cap; every paid step is quoted afresh before it starts. Unknown
        prices refuse automatic work.
        """
        if not message_ids and not eval_run_ids:
            return Decimal(0)
        total = Decimal(0)
        for kb_id in knowledge_base_ids:
            kb = await self._knowledge_base(ctx, kb_id, edit=True)
            candidates = await self._candidates(
                ctx, kb.id, message_ids=message_ids, eval_run_ids=list(eval_run_ids)
            )
            if candidates:
                prompt = _classification_prompt(
                    kb.name, candidates, await self._agent_sources(ctx, candidates)
                )
                classifying = await self._helper_price(
                    ctx,
                    key=KNOWLEDGE_GAP_CLASSIFIER.key,
                    agent_id=kb.gap_classifier_agent_id,
                    chars=len(prompt),
                )
                if classifying is None:
                    raise BadRequestError(message="The knowledge helper has no known model price")
                total += classifying
            resolved = await embeddings_for_collection(kb.collection_name, ctx.organization_id)
            if resolved is None or resolved.key_source.is_degraded:
                raise BadRequestError(
                    message="Knowledge grouping needs this collection's embedding configuration"
                )
            waiting = await knowledge_gap_repo.ungrouped_misses(
                self.db,
                kb.id,
                organization_id=ctx.organization_id,
                threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
                limit=GROUPING_BATCH,
                source_run_ids=source_run_ids,
            )
            tokens = (
                sum(len(row.query.encode("utf-8")) for row in waiting)
                + (len(message_ids) + len(eval_run_ids)) * MAX_QUERY_CHARS
            )
            embedding = price_request(
                RunUsage(input_tokens=tokens),
                resolved.model,
                resolved.provider,
            )
            if embedding is None:
                raise BadRequestError(message="Knowledge grouping has no known embedding price")
            total += embedding
        return total.quantize(Decimal("0.000001"))

    async def _helper_price(
        self, ctx: AuthContext, *, key: str, agent_id: UUID | None, chars: int
    ) -> Decimal | None:
        """The most one run of a knowledge helper costs on a prompt this long; `None` unpriced."""
        _, _, price = await self._priced_helper(ctx, key=key, agent_id=agent_id, chars=chars)
        return price

    async def _priced_helper(
        self, ctx: AuthContext, *, key: str, agent_id: UUID | None, chars: int
    ) -> tuple[Agent, AgentVersion, Decimal | None]:
        """The helper that would run now, its published version, and the most one run of it
        costs on a prompt this long; `None` unpriced."""
        agent = await SystemAgentRunner(self.db).require_runnable(ctx, key=key, agent_id=agent_id)
        version = (
            await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if agent.current_version_id
            else None
        )
        assert version is not None, "require_runnable checked the published version"
        spec = AgentSpec.model_validate(version.spec)
        model = await ModelProfileService(self.db).resolve(ctx, profile_id=spec.model_profile_id)
        priced = price_request(
            RunUsage(input_tokens=(chars + len(spec.instructions)) // 3 + 2000, output_tokens=6000),
            model.model,
            model.provider,
            custom_pricing=model.credential.custom_pricing,
            exchange_rates=model.credential.exchange_rates,
        )
        return agent, version, None if priced is None else priced * steps(spec)

    async def classify_direct_batch(
        self,
        *,
        organization_id: UUID,
        user_id: UUID,
        knowledge_base_id: UUID,
        message_ids: list[UUID] | None = None,
    ) -> tuple[int, int]:
        """Rebuild the direct job's authority for this batch; a departed member stops the check."""
        principal = await PrincipalService(self.db).direct_job_facts(
            organization_id=organization_id, user_id=user_id
        )
        try:
            ctx, kb = await self._classification_access(principal, knowledge_base_id)
        except _InactiveClassificationMember:
            return 0, 0
        return await self._classify_authorized_batch(ctx, kb, message_ids=message_ids)

    async def classify_batch(
        self,
        ctx: AuthContext,
        knowledge_base_id: UUID,
        *,
        message_ids: list[UUID] | None = None,
        eval_run_ids: list[UUID] | None = None,
        improvement_run_id: UUID | None = None,
    ) -> tuple[int, int]:
        """Read the next :data:`CLASSIFY_BATCH` answers in one run, and record its verdicts.

        The knowledge base's newest candidates, or - with `message_ids` - those
        of these answers not read for it yet, as an improvement session sorts
        the answers it found bad. A session also gives `eval_run_ids`, the failed
        eval answers it learns from, read after its chat answers; nothing else
        reads an eval's. The model is shown the instructions and the context files
        of the agent versions that answered, those the caller may read.

        The caller's access is checked again, since a check runs after the
        request that asked for it.

        Returns:
            How many answers were read, and how many of them were misses.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a knowledge base the caller may no longer change.
            SystemAgentUnavailableError: The classifier cannot run for this caller.
            SystemAgentRunError: The run ended without an answer, as a budget
                refusal does; it is recorded.
            SystemAgentOutputError: The classifier answered in a shape that could
                not be read.
        """
        _require_runs_view(ctx)
        kb = await self._knowledge_base(ctx, knowledge_base_id, edit=True)
        return await self._classify_authorized_batch(
            ctx,
            kb,
            message_ids=message_ids,
            eval_run_ids=eval_run_ids,
            improvement_run_id=improvement_run_id,
        )

    async def _classify_authorized_batch(
        self,
        ctx: AuthContext,
        kb: KnowledgeBase,
        *,
        message_ids: list[UUID] | None,
        eval_run_ids: list[UUID] | None = None,
        improvement_run_id: UUID | None = None,
    ) -> tuple[int, int]:
        candidates = await self._candidates(
            ctx, kb.id, message_ids=message_ids, eval_run_ids=eval_run_ids
        )
        if not candidates:
            return 0, 0
        result = await SystemAgentRunner(self.db).run(
            ctx,
            key=KNOWLEDGE_GAP_CLASSIFIER.key,
            agent_id=kb.gap_classifier_agent_id,
            prompt=_classification_prompt(
                kb.name, candidates, await self._agent_sources(ctx, candidates)
            ),
            output_type=KnowledgeGapClassification,
            improvement_run_id=improvement_run_id,
            knowledge_base_ids=[kb.id],
        )
        if improvement_run_id is not None:
            from app.services.improvement_pipeline import ImprovementPipelineService

            await ImprovementPipelineService(self.db).ensure_current(ctx, improvement_run_id)
        verdicts = _verdicts(candidates, result.output.answers)
        # Taken in one order, after the model call, and held to the commit: an
        # erasure of an asker takes the same lock, so it either removed their
        # answer before this reads it or finds the miss to remove afterwards.
        for asker in sorted({v.candidate.asker_id for v in verdicts if v.candidate.asker_id}):
            await hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, asker)
        chat = [v for v in verdicts if v.candidate.message_id is not None]
        answered = [v for v in verdicts if v.candidate.message_id is None]
        kept = await knowledge_gap_repo.still_asked(
            self.db, [v.candidate for v in chat], organization_id=ctx.organization_id
        )
        misses = await knowledge_gap_repo.record_classifications(
            self.db,
            [v for v in chat if v.candidate.message_id in kept],
            kb.id,
            organization_id=ctx.organization_id,
            run_id=result.run.id,
        )
        cleared = await knowledge_gap_repo.eval_answers_kept(
            self.db, [v.candidate.run_id for v in answered], organization_id=ctx.organization_id
        )
        classified, eval_misses = await knowledge_gap_repo.record_eval_classifications(
            self.db,
            [v for v in answered if v.candidate.run_id in cleared],
            kb.id,
            organization_id=ctx.organization_id,
            run_id=result.run.id,
        )
        if classified < len(answered):
            # A discarded answer can have been erased during the model call. Its
            # prompt must not survive only because no classification links to it.
            await personal_data_repo.forget_runs(self.db, [result.run.id])
        return len(verdicts), misses + eval_misses

    async def _candidates(
        self,
        ctx: AuthContext,
        knowledge_base_id: UUID,
        *,
        message_ids: list[UUID] | None,
        eval_run_ids: list[UUID] | None,
    ) -> list[CandidateRow]:
        """The answers one run of the classifier reads: chat answers first, then eval ones."""
        chat = (
            await knowledge_gap_repo.classification_candidates(
                self.db,
                knowledge_base_id,
                organization_id=ctx.organization_id,
                threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
                since=datetime.now(UTC) - CLASSIFY_WINDOW,
                limit=CLASSIFY_BATCH,
                message_ids=message_ids,
            )
            if eval_run_ids is None or message_ids
            else []
        )
        if not eval_run_ids or len(chat) >= CLASSIFY_BATCH:
            return chat
        return chat + await knowledge_gap_repo.eval_answer_candidates(
            self.db,
            knowledge_base_id,
            organization_id=ctx.organization_id,
            run_ids=eval_run_ids,
            limit=CLASSIFY_BATCH - len(chat),
        )

    async def _agent_sources(
        self, ctx: AuthContext, candidates: list[CandidateRow]
    ) -> dict[UUID, _AgentSources]:
        """What each answering version read besides the knowledge base, as the caller may read it.

        Only versions of agents the caller may view, so their instructions reach
        no one the agent was not shared with; their context files are the ones
        the caller may read.
        """
        version_ids = list(
            dict.fromkeys(c.agent_version_id for c in candidates if c.agent_version_id)
        )
        versions = await agent_repo.get_versions_by_ids(
            self.db, version_ids, organization_id=ctx.organization_id
        )
        agents = await agent_repo.get_many(
            self.db,
            list(dict.fromkeys(version.agent_id for version in versions.values())),
            organization_id=ctx.organization_id,
        )
        viewable = await self._viewable_agents(ctx, set(agents))
        sources: dict[UUID, _AgentSources] = {}
        for version_id, version in versions.items():
            if version.agent_id not in viewable:
                continue
            agent = agents[version.agent_id]
            spec = AgentSpec.model_validate(version.spec)
            files = await ContextService(self.db).resolve_for_agent(ctx, list(spec.context_ids))
            readable = [
                file
                for file in files
                if (
                    await AuthorizationService(self.db).authorize(
                        PrincipalService.context_facts(ctx),
                        Action.CONTEXT_VIEW,
                        ContextTarget(context_id=file.id, row=file),
                    )
                ).allowed
            ]
            sources[version_id] = _AgentSources(
                name=agent.name,
                instructions=spec.instructions,
                context_files=readable[:CLASSIFY_CONTEXT_FILES],
            )
        return sources

    async def causes(
        self, ctx: AuthContext, knowledge_base_ids: list[UUID], message_ids: list[UUID]
    ) -> dict[UUID, GapCause]:
        """Why each of these answers went wrong, as read for these knowledge bases.

        Read from the verdicts already recorded; no model is asked. An answer
        rightly refused in any of them is no problem to fix; one missing
        content in any is missing knowledge; one every verdict found no gap in
        is the agent's; one with no verdict at all - no knowledge base, or
        nothing read yet - is unknown, and so the agent's to look at.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a knowledge base the caller may not read.
        """
        _require_runs_view(ctx)
        for knowledge_base_id in knowledge_base_ids:
            await self._knowledge_base(ctx, knowledge_base_id)
        found = await knowledge_gap_repo.classifications_of(
            self.db,
            message_ids,
            knowledge_base_ids,
            organization_id=ctx.organization_id,
        )
        viewable = await self._viewable_agents(
            ctx, {agent_id for agent_id, _ in found.values() if agent_id is not None}
        )
        causes: dict[UUID, GapCause] = {}
        for message_id in message_ids:
            agent_id, verdicts = found.get(message_id, (None, []))
            branch, reason = _cause(verdicts)
            causes[message_id] = GapCause(
                message_id=message_id,
                branch=branch,
                reason=reason if agent_id in viewable else None,
            )
        return causes

    async def eval_causes(
        self, ctx: AuthContext, knowledge_base_ids: list[UUID], run_ids: list[UUID]
    ) -> dict[UUID, tuple[CauseBranch, str | None]]:
        """Why each of these eval answers went wrong, by the run that gave it, as
        :meth:`causes` reads a chat answer: a branch, and the reason when its agent
        may be viewed.

        Raises:
            AuthorizationError: For a caller without `runs:view` across the organization.
            NotFoundError: For a knowledge base the caller may not read.
        """
        _require_runs_view(ctx)
        for knowledge_base_id in knowledge_base_ids:
            await self._knowledge_base(ctx, knowledge_base_id)
        found = await knowledge_gap_repo.eval_classifications_of(
            self.db, run_ids, knowledge_base_ids, organization_id=ctx.organization_id
        )
        viewable = await self._viewable_agents(
            ctx, {agent_id for agent_id, _ in found.values() if agent_id is not None}
        )
        causes: dict[UUID, tuple[CauseBranch, str | None]] = {}
        for run_id in run_ids:
            agent_id, verdicts = found.get(run_id, (None, []))
            branch, reason = _cause(verdicts)
            causes[run_id] = (branch, reason if agent_id in viewable else None)
        return causes

    async def _viewable_agents(self, ctx: AuthContext, agent_ids: set[UUID]) -> set[UUID]:
        """The agents among these the caller may view, whose sources a reason may name."""
        agents = await agent_repo.get_many(
            self.db, sorted(agent_ids), organization_id=ctx.organization_id
        )
        return {
            agent_id
            for agent_id, agent in agents.items()
            if (
                await AuthorizationService(self.db).authorize(
                    PrincipalService.context_facts(ctx),
                    Action.AGENTS_VIEW,
                    AgentTarget(agent_id=agent.id, row=agent),
                )
            ).allowed
        }

    async def waiting_to_be_grouped(self) -> list[tuple[UUID, UUID]]:
        """Every `(organization, knowledge base)` with a miss no topic has taken yet."""
        return await knowledge_gap_repo.knowledge_bases_with_ungrouped_misses(
            self.db, threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY
        )

    async def forget_empty_topics(self) -> int:
        """Remove the topics left with no searches, across the deployment."""
        return await knowledge_gap_repo.delete_empty_topics(self.db)

    async def group_pending(
        self,
        *,
        organization_id: UUID,
        knowledge_base_id: UUID,
        source_run_ids: Sequence[UUID] | None = None,
    ) -> int:
        """Group up to :data:`GROUPING_BATCH` of a knowledge base's ungrouped misses.

        A knowledge base with no misses waiting costs a query and no embedding
        call. One whose embedding credential cannot be resolved is left as it
        is, and its misses wait for a pass that can embed them.

        A pass holds the knowledge base until its transaction ends, so a
        regroup that overlaps the scheduled pass waits and then finds the
        misses that pass placed already taken.

        Returns:
            How many misses were placed in a topic.
        """
        await hold_subject(self.db, LockScope.KNOWLEDGE_GAPS_PER_KNOWLEDGE_BASE, knowledge_base_id)
        misses = await knowledge_gap_repo.ungrouped_misses(
            self.db,
            knowledge_base_id,
            organization_id=organization_id,
            threshold=settings.KNOWLEDGE_GAP_MIN_SIMILARITY,
            limit=GROUPING_BATCH,
            source_run_ids=source_run_ids,
        )
        if not misses:
            return 0
        kb = await knowledge_base_repo.get_by_id(self.db, knowledge_base_id)
        if kb is None or kb.organization_id != organization_id:
            return 0
        resolved = await embeddings_for_collection(kb.collection_name, organization_id)
        if resolved is None:
            logger.warning(
                "knowledge_gaps_not_grouped",
                extra={"knowledge_base_id": str(kb.id), "reason": "no embedding configuration"},
            )
            return 0

        vectors = await self._embed(kb.collection_name, resolved, misses)
        stored = await knowledge_gap_repo.topics_in_space(
            self.db,
            kb.id,
            organization_id=organization_id,
            embedding_model=kb.embedding_model,
        )
        width = len(next(iter(vectors.values())))
        clusters = _assign(
            [(search.id, vectors[_grouped_by(search)]) for search in misses],
            [
                _Cluster(
                    centroid=np.asarray(topic.centroid, dtype=np.float64),
                    size=max(size, 1),
                    topic=topic,
                    searches=[],
                )
                for topic, size in stored
                # A model whose width changed under the same name is another space.
                if len(topic.centroid) == width
            ],
            threshold=settings.KNOWLEDGE_GAP_TOPIC_SIMILARITY,
        )

        placements: list[tuple[UUID, UUID]] = []
        for cluster in clusters:
            if not cluster.moved:
                continue
            centroid = cluster.centroid.tolist()
            if cluster.topic is None:
                topic = await knowledge_gap_repo.create_topic(
                    self.db,
                    organization_id=organization_id,
                    knowledge_base_id=kb.id,
                    centroid=centroid,
                    embedding_model=kb.embedding_model,
                )
            else:
                topic = await knowledge_gap_repo.update_topic(
                    self.db, topic=cluster.topic, update_data={"centroid": centroid}
                )
            placements.extend((topic.id, search_id) for search_id in cluster.searches)
        await knowledge_gap_repo.add_members(self.db, placements)
        return len(placements)

    @staticmethod
    async def _embed(
        collection_name: str, resolved: ResolvedEmbeddings, misses: list[KnowledgeSearch]
    ) -> dict[str, Vector]:
        """Each distinct text a miss is grouped by once, in one request, off the event loop."""
        embedder = embedder_for(collection_name, resolved)
        queries = list(dict.fromkeys(_grouped_by(search) for search in misses))
        embedded = await asyncio.to_thread(embedder.embed_queries, queries)
        return {query: _unit(vector) for query, vector in zip(queries, embedded, strict=True)}
