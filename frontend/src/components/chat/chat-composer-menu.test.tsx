import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { Paperclip, Mic } from "lucide-react";
import { ChatComposerMenu } from "./chat-composer-menu";
import { MainChatContext } from "./main-chat-context";

const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));

afterEach(() => {
  layout.phone = false;
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("keeps the file action compact and closes after selection", async () => {
  const attach = vi.fn();
  const voice = vi.fn();
  render(
    <ChatComposerMenu
      actions={[
        { key: "attach", icon: Paperclip, label: "Files", run: attach },
        { key: "voice", icon: Mic, label: "Voice input", run: voice },
      ]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  const menu = screen.getByRole("dialog", { name: "Add to message" });
  expect(within(menu).getByRole("button", { name: "Voice input" })).toBeVisible();
  await userEvent.click(within(menu).getByRole("button", { name: "Files" }));
  expect(attach).toHaveBeenCalledOnce();
  expect(voice).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows every secondary action in the first panel and restores focus on Escape", async () => {
  const call = vi.fn();
  render(
    <MainChatContext.Provider value={true}>
      <ChatComposerMenu actions={[]}>
        <button type="button" onClick={call}>
          Call agent
        </button>
      </ChatComposerMenu>
    </MainChatContext.Provider>,
  );
  const plus = screen.getByRole("button", { name: "Add to message" });
  await userEvent.click(plus);
  expect(screen.getByRole("dialog", { name: "Add to message" })).toHaveFocus();
  expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Call agent" }));
  expect(call).toHaveBeenCalledOnce();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(plus).toHaveFocus();
});

it("keeps dictation reachable while the primary composer action sends a draft", async () => {
  const voice = vi.fn();
  render(
    <ChatComposerMenu actions={[{ key: "voice", icon: Mic, label: "Voice input", run: voice }]} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  await userEvent.click(
    within(screen.getByRole("dialog", { name: "Add to message" })).getByRole("button", {
      name: "Voice input",
    }),
  );
  expect(voice).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps an action keyboard-focusable and activates it without opening another control", async () => {
  const attach = vi.fn();
  render(
    <ChatComposerMenu
      actions={[{ key: "attach", icon: Paperclip, label: "Files", run: attach }]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  await userEvent.tab();
  expect(screen.getByRole("button", { name: "Files" })).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(attach).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("opens as an action sheet of grouped rows on a phone", async () => {
  layout.phone = true;
  const voice = vi.fn();
  render(
    <ChatComposerMenu actions={[{ key: "voice", icon: Mic, label: "Voice input", run: voice }]}>
      <button type="button">Call agent</button>
    </ChatComposerMenu>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  const sheet = screen.getByRole("dialog", { name: "Add to message" });
  // The actions on one card, the controls on another.
  expect(sheet.querySelectorAll("[data-action-sheet-group]")).toHaveLength(2);
  expect(within(sheet).getByRole("button", { name: "Call agent" })).toBeVisible();

  await userEvent.click(within(sheet).getByRole("button", { name: "Voice input" }));
  expect(voice).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("slides from a held plus into a picker and requires a separate tap for audio", () => {
  vi.useFakeTimers();
  layout.phone = true;
  const attach = vi.fn();
  const voice = vi.fn();
  render(
    <ChatComposerMenu
      actions={[
        { key: "files", icon: Paperclip, label: "Files", run: attach },
        { key: "voice", icon: Mic, label: "Voice input", run: voice },
      ]}
    />,
  );
  const plus = screen.getByRole("button", { name: "Add to message" });
  const touch = { clientX: 32, clientY: 600 };
  const moved = { clientX: 64, clientY: 360 };
  fireEvent.touchStart(plus, { touches: [touch] });
  act(() => vi.advanceTimersByTime(310));
  const menu = screen.getByRole("dialog");
  const files = within(menu).getByRole("button", { name: "Files" });
  const audio = within(menu).getByRole("button", { name: "Voice input" });
  const hit = vi.fn().mockReturnValue(files);
  const original = Object.getOwnPropertyDescriptor(document, "elementFromPoint");
  Object.defineProperty(document, "elementFromPoint", { configurable: true, value: hit });
  try {
    fireEvent.touchMove(plus, { touches: [moved], changedTouches: [moved] });
    expect(files).toHaveAttribute("data-slide-active");
    hit.mockReturnValue(audio);
    fireEvent.touchMove(plus, { touches: [moved], changedTouches: [moved] });
    expect(files).not.toHaveAttribute("data-slide-active");
    expect(audio).not.toHaveAttribute("data-slide-active");
    hit.mockReturnValue(files);
    fireEvent.touchMove(plus, { touches: [moved], changedTouches: [moved] });
    fireEvent.touchEnd(plus, { touches: [], changedTouches: [moved] });
    expect(voice).not.toHaveBeenCalled();
    expect(attach).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).toBeNull();
  } finally {
    if (original) Object.defineProperty(document, "elementFromPoint", original);
    else Reflect.deleteProperty(document, "elementFromPoint");
  }
});

it("cancels a hold if the finger moves first or the system interrupts", () => {
  layout.phone = true;
  vi.useFakeTimers();
  render(<ChatComposerMenu actions={[]} />);
  const plus = screen.getByRole("button", { name: "Add to message" });
  const touches = [{ clientX: 32, clientY: 600 }];
  fireEvent.touchStart(plus, { touches });
  fireEvent.touchMove(plus, { touches: [{ clientX: 32, clientY: 545 }] });
  act(() => vi.advanceTimersByTime(500));
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.touchStart(plus, { touches });
  fireEvent.touchCancel(plus);
  act(() => vi.advanceTimersByTime(500));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("opens a row's own choices beside the menu, and closes both when one is made", async () => {
  const run = vi.fn();
  render(
    <ChatComposerMenu
      actions={[
        { key: "attach", icon: Paperclip, label: "Files", run: vi.fn() },
        {
          key: "project",
          icon: Paperclip,
          label: "Project",
          run,
          panel: (close) => (
            <button type="button" onClick={close}>
              Launch
            </button>
          ),
        },
      ]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  await userEvent.hover(screen.getByRole("button", { name: "Project" }));
  expect(screen.getByRole("dialog", { name: "Project" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Launch" }));
  expect(run).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("leaves focus where a chosen row put it, and opens nothing on its way out", async () => {
  // A closing animation, which keeps the menu on the page after it is closed.
  const computed = window.getComputedStyle.bind(window);
  vi.spyOn(window, "getComputedStyle").mockImplementation((element, pseudo) => {
    const style = computed(element, pseudo);
    const state = element.getAttribute("data-state");
    if (state) Object.defineProperty(style, "animationName", { value: `menu-${state}` });
    return style;
  });
  const call = () => screen.getByRole("textbox", { name: "Call" }).focus();
  render(
    <>
      <input aria-label="Call" />
      <ChatComposerMenu
        actions={[
          { key: "project", icon: Paperclip, label: "Project", panel: () => <p>Launch</p> },
          { key: "call", icon: Mic, label: "Call agent", run: call },
        ]}
      />
    </>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
  const project = screen.getByRole("button", { name: "Project" });
  const menu = screen.getByRole("dialog", { name: "Add to message" });
  fireEvent.click(screen.getByRole("button", { name: "Call agent" }));
  fireEvent.pointerEnter(project, { pointerType: "mouse" });
  expect(screen.queryByText("Launch")).toBeNull();
  const done = new Event("animationend", { bubbles: true });
  Object.defineProperty(done, "animationName", { value: "menu-closed" });
  fireEvent(menu, done);
  await waitFor(() => expect(menu).not.toBeInTheDocument());
  await new Promise((resolve) => setTimeout(resolve, 5));
  expect(screen.getByRole("textbox", { name: "Call" })).toHaveFocus();
});
