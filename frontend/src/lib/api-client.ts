/**
 * Client-side API client.
 * All requests go through Next.js API routes (/api/*), never directly to the backend.
 * This keeps the backend URL hidden from the browser.
 */

import { isPageLeaving } from "@/lib/page-leaving";
import { clientUuid } from "@/lib/ids";
import { accessTokenIdentity, type AccessTokenIdentity } from "@/lib/access-token-identity";
import { ApiError, SessionChangedError, parseErrorMessage } from "@/lib/api-error";
import { markRefreshed, refreshedRecently, withAuthLock } from "@/lib/auth-lock";
import { CONSOLE_TAB, CONSOLE_TAB_HEADER } from "@/lib/console-tab";
import { EMAIL_CONFIRMATION_REQUIRED } from "@/lib/email-confirmation";
import { stepUpMethod } from "@/lib/step-up";
import { useAuthStore, useOrgStore, useStepUpStore } from "@/stores";

// Re-exported because this module was where `ApiError` lived and where the rest
// of the app still imports it from. Its definition moved to `api-error.ts` so
// that reading a refusal does not require pulling in the fetch client.
export { ApiError };

/** How much of a request's body has gone up, from 0 to 1. */
export type UploadProgress = (fraction: number) => void;

interface RequestOptions extends Omit<RequestInit, "body"> {
  /** Pairs allow a repeated key - FastAPI list params arrive as ?status=a&status=b. */
  params?: Record<string, string> | [string, string][];
  body?: unknown;
  /**
   * Report the body's progress as it is sent. The request then goes by
   * `XMLHttpRequest` rather than `fetch`, which reports none.
   */
  onProgress?: UploadProgress;
  /** A progress event without a usable total. */
  onIndeterminate?: () => void;
  /** Keep a transfer in its original organization, including the server default. */
  organizationId?: string | null;
  /**
   * Give up waiting for the session lock when this aborts. Unlike `signal`, it
   * never aborts a request that has gone out, so a step that changes the
   * session can be bounded without losing the cookies it answers with.
   */
  lockWaitDeadline?: AbortSignal;
}

/** How long a sign-out waits for the server before clearing this browser's session itself. */
export const LOGOUT_DEADLINE_MS = 10_000;

/**
 * Sign-outs that cleared the cookies without waiting for the session lock.
 *
 * A request that replaces the session and was already on its way - a two-step
 * confirmation, say - answers with new cookies after such a sign-out, and the
 * browser applies them: reloading would sign the person back in. Each writer
 * notes this mark when it starts and, finding it moved when it answers, revokes
 * and clears what it just wrote.
 *
 * The cookies are shared by every tab, so the mark is too: a writer in another
 * tab must see this tab's sign-out. Storage that refuses (a locked-down profile)
 * leaves the count in this tab, which still fences its own writers.
 */
const FORCED_SIGN_OUT_KEY = "agenticos:forced-sign-out";
let forcedSignOuts = 0;

function storedSignOut(): string | null {
  try {
    return window.localStorage.getItem(FORCED_SIGN_OUT_KEY);
  } catch {
    return null;
  }
}

function signOutMark(): string {
  return `${forcedSignOuts}|${storedSignOut() ?? ""}`;
}

async function postLogout(): Promise<void> {
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      signal: AbortSignal.timeout(LOGOUT_DEADLINE_MS),
    });
  } catch {
    // The local sign-out still runs; the next sign-in replaces the cookies.
  }
}

/** Clear the session cookies through the proxy without waiting for the session lock. */
export async function forceSignOut(): Promise<void> {
  forcedSignOuts += 1;
  try {
    window.localStorage.setItem(FORCED_SIGN_OUT_KEY, `${Date.now()}-${clientUuid()}`);
  } catch {
    // This tab's own count still fences its writers.
  }
  await postLogout();
}

/** Distinguish a lost XHR from errors building or decoding the request. */
export class UploadNetworkError extends TypeError {}

/** Statuses whose response may not carry a body; `new Response` refuses one. */
const NULL_BODY_STATUSES: ReadonlySet<number> = new Set([204, 205, 304]);

