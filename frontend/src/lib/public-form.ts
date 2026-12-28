/**
 * A public page's form: what its frame asks, and how the page around it answers.
 *
 * On a public link the page cannot reach the network - its policy says
 * `connect-src 'none'` - so `agenticos.submit(values)` posts the values to the
 * frame's parent instead. The parent sends them to the link's form route, which
 * hands them to the one form the page's version declares, and tells the page a
 * short code. The page never learns the form's address or anything of its answer
 * beyond that code.
 */

/** What the platform script inside a page posts when it calls `agenticos.submit`. */
const SUBMIT = "agenticos:submit";

/** What the parent posts back, under the same nonce and id. */
export const SUBMIT_RESULT = "agenticos:submit-result";

/** One field the form refused, as the page is told: its name and the validator's word. */
export interface SubmitProblem {
  field: string;
  kind: string;
}

/** What the page's promise settles with: `sent`, or the code it rejects with. */
export interface SubmitResult {
  status: "sent" | "invalid_input" | "rate_limited" | "unavailable" | "busy" | "failed";
  problems?: SubmitProblem[];
}

/**
 * The request a message from this frame makes, or null unless it is a `submit` from
 * this load of the page.
 *
 * Only the frame's own window counts, under the nonce the server minted for this
 * load; anything else - another frame, a page that was replaced - is dropped. Values
 * that are not a plain object come back with `values: null`, to be refused.
 */
export function submitFrom(
  event: MessageEvent,
  frame: HTMLIFrameElement | null,
  nonce: string,
): { id: string; values: Record<string, unknown> | null } | null {
  if (frame === null || event.source !== frame.contentWindow) return null;
  const data: unknown = event.data;
  if (typeof data !== "object" || data === null) return null;
  const { type, n, id, values } = data as {
    type?: unknown;
    n?: unknown;
    id?: unknown;
    values?: unknown;
  };
  if (type !== SUBMIT || n !== nonce || typeof id !== "string") return null;
  const plain = typeof values === "object" && values !== null && !Array.isArray(values);
  return { id, values: plain ? (values as Record<string, unknown>) : null };
}

/** The code an answer of the link's form route comes down to, for the page. */
export function submitOutcome(status: number, body: unknown): SubmitResult {
  if (status === 201) return { status: "sent" };
  if (status === 422) {
    const details = (body as { error?: { details?: { problems?: unknown } } } | null)?.error
      ?.details;
    const problems = Array.isArray(details?.problems) ? details.problems : [];
    return {
      status: "invalid_input",
      problems: problems.map((item: unknown) => {
        const named = (item ?? {}) as { field?: unknown; type?: unknown };
        return { field: String(named.field), kind: String(named.type) };
      }),
    };
  }
  if (status === 429) return { status: "rate_limited" };
  if (status === 403 || status === 404) return { status: "unavailable" };
  return { status: "failed" };
}

/**
 * The values as one line of text, for the visitor to read what the page sent.
 *
 * @throws TypeError - A value JSON cannot write, such as a cycle.
 */
export function describeValues(values: Record<string, unknown>): string {
  return Object.entries(values)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}

/**
 * Send a public page's values to the form its version declares.
 *
 * Straight to the API, as the password is: a stranger has no session for a proxy to
 * carry. `version` is the one the visitor was shown, so the values never reach a form
 * a newer version declares; `password` the link's, when it has one.
 */
export async function sendPublicForm(
  apiUrl: string,
  publicKey: string,
  submission: { version: number; values: Record<string, unknown>; password?: string },
): Promise<SubmitResult> {
  let response: Response;
  try {
    response = await fetch(`${apiUrl}/api/v1/public/apps/${encodeURIComponent(publicKey)}/form`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(submission),
      cache: "no-store",
    });
  } catch {
    return { status: "failed" };
  }
  const body: unknown = await response.json().catch(() => null);
  return submitOutcome(response.status, body);
}
