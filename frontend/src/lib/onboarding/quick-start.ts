/**
 * The owner's first run: a short conversation, then the console.
 *
 * A fresh deployment used to open on three stages and some twenty screens -
 * who may register, organization identity, models, tools, team, organization
 * policies, language, appearance, profile, context, subscriptions - before the
 * first answer. The owner now names the company, picks a language and a role,
 * connects AI, optionally connects tools and starts a task, each as one turn
 * of a conversation; the rest waits on the dashboard's Finish setup list with
 * defaults already in place.
 */
export const QUICK_STEPS = ["company", "language", "role", "ai", "tools", "task"] as const;
export type QuickStep = (typeof QUICK_STEPS)[number];

/** The step a `start-step` value names, if it names one of these. */
export function quickStepFrom(value: string | null): QuickStep | null {
  return QUICK_STEPS.find((step) => `quick.${step}` === value) ?? null;
}

export const QUICK_ROLES = ["use", "build", "administer"] as const;
export type QuickRole = (typeof QUICK_ROLES)[number];

/** What someone who only works with agents needs in the sidebar. */
const USE_NAVIGATION = ["dashboard", "chat", "inbox", "allProjects", "artifacts", "documents"];

const agentUseNavigation = (allowed: readonly string[]) =>
  allowed.filter((entry) => USE_NAVIGATION.includes(entry));

/**
 * The navigation a role starts with, as the personal `navigation` preference.
 *
 * `null` keeps the organization's default; a list is filtered to what the
 * organization offers, so a role never adds an entry it hides.
 */
export function roleNavigation(role: QuickRole, allowed: readonly string[]): string[] | null {
  if (role === "build") return null;
  if (role === "administer") return [...allowed];
  return agentUseNavigation(allowed);
}

/**
 * The role a saved navigation was made from, read back for the conversation.
 *
 * The role itself is not stored: it only chooses a navigation. `null` is the
 * organization's default, which is what building agents keeps; the whole
 * offered list is running the platform, unless the organization offers no
 * more than using agents needs; anything else is using agents.
 */
export function roleFromNavigation(
  saved: readonly string[] | null | undefined,
  allowed: readonly string[],
): QuickRole {
  if (saved === null || saved === undefined) return "build";
  const sameAs = (list: readonly string[]) =>
    list.length === saved.length && list.every((entry) => saved.includes(entry));
  return sameAs(allowed) && !sameAs(agentUseNavigation(allowed)) ? "administer" : "use";
}

/** The organization name's bounds on the server (`OrganizationCreate.name`). */
export const COMPANY_MIN = 2;
export const COMPANY_MAX = 128;

export type CompanyProblem = "empty" | "short" | "long" | "symbols" | "email" | "url";

export type CompanyCheck =
  { ok: true; name: string } | { ok: false; problem: CompanyProblem; length: number };

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const URL_LIKE = /^(?:[a-z][a-z\d+.-]*:\/\/|www\.)\S+$/i;

/**
 * Whether a typed answer can name the company, and if not, why.
 *
 * Runs before anything is sent, so the agent can say what is wrong and ask
 * again instead of handing the server a 5,000-character paste. Whitespace runs
 * collapse to one space; an address or an email is refused because it names
 * where the company is, not what it is called.
 */
export function checkCompanyName(raw: string): CompanyCheck {
  const name = raw.replace(/\s+/g, " ").trim();
  const length = [...name].length;
  if (length === 0) return { ok: false, problem: "empty", length };
  if (length > COMPANY_MAX) return { ok: false, problem: "long", length };
  if (!/[\p{L}\p{N}]/u.test(name)) return { ok: false, problem: "symbols", length };
  if (length < COMPANY_MIN) return { ok: false, problem: "short", length };
  if (EMAIL.test(name)) return { ok: false, problem: "email", length };
  if (URL_LIKE.test(name)) return { ok: false, problem: "url", length };
  return { ok: true, name };
}
