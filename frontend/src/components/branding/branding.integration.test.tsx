import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AnnouncementBanner } from "./announcement-banner";
import { BrandMark } from "./brand-mark";
import { BrandingProvider } from "./branding-provider";
import { DeploymentGate, DeploymentNotices } from "./deployment-gate";
import { MaintenanceScreen } from "./maintenance-screen";
import { BrandLink } from "@/components/layout/brand-link";
import { apiClient } from "@/lib/api-client";
import { BUILT_IN_BRANDING, type Branding, type NoticeResponse } from "@/lib/branding";
import { qk } from "@/lib/query-keys";
import { PAGE_CLEARANCE } from "@/lib/page-clearance";

/**
 * What the deployment's own state does to the product.
 *
 * The three assertions worth having through a render rather than against a
 * function: that an operator's mark actually replaces the built-in glyph, that a
 * maintenance window hides the product from everybody **except** the administrator
 * who has to end it, and that dismissing an announcement is keyed on the sentence
 * rather than on a flag - a flag makes the *next* announcement invisible to
 * everybody who dismissed the last one.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

const authState = { user: null as { is_app_admin?: boolean } | null };
vi.mock("@/hooks", () => ({ useAuth: () => authState }));

function branded(overrides: Partial<Branding> = {}) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={client}>
        <BrandingProvider branding={{ ...BUILT_IN_BRANDING, ...overrides }}>
          {children}
        </BrandingProvider>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  authState.user = { is_app_admin: false };
  vi.mocked(apiClient.get).mockResolvedValue({
    message: null,
    level: "info",
    maintenance_mode: false,
    maintenance_message: null,
  });
});

function notice(overrides: Partial<NoticeResponse> = {}): NoticeResponse {
  return {
    message: null,
    level: "info",
    maintenance_mode: false,
    maintenance_message: null,
    ...overrides,
  };
}

describe("the deployment's mark", () => {
  it("draws the built-in glyph when nothing was uploaded", () => {
    render(<BrandMark />, { wrapper: branded() });

    // The character for a light surface and for a dark one; the theme shows one.
    expect(screen.getByTestId("brand-glyph")).toHaveClass("brand-on-light");
    expect(screen.getByTestId("brand-glyph-dark")).toHaveClass("brand-on-dark");
    expect(screen.queryByTestId("brand-logo")).not.toBeInTheDocument();
  });

  it("writes the built-in name as the full logo, and a renamed one beside its mark", () => {
    const { unmount } = render(<BrandLink />, { wrapper: branded() });
    expect(screen.getByTestId("brand-wordmark")).toHaveAttribute("alt", "AgenticOS");
    expect(screen.queryByTestId("brand-glyph")).not.toBeInTheDocument();
    unmount();

    render(<BrandLink />, { wrapper: branded({ appName: "Acme AI" }) });
    expect(screen.queryByTestId("brand-wordmark")).not.toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveTextContent("Acme AI");
  });

  it("keeps only the character in the collapsed rail", () => {
    render(<BrandLink markOnly />, { wrapper: branded() });
    expect(screen.getByRole("link", { name: "AgenticOS" })).toBeInTheDocument();
    expect(screen.getByTestId("brand-glyph")).toBeInTheDocument();
    expect(screen.queryByTestId("brand-wordmark")).not.toBeInTheDocument();
  });

  it("draws the operator's image once there is one", () => {
    render(<BrandMark />, { wrapper: branded({ logoUrl: "/api/branding/mark/logo?v=3" }) });

    expect(screen.getByTestId("brand-logo")).toHaveAttribute("src", "/api/branding/mark/logo?v=3");
    expect(screen.queryByTestId("brand-glyph")).not.toBeInTheDocument();
  });

  it("leaves the image undescribed, because the name is beside it in text", () => {
    render(<BrandMark />, { wrapper: branded({ logoUrl: "/api/branding/mark/logo?v=3" }) });

    expect(screen.getByTestId("brand-logo")).toHaveAttribute("alt", "");
  });
});

describe("a maintenance window", () => {
  it("hides the product from an ordinary user", () => {
    render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      { wrapper: branded({ maintenanceMode: true }) },
    );

    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
  });

  it("clears the mobile tab bar, on the one branch that renders no page wrapper", () => {
    // `DeploymentGate` returns the maintenance screen *instead of*
    // `PageTransition`, which is where every other page gets its bottom
    // clearance - so a long custom message ended under the fixed tab bar with
    // nothing below it to scroll to (#1241). The token rather than the literal,
    // because a second copy of the calc is a second place to forget the inset.
    const { container } = render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      { wrapper: branded({ maintenanceMode: true }) },
    );

    expect(container.firstElementChild).toHaveClass(...PAGE_CLEARANCE.split(" "));
    // And the box has to grow with the message for that padding to land after
    // it. `min-h-0` here capped it at the viewport, which left `main` unable to
    // scroll to the end of a long message at all (Codex, P1 on this branch).
    expect(container.firstElementChild).not.toHaveClass("min-h-0");
  });

  it("leaves it open for the administrator who has to end it", () => {
    // A maintenance mode that also hides the switch is an outage.
    authState.user = { is_app_admin: true };

    render(
      <>
        <DeploymentNotices />
        <DeploymentGate>
          <p>the dashboard</p>
        </DeploymentGate>
      </>,
      { wrapper: branded({ maintenanceMode: true }) },
    );

    expect(screen.getByText("the dashboard")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/maintenance mode is on/i);
  });

  it("draws no strip for a reader the window shuts out", () => {
    // The maintenance screen says it all; an announcement above it would be a
    // second message about a product they cannot use.
    const { container } = render(<DeploymentNotices />, {
      wrapper: branded({ maintenanceMode: true }),
    });

    expect(container).toBeEmptyDOMElement();
  });

  it("closes a tab that was already open when the window opened", async () => {
    // The defect: the branding context is resolved once by the root server layout,
    // so a non-admin left on a dashboard whose every request had begun answering
    // 503 - with nothing on screen saying why - until they reloaded.
    vi.mocked(apiClient.get).mockResolvedValue(notice({ maintenance_mode: true }));

    render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      { wrapper: branded() },
    );

    expect(screen.getByText("the dashboard")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("the dashboard")).not.toBeInTheDocument());
  });

  it("reopens a tab stuck on the screen once the window closes", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(notice({ maintenance_mode: false }));

    render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      { wrapper: branded({ maintenanceMode: true }) },
    );

    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
    expect(await screen.findByText("the dashboard")).toBeInTheDocument();
  });

  it("changes nothing while no window is open", () => {
    render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      { wrapper: branded() },
    );

    expect(screen.getByText("the dashboard")).toBeInTheDocument();
  });

  it("updates and clears the maintenance message from the live authenticated notice", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(apiClient.get).mockResolvedValue(
      notice({ maintenance_mode: true, maintenance_message: "First live update" }),
    );
    render(
      <QueryClientProvider client={client}>
        <BrandingProvider
          branding={{
            ...BUILT_IN_BRANDING,
            maintenanceMode: true,
            maintenanceMessage: "Original server message",
          }}
        >
          <DeploymentGate>
            <p>the dashboard</p>
          </DeploymentGate>
        </BrandingProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByText("Original server message")).toBeInTheDocument();
    expect(await screen.findByText("First live update")).toBeInTheDocument();
    expect(screen.queryByText("Original server message")).toBeNull();
    vi.mocked(apiClient.get).mockResolvedValue(
      notice({ maintenance_mode: true, maintenance_message: "Changed while this tab stays open" }),
    );
    await act(async () => {
      await client.refetchQueries({ queryKey: qk.branding.notice() });
    });
    expect(await screen.findByText("Changed while this tab stays open")).toBeInTheDocument();
    expect(screen.queryByText("First live update")).toBeNull();
    vi.mocked(apiClient.get).mockResolvedValue(
      notice({ maintenance_mode: true, maintenance_message: null }),
    );
    await act(async () => {
      await client.refetchQueries({ queryKey: qk.branding.notice() });
    });
    expect(await screen.findByText(/Try again shortly/i)).toBeInTheDocument();
    expect(screen.queryByText("Changed while this tab stays open")).toBeNull();
    expect(screen.queryByText("Original server message")).toBeNull();
    expect(screen.queryByText("the dashboard")).toBeNull();
  });

  it("keeps the initial public maintenance message without an authenticated notice request", () => {
    authState.user = null;
    render(
      <DeploymentGate>
        <p>the dashboard</p>
      </DeploymentGate>,
      {
        wrapper: branded({
          maintenanceMode: true,
          maintenanceMessage: "Public maintenance fallback",
        }),
      },
    );
    expect(screen.getByText("Public maintenance fallback")).toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("does not replace the public fallback with a notice cached by an authenticated session", () => {
    authState.user = null;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(
      qk.branding.notice(),
      notice({ maintenance_mode: true, maintenance_message: "Authenticated cached update" }),
    );
    render(
      <QueryClientProvider client={client}>
        <BrandingProvider
          branding={{
            ...BUILT_IN_BRANDING,
            maintenanceMode: true,
            maintenanceMessage: "Public maintenance fallback",
          }}
        >
          <DeploymentGate>
            <p>the dashboard</p>
          </DeploymentGate>
        </BrandingProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByText("Public maintenance fallback")).toBeInTheDocument();
    expect(screen.queryByText("Authenticated cached update")).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("says what the operator wrote, when they wrote something", () => {
    render(<MaintenanceScreen />, {
      wrapper: branded({ maintenanceMode: true, maintenanceMessage: "Back at 22:00, ping ops." }),
    });

    expect(screen.getByText("Back at 22:00, ping ops.")).toBeInTheDocument();
  });

  it("falls back to wording of its own when they did not", () => {
    render(<MaintenanceScreen />, { wrapper: branded({ maintenanceMode: true }) });

    expect(screen.getByRole("heading")).toHaveTextContent(/under maintenance/i);
  });
});

describe("the announcement banner", () => {
  it("stays away while the first answer is still in flight", () => {
    render(<AnnouncementBanner notice={undefined} />, { wrapper: branded() });

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("stays away when there is no announcement", () => {
    render(<AnnouncementBanner notice={notice()} />, { wrapper: branded() });

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows what the administrator wrote", () => {
    render(
      <AnnouncementBanner notice={notice({ message: "Upgrade at 22:00", level: "warning" })} />,
      {
        wrapper: branded(),
      },
    );

    expect(screen.getByText("Upgrade at 22:00")).toBeInTheDocument();
  });

  it("stays dismissed once dismissed", async () => {
    render(<AnnouncementBanner notice={notice({ message: "Upgrade at 22:00" })} />, {
      wrapper: branded(),
    });

    await userEvent.click(screen.getByRole("button", { name: /dismiss/i }));

    expect(screen.queryByText("Upgrade at 22:00")).not.toBeInTheDocument();
  });

  it("keys the dismissal on the sentence, so the next announcement is seen", () => {
    // A flag would make every later announcement invisible to anybody who
    // dismissed one; the settings row's timestamp would un-dismiss a notice
    // whenever the deployment was renamed. The text is what changed.
    window.localStorage.setItem("deployment.notice", "The previous one");

    render(<AnnouncementBanner notice={notice({ message: "A new one" })} />, {
      wrapper: branded(),
    });

    expect(screen.getByText("A new one")).toBeInTheDocument();
  });

  it("draws rather than throwing where storage cannot be read", () => {
    // A browser with site data blocked, a privacy mode, an embedded webview: the
    // *getter* throws `SecurityError`, and thrown from inside
    // `useSyncExternalStore` that took the whole dashboard down for every signed-in
    // user rather than merely failing to remember a dismissal.
    const getItem = vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });

    render(<AnnouncementBanner notice={notice({ message: "Upgrade at 22:00" })} />, {
      wrapper: branded(),
    });

    expect(screen.getByText("Upgrade at 22:00")).toBeInTheDocument();
    getItem.mockRestore();
  });

  it("closes now even where the dismissal cannot be stored", async () => {
    // Unstorable is not unimportant: the banner goes away and comes back on the
    // next load, rather than refusing to close at all.
    const setItem = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });

    render(<AnnouncementBanner notice={notice({ message: "Upgrade at 22:00" })} />, {
      wrapper: branded(),
    });
    await userEvent.click(screen.getByRole("button", { name: /dismiss/i }));

    expect(screen.queryByText("Upgrade at 22:00")).not.toBeInTheDocument();
    setItem.mockRestore();
  });
});

it("keeps a multiline announcement literal, labelled, and dismissible", async () => {
  const message = "New workspace\n<script>not executable</script>";
  render(<AnnouncementBanner notice={notice({ message, level: "critical" })} />, {
    wrapper: branded(),
  });
  const banner = screen.getByRole("status");
  expect(banner).toHaveAttribute("data-level", "critical");
  expect(screen.getByText("Announcement")).toBeVisible();
  expect(banner.querySelector("script")).toBeNull();
  expect(banner.textContent).toContain(message);
  await userEvent.click(screen.getByRole("button", { name: /dismiss/i }));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

it("shows a planned end as information and keeps maintenance closed after that time", async () => {
  const end = "2026-01-01T10:00:00Z";
  vi.mocked(apiClient.get).mockResolvedValue(
    notice({ maintenance_mode: true, maintenance_planned_end_at: end }),
  );
  const result = render(
    <DeploymentGate>
      <p>the dashboard</p>
    </DeploymentGate>,
    { wrapper: branded({ maintenanceMode: true }) },
  );
  await waitFor(() =>
    expect(result.container.querySelector("time")).toHaveAttribute("datetime", end),
  );
  expect(screen.getByText(/This is an estimate/)).toBeVisible();
  expect(screen.queryByText("the dashboard")).toBeNull();
});
