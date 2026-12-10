"""The text a chunk is embedded and keyword-scored as, which is not always its stored text.

A link's address says nothing about what a chunk means: `[the pricing
page](https://example.com/p?utm_source=x)` embeds and scores better as `the pricing
page`. The stored chunk keeps the address, since it is what a citation shows.

The rules are versioned because a stored vector has to agree with the text it was
made from: the embedding probe re-embeds a stored chunk and compares, so it must
rebuild the exact text the chunk was embedded as. A chunk records the version it
was embedded with in its metadata (`embedding_text`); one stored before has none.
"""

import string

from app.services.rag._blocks import read_blocks

EMBEDDING_TEXT_VERSION = 2
"""The current rules. A chunk with no marker was embedded as its stored text."""


def embedding_text(content: str, version: int | None) -> str:
    """The text a markdown chunk is embedded as under the rules of `version`.

    Version 2: an inline link `[label](dest "title")` becomes its label as
    written, emphasis kept; an autolink `<https://...>` or `<a@b.c>` loses its
    brackets, since its address is the text it shows; a backslash escape loses
    its backslash. Images, inline HTML, code spans and code blocks, reference-style
    links and their definitions are left as written.

    Args:
        content: The chunk's stored text, in the markdown dialect.
        version: The rules to apply; `None` for a chunk stored without a marker,
            which leaves `content` unchanged.

    Returns:
        The text to embed or score.
    """
    if version is None:
        return content
    dropped: list[tuple[int, int]] = []
    for block in read_blocks(content, "markdown"):
        for mark in block.marks:
            if mark.rule == "link":
                # A reference-style link names a definition, not an address.
                if content.startswith("](", mark.label_end):
                    dropped += [(mark.start, mark.start + 1), (mark.label_end, mark.end)]
            elif mark.rule == "autolink":
                # The address is the link's only visible text, so it stays.
                dropped += [(mark.start, mark.start + 1), (mark.end - 1, mark.end)]
            elif content[mark.start + 1] in string.punctuation:
                # Only an escaped ASCII punctuation character loses its backslash.
                dropped.append((mark.start, mark.start + 1))
    kept: list[str] = []
    position = 0
    # Overlapping ranges (an escape inside a link's dropped part) drop once.
    for start, stop in sorted(dropped):
        if start > position:
            kept.append(content[position:start])
        position = max(position, stop)
    kept.append(content[position:])
    return "".join(kept)
