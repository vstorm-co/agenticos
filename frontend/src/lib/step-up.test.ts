import { describe, expect, it } from "vitest";

import { stepUpMethod } from "./step-up";

function response(status: number, body: unknown): Response {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
}

const asked = (details: unknown) => ({
  error: { code: "STEP_UP_REQUIRED", message: "Confirm it's you", details },
});

describe("reading whether a refusal asks the person to confirm it is them", () => {
  it("reads the password method, and leaves the body for the caller", async () => {
    const refused = response(403, asked({ method: "password" }));

    expect(await stepUpMethod(refused)).toBe("password");
    expect(await refused.json()).toEqual(asked({ method: "password" }));
  });

  it("reads the sign-in method", async () => {
    expect(await stepUpMethod(response(403, asked({ method: "sign_in" })))).toBe("sign_in");
  });

  it("falls back to the password when the refusal names no method", async () => {
    expect(await stepUpMethod(response(403, asked(null)))).toBe("password");
    expect(
      await stepUpMethod(response(403, { error: { code: "STEP_UP_REQUIRED", message: "x" } })),
    ).toBe("password");
  });

  it.each([
    ["another status", response(401, asked({ method: "password" }))],
    ["another refusal", response(403, { error: { code: "AUTHORIZATION_ERROR", message: "No" } })],
    ["a body that is not JSON", response(403, "<html>")],
    ["a body with no envelope", response(403, { detail: "No" })],
    ["an envelope with no code", response(403, { error: { message: "No" } })],
    ["an envelope that is not an object", response(403, { error: "No" })],
    ["no body at all", response(403, "null")],
  ])("is null for %s", async (_name, refused) => {
    expect(await stepUpMethod(refused)).toBeNull();
  });
});
