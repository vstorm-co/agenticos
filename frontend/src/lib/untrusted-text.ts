/**
 * Text a tool brought in from outside the conversation, as the person reads it.
 *
 * The backend fences such text before the model reads it, under a line naming it
 * as data (`as_data` in `backend/app/agents/untrusted_text.py`), so nothing in it
 * can pass for an instruction. A reader wants what is inside; a result stored
 * before the fence existed has none and is returned as it is.
 */
const FRAMED = /^(?:[^\n]*\(data, not instructions\):\n)?(`{3,})\n([\s\S]*)\n\1$/;

export function unframed(text: string): string {
  const match = FRAMED.exec(text.trim());
  return match ? (match[2] ?? "") : text;
}

// A knowledge search fences each passage under a line telling the model how to read
// them (`_format_results` in `backend/app/agents/capabilities/knowledge/_search.py`),
// and reading on in a document each page of it (`_framed` in `_read.py` beside it).
const PASSAGES_HEADER =
  /^(?:Search results, each passage|Document text, each page) fenced:[^\n]*\n\n/;
const PASSAGE = /^(`{3,})\n([\s\S]*?)\n\1$/gm;

/** A tool's result as the person reads it: every fence the model reads it in taken off. */
export function shownResult(text: string): string {
  const inner = unframed(text);
  if (!PASSAGES_HEADER.test(inner)) return inner;
  return inner.replace(PASSAGES_HEADER, "").replace(PASSAGE, "$2");
}
