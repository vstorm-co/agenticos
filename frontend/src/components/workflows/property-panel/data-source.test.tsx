import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { candidateKey, type SourceCandidate } from "./bindings";
import { DataSourceMenu } from "./data-source";

function candidate(
  nodeId: string,
  fieldPath: string[] = [],
  patch: Partial<SourceCandidate> = {},
): SourceCandidate {
  return {
    key: candidateKey(nodeId, patch.port ?? "out", fieldPath),
    nodeId,
    port: "out",
    fieldPath,
    nodeLabel: nodeId,
    portLabel: "Output",
    typeToken: "string",
    dynamic: false,
    ...patch,
  };
}

const NAMES = new Map([
  ["a", "Fetch lead"],
  ["b", "Ask the agent"],
]);
const CANDIDATES = [
  candidate("a"),
  candidate("a", ["payload"], { typeToken: "object" }),
  candidate("a", ["payload", "email"]),
  candidate("a", ["status"]),
  candidate("b"),
  candidate("b", ["answer"]),
];

function mount(props: Partial<Parameters<typeof DataSourceMenu>[0]> = {}) {
  const onPick = vi.fn();
  render(
    <DataSourceMenu
      candidates={CANDIDATES}
      names={NAMES}
      label="Take Message from an earlier step"
      onPick={onPick}
      {...props}
    />,
  );
  return onPick;
}

async function openMenu() {
  await userEvent.click(screen.getByRole("button", { name: "Take Message from an earlier step" }));
}