/**
 * A request by `XMLHttpRequest`, for the one thing `fetch` cannot do: say how
 * much of the body has gone up. `onProgress` hears each step, and 1 once the
 * last byte has left.
 *
 * It answers the way `fetch` does, so whoever reads the answer cannot tell the
 * two apart: a `Response` for any status, a `TypeError` when the request never
 * reached a server, and an `AbortError` when `signal` cancelled it. That is
 * what `dictationReason` reads a failure by - offline, or nobody's fault.
 *
 * Credentials follow `fetch`'s default: cookies go to this origin only.
 */
export function sendWithProgress(
  url: string,
  init: {
    method: string;
    headers: HeadersInit;
    body: XMLHttpRequestBodyInit | null;
    onIndeterminate?: () => void;
    signal?: AbortSignal | null;
  },
  onProgress: UploadProgress,
): Promise<Response> {
  const { signal } = init;
  return new Promise<Response>((resolve, reject) => {
    // i18n-exempt: an exception's name and message, read by code, never shown
    const aborted = () => new DOMException("The request was aborted.", "AbortError");
    if (signal?.aborted) {
      reject(aborted());
      return;
    }
    const xhr = new XMLHttpRequest();
    const onAbort = () => xhr.abort();
    const settle = () => signal?.removeEventListener("abort", onAbort);
    xhr.open(init.method, url);
    new Headers(init.headers).forEach((value, name) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
      else init.onIndeterminate?.();
    };
    xhr.upload.onload = () => onProgress(1);
    xhr.onload = () => {
      settle();
      const headers = new Headers();
      for (const line of xhr
        .getAllResponseHeaders()
        .trim()
        .split(/[\r\n]+/)) {
        const colon = line.indexOf(":");
        if (colon > 0) headers.append(line.slice(0, colon).trim(), line.slice(colon + 1).trim());
      }
      resolve(
        new Response(NULL_BODY_STATUSES.has(xhr.status) ? null : xhr.responseText, {
          status: xhr.status,
          statusText: xhr.statusText,
          headers,
        }),
      );
    };
    xhr.onerror = () => {
      settle();
      // i18n-exempt: what `fetch` rejects with, read by code as "offline"
      reject(new UploadNetworkError("Failed to fetch"));
    };
    xhr.onabort = () => {
      settle();
      reject(aborted());
    };
    signal?.addEventListener("abort", onAbort);
    xhr.send(init.body);
  });
}

// The proxy route that mints a fresh access token from the refresh cookie.
const REFRESH_ENDPOINT = "/auth/refresh";

// These 401s reject a submitted credential, not the browser's existing session.
// Refreshing would resubmit the same bad credential and could sign out a valid
// session when the retried answer is refused too.
const NO_REFRESH_RETRY: ReadonlySet<string> = new Set([
  REFRESH_ENDPOINT,
  "/auth/password/change",
  "/auth/login",
  "/auth/ldap/login",
  "/auth/register",
  "/auth/password-reset/confirm",
  "/auth/magic-link/verify",
  "/auth/mfa/verify",
  "/auth/email-change/confirm",
  "/auth/email-change/cancel",
  "/auth/oauth-callback",
]);

const MFA_MANAGEMENT: ReadonlySet<string> = new Set([
  "/auth/mfa/totp/enroll",
  "/auth/mfa/totp/confirm",
  "/auth/mfa/totp/disable",
]);

async function rejectedMfaSubmission(endpoint: string, response: Response): Promise<boolean> {
  if (response.status !== 401 || !MFA_MANAGEMENT.has(endpoint)) return false;
  try {
    const data: unknown = await response.clone().json();
    const error = new ApiError(401, parseErrorMessage(data), data);
    return (
      error.code === "AUTHENTICATION_ERROR" &&
      (error.details?.reason === "mfa_invalid_code" ||
        error.details?.reason === "mfa_wrong_password" ||
        error.details?.reason === "mfa_expired" ||
        error.details?.reason === "mfa_factor_locked")
    );
  } catch {
    return false;
  }
}

// Endpoints whose proxy route refreshes on the server when the access cookie has
// expired, and so spends the refresh cookie like a refresh does. Sent under the
// cross-tab auth lock; their own 401 recovery runs outside it, because the lock
// is not reentrant.
const SERVER_REFRESHING: ReadonlySet<string> = new Set(["/auth/me", REFRESH_ENDPOINT]);

