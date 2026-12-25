/**
 * The first run of whoever sets AgenticOS up: where the model comes from,
 * connecting it, one real task, and the agent's answer to it.
 *
 * Everything else - who may join, two-step sign-in, tools, the team, the
 * person's own profile - keeps a working default. It waits on the Finish setup
 * list and in the finished setup's summary.
 */
export const FIRST_RUN_STEPS = ["source", "connect", "task", "result"] as const;
export type FirstRunStep = (typeof FIRST_RUN_STEPS)[number];
/** An owner without a company is asked for its name first; it is not one of the counted steps. */
export type FirstRunView = "company" | FirstRunStep;

const VIEWS: readonly FirstRunView[] = ["company", ...FIRST_RUN_STEPS];

/** The view a `start-step` value names, if it names one of these. */
export function firstRunViewFrom(value: string | null): FirstRunView | null {
  return VIEWS.find((view) => `first.${view}` === value) ?? null;
}

/**
 * Where a page that opens on `requested` starts. Two views cannot be opened
 * cold: connecting needs a source, and a result needs a task just sent.
 */
export function openingView(requested: FirstRunView | null, asksCompany: boolean): FirstRunView {
  if (requested === "task" || requested === "result") return "task";
  if (requested === "source" || requested === "connect") return "source";
  return asksCompany ? "company" : "source";
}

export const FIRST_TASKS = ["compare", "research", "plan"] as const;
export type FirstTask = (typeof FIRST_TASKS)[number];
