import { afterEach, describe, expect, it, vi } from "vitest";

import { describeValues, sendPublicForm, submitFrom, submitOutcome } from "./public-form";

function frameWith(contentWindow: unknown): HTMLIFrameElement {
  return { contentWindow } as unknown as HTMLIFrameElement;
}

describe("a public page's form request", () => {
  const page = {};

  it("is read only from the frame's own window under this load's nonce", () => {
    const frame = frameWith(page);
    const data = { type: "agenticos:submit", n: "n1", id: "s1", values: { name: "Ada" } };

    expect(submitFrom({ source: page, data } as MessageEvent, frame, "n1")).toEqual({
      id: "s1",
      values: { name: "Ada" },
    });
    expect(submitFrom({ source: {}, data } as MessageEvent, frame, "n1")).toBeNull();
    expect(submitFrom({ source: page, data } as MessageEvent, frame, "n2")).toBeNull();
    expect(submitFrom({ source: page, data } as MessageEvent, null, "n1")).toBeNull();
    expect(
      submitFrom(
        { source: page, data: { ...data, type: "agenticos:run" } } as MessageEvent,
        frame,
        "n1",
      ),
    ).toBeNull();
    expect(
      submitFrom({ source: page, data: { ...data, id: 3 } } as MessageEvent, frame, "n1"),
    ).toBeNull();
    expect(submitFrom({ source: page, data: "x" } as MessageEvent, frame, "n1")).toBeNull();
  });

  it("carries values that are not an object as none, to be refused", () => {
    const frame = frameWith(page);
    for (const values of [["Ada"], null, "Ada"]) {
      const data = { type: "agenticos:submit", n: "n1", id: "s1", values };
      expect(submitFrom({ source: page, data } as MessageEvent, frame, "n1")).toEqual({
        id: "s1",
        values: null,
      });
    }
  });
});

describe("what the page is told", () => {
  it("comes down to a short code, with the fields a refusal named", () => {
    expect(submitOutcome(201, { message: "Thanks" })).toEqual({ status: "sent" });
    expect(
      submitOutcome(422, {
        error: { details: { problems: [{ field: "seats", message: "x", type: "int_type" }] } },
      }),
    ).toEqual({ status: "invalid_input", problems: [{ field: "seats", kind: "int_type" }] });
    expect(submitOutcome(422, null)).toEqual({ status: "invalid_input", problems: [] });
    expect(submitOutcome(422, { error: { details: { problems: [null] } } })).toEqual({
      status: "invalid_input",
      problems: [{ field: "undefined", kind: "undefined" }],
    });
    expect(submitOutcome(429, null)).toEqual({ status: "rate_limited" });
    expect(submitOutcome(404, null)).toEqual({ status: "unavailable" });
    expect(submitOutcome(403, null)).toEqual({ status: "unavailable" });
    expect(submitOutcome(500, null)).toEqual({ status: "failed" });
  });

  it("shows the visitor every value as text", () => {
    expect(describeValues({ name: "Ada", seats: 3, tags: ["a"] })).toBe(
      'name: Ada, seats: 3, tags: ["a"]',
    );
  });
});

describe("sending", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts the version, the values and the password to the link's form route", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await sendPublicForm("https://api.example", "k/y", {
      version: 2,
      values: { name: "Ada" },
      password: "pw",
    });

    expect(result).toEqual({ status: "sent" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("https://api.example/api/v1/public/apps/k%2Fy/form");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      version: 2,
      values: { name: "Ada" },
      password: "pw",
    });
  });

  it("reads an answer that is not JSON by its status alone", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("busy", { status: 429 })));
    await expect(
      sendPublicForm("https://api.example", "k", { version: 1, values: {} }),
    ).resolves.toEqual({ status: "rate_limited" });
  });

  it("says failed when the request never reaches the server", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(
      sendPublicForm("https://api.example", "k", { version: 1, values: {} }),
    ).resolves.toEqual({ status: "failed" });
  });
});
