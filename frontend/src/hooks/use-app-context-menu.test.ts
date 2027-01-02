import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { useAppContextMenu } from "./use-app-context-menu";

/** Whether a right click on the element would open the browser's menu. */
function opens(selector: string): boolean {
  const click = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
  return document.querySelector(selector)!.dispatchEvent(click);
}

describe("useAppContextMenu", () => {
  afterEach(() => {
    window.getSelection()?.removeAllRanges();
    document.body.replaceChildren();
  });

  it("answers on content and fields, and stays quiet on the app's own surfaces", () => {
    document.body.innerHTML = `
      <aside><a id="row" href="/inbox">Inbox</a><input id="search" /></aside>
      <main><p id="text">Report</p><a id="link" href="/r">r</a></main>`;
    const view = renderHook(() => useAppContextMenu(true));
    expect(opens("#row")).toBe(false);
    expect(opens("#text")).toBe(false);
    expect(opens("#search")).toBe(true);
    expect(opens("#link")).toBe(true);
    window.getSelection()!.selectAllChildren(document.querySelector("#text")!);
    expect(opens("#text")).toBe(true);
    window.getSelection()!.removeAllRanges();
    expect(window.dispatchEvent(new MouseEvent("contextmenu", { cancelable: true }))).toBe(false);
    view.unmount();
    expect(opens("#text")).toBe(true);
  });

  it("leaves a browser alone", () => {
    document.body.innerHTML = `<p id="text">Report</p>`;
    renderHook(() => useAppContextMenu(false));
    expect(opens("#text")).toBe(true);
  });
});
