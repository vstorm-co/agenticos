import { beforeEach, expect, it } from "vitest";

import { useSetupSnoozeStore } from "./setup-snooze-store";

const restore = async (state: unknown) => {
  localStorage.setItem("setup-snooze", JSON.stringify({ state, version: 0 }));
  await useSetupSnoozeStore.persist.rehydrate();
  return useSetupSnoozeStore.getState().until;
};

beforeEach(() => restore({}));

it("keeps when each step comes back across a reload", async () => {
  useSetupSnoozeStore.getState().snooze("model", 100);
  useSetupSnoozeStore.getState().snooze("invite", 200);
  await useSetupSnoozeStore.persist.rehydrate();
  expect(useSetupSnoozeStore.getState().until).toEqual({ model: 100, invite: 200 });
});

it("puts nothing off for what it cannot read as a time", async () => {
  expect(await restore({ until: { model: 100, invite: "later" } })).toEqual({ model: 100 });
  expect(await restore({ until: "later" })).toEqual({});
  expect(await restore(null)).toEqual({});
});
