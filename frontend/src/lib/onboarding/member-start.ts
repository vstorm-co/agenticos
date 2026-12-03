import type { StartStep } from "@/lib/onboarding-api";

/**
 * An invited person's first run: the owner's conversation, asking only what the
 * account and the organization leave open.
 *
 * The name is asked when the account has none, the language when the account
 * never chose one - both belong to the account, so a second organization does
 * not ask again. The role is asked when there is more than one to choose; the
 * AI turn appears only when no agent can answer this person, since a member
 * cannot connect a model. The first task always ends the conversation.
 */
export const MEMBER_STEPS = ["name", "language", "role", "ai", "task"] as const;
export type MemberStep = (typeof MEMBER_STEPS)[number];

/** What decides which questions are left. */
export interface MemberFacts {
  named: boolean;
  localeChosen: boolean;
  /** How many roles the person may pick from. */
  roles: number;
  /** At least one published agent this person can run. */
  answerable: boolean;
}

export function memberPlan(facts: MemberFacts): MemberStep[] {
  return MEMBER_STEPS.filter((step) => {
    if (step === "name") return !facts.named;
    if (step === "language") return !facts.localeChosen;
    if (step === "role") return facts.roles > 1;
    if (step === "ai") return !facts.answerable;
    return true;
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
 * known steps, each once, and the first task among them. It is read back in
 * the order the conversation asks them.
 */
export function memberPlanFrom(value: string | null): MemberStep[] | null {
  if (!value) return null;
  const names = value.split(".");
  const plan = MEMBER_STEPS.filter((step) => names.includes(step));
  return plan.length === names.length && plan.at(-1) === "task" ? plan : null;
}

/**
 * The resumable step the server keeps for each turn, which the members table
 * shows an administrator. Its vocabulary predates the conversation, so each
 * turn reports the old screen that asked the same thing.
 */
export const REPORTED_STEP: Record<MemberStep, StartStep> = {
  name: "member.profile",
  language: "preferences.language",
  role: "member.welcome",
  ai: "member.models",
  task: "member.task",
};
