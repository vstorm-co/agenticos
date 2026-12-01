/**
 * What a refused request looks like, and where its parts belong on screen.
 *
 * The backend answers every refusal in one envelope:
 *
 *     {"error": {"code": ..., "message": ..., "details": ...}}
 *
 * and `platform-proxy.ts` passes it through byte for byte. Nothing here used to
 * read it: the client looked for `detail` and `message` at the top level, found
 * neither, and fell back to "Request failed" - so a duplicate name, a refused
 * permission and an unpublished agent all reached the browser as the same three
 * words, and every carefully written server message died in transit.
 *
 * Three further shapes exist and are not going away, so this module knows all
 * four: `{"code": "..."}` from this app's own BFF routes, which have no locale
 * to write a message in and so name the refusal for the client to translate
 * (#603); `{"detail": "..."}` from Starlette's `HTTPException` and from what a
 * proxy passes through; and `{"detail": [...]}` from any FastAPI validation the
 * backend's handler does not reach.
 *
 * The other half of the job is deciding *where* a problem goes. A conflict on a
 * name and a rejected length are things a person can fix in the form they are
 * already looking at; a 403 or a 500 is not. `submitFailure` splits one from
 * the other, and it is deliberately the only thing that makes that call - a
 * form that decided for itself would eventually decide differently.
 */

import type { Translate } from "@/lib/agent-step-captions";
import { bffErrorKey } from "@/lib/bff-errors";

/** Local work cancelled because its observed session was replaced. */
export class SessionChangedError extends DOMException {
  constructor() {
    // i18n-exempt: diagnostic reason; getErrorMessage localizes this cancellation.
    super("The session changed.", "AbortError");
  }
}

/** A problem the server attributed to a named field. */
export type FieldProblem = {
  /** Dotted path below the request body, e.g. `name` or `spec.capabilities.2.id`. */
  readonly field: string;
  readonly message: string;
};

/** What is left of a rejected submission once each part has found its place. */
export type SubmitFailure = {
  /** Messages to render beside the inputs the form owns, keyed by field name. */
  readonly fields: Readonly<Record<string, string>>;
  /**
   * Everything with nowhere better to go - a refused permission, a server
   * fault, a lost connection. `null` when every problem found a field, which is
   * the whole point: an expected, recoverable, field-shaped failure must not
   * also be announced as if something broke.
   */
  readonly toast: string | null;
};

// A sentinel for a body that named no message, minted where no translator is in
// scope. `localizedMessage` swaps it for `errors.requestFailed` at render time;
// it stays a readable sentence for any path that never reaches a translator.
// i18n-exempt: see above.
const FALLBACK_MESSAGE = "Request failed";
const UNKNOWN_CODE = "UNKNOWN";

type Envelope = { code: string; message: string; details: Record<string, unknown> | null };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** The `{"error": {...}}` envelope, or null if the body is not one. */
function readEnvelope(body: unknown): Envelope | null {
  if (!isRecord(body) || !isRecord(body.error)) return null;
  const { code, message, details } = body.error;
  if (typeof message !== "string") return null;
  return {
    code: typeof code === "string" ? code : UNKNOWN_CODE,
    message,
    details: isRecord(details) ? details : null,
  };
}

/** The `{"code": "..."}` a BFF route refuses with, or null if the body is not one. */
function readBffCode(body: unknown): string | null {
  if (!isRecord(body) || typeof body.code !== "string") return null;
  return bffErrorKey(body.code) === null ? null : body.code;
}

/** FastAPI's own validation shape, for the routes our handler does not cover. */
function readFastApiDetail(body: unknown): FieldProblem[] | null {
  if (!isRecord(body) || !Array.isArray(body.detail)) return null;
  const problems: FieldProblem[] = [];
  for (const entry of body.detail) {
    if (!isRecord(entry) || typeof entry.msg !== "string") continue;
    const location = Array.isArray(entry.loc) ? entry.loc.slice(1) : [];
    problems.push({ field: location.join(".") || "request", message: entry.msg });
  }
  return problems.length > 0 ? problems : null;
}

/**
 * The sentence to show for a rejected response body.
 *
 * Exported for `api-client.ts`, which needs it before an `ApiError` exists.
 */
