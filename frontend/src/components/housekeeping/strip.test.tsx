import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { Archive } from "lucide-react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { HousekeepingStrip, StripCell, StripLine } from "./strip";

function Banner({ name }: { name: string }) {
  return (
    <StripCell summary={<StripLine icon={Archive} label={name} text={`${name} in a line`} />}>
      <p>{`${name} in full`}</p>
    </StripCell>
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("the housekeeping strip", () => {
  it("renders a banner's full card outside a strip", () => {
    render(<Banner name="Usage" />);
    expect(screen.getByText("Usage in full")).toBeVisible();
    expect(screen.queryByText("Usage in a line")).toBeNull();
  });

  it("renders closed on the server, whatever the browser remembers", () => {
    localStorage.setItem("housekeeping-strip:a-1", "open");
    const html = renderToString(
      <HousekeepingStrip storageId="a-1">
        <Banner name="Usage" />
      </HousekeepingStrip>,
    );
    expect(html).toContain("Usage in a line");
    expect(html).not.toContain("Usage in full");
  });

  it("remembers each page's choice on its own", async () => {
    localStorage.setItem("housekeeping-strip:a-2", "open");
    const { rerender } = render(
      <HousekeepingStrip storageId="a-1">
        <Banner name="Usage" />
      </HousekeepingStrip>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("Usage in full")).toBeVisible();

    rerender(
      <HousekeepingStrip storageId="a-2">
        <Banner name="Usage" />
      </HousekeepingStrip>,
    );
    expect(screen.getByRole("button", { name: "Hide details" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Hide details" }));
    expect(localStorage.getItem("housekeeping-strip:a-2")).toBeNull();
    expect(localStorage.getItem("housekeeping-strip:a-1")).toBe("open");
  });

  it("still opens and closes where the browser refuses storage", async () => {
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new Error("denied");
    });
    render(
      <HousekeepingStrip storageId="a-1">
        <Banner name="Usage" />
        <Banner name="Model" />
      </HousekeepingStrip>,
    );
    expect(screen.getByTestId("housekeeping-strip")).toHaveAttribute("data-columns", "2");
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("Model in full")).toBeVisible();
  });

  it("gives a banner's column back when it stops applying, and hides once none does", () => {
    const { rerender } = render(
      <HousekeepingStrip storageId="a-1">
        <Banner name="Usage" />
        <Banner name="Model" />
      </HousekeepingStrip>,
    );
    rerender(
      <HousekeepingStrip storageId="a-1">
        <Banner name="Usage" />
      </HousekeepingStrip>,
    );
    expect(screen.getByTestId("housekeeping-strip")).toHaveAttribute("data-columns", "1");
    rerender(<HousekeepingStrip storageId="a-1">{null}</HousekeepingStrip>);
    expect(screen.getByTestId("housekeeping-strip")).toHaveAttribute("data-columns", "0");
    expect(screen.queryByRole("button", { name: "Details" })).toBeNull();
  });

  it("shows what fits beside a line, after the text", () => {
    render(
      <StripLine icon={Archive} label="Usage" text="Last run" trailing={<span>badge</span>} />,
    );
    expect(screen.getByRole("note", { name: "Usage" })).toHaveTextContent("Last runbadge");
  });
});
