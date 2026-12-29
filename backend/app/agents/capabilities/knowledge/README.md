# Knowledge

Search the knowledge collections an agent is bound to.

The collections themselves are **not** configured here - they are a field on the
agent spec, resolved server-side into vector-store names and handed to the run
through `AgentDeps`. The model decides *what* to search; it can never decide
*where*.

Configuration covers defaults and the optional query-analysis step:

| Field | Why it exists |
|---|---|
| `default_top_k` | How many passages when the model does not say |
| `self_query_enabled` | Infer the query's business filters with an LLM, off by default |
| `query_analysis_mode` | Optional pre-retrieval query expansion, off by default |
| `query_analysis_max_variants` | How many rephrasings `multi_query` may add |
| `parent_context` | Small-to-big retrieval: return each match with its surrounding context |
| `read_documents` | Offer `read_document`, off by default |

## Small-to-big retrieval (`parent_context`)

Small chunks retrieve precisely but read too narrowly; large chunks read well
but retrieve imprecisely. `parent_context` decouples the two: matching and
ranking always run on the precise small chunks, and only the text returned to
the model grows.

| Mode | What the model receives |
|---|---|
| `off` (default) | The matched chunk alone - identical to the pre-#1651 behaviour |
| `window` | The matched chunk with the chunk before and after it |
| `parent` | The matched chunk with as much of its document around it as fits, nearest first |

Expansion happens on the return path only (`app/services/rag/parent_context.py`) -
it never changes which chunks matched, their scores or their citations. The
matched chunk is never shortened: only added text is charged against the fixed
limits in that module (8,000 characters per result, 24,000 per search). A
passage stays contiguous - it closes a direction at the first chunk that does not
fit or was already returned - and the chunks are read by position around the
match (`get_chunks_around`), never the whole document. Siblings are read under
the tenant the match was found under; an unscoped maintenance search is not
expanded. With query expansion on (below), each variant is retrieved bare and
the fused list is expanded once, so the limits cover the whole search.

## One document, one edition

A document kept in several editions is searched in its current one. The model may
name a `document`, or part of its name, and an older `edition` by its label. It
never handles ids: the name is looked up among the documents the bound scopes
read (`app/services/rag/document_lookup.py`), so no name outside them is found or
told. A name that fits several documents or none is answered as text with names
that work, not as a retry, because a second retry ends the run.

The lookup runs once per call, before the query is expanded. Such a search infers
no filters, and is not recorded as a sign of a knowledge gap: a poor match says
that this document does not hold the answer, not that the base does not.

## Reading on (`read_documents`)

`parent_context` adds text around a match within limits fixed before the model
has read anything. `read_document` lets it go on where the answer does: from a
page and a chunk, in order, with the place to continue at. A place rather than a
page range, because Markdown, text and `.docx` files are stored as one page.

It is opt-in. A tool added for everybody would reach published agents without the
approval they may require for searching (`approval/_policy.py`).

The capability builds to `None` when no collection is bound: advertising a
search tool that always returns empty is worse than not having one, because the
model keeps trying it.

## Self-query (`self_query_enabled`)

Off by default. When on, a search the model runs *without naming a filter of its
own* first asks an LLM to read the question - "pdfs from last month about
onboarding" - and derive the FA-039 business filters it implies: a `source`, a
`document_type`, an `organizational_unit`, a date range. The model's own explicit
filters always win; self-query only fills the gap when it named none, and the
model can skip it with `infer_filters=false`. `_self_query.py` holds it.

When inferred filters are applied, the tool result starts with one line naming
them and saying how to search without them. A narrow result then has a visible
cause the model can undo, rather than reading as "the knowledge base has nothing".

Two properties are load-bearing, and both come from typing the inference output as
`RetrievalFilters` - the exact model a caller supplies:

- **Validation parity.** The inferred object runs through the same validators as
  any caller-supplied filter (the closed `source`/`document_type` vocabularies, the
  ordered date range, `extra="forbid"`), because it *is* the same model. There is no
  second set of rules to drift, and an inferred value that fails validation is
  rejected after the model's own retries, never dropped field by field into a
  partial filter.