// These BFF handlers replace or clear the same httpOnly session cookies.
const SESSION_POST_WRITERS: ReadonlySet<string> = new Set([
  "/auth/login",
  "/auth/ldap/login",
  "/auth/oauth-callback",
  "/auth/magic-link/verify",
  "/auth/mfa/verify",
  "/auth/mfa/totp/confirm",
  "/auth/mfa/totp/disable",
  "/auth/pair",
  "/auth/password/change",
  "/auth/logout",
]);

function replacesSession(method: string, path: string): boolean {
  const verb = method.toUpperCase();
  if (verb === "DELETE") return path === "/auth/impersonation";
  return (
    verb === "POST" &&
    (SESSION_POST_WRITERS.has(path) || /^\/admin\/users\/[^/]+\/impersonate$/.test(path))
  );
}

// Shared in-flight refresh promise so a burst of concurrent 401s triggers only
// ONE refresh round-trip. Reset once the refresh settles.
type SessionContext = {
  generation: number;
  ownerId: string | null;
  userId: string | null;
  token: AccessTokenIdentity;
};

function sessionContext(): SessionContext {
  const state = useAuthStore.getState();
  return {
    generation: state.sessionGeneration,
    ownerId: state.sessionOwnerId,
    userId: state.user?.id ?? null,
    token: accessTokenIdentity(state.accessToken),
  };
}

function sameSession(left: SessionContext, right = sessionContext()): boolean {
  return (
    left.generation === right.generation &&
    left.ownerId === right.ownerId &&
    left.userId === right.userId
  );
}

function matchesRefresh(context: SessionContext, token: string | null): boolean {
  const returned = accessTokenIdentity(token);
  const expectedUser = context.userId ?? context.ownerId ?? context.token.sub;
  return (
    (context.token.sid === null || context.token.sid === returned.sid) &&
    (expectedUser === null || returned.sub === null || expectedUser === returned.sub)
  );
}

function responseToken(value: unknown): string | null {
  return typeof value === "object" &&
    value !== null &&
    "access_token" in value &&
    typeof value.access_token === "string"
    ? value.access_token
    : null;
}

function dropMismatchedView(context: SessionContext): void {
  if (sameSession(context)) useAuthStore.getState().dropLocalSessionView();
}

function endRefusedSession(): void {
  const state = useAuthStore.getState();
  if (
    state.user !== null ||
    state.sessionOwnerId !== null ||
    state.accessToken !== null ||
    state.isAuthenticated
  )
    state.logout();
}

function requireSession(context: SessionContext): void {
  if (!sameSession(context)) throw new SessionChangedError();
}

type RefreshOutcome = "refreshed" | "refused" | "cancelled";

let refreshFlight: { context: SessionContext; promise: Promise<RefreshOutcome> } | null = null;

/** The code a refused refresh named, or null when its body named none. */
async function refusalCode(res: Response): Promise<string | null> {
  try {
    const data = (await res.json()) as { code?: unknown };
    return typeof data?.code === "string" ? data.code : null;
  } catch {
    return null;
  }
}

/**
 * Attempt a single token refresh, de-duplicating concurrent callers.
 * Resolves true on success (cookies + in-memory access token updated), false
 * if the refresh itself failed (caller should surface the original 401).
 *
 * Serialized across tabs by `withAuthLock`. A tab that waited behind another's
 * refresh finds the cookies already rotated and retries with them instead of
 * spending the refresh token a second time.
 */
