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
