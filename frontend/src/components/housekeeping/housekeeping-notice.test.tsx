import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { HousekeepingNotice, HousekeepingNoticeRow, ReviewButton } from "./housekeeping-notice";

describe("HousekeepingNotice", () => {
  it("keeps its actions in a column of their own, apart from the text", () => {
    render(
      <HousekeepingNotice
        role="status"
        title="Models nothing uses"
        actions={<button>Review</button>}
      >
        <p>Mistral Large</p>
      </HousekeepingNotice>,
    );

    const text = screen.getByText("Mistral Large").parentElement!;
    expect(text).toHaveTextContent("Models nothing uses");
    expect(text).not.toContainElement(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("status")).toContainElement(screen.getByRole("button"));
  });

  it("draws no action column when there is nothing to do", () => {
    const { container } = render(
      <HousekeepingNotice tone="neutral">
        <p>Used yesterday</p>
      </HousekeepingNotice>,
    );

    expect(screen.queryByRole("button")).toBeNull();
    expect(container.querySelectorAll(".justify-end")).toHaveLength(0);
  });

  it("gives each listed item its own actions beside it", () => {
    render(
      <HousekeepingNotice>
        <HousekeepingNoticeRow actions={<button>Restore</button>}>
          <span>Old docs</span>
        </HousekeepingNoticeRow>
        <HousekeepingNoticeRow>
          <span>Old skill</span>
        </HousekeepingNoticeRow>
      </HousekeepingNotice>,
    );

    expect(screen.getByText("Old docs").parentElement).not.toContainElement(
      screen.getByRole("button", { name: "Restore" }),
    );
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
});

describe("ReviewButton", () => {
  it("carries the broom and answers a click", async () => {
    const onClick = vi.fn();
    render(<ReviewButton onClick={onClick}>Review</ReviewButton>);

    const button = screen.getByRole("button", { name: "Review" });
    expect(button.querySelector("svg")).not.toBeNull();
    await userEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
  });
});
