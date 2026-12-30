import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Gauge } from "lucide-react";

import { ActionSheetRow } from "@/components/ui/action-sheet";
import { ComposerSheet } from "./composer-sheet";
import { MainChatContext } from "./main-chat-context";

// Two triggers are drawn and CSS shows one: the menu's at a desk, the sheet's on a
// phone. jsdom applies no CSS, so the tests pick them by order.
const deskPlus = () => screen.getAllByRole("button", { name: "Add to message" })[0]!;
const phonePlus = () => screen.getAllByRole("button", { name: "Add to message" })[1]!;

it("offers the iOS photo library directly in the main chat composer", async () => {
  window.__AGENTICOS_SHELL__ = {
    platform: "ios",
    version: "0.2.0",
    window: "main",
    vibrancy: false,
  };
  const onAttach = vi.fn();
  try {
    render(
      <MainChatContext.Provider value>
        <ComposerSheet onAttach={onAttach} />
      </MainChatContext.Provider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    await userEvent.click(screen.getByRole("button", { name: "Photos" }));
    expect(onAttach).toHaveBeenCalledWith("photos");
  } finally {
    delete window.__AGENTICOS_SHELL__;
  }
});

describe("the composer's `+` at a desk", () => {
  it("names each action and says what it does", async () => {
    const onAttach = vi.fn();
    render(<ComposerSheet onAttach={onAttach} onVoice={vi.fn()} />);

    await userEvent.click(deskPlus());
    const attach = await screen.findByRole("menuitem", { name: /Attach file/ });
    expect(attach).toHaveTextContent("Images, PDFs, spreadsheets and documents");

    await userEvent.click(attach);
    expect(onAttach).toHaveBeenCalledOnce();
  });

  it("highlights whole action rows with pointer and keyboard without selecting them", async () => {
    const user = userEvent.setup();
    const onAttach = vi.fn();
    const onVoice = vi.fn();
    render(<ComposerSheet onAttach={onAttach} onVoice={onVoice} />);
    await user.click(deskPlus());
    const attach = await screen.findByRole("menuitem", { name: /Attach file/ });
    const voice = screen.getByRole("menuitem", { name: /Voice input/ });
    await user.hover(voice);
    expect(voice).toHaveAttribute("data-highlighted");
    expect(attach).not.toHaveAttribute("data-highlighted");
    await user.keyboard("{ArrowUp}");
    expect(attach).toHaveAttribute("data-highlighted");
    expect(voice).not.toHaveAttribute("data-highlighted");
    expect(onAttach).not.toHaveBeenCalled();
    expect(onVoice).not.toHaveBeenCalled();
  });
});

describe("starting a chat in a project", () => {
  it("is offered while the chat has not started, and only then", async () => {
    const onProject = vi.fn();
    const { unmount } = render(
      <ComposerSheet onAttach={vi.fn()} onVoice={vi.fn()} onProject={onProject} />,
    );
    await userEvent.click(deskPlus());
    await userEvent.click(await screen.findByRole("menuitem", { name: /Work in a project/ }));
    expect(onProject).toHaveBeenCalledOnce();
    unmount();

    render(<ComposerSheet onAttach={vi.fn()} onVoice={vi.fn()} />);
    await userEvent.click(deskPlus());
    await screen.findByRole("menuitem", { name: /Attach file/ });
    expect(screen.queryByRole("menuitem", { name: /Work in a project/ })).toBeNull();
  });
});

describe("the project a chat is in, behind the `+`", () => {
  it("is named on its row and marked on the `+`, to change before the chat starts", async () => {
    const onProject = vi.fn();
    render(
      <ComposerSheet
        onAttach={vi.fn()}
        onProject={onProject}
        project={{ name: "Q1 launch", open: vi.fn() }}
      />,
    );
    expect(screen.getAllByTestId("composer-project-mark").length).toBeGreaterThan(0);
    await userEvent.click(deskPlus());
    await userEvent.click(await screen.findByRole("menuitem", { name: /Project: Q1 launch/ }));
    expect(onProject).toHaveBeenCalledOnce();
  });

  it("opens the project once the chat has started in it", async () => {
    const open = vi.fn();
    render(<ComposerSheet onAttach={vi.fn()} project={{ name: "Q1 launch", open }} />);
    await userEvent.click(deskPlus());
    const row = await screen.findByRole("menuitem", { name: /Project: Q1 launch/ });
    expect(row).toHaveTextContent("Open its files and instructions");
    await userEvent.click(row);
    expect(open).toHaveBeenCalledOnce();
  });
});

describe("the main chat's `+`", () => {
  it("marks the project the chat is in, and names it on hover", () => {
    render(
      <MainChatContext.Provider value>
        <ComposerSheet onAttach={vi.fn()} project={{ name: "Q1 launch", open: vi.fn() }} />
      </MainChatContext.Provider>,
    );
    const plus = screen.getByRole("button", { name: "Add to message" });
    expect(plus).toHaveAttribute("title", "Project: Q1 launch");
    expect(screen.getByTestId("composer-project-mark")).toBeInTheDocument();
  });

  it("marks nothing outside a project", () => {
    render(
      <MainChatContext.Provider value>
        <ComposerSheet onAttach={vi.fn()} />
      </MainChatContext.Provider>,
    );
    expect(screen.getByRole("button", { name: "Add to message" })).not.toHaveAttribute("title");
    expect(screen.queryByTestId("composer-project-mark")).toBeNull();
  });
});

describe("the phone composer's sheet", () => {
  it("opens from its `+` and closes on the action picked", () => {
    const onAttach = vi.fn();
    const onVoice = vi.fn();
    render(<ComposerSheet onAttach={onAttach} onVoice={onVoice} />);
    expect(screen.queryByRole("dialog")).toBeNull();

    // Where a file comes from, as three tiles.
    for (const [tile, source] of [
      ["Camera", "camera"],
      ["Photos", "photos"],
      ["Files", "files"],
    ] as const) {
      fireEvent.click(phonePlus());
      fireEvent.click(screen.getByRole("button", { name: tile }));
      expect(onAttach).toHaveBeenLastCalledWith(source);
      expect(screen.queryByRole("dialog")).toBeNull();
    }

    fireEvent.click(phonePlus());
    fireEvent.click(screen.getByRole("button", { name: /Voice input/ }));
    expect(onVoice).toHaveBeenCalledOnce();
  });

  it("closes on its own button, and lists the composer's other controls as rows", () => {
    render(
      <ComposerSheet
        onAttach={vi.fn()}
        phoneRows={
          <ActionSheetRow icon={Gauge} label="Context used">
            <span>1.2%</span>
          </ActionSheetRow>
        }
      />,
    );

    fireEvent.click(phonePlus());
    expect(screen.getByText("Context used")).toBeInTheDocument();
    expect(screen.getByText("1.2%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("fills the phone width and reserves only the home inset left above the keyboard", () => {
    render(<ComposerSheet onAttach={vi.fn()} onVoice={vi.fn()} />);

    fireEvent.click(phonePlus());

    expect(screen.getByRole("dialog")).toHaveClass(
      "inset-x-0",
      "bottom-[max(0px,calc(100dvh-var(--app-height,100dvh)))]",
      "pb-[max(0px,calc(var(--safe-bottom)-var(--keyboard-lift,0px)))]",
    );
  });

  it("cannot be opened while the composer is disabled", () => {
    render(<ComposerSheet onAttach={vi.fn()} onVoice={vi.fn()} disabled />);

    expect(deskPlus()).toBeDisabled();
    expect(phonePlus()).toBeDisabled();
  });
});

describe("the call row", () => {
  it("calls from the main chat's `+`", async () => {
    const run = vi.fn();
    render(
      <MainChatContext.Provider value>
        <ComposerSheet onAttach={vi.fn()} call={{ label: "Call AgenticOS", run }} />
      </MainChatContext.Provider>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    await userEvent.click(screen.getByRole("button", { name: "Call AgenticOS" }));
    expect(run).toHaveBeenCalledOnce();
  });

  it("says how to turn calls on when the agent takes none, and goes there", async () => {
    const run = vi.fn();
    render(
      <MainChatContext.Provider value>
        <ComposerSheet
          onAttach={vi.fn()}
          call={{ label: "Call AgenticOS", off: "Turn on calls on its Voice card", run }}
        />
      </MainChatContext.Provider>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    const row = screen.getByRole("button", { name: /Call AgenticOS/ });
    expect(row).toHaveAttribute("title", "Turn on calls on its Voice card");
    await userEvent.click(row);
    expect(run).toHaveBeenCalledOnce();
  });
});

describe("a composer that takes no files (#3902)", () => {
  it("offers no attach row at a desk, and no file tiles on a phone", async () => {
    render(<ComposerSheet onVoice={vi.fn()} />);

    fireEvent.click(phonePlus());
    expect(screen.queryByRole("button", { name: "Files" })).toBeNull();
    expect(screen.getByRole("button", { name: /Voice input/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    await userEvent.click(deskPlus());
    expect(await screen.findByRole("menuitem", { name: /Voice input/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /Attach file/ })).toBeNull();
  });

  it("draws no `+` when it has nothing to offer", () => {
    render(<ComposerSheet />);

    expect(screen.queryByRole("button", { name: "Add to message" })).toBeNull();
  });
});
