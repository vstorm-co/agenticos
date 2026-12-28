import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, expect, it, vi } from "vitest";

// Use the exact host script shipped in the embed rather than a second SDK implementation.
const host = readFileSync(
  join(process.cwd(), "..", "backend", "app", "core", "catalog", "public_app.js"),
  "utf8",
);

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("accepts only the App frame and selected action, keeping the receipt outside its messages", async () => {
  const page = document.createElement("iframe");
  page.id = "page";
  document.body.append(page);
  const guest = page.contentWindow;
  if (!guest) throw new Error("Missing guest frame");
  const send = vi.spyOn(guest, "postMessage").mockImplementation(() => {});
  const ticket = { run_id: "run", receipt: "private value" };
  const state = { finished: true, status: "succeeded", output_text: "Done", files: [] };
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json(ticket))
    .mockResolvedValueOnce(Response.json(state));
  vi.stubGlobal("fetch", fetcher);
  const start: (config: object) => void = (0, eval)(`(${host})`);
  start({
    n: "nonce",
    generation: "rev",
    label: "Generate",
    name: "Report",
    workflow: "workflow",
    fields: { doc: "file" },
    hours: 4,
  });
  const run = { n: "nonce", type: "agenticos:run", id: "r1", action: "Generate", input: {} };
  const dispatch = (data: object, source: Window = guest) =>
    window.dispatchEvent(new MessageEvent("message", { source, data }));
  dispatch(run, window);
  dispatch({ ...run, n: "stale" });
  expect(send).not.toHaveBeenCalled();
  dispatch({ ...run, action: "Other" });
  await vi.waitFor(() =>
    expect(send).toHaveBeenLastCalledWith(
      expect.objectContaining({ event: "rejected", reason: "unknown_action" }),
      "*",
    ),
  );
  dispatch({ ...run, input: { doc: "foreign-file" } });
  await vi.waitFor(() =>
    expect(send).toHaveBeenLastCalledWith(
      expect.objectContaining({ reason: "invalid_input" }),
      "*",
    ),
  );
  expect(fetcher).not.toHaveBeenCalled();
  dispatch(run);
  await vi.waitFor(() =>
    expect(send).toHaveBeenLastCalledWith(
      expect.objectContaining({ ...state, event: "progress" }),
      "*",
    ),
  );
  expect(fetcher).toHaveBeenLastCalledWith(
    expect.stringMatching(/tasks\/state$/),
    expect.objectContaining({ credentials: "omit", body: JSON.stringify(ticket) }),
  );
  expect(JSON.stringify(send.mock.calls)).not.toContain(ticket.receipt);
  page.remove();
});
