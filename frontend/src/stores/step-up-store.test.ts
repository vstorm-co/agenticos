import { afterEach, describe, expect, it } from "vitest";

import { useStepUpStore } from "./step-up-store";

afterEach(() => useStepUpStore.getState().settle(false));

describe("asking the person to confirm it is them", () => {
  it("opens with how to confirm, and answers with what they chose", async () => {
    const answer = useStepUpStore.getState().ask("password");

    expect(useStepUpStore.getState().method).toBe("password");
    useStepUpStore.getState().settle(true);

    await expect(answer).resolves.toBe(true);
    expect(useStepUpStore.getState().method).toBeNull();
  });

  it("asks once for requests refused together", async () => {
    const first = useStepUpStore.getState().ask("sign_in");
    const second = useStepUpStore.getState().ask("password");

    expect(second).toBe(first);
    expect(useStepUpStore.getState().method).toBe("sign_in");
    useStepUpStore.getState().settle(false);

    await expect(Promise.all([first, second])).resolves.toEqual([false, false]);
  });

  it("asks afresh once the last question was answered", async () => {
    const first = useStepUpStore.getState().ask("password");
    useStepUpStore.getState().settle(true);
    await first;

    const second = useStepUpStore.getState().ask("password");

    expect(second).not.toBe(first);
  });
  it("ignores a confirmation belonging to a prompt that was already cancelled", async () => {
    const first = useStepUpStore.getState().ask("password");
    const oldId = useStepUpStore.getState().requestId;
    useStepUpStore.getState().settle(false);
    await expect(first).resolves.toBe(false);
    const next = useStepUpStore.getState().ask("password");
    const generation = useStepUpStore.getState().cancellationGeneration;
    let settled = false;
    void next.then(() => {
      settled = true;
    });

    useStepUpStore.getState().settle(true, oldId ?? undefined);
    await Promise.resolve();

    expect(settled).toBe(false);
    expect(useStepUpStore.getState().cancellationGeneration).toBe(generation);
    expect(useStepUpStore.getState().method).toBe("password");
    useStepUpStore.getState().settle(true, useStepUpStore.getState().requestId ?? undefined);
    await expect(next).resolves.toBe(true);
  });
});
