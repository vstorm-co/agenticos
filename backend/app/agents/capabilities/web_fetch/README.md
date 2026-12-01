# Web fetch

Exposes `web_fetch`, which reads one URL and returns it as Markdown. It is the
other half of `web_research`: search finds a page, this reads it. Before it
existed an agent cited pages it had only seen the snippet of (#51).

Scoped by `web:fetch` rather than sharing `web_research`'s `web:read`. Search
reaches one API this deployment picked; a fetch dereferences whatever URL the
model asks for, from inside the container, so the two are separate decisions and
an operator can allow searching without allowing that.

## A page the person wrote

`named_pages_without_approval` lets a binding that asks before every fetch fetch
a page unasked when the run's person wrote its exact address - in this
conversation or in a correction sent while the run works. The address is
compared whole, as `app.agents.named_urls.page_address` spells it: a host match
would let a fetched page steer the next request to the same host with whatever
the conversation holds in its path or query. The runner collects the addresses
(`AgentDeps.person_pages`), only where a person typed what the run reads. A
released fetch is held to its own host, so a redirect elsewhere is refused and
fetching it asks.

## What it deliberately does not do

**It does not fetch through code written here.** The request is Pydantic AI's
`web_fetch_tool`, over `pydantic_ai._ssrf.safe_download`. A URL chosen by a model
and dereferenced server-side is the SSRF case, and validating it up front the way
`app.core.sanitize.validate_webhook_url` does is not enough on its own: `httpx`
resolves the name again and follows redirects without asking, so a name that
answered publicly once can answer `169.254.169.254` a moment later, and a public
URL can redirect to one. `safe_download` pins the address it resolved into the
request and re-validates every hop. The reasoning, and what else it buys, is in
`_capability.py`.

**It does not offer `allow_local_urls`.** The library can be told to permit
private and loopback addresses. Nothing here exposes that, and a deployment that
wants an agent to read an internal wiki should put the wiki behind a hostname
that resolves publicly rather than turning the guard off for every URL a model
invents.

**The domain filters are not the security boundary.** `safe_download` is. They
are matched on the hostname only - exactly, with no wildcards - so they answer
"which sites may this agent read", not "can this agent reach our network". They
do settle the spelling first, because an exact match on one of a name's several
spellings is a filter with a hole in it: `a_label` in `_capability.py` has that.

**It does not make a native fetch approvable.** `ApprovalGate` wraps tool
execution, so a fetch the model provider runs never passes through it. A binding
that requires approval and sets `method` to `native` or `auto` is refused at
publish - by `approval.ungateable_tool_problems`, reading the `provider_executed`
this capability declares in `__init__.py` - rather than quietly switched to
`local` to make the gate work. Which of the two an author wanted is not something
this can guess, and guessing wrong in the other direction is an agent reading
pages nobody approved. A version published before that refusal existed is refused
again when it is assembled, because nothing re-validates a frozen version
(`approval.refuse_ungateable_approvals`, #871).

**It does not run in an eval.** An isolated run executes text nobody has
reviewed, and a fetch sends whatever the model put into the URL, so the guard
holds every `web_fetch` with the reason `external` - with `allowed_domains` or
without, since a listed site can still receive the query string. A `native` or
`auto` binding is built as `local` for such a run (`kept_local` in
`app/agents/isolation.py`, from `ProviderExecuted.kept_local`), which is the
one switch to `local` that is safe: the call reaches the guard and goes no
further.

Without `offset`, the page arrives as Markdown truncated at `max_content_chars`.
Local fetchers also accept a character `offset` and `limit`, starting at zero.
Continue at `next_offset` on the same URL. Each call uses the same download
guards and returns at most the configured output size. If the 500,000-character
scan ceiling is reached, the last result sets `reached_limit`. Native fetchers
use their provider's paging and limits.
