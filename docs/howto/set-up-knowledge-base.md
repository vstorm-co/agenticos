# Set up a knowledge base

Getting an agent to answer from your own documents, end to end. About twenty
minutes, no terminal, and one decision on the way that cannot be undone.

[File processing](../file-processing.md) explains the pipeline; this is the
recipe.

## 1. Create the collection

**Knowledge → New**. Give it a name a person would recognise — it is what
somebody picks from a list later — and a scope, which decides whether it is
yours or the organization's. You can rename it or change its description later
from its page: **More actions → Edit details**. A rename changes nothing that is
indexed.

!!! danger "The embedding model is frozen at creation"

    It is the one choice on this page you cannot change afterwards. The vector
    column is created at that model's width, and two models of equal width still
    write into *different* spaces — so search would go on comparing vectors that
    do not mean the same thing.

    Changing your mind later means creating a new collection and re-ingesting
    everything. The one exception is another ID of the same model, such as a
    Bedrock regional inference profile: the **Embeddings** dialog offers those,
    and moving between them keeps every stored vector. The form offers the models the chosen provider serves and
    preselects the first; take it unless you have a reason not to, and if you
    have one, see [Choosing a model](../choosing-models.md#embeddings-are-a-separate-permanent-choice).

Under **Embeddings**, choose the provider that serves the model and the vault
key that pays for it. Both are required: there is no deployment-wide embedding
key, so a collection without one is refused here rather than created and left
unable to index its first document. The key has to be one for the chosen
provider; if the organization has none yet, the form beside the picker stores
one. The provider and the key can be changed later, the model cannot - see
[File processing](../file-processing.md#embeddings-the-model-whose-endpoint-answers-and-whose-key-pays).

**Ollama** is in the provider list too. It takes no key: choose it, one of its
models, and the **server** it answers at - a service connection registered under
Knowledge → Integrations, the organization's own or one the deployment's
administrator registered for everyone - and the collection's documents never
leave the deployment's own network. The same tab holds OCR servers for
LiteParse, chosen under the parsing settings. To embed through an OpenAI-compatible gateway instead, add
it there as a connection with API style *OpenAI-compatible* and, if it wants a key, an organization
vault key; then choose **Custom (OpenAI-compatible)**, type the model and press **Test** before creating
the collection. A move to another endpoint later is tested against the stored chunks the same way.

A knowledge base created against a collection name that already exists adopts
that collection's provider and key instead - a missing one included, because
every row on one collection has to embed the same way. Give such a collection
a key on its own page afterwards.

## 2. Decide how documents are read

Every collection carries its own ingestion settings, and every upload can
override them. The defaults are sensible; these are the three worth a thought.

**Which parser reads a PDF.**

| | What it is | Pick it when |
|---|---|---|
| `pymupdf` | Local, fast, free — and the only one that extracts embedded images for description | Text-first documents. Start here |
| `liteparse` | Local, layout-aware, keeps tables as ASCII grids rather than flattening them | Documents whose meaning is in their tables |
| `llamaparse` | A cloud service, billed per page, returns markdown | Scanned or awkward documents the local two mangle — and you accept the pages leaving |

**Whether to OCR.** On for scans and photographs of documents, off otherwise. It
is slower and it invents characters on clean text.

**How pages are cut into chunks.** `recursive` splits on structure and is the
right default; `markdown` follows headings, which is better when your documents
genuinely have them; `fixed` is a blunt character count, for when the other two
produce nonsense.

!!! tip "Change one thing at a time"

    These settings interact. If retrieval is poor, change the parser *or* the
    chunking, re-ingest one document, and ask the same question again.

## 3. Put documents in

Two ways, and you can use both in one collection.

**Upload** files directly — the parser you chose reads them, chunks them, embeds
them, and the document shows as `processing` until that finishes.

**Sync a source** — a Google Drive folder or an S3 bucket, re-read on a
schedule, so the collection follows the folder instead of a copy of it. See
[Configure sync sources](configure-sync-sources.md).

!!! warning "If ingestion fails on a fresh install, check the database image"

    The store issues `CREATE EXTENSION IF NOT EXISTS vector` the first time a
    collection is written to, and stock Postgres answers *extension "vector" is
    not available* — a 500 before any row is committed. The image must be
    `pgvector/pgvector:pg16`.

## 4. Give it to an agent

In the Builder, on the agent:

1. Switch on the **Knowledge search** capability.
2. Bind the collection — an agent searches the collections you name and nothing
   else.
3. Set `default_top_k`, the number of chunks a search returns.

**Start at three.** Eight chunks where three would do is the most common quiet
overspend in this product: retrieved text is read on the turn it arrives, on
every turn it is carried, and it is usually the largest thing in the prompt.

Then say so in the instructions. Retrieval puts the text in front of the model;
the instructions decide what it does with it:

```
Answer from the knowledge collection and cite the document you used.
If the collection does not cover it, say so rather than guessing.
```

That second sentence is what turns a confident invention into "I do not have
that" — and it is worth testing deliberately, by asking something you know is
not in the documents.

## 5. Test it

Publish, open the agent's **Test** tab, and ask three questions:

| Ask | You are checking |
|---|---|
| Something clearly in the documents | That retrieval works at all, and that the answer carries a citation |
| Something clearly *not* in them | That it refuses instead of inventing |
| Something on the edge — a detail in a table, or in a scan | Whether the parser actually read that part |

The third is the one that finds real problems, and it is why the parser choice
in step 2 is worth revisiting rather than trusting.

## When it cannot find something that is definitely there

Work down this list; it is roughly in order of how often each is the cause.

1. **Is the document `processing` or failed?** A failed document's error is on
   the document itself and says which stage gave up.
2. **Is the collection bound to *this* agent?** Binding is per agent, and a
   published version carries the bindings it had when it was published.
3. **Did the parser read that part?** Open the document and look at the extracted
   text. A table flattened into prose or a scan with no OCR is invisible to
   search, however clearly you can see it.
4. **Is `default_top_k` too small?** Three is right for a focused corpus and too
   few for a broad one.
5. **Is the page actually empty, or did the request fail?** Both render the same
   "nothing here". Check the network tab before concluding anything.

## Recap

- The **embedding model is frozen at creation**, apart from moving to another
  ID of the same model. It is the only irreversible choice here.
- **`pymupdf` first**, `liteparse` for table-heavy documents, `llamaparse` when
  the pages may leave and the others cannot cope.
- **Start `default_top_k` at three** and raise it only if answers are actually
  missing context.
- Instructions have to say **"say so rather than guessing"** — retrieval alone
  does not stop invention.
- Test with something that is **not** in the documents, and something buried in
  a table.

[The pipeline in detail →](../file-processing.md) ·
[Syncing a folder →](configure-sync-sources.md)