function refreshAccessToken(context: SessionContext): Promise<RefreshOutcome> {
  if (refreshFlight && sameSession(context, refreshFlight.context)) return refreshFlight.promise;
  const controller = new AbortController();
  let subscribed = true;
  const stopObserving = () => {
    if (subscribed) {
      subscribed = false;
      unsubscribe();
    }
  };
  const unsubscribe = useAuthStore.subscribe(() => {
    if (!sameSession(context)) {
      controller.abort();
      stopObserving();
    }
  });
  const promise = withAuthLock<RefreshOutcome>(
    async (requestSignal) => {
      if (refreshedRecently()) return "refreshed";
      const res = await fetch(`/api${REFRESH_ENDPOINT}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: requestSignal,
      });
      if (!sameSession(context)) return "cancelled";
      if (!res.ok) {
        const code = await refusalCode(res);
        if (!sameSession(context)) return "cancelled";
        requestSignal?.throwIfAborted();
        if (res.status === 401 && code === "IMPERSONATION_ENDED") {
          stopObserving();
          useAuthStore.getState().setImpersonationRevoked(true);
        } else if (res.status === 401 || code === EMAIL_CONFIRMATION_REQUIRED) {
          stopObserving();
          endRefusedSession();
        }
        return "refused";
      }
      let data: unknown;
      try {
        data = await res.json();
      } catch {
        // Cookies may have rotated even when the response body was not JSON.
        data = null;
      }
      if (!sameSession(context)) return "cancelled";
      requestSignal?.throwIfAborted();
      const token = responseToken(data);
      if (!matchesRefresh(context, token)) {
        stopObserving();
        dropMismatchedView(context);
        return "cancelled";
      }
      markRefreshed();
      if (token) useAuthStore.getState().setAccessToken(token);
      return "refreshed";
    },
    controller.signal,
    { cancelOnTimeout: true },
  )
    .catch((): RefreshOutcome => (sameSession(context) ? "refused" : "cancelled"))
    .finally(() => {
      stopObserving();
      // An older session's completion must not evict the new session's flight.
      if (refreshFlight?.promise === promise) refreshFlight = null;
    });
  refreshFlight = { context, promise };
  return promise;
}

class ApiClient {
  private async send(
    endpoint: string,
    options: RequestOptions & { method: string },
    context = sessionContext(),
  ): Promise<Response> {
    let sessionRefused = false;
    const endedThisSession = () => {
      const state = useAuthStore.getState();
      return (
        sessionRefused &&
        state.sessionGeneration === context.generation + 1 &&
        ((!state.isAuthenticated && state.sessionOwnerId === null && state.user === null) ||
          (state.impersonationRevoked &&
            state.sessionOwnerId === context.ownerId &&
            (state.user?.id ?? null) === context.userId))
      );
    };
    try {
      const {
        params,
        body,
        onProgress,
        onIndeterminate,
        organizationId,
        lockWaitDeadline,
        ...fetchOptions
      } = options;

      let url = `/api${endpoint}`;

      if (params) {
        const searchParams = new URLSearchParams(params);
        url += `?${searchParams.toString()}`;
      }

      const activeOrgId = useOrgStore.getState().activeOrgId;
      const requestOrgId = organizationId === undefined ? activeOrgId : organizationId;
      let stepUpGeneration = useStepUpStore.getState().cancellationGeneration;

      // A FormData body carries its own multipart content type, boundary and all,
      // and is sent as-is. Anything else is JSON.
      const isMultipart = body instanceof FormData;
      const isBinary = body instanceof Blob;

      const headers = {
        ...(isMultipart
          ? {}
          : {
              "Content-Type": isBinary
                ? body.type || "application/octet-stream"
                : "application/json",
            }),
        // The active organization travels on every request so org-scoped
        // endpoints resolve the same tenant the UI is showing. The server
        // verifies membership; an id the user does not belong to is refused,
        // and no header at all falls back to their personal org.
        ...(requestOrgId ? { "X-Organization-Id": requestOrgId } : {}),
        [CONSOLE_TAB_HEADER]: CONSOLE_TAB,
        ...fetchOptions.headers,
      };
      const payload =
        body instanceof FormData || body instanceof Blob
          ? body
          : body
            ? JSON.stringify(body)
            : undefined;

      // A fresh request each time, so the retry after a refresh reports its own
      // progress from zero.
      const doFetch = (requestSignal = fetchOptions.signal) =>
        onProgress
          ? sendWithProgress(
              url,
              {
                method: fetchOptions.method,
                headers,
                body: payload ?? null,
                onIndeterminate,
                signal: requestSignal,
              },
              onProgress,
            )
          : fetch(url, {
              ...fetchOptions,
              headers,
              body: payload,
              signal: requestSignal,
              // Without it the browser drops what is asked for as the page closes.
              ...(isPageLeaving() && { keepalive: true }),
            });

      const path = endpoint.replace(/\?[\s\S]*/, "");
      const serverRefreshing = SERVER_REFRESHING.has(path);
      const sessionWriter = replacesSession(fetchOptions.method, path);
      const signOutsBefore = signOutMark();
      // Signed out while a session writer was in flight: whatever session it
      // just wrote must not outlive the sign-out.
      const fenceLateSession = async () => {
        if (!sessionWriter || signOutMark() === signOutsBefore) return;
        await postLogout();
        throw new SessionChangedError();
      };
      const lockOptions = { cancelOnTimeout: serverRefreshing, waitDeadline: lockWaitDeadline };
      const fetchCurrent = (requestSignal?: AbortSignal) => {
        requireSession(context);
        return doFetch(requestSignal);
      };
      let response = await (serverRefreshing || sessionWriter
        ? withAuthLock(
            (requestSignal) => {
              requireSession(context);
              if (sessionWriter) {
                context.generation = useAuthStore.getState().invalidateSessionWork();
                stepUpGeneration = useStepUpStore.getState().cancellationGeneration;
              }
              return doFetch(requestSignal);
            },
            fetchOptions.signal ?? undefined,
            lockOptions,
          )
        : doFetch());
      // Before the session check: a sign-out that also cleared this tab's
      // session would make that check throw and leave the cookies just written.
      await fenceLateSession();
      if (serverRefreshing || sessionWriter) requireSession(context);

      let retriedAfterRefresh = false;
      let mfaSubmissionRejected = await rejectedMfaSubmission(path, response);

      // Transparent 401 recovery: refresh once, then retry the request once.
      // Never on an endpoint whose 401 is the answer rather than an expired token,
      // and only a single time per call.
      if (response.status === 401 && !NO_REFRESH_RETRY.has(path) && !mfaSubmissionRejected) {
        requireSession(context);
        const outcome = await refreshAccessToken(context);
        sessionRefused = outcome === "refused";
        if (outcome === "cancelled") throw new SessionChangedError();
        if (outcome === "refreshed") {
          requireSession(context);
          retriedAfterRefresh = true;
          response = await withAuthLock(
            fetchCurrent,
            fetchOptions.signal ?? undefined,
            lockOptions,
          );
          mfaSubmissionRejected = await rejectedMfaSubmission(path, response);
        }
      }

      const sameStepUpContext = () =>
        sameSession(context) &&
        useStepUpStore.getState().cancellationGeneration === stepUpGeneration &&
        useOrgStore.getState().activeOrgId === activeOrgId;
      const method = await stepUpMethod(response);
      if (
        method !== null &&
        sameStepUpContext() &&
        (await useStepUpStore.getState().ask(method)) &&
        sameStepUpContext()
      ) {
        response = await withAuthLock(
          (requestSignal) => {
            if (!sameStepUpContext()) throw new SessionChangedError();
            return fetchCurrent(requestSignal);
          },
          fetchOptions.signal ?? undefined,
          lockOptions,
        );
        mfaSubmissionRejected = await rejectedMfaSubmission(path, response);
      }

      await fenceLateSession();

      if (!response.ok) {
        let errorData: unknown;
        try {
          errorData = await response.json();
        } catch {
          errorData = null;
        }
        if (!sameSession(context) && !endedThisSession()) {
          throw new SessionChangedError();
        }
        if (
          response.status === 401 &&
          retriedAfterRefresh &&
          !mfaSubmissionRejected &&
          sameSession(context)
        ) {
          sessionRefused = true;
          // A recent refresh is only a reason to retry, not proof the session
          // still exists. Tell AuthGuard when the refreshed cookies are refused.
          if (
            typeof errorData === "object" &&
            errorData !== null &&
            "code" in errorData &&
            errorData.code === "IMPERSONATION_ENDED"
          ) {
            useAuthStore.getState().setImpersonationRevoked(true);
          } else {
            endRefusedSession();
          }
        }
        const error = new ApiError(
          response.status,
          parseErrorMessage(errorData),
          errorData,
          response.headers?.get("retry-after"),
        );
        // Every later request would be refused too, so the session ends here and
        // `AuthGuard` sends the person to sign in with the reason.
        if (
          error.code === EMAIL_CONFIRMATION_REQUIRED &&
          !NO_REFRESH_RETRY.has(path) &&
          sameSession(context)
        ) {
          sessionRefused = true;
          endRefusedSession();
        }
        throw error;
      }

      return response;
    } catch (error) {
      if (!sameSession(context) && !endedThisSession()) throw new SessionChangedError();
      throw error;
    }
  }

  private async request<T>(
    endpoint: string,
    options: RequestOptions & { method: string },
  ): Promise<T> {
    const context = sessionContext();
    const response = await this.send(endpoint, options, context);

    let text: string;
    try {
      text = await response.text();
    } catch (error) {
      requireSession(context);
      throw error;
    }
    const path = endpoint.replace(/\?[\s\S]*/, "");
    requireSession(context);
    if (!text) {
      return null as T;
    }

    if (path === REFRESH_ENDPOINT && !matchesRefresh(context, responseToken(JSON.parse(text)))) {
      dropMismatchedView(context);
      throw new SessionChangedError();
    }
    return JSON.parse(text);
  }

  /**
   * The `Response` itself, for a body that is not JSON.
   *
   * A download and a preview want bytes, or text, or the `Content-Type` the
   * server chose - none of which survive `JSON.parse`. They were written as
   * bare `fetch` calls for that reason, and a bare `fetch` sends no
   * `X-Organization-Id`: on an org-scoped endpoint the backend then falls back
   * to the caller's personal organization, so a knowledge base belonging to the
   * organization on screen was fetched from a different tenant entirely.
   *
   * Everything `request` does except the parse - the organization header, the
   * one-shot 401 refresh, `ApiError` on a failure - so a caller reaching for
   * bytes does not have to give the rest up.
   */
  raw(endpoint: string, options?: RequestOptions) {
    return this.send(endpoint, { ...options, method: options?.method ?? "GET" });
  }

  get<T>(endpoint: string, options?: RequestOptions) {
    return this.request<T>(endpoint, { ...options, method: "GET" });
  }

  post<T>(endpoint: string, body?: unknown, options?: RequestOptions) {
    return this.request<T>(endpoint, { ...options, method: "POST", body });
  }

  put<T>(endpoint: string, body?: unknown, options?: RequestOptions) {
    return this.request<T>(endpoint, { ...options, method: "PUT", body });
  }

  patch<T>(endpoint: string, body?: unknown, options?: RequestOptions) {
    return this.request<T>(endpoint, { ...options, method: "PATCH", body });
  }

  delete<T>(endpoint: string, options?: RequestOptions) {
    return this.request<T>(endpoint, { ...options, method: "DELETE" });
  }

  /**
   * POST several files as one multipart body, naming each.
   *
   * The name matters: a folder upload carries `webkitRelativePath`, and that
   * path *is* the resource's name on the other side. Appending the bare `File`
   * would send only the basename, and a folder would arrive flattened with
   * every collision silently resolved by whichever file went last.
   */
  uploadMany<T>(endpoint: string, files: File[], nameOf: (file: File) => string) {
    const form = new FormData();
    for (const file of files) form.append("files", file, nameOf(file));
    return this.request<T>(endpoint, { method: "POST", body: form });
  }

  /**
   * POST a file as multipart, through the same proxy as everything else.
   *
   * `Content-Type` is deliberately absent: only the browser knows the multipart
   * boundary it generated, and setting the header by hand drops it - FastAPI
   * then rejects a body it was just handed. Going through `request` rather than
   * a bare `fetch` is what keeps the active organization header on an
   * org-scoped upload, and the 401-refresh with it.
   *
   * A `File` is sent as the form's `file` field; a form with other fields
   * beside it is built by the caller and sent as it is. `onProgress` reports
   * how much of it has gone up.
   */
  upload<T>(endpoint: string, file: File | FormData, options?: RequestOptions) {
    let form = file;
    if (file instanceof File) {
      form = new FormData();
      form.append("file", file);
    }
    return this.request<T>(endpoint, {
      ...options,
      method: "POST",
      body: form,
    });
  }
}

export const apiClient = new ApiClient();