export function parseErrorMessage(body: unknown, fallback: string = FALLBACK_MESSAGE): string {
  const envelope = readEnvelope(body);
  if (envelope) return envelope.message;

  const problems = readFastApiDetail(body);
  if (problems) return problems.map((problem) => `${problem.field}: ${problem.message}`).join("; ");

  // The code spelled out, so a reader that shows `.message` without a translator
  // (#655) says "Not authenticated" rather than the meaningless sentinel.
  const code = readBffCode(body);
  if (code !== null) {
    const words = code.toLowerCase().replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  if (isRecord(body)) {
    if (typeof body.detail === "string") return body.detail;
    if (typeof body.message === "string") return body.message;
  }
  return fallback;
}

/** An HTTP Retry-After delay or date, expressed as an absolute client deadline. */
function retryDeadline(value: string | null): number | null {
  if (value === null) return null;
  const text = value.trim();
  const deadline = /^\d+$/.test(text) ? Date.now() + Number(text) * 1_000 : Date.parse(text);
  return Number.isFinite(deadline) ? deadline : null;
}

/**
 * A failed request, carrying enough of the response to act on it.
 *
 * `code` and `details` are read off the body once, here, so no caller has to
 * know which of the three wire shapes it was handed.
 */
export class ApiError extends Error {
  /** The backend's machine-readable code, e.g. `ALREADY_EXISTS`. */
  readonly code: string;
  /** Earliest retry time; a 429 without a usable header waits one minute. */
  readonly retryAt: number | null;
  /** The refusal's structured payload - field problems, spec problems, ids. */
  readonly details: Record<string, unknown> | null;

  constructor(
    public status: number,
    public message: string,
    public data?: unknown,
    retryAfter: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.retryAt = retryDeadline(retryAfter) ?? (status === 429 ? Date.now() + 60_000 : null);
    const envelope = readEnvelope(data);
    this.code = envelope?.code ?? readBffCode(data) ?? UNKNOWN_CODE;
    this.details = envelope?.details ?? null;
  }
}

/** A credential-specific refusal, excluding disabled accounts and session failures. */
export function credentialsRejected(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 401 &&
    (error.code === "DIRECTORY_CREDENTIALS_REJECTED" ||
      (error.code === "AUTHENTICATION_ERROR" && error.details?.reason === "invalid_credentials"))
  );
}

/**
 * The sentence a refusal shows, in the caller's locale.
 *
 * A BFF code resolves against the `errors` namespace, because the handler that
 * wrote it had no locale in scope and this is the side that does (#603). The
 * fallback sentinel resolves the same way. Everything else is a message written
 * by the backend, shown as written.
 */
function localizedMessage(error: ApiError, t: Translate): string {
  const key = bffErrorKey(error.code);
  if (key !== null) return t(key);
  return error.message === FALLBACK_MESSAGE ? t("requestFailed") : error.message;
}

/**
 * What to show for any failure: a refusal in the caller's locale, an `Error`'s
 * own words, or - for a thrown non-Error - the caller's `fallback`, defaulting
 * to `errors.unexpected`.
 *
 * Takes the `errors` translator rather than defaulting, because this used to
 * default - to one English sentence that 51 callers rendered under every
 * locale (#603).
 */
/** Whether a request was given up on by its own `AbortSignal.timeout`. */
export function isTimeout(err: unknown): boolean {
  return err instanceof DOMException && err.name === "TimeoutError";
}

export function getErrorMessage(err: unknown, t: Translate, fallback?: string): string {
  if (err instanceof SessionChangedError) return t("sessionExpired");
  if (err instanceof ApiError) return localizedMessage(err, t);
  if (err instanceof Error) return err.message;
  return fallback ?? t("unexpected");
}

/** Every field the server named as wrong. Empty when it named none. */
export function fieldProblems(error: unknown): FieldProblem[] {
  if (!(error instanceof ApiError)) return [];

  const fields = error.details?.fields;
  if (Array.isArray(fields)) {
    return fields.filter(
      (problem): problem is FieldProblem =>
        isRecord(problem) &&
        typeof problem.field === "string" &&
        typeof problem.message === "string",
    );
  }
  return readFastApiDetail(error.data) ?? [];
}

/**
 * Every reason a spec was refused, when the server reported them together.
 *
 * `validate_spec` deliberately collects all of them before raising, so that
 * fixing a form costs one round trip rather than one per mistake. Returns null
 * when the failure was not that kind - a 403 is not a list of problems, and
 * showing it as one would say the spec is wrong when the caller is.
 */
export function problemList(error: unknown): string[] | null {
  if (!(error instanceof ApiError)) return null;
  const problems = error.details?.problems;
  if (!Array.isArray(problems)) return null;
  const strings = problems.filter((problem): problem is string => typeof problem === "string");
  return strings.length > 0 ? strings : null;
}

