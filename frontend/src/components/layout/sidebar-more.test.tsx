import { describe, expect, it } from "vitest";

import { NAV_GROUPS } from "@/lib/nav-sections";
import { hiddenDestinations } from "./sidebar-more";

const all = () => true;

describe("hiddenDestinations", () => {
  it("keeps what is hidden under the sidebar's own headings, in its order", () => {
    const groups = hiddenDestinations(["vault", "agents", "tables", "workflows"], all);
    expect(groups.map((group) => group.labelKey)).toEqual(["build", "knowledge", "connections"]);
    expect(groups[0]!.items.map((item) => item.labelKey)).toEqual(["agents", "workflows"]);
  });

  it("leaves out a group with nothing hidden, and an entry the person may not open", () => {
    const vault = NAV_GROUPS.flatMap((group) => group.items).find(
      (item) => item.labelKey === "vault",
    )!;
    expect(vault.permission).toBeDefined();
    const groups = hiddenDestinations(
      ["vault", "agents"],
      (permission) => permission !== vault.permission,
    );
    expect(groups.map((group) => group.labelKey)).toEqual(["build"]);
  });

  it("adds the pages the rail has no room for, under their heading", () => {
    const [group, ...rest] = hiddenDestinations([], all, ["vault", "mcpServers"]);
    expect(rest).toEqual([]);
    expect(group!.labelKey).toBe("connections");
    expect(group!.items.map((item) => item.labelKey)).toEqual(["mcpServers", "vault"]);
  });

  it("offers nothing when nothing is hidden", () => {
    expect(hiddenDestinations([], all)).toEqual([]);
  });
});
