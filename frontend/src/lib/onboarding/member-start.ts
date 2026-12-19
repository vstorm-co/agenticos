import type { StartStep } from "@/lib/onboarding-api";

/**
 * An invited person's first run: the owner's conversation, asking only what the
 * account and the organization leave open.
 *
 * The language comes first, when the account never chose one, so every later
 * question is in it; the name is asked when the account has none, and who the person is, what they work on and when, while
 * the profile does not say - all of it belongs to the account, so a second
 * organization does not ask again. The role is asked when there is more than one to choose; the
 * AI turn appears only when no agent can answer this person, since a member
 * cannot connect a model. The organization can hide the AI or first-task question.
 */
export const MEMBER_STEPS = [
  "language",
  "name",
  "job",
  "work",
  "hours",
  "role",
  "ai",
  "task",
] as const;
export type MemberStep = (typeof MEMBER_STEPS)[number];

/** What decides which questions are left. */
export interface MemberFacts {
  named: boolean;
  localeChosen: boolean;
  /** The profile already says what the person does (`job_title`). */
  hasJob: boolean;
  /** The profile already says what they work on (`about`). */
  hasWork: boolean;
  /** The profile already says when they work: a time zone or working hours (#3930). */
  hasHours: boolean;
  /** How many roles the person may pick from. */
  roles: number;
  /** At least one published agent this person can run. */
  answerable: boolean;
  hideModels?: boolean;
  hideFirstTask?: boolean;
}

export function memberPlan(facts: MemberFacts): MemberStep[] {
  return MEMBER_STEPS.filter((step) => {
    if (step === "name") return !facts.named;
    if (step === "language") return !facts.localeChosen;
    if (step === "job") return !facts.hasJob;
    if (step === "work") return !facts.hasWork;
    if (step === "hours") return !facts.hasHours;
    if (step === "role") return facts.roles > 1;
    if (step === "ai") return !facts.answerable && !facts.hideModels;
    return !facts.hideFirstTask;
  });
}

/** The step a `start-step` value names, if it is one of the member's. */
export function memberStepFrom(value: string | null): MemberStep | null {
  return MEMBER_STEPS.find((step) => `member.${step}` === value) ?? null;
}

/** How a plan rides along in the address, so a language change keeps it. */
export const planParam = (plan: readonly MemberStep[]) => plan.join(".");

/**
 * A plan carried through a reload, if it is one `memberPlan` could have made:
 * known steps, each once, read back in the order the conversation asks them.
 * The organization's current policy still decides which questions can appear.
 */
export function memberPlanFrom(
  value: string | null,
  policy: Pick<MemberFacts, "hideModels" | "hideFirstTask"> = {},
): MemberStep[] | null {
  if (!value) return null;
  const names = value.split(".");
  const plan = MEMBER_STEPS.filter((step) => names.includes(step));
  if (plan.length !== names.length || (!policy.hideFirstTask && plan.at(-1) !== "task"))
    return null;
  return plan.filter(
    (step) => !(step === "ai" && policy.hideModels) && !(step === "task" && policy.hideFirstTask),
  );
}

/**
 * The resumable step the server keeps for each turn, which the members table
 * shows an administrator. Its vocabulary predates the conversation, so each
 * turn reports the old screen that asked the same thing.
 */
export const REPORTED_STEP: Record<MemberStep, StartStep> = {
  name: "member.profile",
  language: "preferences.language",
  job: "member.profile",
  work: "member.profile",
  hours: "member.profile",
  role: "member.welcome",
  ai: "member.models",
  task: "member.task",
};
