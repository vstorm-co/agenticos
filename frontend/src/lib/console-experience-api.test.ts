import { expect, it, vi } from "vitest";
import { apiClient } from "./api-client";
import {
  countPersonalChanges,
  readConsoleExperience,
  saveConsoleExperience,
  type ConsoleExperience,
} from "./console-experience-api";
vi.mock("./api-client", () => ({ apiClient: { get: vi.fn(), patch: vi.fn() } }));
it("pins both reads and partial or whole resets to the chosen membership", async () => {
  await readConsoleExperience("org-one");
  expect(apiClient.get).toHaveBeenCalledWith("/users/me/console-experience", {
    headers: { "X-Organization-Id": "org-one" },
  });
  await saveConsoleExperience("org-one", { preferences: { inbox: null, greeting: false } });
  expect(apiClient.patch).toHaveBeenLastCalledWith(
    "/users/me/console-experience",
    { preferences: { inbox: null, greeting: false } },
    { headers: { "X-Organization-Id": "org-one" } },
  );
  await saveConsoleExperience("org-two", { preferences: null });
  expect(apiClient.patch).toHaveBeenLastCalledWith(
    "/users/me/console-experience",
    { preferences: null },
    { headers: { "X-Organization-Id": "org-two" } },
  );
});

it("counts the preferences a person set apart from their organization", () => {
  const base: ConsoleExperience = {
    reminders: {
      availability: true,
      organization_defaults: {},
      preferences: {},
      effective: { enabled: true, snooze_days: 1 },
    },
    availability: { inbox: true, starters: true, greeting: true, feature_hints: true },
    organization_defaults: {},
    preferences: {},
    effective: { inbox: true, starters: true, greeting: true, feature_hints: true },
  };
  expect(countPersonalChanges(base)).toBe(0);
  expect(
    countPersonalChanges({
      ...base,
      preferences: { inbox: false, greeting: null },
      reminders: { ...base.reminders, preferences: { snooze_days: 7 } },
    }),
  ).toBe(2);
});
