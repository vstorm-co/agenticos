import { describe, expect, it } from "vitest";

import en from "../../../messages/en.json";
import type { ToolCall } from "@/types";

import { workOutcome } from "./work-outcome";

function translate(messages: Record<string, unknown>) {
  return (key: string, values: Record<string, string | number> = {}) => {
    const message = messages[key];
    if (typeof message !== "string") throw new Error(`missing ${key}`);
    return message
      .replace(/\{count, plural, =1 \{1 more\} other \{# more\}\}/, (_) =>
        values.count === 1 ? "1 more" : `${values.count} more`,
      )
      .replace(/\{named, select, no \{[^}]*\} other \{([^}]*)\}\}/, "$1")
      .replace(/\{(\w+)\}/g, (_, name: string) => String(values[name] ?? ""));
  };
}

const steps = translate(en.chat.steps);
const tools = translate(en.chat.tools);

function call(name: string, args: Record<string, unknown>, result: string, id = name): ToolCall {
  return { id, name, args, result, status: "completed" } as ToolCall;
}

const PUBLISHED = JSON.stringify({
  kind: "artifact",
  artifact_id: "a1",
  version_id: "v1",
  version: 1,
  title: "Bill splitter",
});

describe("workOutcome", () => {
  it("names the App a turn published, and not the page it wrote for it", () => {
    const calls = [
      call("write_file", { path: "bill-splitter.html" }, "Wrote bill-splitter.html"),
      call("publish_artifact", { path: "bill-splitter.html" }, PUBLISHED),
    ];

    expect(workOutcome(calls, steps, tools)).toBe("Published Bill splitter");
  });

  it("names a file the turn wrote, and counts what else it made", () => {
    const calls = [
      call("write_file", { path: "notes.md" }, "ok", "w1"),
      call("write_file", { path: "plan.md" }, "ok", "w2"),
      call(
        "generate_image",
        { prompt: "a fox" },
        JSON.stringify({ kind: "generated_image" }),
        "g1",
      ),
      call("generate_image", { prompt: "a cat" }, "The image model is not set up", "g2"),
    ];

    expect(workOutcome(calls, steps, tools)).toBe("Wrote notes.md and 2 more");
  });

  it("has nothing to say about work that only read and searched", () => {
    const calls = [
      call("read_file", { path: "notes.md" }, "text"),
      call("web_search", { query: "pricing" }, "[]"),
    ];

    expect(workOutcome(calls, steps, tools)).toBeNull();
  });

  it("does not claim an App whose publish was refused", () => {
    const calls = [call("publish_artifact", { path: "page.html" }, "The page is too large")];

    expect(workOutcome(calls, steps, tools)).toBeNull();
  });
});
