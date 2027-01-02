import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ChangeList } from "./spec-change-list";
import type { SpecChange } from "@/lib/spec-changes";

vi.mock("@/hooks", () => ({
  useCapabilityCatalog: () => ({ capabilities: [{ id: "gmail", name: "Gmail" }] }),
  useModelProfiles: () => ({ profiles: [{ id: "m-1", label: "Opus" }] }),
}));

it.each<[SpecChange, string]>([
  [{ kind: "model", after: "m-1" }, "Moved to Opus"],
  [{ kind: "model", after: "gone" }, "Changed the model"],
  [{ kind: "budget", before: 5, after: 20 }, "Set the monthly limit to $20.00"],
  [{ kind: "budget", before: 5, after: null }, "Removed the monthly limit"],
  [{ kind: "capability", id: "gmail", change: "asks" }, "Asks before it uses Gmail"],
  [{ kind: "capability", id: "unknown", change: "removed" }, "No longer uses unknown"],
  [{ kind: "linked", field: "skill_ids", added: 0, removed: 2 }, "Changed its skills −2"],
  [{ kind: "other", count: 1 }, "Changed 1 more setting"],
])("says %o in words", (change, words) => {
  render(<ChangeList changes={[change]} />);
  expect(screen.getByRole("listitem")).toHaveTextContent(words);
});

it("quotes instructions as they were written, the removed line struck", () => {
  render(<ChangeList changes={[{ kind: "instructions", added: ["New"], removed: ["Old"] }]} />);
  expect(screen.getByText("Old").tagName).toBe("DEL");
  expect(screen.getByText("“New”").tagName).toBe("INS");
});

it("says so when nothing changed", () => {
  render(<ChangeList changes={[]} />);
  expect(screen.getByText("Nothing changed.")).toBeInTheDocument();
});
