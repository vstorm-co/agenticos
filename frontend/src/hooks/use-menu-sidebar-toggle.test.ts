import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useSidebarStore } from "@/stores";

import { TOGGLE_SIDEBAR_EVENT, useMenuSidebarToggle } from "./use-menu-sidebar-toggle";

const fire = () => act(() => void window.dispatchEvent(new Event(TOGGLE_SIDEBAR_EVENT)));

describe("useMenuSidebarToggle", () => {
  beforeEach(() =>
    useSidebarStore.setState({ isCollapsed: false, isOpen: false, chatNavigationExpanded: false }),
  );

  it("collapses and expands the column from the app menu", () => {
    renderHook(() => useMenuSidebarToggle(false, false));
    fire();
    expect(useSidebarStore.getState().isCollapsed).toBe(true);
    fire();
    expect(useSidebarStore.getState().isCollapsed).toBe(false);
  });

  it("opens the drawer where the window is too narrow for a column", () => {
    renderHook(() => useMenuSidebarToggle(true, false));
    fire();
    expect(useSidebarStore.getState().isOpen).toBe(true);
    expect(useSidebarStore.getState().isCollapsed).toBe(false);
  });

  it("flips the chat's own choice where the chat keeps the column as a rail", () => {
    renderHook(() => useMenuSidebarToggle(false, true));
    fire();
    expect(useSidebarStore.getState().chatNavigationExpanded).toBe(true);
    expect(useSidebarStore.getState().isCollapsed).toBe(false);
    fire();
    expect(useSidebarStore.getState().chatNavigationExpanded).toBe(false);
  });

  it("stops listening once unmounted", () => {
    const { unmount } = renderHook(() => useMenuSidebarToggle(false, false));
    unmount();
    fire();
    expect(useSidebarStore.getState().isCollapsed).toBe(false);
  });
});
