import { expect, it } from "vitest";
import { suggestedModel } from "./suggested-model";

it("prefers the newest everyday model of the provider's own maker", () => {
  expect(
    suggestedModel("anthropic", [
      "claude-haiku-4-5",
      "claude-opus-5",
      "claude-sonnet-4-5-20250929",
      "claude-sonnet-5",
    ]),
  ).toBe("claude-sonnet-5");
  expect(suggestedModel("openai", ["gpt-5.6-luna", "gpt-5.10", "gpt-5.6-sol", "gpt-4o"])).toBe(
    "gpt-5.10",
  );
  expect(
    suggestedModel("antigravity", ["claude-sonnet-5", "gemini-3.5-flash-lite", "gemini-3.6-flash"]),
  ).toBe("gemini-3.6-flash");
});

it("reads a gateway's ids by the model, and falls back to another maker or the first", () => {
  expect(suggestedModel("openrouter", ["openai/gpt-5.6-sol", "anthropic/claude-sonnet-5"])).toBe(
    "anthropic/claude-sonnet-5",
  );
  expect(suggestedModel("kimi", ["kimi-k3", "kimi-k2"])).toBe("kimi-k3");
  expect(suggestedModel("openai", [])).toBeUndefined();
});
