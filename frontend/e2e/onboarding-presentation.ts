import type { Page } from "@playwright/test";
import { z } from "zod";

import { expect } from "./fixtures";
import { OWNER_EMAIL, SEEDED_AGENT_NAME } from "./helpers";
import type { StartScope, StartStep } from "../src/lib/onboarding-api";

const scopeName = z.enum(["deployment", "organization", "personal"]);
const onboarding = z
  .object({
    organization_id: z.uuid(),
    completed: z.boolean(),
    agents: z.array(z.object({ id: z.uuid(), name: z.string() }).passthrough()),
    active_scope: scopeName.nullable(),
    scopes: z
      .array(
        z
          .object({
            scope: scopeName,
            applicable: z.boolean(),
            completed: z.boolean(),
            completed_at: z.string().nullable(),
            current_step: z.string().nullable(),
          })
          .passthrough(),
      )
      .length(3),
  })
  .passthrough();

/** Present one authorized wizard stage without completing shared setup in the database.
 * Layout specs retain the real account, grants, organization and seeded runnable agents.
 * Progress writes are confined to this page's presentation; no setup is persisted.
 */
export async function presentOnboardingStep(page: Page, scope: StartScope, step: StartStep) {
  const response = await page.request.get("/api/me/onboarding");
  expect(response.ok()).toBe(true);
  const state = onboarding.parse(await response.json());
  expect(state.agents.some((agent) => agent.name === SEEDED_AGENT_NAME)).toBe(true);
  expect(state.scopes.map((item) => item.scope)).toEqual([
    "deployment",
    "organization",
    "personal",
  ]);
  expect(state.scopes.find((item) => item.scope === scope)?.applicable).toBe(true);

  const account = await page.request.get("/api/auth/me");
  expect(account.ok()).toBe(true);
  expect(z.object({ email: z.string() }).parse(await account.json()).email).toBe(OWNER_EMAIL);
  const permissionResponse = await page.request.get("/api/me/permissions");
  expect(permissionResponse.ok()).toBe(true);
  const permissions = z
    .object({
      organization_id: z.uuid(),
      permissions: z.array(z.object({ permission: z.string(), scope: z.string() })),
    })
    .parse(await permissionResponse.json());
  expect(permissions.organization_id).toBe(state.organization_id);
  if (scope === "organization")
    expect(permissions.permissions.some((item) => item.permission === "connections:manage")).toBe(
      true,
    );

  const index = state.scopes.findIndex((item) => item.scope === scope);
  let currentStep: string = step;
  const presented = (actual: z.infer<typeof onboarding>) => ({
    ...actual,
    active_scope: scope,
    ...(scope === "personal" ? { completed: false, current_step: currentStep } : {}),
    scopes: actual.scopes.map((item, position) =>
      position < index
        ? { ...item, completed: true }
        : position === index
          ? { ...item, completed: false, completed_at: null, current_step: currentStep }
          : item,
    ),
  });
  await page.route(
    /\/api\/me\/onboarding(?:\/scopes\/(?:deployment|organization|personal))?(?:\?.*)?$/,
    async (route) => {
      if (route.request().method() === "PATCH") {
        const progress = z
          .object({ current_step: z.string() })
          .strict()
          .parse(route.request().postDataJSON());
        currentStep = progress.current_step;
        await route.fulfill({ json: presented(state) });
        return;
      }
      expect(route.request().method()).toBe("GET");
      const actualResponse = await route.fetch();
      expect(actualResponse.ok()).toBe(true);
      const actual = onboarding.parse(await actualResponse.json());
      expect(actual.organization_id).toBe(state.organization_id);
      expect(actual.scopes.find((item) => item.scope === scope)?.applicable).toBe(true);
      await route.fulfill({ response: actualResponse, json: presented(actual) });
    },
  );
  return state.organization_id;
}
