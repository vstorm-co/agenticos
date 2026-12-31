import { isSafeReturnPath } from "@/lib/safe-return-path";
import { ROUTES } from "@/lib/constants";
import { invitationFlowFrom, pendingLandingFor } from "@/lib/invitation-links";
import { readShellInfo } from "@/lib/desktop/shell";

/**
 * Where a fresh session lands: the deep link the visitor was headed to when
 * it is safe to honour, the conversation workspace otherwise.
 *
 * Every sign-in path - password, the OAuth callback, the magic link - resolves
 * its redirect here. Each of them establishes a session by a different route,
 * which is exactly why the destination must not be decided in three places:
 * the answers drift, and which door somebody came through starts deciding
 * where they land.
 *
 * The default is deliberately the same for every role. What a role may not
 * see is handled by not rendering the widget, never by a different landing
 * page - a role fork here quietly splits one product into two.
 */
export function postSignInDestination(returnTo?: string | null): string {
  return honouredReturnTo(returnTo) ?? ROUTES.CHAT;
}

/** The pages a visitor signs in or recovers an account on. */
const SIGN_IN_PAGES = new Set<string>([
  ROUTES.LOGIN,
  ROUTES.REGISTER,
  ROUTES.FORGOT_PASSWORD,
  "/reset-password",
  "/magic-link-sent",
]);

/**
 * Whether `path` is one of the sign-in pages - never a place to come back to.
 *
 * Signing out leaves the dashboard for the login page, and the dashboard's
 * guard, finding nobody signed in a moment later, read the address it was
 * already on: `/login?returnTo=/login`. Signing in again then sent the fresh
 * session to the login page, which sent it on to its `returnTo` - the login
 * page - and the button said "Logging in..." until the app was restarted.
 * A locale prefix (`/vi/login`) is the same page.
 */
export function isSignInPage(path: string): boolean {
  const { pathname } = new URL(path, window.location.origin);
  let decoded: string;
  try {
    // Next also serves /lo%67in as /login; reserved separators stay encoded.
    decoded = decodeURI(pathname);
  } catch {
    return false;
  }
  const bare = decoded.replace(/\/+$/, "") || "/";
  return (
    SIGN_IN_PAGES.has(bare) ||
    SIGN_IN_PAGES.has(bare.replace(/^\/[a-z]{2}(?:-[A-Za-z]{2,4})?(?=\/)/, ""))
  );
}

/**
 * A sign-in page link that keeps where the visitor was headed.
 *
 * Moving between the sign-in pages - to "forgot password" and back, to sign in after
 * a reset - used to drop the `returnTo` the first page was given, and an invitee who
 * had forgotten their password reached the console with no invitation left to accept
 * (#3730). The value rides along as it came, the way `registerHref` carries it: the
 * page that finally signs somebody in decides whether to honour it, through
 * {@link postSignInDestination}, so a second check here would be a second answer.
 * Pure, because it builds links during a render that may run on the server.
 */
export function signInPageHref(page: string, returnTo: string | null | undefined): string {
  return returnTo ? `${page}?${new URLSearchParams({ returnTo }).toString()}` : page;
}

/**
 * The `returnTo` a fresh session would honour, or `null`.
 *
 * {@link postSignInDestination}'s rule, for a caller that has to send the path on
 * rather than navigate to it - the password reset request, whose link arrives by
 * email and is refused by the backend if it names anything but a path here.
 */
export function honouredReturnTo(returnTo: string | null | undefined): string | null {
  return isSafeReturnPath(returnTo, window.location.origin) && !isSignInPage(returnTo)
    ? returnTo
    : null;
}

/**
 * Where a new account lands: setup, or first the invitation it was created for.
 *
 * Somebody who signed up from an invitation link did so to join that organization,
 * so the pending landing accepts it straight away and opens setup inside it. Sending
 * them to setup with the invitation as one more card to find left new members in no
 * organization until they opened the link a second time.
 */
export function postRegistrationDestination(returnTo?: string | null): string {
  const flow = invitationFlowFrom(returnTo);
  if (flow) return pendingLandingFor(flow);
  return `${ROUTES.ONBOARDING}?${new URLSearchParams({ welcome: "1", entry: "account" })}`;
}

/**
 * Go to where a fresh session lands, by whichever navigation survives the path.
 *
 * `next@16.2`'s segment cache appends a fragment a second time on a soft
 * navigation - `/path#x` becomes `/path#x#x` in a production build - so a
 * destination carrying one has to load the document instead. The branches are
 * **not** equivalent: a document load drops the in-memory access token, which is
 * re-adopted from `/auth/me` on arrival, and anything the caller runs afterwards
 * fires into an unloading page.
 *
 * Here rather than at each sign-in path, for the reason
 * {@link postSignInDestination} is: the password form had this branch and the
 * OAuth callback did not, so a deep link with an anchor behaved differently
 * depending on which button somebody pressed - which is the drift #135 is
 * about, one axis over.
 */
export function goToDestination(
  destination: string,
  navigate: (href: string) => void,
  replace = false,
): void {
  // An app that carries the console takes over from the server's page here, and it
  // sees a page load only.
  if (destination.includes("#") || readShellInfo()?.packagedConsole) {
    if (replace) window.location.replace(destination);
    else window.location.assign(destination);
    return;
  }
  navigate(destination);
}
