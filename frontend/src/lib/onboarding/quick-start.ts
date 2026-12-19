/**
 * First run as one conversation, in chapters by what the person runs.
 *
 * The language comes first, before any question has to be understood. Then the
 * deployment's owner says whom it is for - a company, or just themselves - and
 * answers for the deployment (the company, who may join, two-step sign-in,
 * where newcomers land), then for the organization (AI, tools, the team), then
 * for themselves: who they are, what they work on and
 * when - what every agent is told about them - and the sidebar. The language is
 * the person's own, so it counts in their chapter wherever it is asked. An
 * organization's administrator starts at the organization; everybody else has
 * their own conversation. Every question is one turn; the rest keeps a working
 * default and waits on the dashboard's Finish setup list.
 */
export const QUICK_CHAPTERS = {
  deployment: ["usage", "company", "access", "mfa", "landing"],
  organization: ["ai", "tools", "team"],
  you: ["language", "name", "job", "work", "hours", "role", "task"],
} as const;
export type QuickChapter = keyof typeof QUICK_CHAPTERS;
export type QuickStep = (typeof QUICK_CHAPTERS)[QuickChapter][number];
export const QUICK_STEPS: readonly QuickStep[] = [
  "language",
  ...QUICK_CHAPTERS.deployment,
  ...QUICK_CHAPTERS.organization,
  ...QUICK_CHAPTERS.you.filter((step) => step !== "language"),
];

/** The chapter a step belongs to. */
export function quickChapterOf(step: QuickStep): QuickChapter {
  return (Object.keys(QUICK_CHAPTERS) as QuickChapter[]).find((chapter) =>
    (QUICK_CHAPTERS[chapter] as readonly QuickStep[]).includes(step),
  )!;
}

/** Whom the deployment is for, as its owner answers the first question after the language. */
export const QUICK_USAGES = ["company", "personal"] as const;
export type QuickUsage = (typeof QUICK_USAGES)[number];

/** What only a company is asked: its name, who may join and how, and the team. */
const COMPANY_STEPS: readonly QuickStep[] = ["company", "access", "mfa", "landing", "team"];

/**
 * The questions a person is asked, in order: the deployment's chapter only for
 * its administrator, the organization's for whoever may set it up, the team
 * only for somebody who may invite, and the name only for an account without
 * one - sign-up usually asked it already. An owner setting the deployment up
 * for themselves alone is asked nothing a company needs.
 */
export function quickStepsFor(may: {
  deployment: boolean;
  organization: boolean;
  invite: boolean;
  named: boolean;
  personal: boolean;
}): QuickStep[] {
  return QUICK_STEPS.filter((step) => {
    if (step === "name") return !may.named;
    if (may.deployment && may.personal && COMPANY_STEPS.includes(step)) return false;
    const chapter = quickChapterOf(step);
    if (chapter === "deployment") return may.deployment;
    if (chapter === "organization") return may.organization && (step !== "team" || may.invite);
    return true;
  });
}

/** The step a `start-step` value names, if it names one of these. */
export function quickStepFrom(value: string | null): QuickStep | null {
  return QUICK_STEPS.find((step) => `quick.${step}` === value) ?? null;
}

const CARRIED_ANSWERS = "agenticos:quick-start-answers";

/**
 * Keep an answer for the page that loads next. Creating the company switches
 * the organization, and a language reloads the page: the conversation loads
 * again from nothing, and its loading view shows the answer as it was sent
 * instead of a grey bar where it stood. Kept for the tab only.
 */
export function carryQuickAnswer(step: QuickStep, answer: string): void {
  try {
    sessionStorage.setItem(
      CARRIED_ANSWERS,
      JSON.stringify({ ...carriedQuickAnswers(), [step]: answer }),
    );
  } catch {
    // Storage refused: the loading view shows the bar instead, as before.
  }
}

/** The carried answers as stored, or null where there is no storage (the server). */
export function carriedQuickAnswersRaw(): string | null {
  try {
    return sessionStorage.getItem(CARRIED_ANSWERS);
  } catch {
    return null;
  }
}

/** The answers carried across a reload, by step. */
export function carriedQuickAnswers(
  raw: string | null = carriedQuickAnswersRaw(),
): Partial<Record<QuickStep, string>> {
  try {
    const parsed: unknown = JSON.parse(raw ?? "{}");
    if (typeof parsed !== "object" || parsed === null) return {};
    return Object.fromEntries(
      Object.entries(parsed).filter(
        (entry): entry is [QuickStep, string] =>
          (QUICK_STEPS as readonly string[]).includes(entry[0]) && typeof entry[1] === "string",
      ),
    );
  } catch {
    return {};
  }
}

export const QUICK_ROLES = ["use", "build", "administer"] as const;
export type QuickRole = (typeof QUICK_ROLES)[number];

/**
 * The roles a person may pick: using agents always, building them only with
 * the permission to edit one, running the platform only with the
 * organization's settings. A role offered without its permission would set a
 * sidebar of pages that refuse the person who chose it.
 */
export function offeredRoles(may: { build: boolean; administer: boolean }): QuickRole[] {
  return QUICK_ROLES.filter((role) => role === "use" || may[role]);
}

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

/** The display name's bound on the server (`UserUpdate.full_name`). */
export const PERSON_NAME_MAX = 255;

export type PersonNameProblem = "empty" | "long" | "letters" | "email" | "url";

export type PersonNameCheck =
  { ok: true; name: string } | { ok: false; problem: PersonNameProblem; length: number };

/**
 * Whether a typed answer can be the name teammates and agents see, and if not,
 * why. The company's rules, except that one letter is enough and a name needs
 * a letter rather than only digits.
 */
export function checkPersonName(raw: string): PersonNameCheck {
  const name = raw.replace(/\s+/g, " ").trim();
  const length = [...name].length;
  if (length === 0) return { ok: false, problem: "empty", length };
  if (length > PERSON_NAME_MAX) return { ok: false, problem: "long", length };
  if (!/\p{L}/u.test(name)) return { ok: false, problem: "letters", length };
  if (EMAIL.test(name)) return { ok: false, problem: "email", length };
  if (URL_LIKE.test(name)) return { ok: false, problem: "url", length };
  return { ok: true, name };
}