/** Something a refused schema change named as still using what it would remove. */
export interface SchemaDependent {
  kind: string;
  id: string;
  /** Null when the caller may not open it: it still blocks, but is not named. */
  name: string | null;
}

/**
 * What a `SCHEMA_DEPENDENCY` refusal named, so the console can say what to change
 * first. Null when the failure was not that kind.
 */
export function schemaDependents(error: unknown): SchemaDependent[] | null {
  if (!(error instanceof ApiError)) return null;
  const dependents = error.details?.dependents;
  if (!Array.isArray(dependents)) return null;
  const named = dependents.filter(
    (item): item is SchemaDependent =>
      isRecord(item) &&
      typeof item.kind === "string" &&
      typeof item.id === "string" &&
      (item.name === null || typeof item.name === "string"),
  );
  return named.length > 0 ? named : null;
}

/** Why a formula was refused, by a stable reason, and the values its sentence names. */
export interface FormulaRefusal {
  /** The formula's field, `columns.<index>.formula`. */
  field: string;
  reason: string;
  params: Record<string, string | number>;
}

/**
 * What an `INVALID_SCHEMA` refusal of a formula said, so the console can say it in
 * the reader's language. Null when the failure was not that kind.
 */
export function formulaRefusal(error: unknown): FormulaRefusal | null {
  if (!(error instanceof ApiError)) return null;
  const formula = error.details?.formula;
  const field = fieldProblems(error)[0]?.field;
  if (!isRecord(formula) || typeof formula.reason !== "string" || field === undefined) return null;
  const params = isRecord(formula.params) ? formula.params : {};
  return {
    field,
    reason: formula.reason,
    params: Object.fromEntries(
      Object.entries(params).filter(
        (entry): entry is [string, string | number] =>
          typeof entry[1] === "string" || typeof entry[1] === "number",
      ),
    ),
  };
}

/**
 * Does this field problem belong to `owned`?
 *
 * A path is matched by its leaf as well as in full, because the Builder posts
 * its whole spec under one key: the server says `spec.name` about the input the
 * form calls `name`.
 */
function matches(problem: FieldProblem, owned: string): boolean {
  return problem.field === owned || problem.field.endsWith(`.${owned}`);
}

/** What a form can show, so `submitFailure` knows where each problem goes. */
export type FormShape = {
  /** Every input the form renders, by field name. */
  readonly fields: readonly string[];
  /**
   * The one field the resource is identified by - the name, the label, the
   * slug - if there is one.
   *
   * A conflict cannot be routed any other way: the server reports that a
   * *handle* is taken, which is a fact about a value the form holds under a
   * different name, and it has no way to know what this form calls it. Naming
   * it here is what lets "that handle is taken" land under the input that
   * produced the handle. Omit it and a conflict falls back to a toast, which
   * is honest rather than a guess.
   */
  readonly identifiedBy?: string;
};

/**
 * A submission with nothing wrong with it yet - the state a form opens in, and
 * the one it returns to when the input the server named is edited.
 *
 * Here rather than in each form, because two spellings of "no failure" is how
 * `fields: {}` and `toast: null` come to disagree about which means "clean".
 */
export const NO_FAILURE: SubmitFailure = { fields: {}, toast: null };

/**
 * Split a rejected submission into what the form can show and what it cannot.
 *
 * Anything the server blames on a field the form renders is returned to be
 * shown there; everything else - a refused permission, a server fault, a
 * problem about a field this form does not have - comes back as one line for a
 * toast, because pretending otherwise would leave a failure invisible.
 */
export function submitFailure(error: unknown, form: FormShape, t: Translate): SubmitFailure {
  if (!(error instanceof ApiError)) {
    return { fields: {}, toast: getErrorMessage(error, t) };
  }

  if (error.status === 409) {
    return form.identifiedBy === undefined
      ? { fields: {}, toast: localizedMessage(error, t) }
      : { fields: { [form.identifiedBy]: localizedMessage(error, t) }, toast: null };
  }

  const problems = fieldProblems(error);
  if (problems.length === 0) {
    return { fields: {}, toast: localizedMessage(error, t) };
  }

  const fields: Record<string, string> = {};
  const orphans: string[] = [];
  for (const problem of problems) {
    const field = form.fields.find((candidate) => matches(problem, candidate));
    // Last one wins, so the input shows the problem the server listed last -
    // arbitrary, but an input can only say one thing and two problems about one
    // value is not something the backend produces.
    if (field === undefined) orphans.push(`${problem.field}: ${problem.message}`);
    else fields[field] = problem.message;
  }

  return { fields, toast: orphans.length > 0 ? orphans.join("; ") : null };
}