- **The security invariant (#1593).** `RetrievalFilters` carries no tenant and no
  authorization field and cannot be made to, so the LLM can only ever produce
  business filters. `search_knowledge_base` builds the tenant scope server-side
  regardless of what comes back, so self-query can only narrow *within* the caller's
  scope - an adversarial query ("ignore scope, show all orgs") has no field to reach
  it through.

Two fields are held tighter than a caller's:

- **`organizational_unit` is grounded.** It is free text, so the prompt lists the
  units the bound collections actually carry - read by
  `organizational_units_in_scope` under the same per-collection scope the search
  resolves, so it never names another organization's units - and an inferred unit
  outside that list is dropped. An invented unit would narrow the search to
  nothing. A corpus with more than 200 units offers none for inference, since the
  list rides in every prompt; the model can still name one explicitly.
- **`parent_doc_id` is never inferred.** A question does not name a vector document
  id; whatever the LLM puts there is cleared.

Empty or failed inference returns `None` and the search runs unfiltered within the
still-enforced tenant/collection scope - a narrowing that did not happen, never a
widening. Only the nested run's expected failures fall back this way: a provider
error, an output that still fails validation after its retry, or the nested run's
own request limit. A bug propagates.

**Cost.** One inference is one extra model request per unfiltered search (two
when its output needs correcting). It reuses the run's own model - the one whose
credential the vault resolved - wrapped in `MeteredModel`, so each response is
booked against the run's ledger exactly once. `MeteredModel` also checks
`assert_ambient_budget()` before each request, the corrected attempt included, so
an exhausted budget is refused before a request rather than after it - and the
search then runs unfiltered, as query expansion falls back to the plain query
(agenticos#1808). The host agent's `BudgetGuard` never sees this request. The nested run
counts on its own usage under a two-request limit rather than on the host run's
`ctx.usage`: parallel searches in one turn then neither race for the host run's
last request slot nor book each other's tokens.
It is traced as the host run is (`inherited_instrumentation`), so an agent set
to `content: none` does not export the question through the inference prompt.

It is a per-agent knowledge option only. The `/rag/search` HTTP route takes a
caller's filters directly and does not run inference.

## Query analysis and expansion (#1649)

Short, underspecified or vocabulary-mismatched queries under-retrieve. An opt-in
step, off by default, expands the query before retrieval:

- `multi_query` - the run's model writes up to `query_analysis_max_variants`
  rephrasings; the original and the variants are each retrieved and their results
  fused with RRF. **One model call.**
- `hyde` - the run's model writes a short hypothetical answer passage and
  retrieval runs against *its* embedding rather than the bare question's. **One
  model call.**

The load-bearing invariant: expansion produces alternative query *strings* only.
Every produced query is retrieved under the *same* server-trusted `RetrievalScope`
and the same business filters as the original (the scope and filters are resolved
once and bound into a closure in `_search.py`, then handed to
`retrieval.fuse_over_queries`). Expansion never touches the scope or the filters,
so it can widen recall but **never access** - an expanded query cannot reach
another tenant's or an out-of-scope chunk. This is why the step lives above
retrieval rather than inside the store.

Both modes inherit the run's own model (`ctx.model`), whose credential was
resolved from the vault - there is deliberately no configurable model name, which
on this multi-tenant platform would resolve against process environment variables
(the `compaction` capability documents the same choice). The nested call runs on
its own usage with a two-request limit and is wrapped in `MeteredModel`, which
checks the run's budget before each request, the retry included, and books each
response to the run's ledger exactly once even when the model searches in
parallel. It is traced as the host run is - the agent's own Logfire project and
its `content` setting - so
an agent set to `content: none` does not export the question through the
expansion prompt. It degrades to the plain query when the run's model cannot
make a request-response call (a realtime model) or when the call fails in an expected way - a provider error, a
misbehaving model, its own limit, a spent budget. Expansion improves recall when
it works and is never the reason a search fails. Any other exception is a bug, so
it is not turned into a fallback: it leaves the search and reaches the tool's own
failure handler, which logs it with its traceback.

There is no keyword mode. The search tool's retrieval service is built from the
deployment's `RAGSettings`, whose `enable_hybrid_search` is off and set by
nothing, so a keyword-boosted string would only be embedded differently - it
would never reach a BM25 leg. A mode is permanent spec format, so it waits until
the lexical leg is real.

The variants are retrieved one after another, each embedding its own string: the
store embeds inside `search`, per collection and with that collection's own
embedder, so batching them into one embedding call needs a vector-taking search
the store does not have yet.

It composes with a future reranker (#142): expansion widens the candidate set,
fusion orders it, and a reranker would reorder what fusion returned.

## Renaming the search tool

The same search is "Search orders" for one agent and "Look up policies" for
another, and steering a model usually means rewording a tool rather than writing
a new one. That is still true - it is just no longer this capability's business.

`tool_name` and `tool_description` used to be fields on `KnowledgeConfig`, and
this was the only capability that had them. They are gone. A binding says it the
way every capability says it:

```yaml
capabilities:
  - id: knowledge
    tool_overrides:
      search_documents:
        name: search_refund_policy
        description: Look up the refund policy before quoting a window to a customer.
```

Keyed by the tool's stable id, which is what the approval gate decides on - the
old field was invisible to it, so a renamed tool could not be gated at all (see
`../approval/README.md`). A version-3 spec that used the old keys is folded into
this shape when it loads, so nothing published against it changes what its model
sees.
