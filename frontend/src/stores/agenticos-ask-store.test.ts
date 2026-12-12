import { beforeEach, describe, expect, it } from "vitest";

import { useAgenticOSAskStore } from "./agenticos-ask-store";

beforeEach(() => {
  useAgenticOSAskStore.setState({ request: null });
});

describe("useAgenticOSAskStore", () => {
  it("makes the same words asked twice two asks", () => {
    useAgenticOSAskStore.getState().ask("Make an agent");
    const first = useAgenticOSAskStore.getState().request;
    useAgenticOSAskStore.getState().ask("Make an agent");
    const second = useAgenticOSAskStore.getState().request;

    expect(second?.text).toBe("Make an agent");
    expect(second?.id).not.toBe(first?.id);
  });

  it("drops an answered ask, and never a newer one asked meanwhile", () => {
    useAgenticOSAskStore.getState().ask("first");
    const first = useAgenticOSAskStore.getState().request!;
    useAgenticOSAskStore.getState().ask("second");

    useAgenticOSAskStore.getState().answered(first.id);
    expect(useAgenticOSAskStore.getState().request?.text).toBe("second");

    useAgenticOSAskStore.getState().answered(useAgenticOSAskStore.getState().request!.id);
    expect(useAgenticOSAskStore.getState().request).toBeNull();
  });

  it("gives an ask after an answered one a new id", () => {
    useAgenticOSAskStore.getState().ask("first");
    const first = useAgenticOSAskStore.getState().request!;
    useAgenticOSAskStore.getState().answered(first.id);

    useAgenticOSAskStore.getState().ask("second");

    expect(useAgenticOSAskStore.getState().request!.id).toBeGreaterThan(first.id);
  });
});
