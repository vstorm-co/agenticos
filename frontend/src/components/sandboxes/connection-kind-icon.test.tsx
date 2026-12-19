import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { ConnectionKindIcon } from "./connection-kind-icon";

vi.mock("@/components/icons/custom-icons", async () => {
  const actual = await vi.importActual<typeof import("@/components/icons/custom-icons")>(
    "@/components/icons/custom-icons",
  );
  return { ...actual, useCustomIcons: () => new Set(["boxd"]) };
});

it("uses the same decorative, theme-aware boxd mark for a connection and its vault key", () => {
  for (const component of [
    <ConnectionKindIcon key="connection" kind="boxd" />,
    <ProviderIcon key="vault" provider="boxd" />,
  ]) {
    const { container, unmount } = render(component);
    const mark = container.firstElementChild;
    if (!(mark instanceof HTMLElement)) throw new Error("The boxd mark is missing");
    expect(mark).toHaveAttribute("aria-hidden", "true");
    expect(mark.style.maskImage).toBe('url("/api/catalog/icons/boxd")');
    expect(mark.style.backgroundColor).toBe("currentcolor");
    expect(container.querySelector("svg")).toBeNull();
    expect(container.textContent).toBe("");
    unmount();
  }
});
