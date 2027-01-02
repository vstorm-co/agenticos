import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";

import { SidePanel, SplitView } from "@/components/ui/side-panel";
import { onNarrowScreen } from "@/test-utils/narrow-screen";

function Page({ onClosed = () => {} }: { onClosed?: () => void }) {
  const [open, setOpen] = useState(false);
  const close = () => {
    setOpen(false);
    onClosed();
  };
  return (
    <SplitView
      panel={
        open && (
          <SidePanel
            title="Refund policy"
            subtitle="PDF"
            footer={<span>Foot</span>}
            onClose={close}
          >
            <input aria-label="Note" />
          </SidePanel>
        )
      }
    >
      <button onClick={() => setOpen(true)}>Open</button>
      <input aria-label="Search" />
    </SplitView>
  );
}

it("opens beside the list without covering it, and gives focus back on Escape", async () => {
  const user = userEvent.setup();
  render(<Page />);
  const opener = screen.getByRole("button", { name: "Open" });
  await user.click(opener);
  expect(screen.getByRole("complementary", { name: "Refund policy" })).toHaveTextContent("Foot");
  expect(screen.queryByRole("dialog")).toBeNull();
  await user.click(screen.getByRole("textbox", { name: "Note" }));
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(opener).toHaveFocus();
});

it("leaves an Escape pressed in one of the page's own fields to that field", async () => {
  const user = userEvent.setup();
  const onClosed = vi.fn();
  render(<Page onClosed={onClosed} />);
  await user.click(screen.getByRole("button", { name: "Open" }));
  await user.click(screen.getByRole("textbox", { name: "Search" }));
  await user.keyboard("{Escape}");
  expect(onClosed).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(onClosed).toHaveBeenCalledOnce();
});

it("opens over the list where the two do not fit side by side", async () => {
  onNarrowScreen();
  render(<Page />);
  await userEvent.click(screen.getByRole("button", { name: "Open" }));
  expect(screen.getByRole("dialog", { name: "Refund policy" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
});
