import { expect, it, vi } from "vitest";

import { ApiError } from "./api-error";
import { storeUnderFreeName } from "./secret-name";

const taken = (name: string) =>
  new ApiError(409, "taken", {
    error: { code: "ALREADY_EXISTS", message: "taken", details: { name } },
  });

it("stores under the name itself while it is free", async () => {
  const store = vi.fn().mockResolvedValue("stored");
  await expect(storeUnderFreeName("OpenAI", store)).resolves.toBe("stored");
  expect(store).toHaveBeenCalledExactlyOnceWith("OpenAI");
});

it("counts up past the names somebody else has", async () => {
  const store = vi
    .fn()
    .mockRejectedValueOnce(taken("OpenAI"))
    .mockRejectedValueOnce(taken("OpenAI 2"))
    .mockResolvedValue("stored");
  await storeUnderFreeName("OpenAI", store);
  expect(store.mock.calls).toEqual([["OpenAI"], ["OpenAI 2"], ["OpenAI 3"]]);
});

it("passes on every other refusal", async () => {
  const refusal = new ApiError(422, "bad key");
  const store = vi.fn().mockRejectedValue(refusal);
  await expect(storeUnderFreeName("OpenAI", store)).rejects.toBe(refusal);
  expect(store).toHaveBeenCalledTimes(1);
});
