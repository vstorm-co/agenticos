import { act, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { DashboardHeader, firstName, partOfDay } from "./me-header";

let user: { full_name?: string | null; email: string } | null = null;
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: typeof user }) => unknown) => select({ user }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/dashboard" }));

const mount = (props: React.ComponentProps<typeof DashboardHeader> = {}) =>
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <DashboardHeader {...props} />
    </NextIntlClientProvider>,
  );

beforeEach(() => {
  user = { full_name: "Kacper Włodarczyk", email: "kacper@example.com" };
});

describe("partOfDay and firstName", () => {
  it("greets by the hour", () => {
    expect(partOfDay(0)).toBe("night");
    expect(partOfDay(8)).toBe("morning");
    expect(partOfDay(13)).toBe("afternoon");
    expect(partOfDay(21)).toBe("evening");
  });

  it("calls a person by their first name, else their address", () => {
    expect(firstName("  Kacper  Włodarczyk ", "k@x.io")).toBe("Kacper");
    expect(firstName(null, "kacper@example.com")).toBe("kacper");
    expect(firstName("", undefined)).toBeNull();
  });
});

describe("the page's header", () => {
  it("greets the person by name, or without one", () => {
    const { unmount } = mount();
    expect(screen.getByRole("heading")).toHaveTextContent(
      /(Good (morning|afternoon|evening)|Hello), Kacper/,
    );
    unmount();
    user = null;
    mount();
    expect(screen.getByRole("heading")).toHaveTextContent(
      /^.*(Good (morning|afternoon|evening)|Hello)$/,
    );
  });

  it("carries a page's own title and its actions", () => {
    mount({ title: "Finance", name: "Finance", actions: <button>Customize</button> });
    expect(screen.getByRole("heading")).toHaveTextContent("Finance");
    expect(screen.getByRole("heading")).not.toHaveTextContent("Kacper");
    expect(screen.getByRole("button", { name: "Customize" })).toBeVisible();
  });

  it("updates a mounted greeting at midnight", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date(2026, 10, 19, 23, 59, 59));
      mount();
      expect(screen.getByRole("heading")).toHaveTextContent("Good evening, Kacper");
      expect(screen.getByRole("heading")).toHaveAttribute(
        "data-compact-title",
        "Good evening, Kacper",
      );
      act(() => vi.advanceTimersByTime(1_000));
      expect(screen.getByRole("heading")).toHaveTextContent("Hello, Kacper");
    } finally {
      vi.useRealTimers();
    }
  });
});