describe("DataSourceMenu", () => {
  it("lists the steps folded, so a long output is not a wall of fields", async () => {
    mount();
    await openMenu();
    expect(screen.getByRole("option", { name: "Fetch lead" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.getByRole("option", { name: "Ask the agent" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /^payload/ })).toBeNull();
  });

  it("unfolds a step to its fields, and folds it again", async () => {
    mount();
    await openMenu();
    await userEvent.click(screen.getByRole("option", { name: "Fetch lead" }));
    expect(screen.getByRole("option", { name: "Fetch lead" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("option", { name: /everything it hands on/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^status/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Fields of payload" }));
    expect(screen.getByRole("option", { name: /^email/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Fetch lead" }));
    expect(screen.queryByRole("option", { name: /^status/ })).toBeNull();
  });

  it("has the step the field already reads from open, and marks the field", async () => {
    mount({ current: { nodeId: "b", port: "out", fieldPath: ["answer"] } });
    await openMenu();
    const answer = screen.getByRole("option", { name: /^answer/ });
    expect(answer).toHaveAttribute("data-current", "true");
    expect(screen.queryByRole("option", { name: /^status/ })).toBeNull();
  });

  it("has every step a template names open", async () => {
    mount({
      referenced: [
        { nodeId: "a", port: "out" },
        { nodeId: "b", port: "out" },
      ],
    });
    await openMenu();
    expect(screen.getByRole("option", { name: /^status/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^answer/ })).toBeInTheDocument();
  });

  it("hands on the candidate of the field that was picked", async () => {
    const onPick = mount();
    await openMenu();
    await userEvent.click(screen.getByRole("option", { name: "Fetch lead" }));
    await userEvent.click(screen.getByRole("button", { name: "Fields of payload" }));
    await userEvent.click(screen.getByRole("option", { name: /^email/ }));
    expect(onPick).toHaveBeenCalledWith(CANDIDATES[2]);
    expect(screen.queryByRole("option", { name: /^email/ })).toBeNull();
  });

  it("hands on a step's whole output through its own row", async () => {
    const onPick = mount();
    await openMenu();
    await userEvent.click(screen.getByRole("option", { name: "Ask the agent" }));
    await userEvent.click(screen.getByRole("option", { name: /everything it hands on/ }));
    expect(onPick).toHaveBeenCalledWith(CANDIDATES[4]);
  });

  it("opens the steps and fields a filter matches, and hides the rest", async () => {
    mount();
    await openMenu();
    await userEvent.type(screen.getByPlaceholderText("Search steps and fields"), "email");
    expect(screen.getByRole("option", { name: /^email/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /^status/ })).toBeNull();
    expect(screen.queryByRole("option", { name: "Ask the agent" })).toBeNull();
  });

  it("finds a step by its name and shows what it holds", async () => {
    mount();
    await openMenu();
    await userEvent.type(screen.getByPlaceholderText("Search steps and fields"), "agent");
    expect(screen.getByRole("option", { name: /^answer/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Fetch lead" })).toBeNull();
  });

  it("says nothing matches", async () => {
    mount();
    await openMenu();
    await userEvent.type(screen.getByPlaceholderText("Search steps and fields"), "zzz");
    expect(screen.getByText("Nothing matches.")).toBeInTheDocument();
  });

  it("is operated from the keyboard: the filter, the arrows and Enter", async () => {
    const onPick = mount();
    await openMenu();
    await userEvent.type(screen.getByPlaceholderText("Search steps and fields"), "stat");
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onPick).toHaveBeenCalledWith(CANDIDATES[3]);
  });

  it("shows a group it cannot pick as a label, with the field under it that it can", async () => {
    const onPick = mount({
      candidates: [candidate("a", ["address", "city"])],
      current: { nodeId: "a", port: "out", fieldPath: ["address", "city"] },
    });
    await openMenu();
    expect(screen.getByText("address")).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /^address/ })).toBeNull();
    await userEvent.click(screen.getByText("address"));
    expect(onPick).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("option", { name: /^city/ }));
    expect(onPick).toHaveBeenCalledOnce();
  });

  it("names a step's ports only when it has several", async () => {
    mount({
      candidates: [
        candidate("a", [], { port: "yes", portLabel: "Yes" }),
        candidate("a", [], { port: "no", portLabel: "No" }),
      ],
      current: { nodeId: "a", port: "no", fieldPath: [] },
    });
    await openMenu();
    expect(screen.getByRole("option", { name: "Yes" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("option", { name: "No" })).toHaveAttribute("aria-expanded", "true");
  });

  it("says when there is nothing to take", async () => {
    mount({ candidates: [] });
    await openMenu();
    expect(screen.getByText("No compatible upstream outputs")).toBeInTheDocument();
  });

  describe("nested fields", () => {
    const nested = [
      candidate("a", ["payload"], { typeToken: "object" }),
      candidate("a", ["payload", "email"]),
      candidate("a", ["payload", "address"], { typeToken: "object" }),
      candidate("a", ["payload", "address", "city"]),
    ];
    const at = (fieldPath: string[]) => ({ nodeId: "a", port: "out", fieldPath });

    it("hides a field's children until it is unfolded, without picking it", async () => {
      const onPick = mount({ candidates: nested, current: at(["payload"]) });
      await openMenu();
      expect(screen.queryByRole("option", { name: /^email/ })).toBeNull();
      const toggle = screen.getByRole("button", { name: "Fields of payload" });
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      await userEvent.click(toggle);
      expect(onPick).not.toHaveBeenCalled();
      expect(screen.getByRole("option", { name: /^email/ })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Fields of payload" })).toHaveAttribute(
        "aria-expanded",
        "true",
      );
    });

    it("unfolds a field from the keyboard without picking it", async () => {
      const onPick = mount({ candidates: nested, current: at(["payload"]) });
      await openMenu();
      const toggle = screen.getByRole("button", { name: "Fields of payload" });
      fireEvent.keyDown(toggle, { key: "a" });
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      fireEvent.keyDown(toggle, { key: "Enter" });
      expect(onPick).not.toHaveBeenCalled();
      expect(screen.getByRole("option", { name: /^email/ })).toBeInTheDocument();
    });

    it("still picks the parent field itself", async () => {
      const onPick = mount({ candidates: nested, current: at(["payload"]) });
      await openMenu();
      await userEvent.click(screen.getByRole("option", { name: /^payload/ }));
      expect(onPick).toHaveBeenCalledWith(nested[0]);
    });

    it("starts open along the bound path", async () => {
      mount({ candidates: nested, current: at(["payload", "address", "city"]) });
      await openMenu();
      expect(screen.getByRole("option", { name: /^city/ })).toBeInTheDocument();
    });

    it("shows a deep filter match under its folded parents", async () => {
      mount({ candidates: nested, current: at(["payload"]) });
      await openMenu();
      await userEvent.type(screen.getByPlaceholderText("Search steps and fields"), "city");
      expect(screen.getByRole("option", { name: /^city/ })).toBeInTheDocument();
    });
  });
});
