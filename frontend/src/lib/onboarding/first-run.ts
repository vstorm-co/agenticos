/**
 * The first run of whoever sets AgenticOS up: where the model comes from,
 * and connecting it. The first task is done in the app's own chat.
 *
 * Everything else - who may join, two-step sign-in, tools, the team, the
 * person's own profile - keeps a working default. It waits on the Finish setup
 * list and in the finished setup's summary.
 */
export const FIRST_RUN_STEPS = ["source", "connect"] as const;
export type FirstRunStep = (typeof FIRST_RUN_STEPS)[number];
/** An owner without a company is asked for its name first; it is not one of the counted steps. */
export type FirstRunView = "company" | FirstRunStep;

const VIEWS: readonly FirstRunView[] = ["company", ...FIRST_RUN_STEPS];

/** The view a `start-step` value names, if it names one of these. */
export function firstRunViewFrom(value: string | null): FirstRunView | null {
  return VIEWS.find((view) => `first.${view}` === value) ?? null;
}

/**
 * Where a page that opens on `requested` starts. Connecting cannot be opened
 * cold: it needs a source.
 */
export function openingView(requested: FirstRunView | null, asksCompany: boolean): FirstRunView {
  if (requested === "source" || requested === "connect") return "source";
  return asksCompany ? "company" : "source";
}

/** What a new chat offers until the first answer: things worth doing at work. */
export const FIRST_TASKS = ["compare", "research", "plan"] as const;
