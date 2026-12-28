import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiKeysManager } from "./api-keys-manager";
import type { FindingAction } from "@/components/housekeeping";
import type { HousekeepingFinding, PlannedPause } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import type { ApiKey } from "@/types/api-keys";

// The signed-in person owns the keys and applications whose `user_id` is "u1".
beforeEach(() => {
  useAuthStore.setState({ user: { id: "u1" } as never });
});

/**
 * Who sees what on the API keys page: the create control only with
 * `api_keys:create`, the issuer column only with `api_keys:view`, and a revoke
 * only on a key that still works.
 */

const useApiKeysMock = vi.fn();
let held: string[] = [];

vi.mock("@/hooks", () => ({
  useApiKeys: (...args: unknown[]) => useApiKeysMock(...args),
  usePermissions: () => ({ can: (perm: string) => held.includes(perm) }),
}));

const review = vi.hoisted(() => ({
  shown: null as string | null,
  setShown: vi.fn(),
  findings: [] as HousekeepingFinding[],
  planned: [] as PlannedPause[],
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-url-state", () => ({
  useUrlState: () => [review.shown, review.setShown],
}));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useHousekeepingFindings: () => ({
    findings: review.findings,
    findingFor: (type: string, id: string) =>
      review.findings.find((item) => item.resource_type === type && item.resource_id === id),
    isLoading: review.isLoading,
    error: review.error,
    refetch: review.refetch,
  }),
  useHousekeepingSummary: () => ({ data: undefined }),
  usePlannedPauses: () => (id: string) => review.planned.find((item) => item.resource_id === id),
  useHousekeepingDecisions: () => ({
    keep: { mutateAsync: vi.fn(), isPending: false },
    revoke: { mutateAsync: vi.fn(), isPending: false },
  }),
}));
vi.mock("@/components/housekeeping", async () => {
  const actual = await vi.importActual<typeof import("@/components/housekeeping")>(
    "@/components/housekeeping",
  );
  return {
    ...actual,
    HousekeepingBanner: ({ onReview }: { onReview: () => void }) =>
      review.findings.length > 0 ? (
        <button type="button" onClick={onReview}>
          review suggestions
        </button>
      ) : null,
    FindingActions: ({ actions }: { actions: FindingAction[] }) => (
      <>
        {actions.map((action) => (
          <button key={action.key} type="button" onClick={action.onSelect}>
            {action.label}
          </button>
        ))}
      </>
    ),
  };
});

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "api_key",
    resource_id: "k1",
    resource_name: "Nightly import",
    rule: "api_key_unused",
    reason_key: "never_used",
    params: { days: 58, since: "2026-10-09T10:00:00Z" },
    estimated_monthly_usd: null,
    personal: true,
    evidence_as_of: "2026-12-06T03:00:00Z",
    first_seen_at: "2026-12-06T03:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

function mutation() {
  return {
    reset: vi.fn(),
    mutate: vi.fn((_id: string, options: { onSuccess: () => void }) => options.onSuccess()),
    mutateAsync: vi.fn().mockResolvedValue(undefined),
    isPending: false,
  };
}

function key(overrides: Partial<ApiKey> = {}): ApiKey {
  return {
    id: "k1",
    name: "Nightly import",
    prefix: "aos_0123abcd",
    scopes: ["collections:view", "collections:edit"],
    user_id: "u1",
    issuer_email: "ada@example.com",
    status: "active",
    expires_at: "2027-01-01T00:00:00Z",
    last_used_at: null,
    revoked_at: null,
    created_at: "2026-10-09T10:00:00Z",
    ...overrides,
  };
}

function state(overrides: Record<string, unknown> = {}) {
  return {
    keys: [key()],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    catalog: { scopes: ["agents:view"], presets: [{ id: "read_only", scopes: ["agents:view"] }] },
    create: mutation(),
    revoke: mutation(),
    ...overrides,
  };
}

describe("ApiKeysManager", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    held = ["api_keys:create"];
    Object.assign(review, {
      shown: null,
      findings: [],
      planned: [],
      isLoading: false,
      error: null,
    });
  });

  it("lists a key by its prefix, never the key, and offers to revoke it", async () => {
    const revoke = mutation();
    useApiKeysMock.mockReturnValue(state({ revoke }));
    render(<ApiKeysManager />);

    expect(within(screen.getByRole("table")).getByText("aos_0123abcd…")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("2 permissions")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Active")).toBeInTheDocument();
    expect(screen.getAllByText("Never").length).toBeGreaterThan(0);
    expect(screen.queryByText("Issued by")).not.toBeInTheDocument();

    await userEvent.click(
      within(screen.getByRole("table")).getByRole("button", { name: "Revoke" }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));

    expect(revoke.mutate).toHaveBeenCalledWith(
      "k1",
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it("revokes nothing when the confirmation is dismissed", async () => {
    const revoke = mutation();
    useApiKeysMock.mockReturnValue(state({ revoke }));
    render(<ApiKeysManager />);

    await userEvent.click(
      within(screen.getByRole("table")).getByRole("button", { name: "Revoke" }),
    );
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }),
    );

    expect(revoke.mutate).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("names the issuer for somebody managing every key, and offers nothing on a dead one", () => {
    held = ["api_keys:create", "api_keys:view", "api_keys:revoke"];
    useApiKeysMock.mockReturnValue(
      state({
        keys: [
          key({ status: "revoked", expires_at: null, last_used_at: "2026-10-08T10:00:00Z" }),
          key({ id: "k2", status: "expired" }),
        ],
      }),
    );
    render(<ApiKeysManager />);

    expect(within(screen.getByRole("table")).getByText("Issued by")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Revoked")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Expired")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("No expiry")).toBeInTheDocument();
    expect(
      within(screen.getByRole("table")).queryByRole("button", { name: "Revoke" }),
    ).not.toBeInTheDocument();
  });

  it("does not draw the create control without api_keys:create", () => {
    held = [];
    useApiKeysMock.mockReturnValue(state({ catalog: null, keys: [] }));
    render(<ApiKeysManager />);

    expect(screen.queryByRole("button", { name: "Create key" })).not.toBeInTheDocument();
    expect(screen.getByText("No API keys yet")).toBeInTheDocument();
    expect(useApiKeysMock).toHaveBeenCalledWith({ canCreate: false });
  });

  it("creates a key from the dialog it opens", async () => {
    const create = mutation();
    create.mutateAsync.mockResolvedValue({ ...key(), key: "aos_0123abcdsecret" });
    useApiKeysMock.mockReturnValue(state({ create }));
    render(<ApiKeysManager />);

    await userEvent.click(screen.getByRole("button", { name: "Create key" }));
    await userEvent.type(await screen.findByLabelText("Name"), "ci");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(create.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ name: "ci", scopes: ["agents:view"] }),
    );
    expect(await screen.findByDisplayValue("aos_0123abcdsecret")).toBeInTheDocument();
  });

  it("tells a failed load apart from an empty list, and retries", async () => {
    const refetch = vi.fn();
    useApiKeysMock.mockReturnValue(state({ keys: [], error: new Error("502"), refetch }));
    render(<ApiKeysManager />);

    expect(screen.getByText("Could not load your API keys")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });
});

it("searches key names, prefixes and issuers, and resets unmatched searches", async () => {
  useApiKeysMock.mockReturnValue(
    state({
      keys: [
        key(),
        key({
          id: "k2",
          name: "Support automation",
          prefix: "aos_other",
          issuer_email: "grace@example.com",
        }),
      ],
    }),
  );
  render(<ApiKeysManager />);
  const search = screen.getByPlaceholderText("Search API keys…");
  await userEvent.type(search, "grace@example.com");
  expect(within(screen.getByRole("table")).getByText("Support automation")).toBeInTheDocument();
  expect(screen.queryByText("Nightly import")).not.toBeInTheDocument();
  await userEvent.clear(search);
  await userEvent.type(search, "aos_0123");
  expect(within(screen.getByRole("table")).getByText("Nightly import")).toBeInTheDocument();
  await userEvent.clear(search);
  await userEvent.type(search, "missing");
  expect(screen.getByText("No matching API keys")).toBeInTheDocument();
  const [clear] = screen.getAllByRole("button", { name: "Clear search" });
  if (!clear) throw new Error("Missing search reset");
  await userEvent.click(clear);
  expect(within(screen.getByRole("table")).getByText("Support automation")).toBeInTheDocument();
});

it("keeps refused revocation open for retry and clears creation state on Done", async () => {
  held = ["api_keys:create"];
  const revoke = mutation();
  revoke.mutate.mockImplementationOnce(() => {});
  const create = mutation();
  create.mutateAsync.mockResolvedValue({ ...key(), key: "aos_0123abcdsecret" });
  useApiKeysMock.mockReturnValue(state({ revoke, create }));
  render(<ApiKeysManager />);
  await userEvent.click(within(screen.getByRole("table")).getByRole("button", { name: "Revoke" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
  expect(dialog).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Create key" }));
  await userEvent.type(screen.getByLabelText("Name"), "ci");
  await userEvent.click(screen.getByRole("button", { name: "Create" }));
  await userEvent.click(await screen.findByRole("button", { name: "Done" }));
  expect(create.reset).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Create key" }));
  expect(screen.getByLabelText("Name")).toHaveValue("");
  expect(screen.queryByDisplayValue("aos_0123abcdsecret")).not.toBeInTheDocument();
});

it("offers recovery when the permissions catalog fails instead of silently hiding creation", async () => {
  held = ["api_keys:create"];
  const retryCatalog = vi.fn();
  useApiKeysMock.mockReturnValue(
    state({ catalog: null, catalogError: new Error("refused"), retryCatalog }),
  );
  render(<ApiKeysManager />);
  expect(screen.getByText("Could not load available permissions")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(retryCatalog).toHaveBeenCalledOnce();
});

it("keeps a phone card's complete identity and lets its revoke action open confirmation", async () => {
  held = ["api_keys:create", "api_keys:view", "api_keys:revoke"];
  const name = "Customer-support knowledge synchronisation";
  useApiKeysMock.mockReturnValue(state({ keys: [key({ name })] }));
  render(<ApiKeysManager />);
  const card = screen.getByRole("listitem");
  expect(within(card).getByRole("heading", { name })).toBeInTheDocument();
  expect(within(card).getByText("ada@example.com")).toBeInTheDocument();
  expect(within(card).getByText("Jan 1, 2027")).toBeInTheDocument();
  expect(within(card).getByText("2 permissions")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Revoke" }));
  expect(
    within(screen.getByRole("dialog")).getByRole("heading", { name: `Revoke ${name}?` }),
  ).toBeInTheDocument();
});

it("clears an unmatched API key search from the empty state", async () => {
  useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
  render(<ApiKeysManager />);
  await userEvent.type(screen.getByPlaceholderText("Search API keys…"), "no-match-at-all");
  const clear = screen.getByRole("button", { name: "Clear filters" });
  await userEvent.click(clear);
  expect(screen.getByPlaceholderText("Search API keys…")).toHaveValue("");
  expect(screen.getByRole("table")).toHaveTextContent(key().name);
});

it("keeps the search toolbar and actual table columns in place during the initial read", () => {
  useApiKeysMock.mockReturnValue(state({ keys: [], isLoading: true }));
  const { rerender } = render(<ApiKeysManager />);
  const search = screen.getByRole("textbox", { name: "Search API keys…" });
  expect(search).toBeEnabled();
  const columns = within(screen.getByRole("table"))
    .getAllByRole("columnheader")
    .map((cell) => cell.textContent);
  useApiKeysMock.mockReturnValue(state());
  rerender(<ApiKeysManager />);
  expect(screen.getByRole("textbox", { name: "Search API keys…" })).toBe(search);
  expect(search).toBeEnabled();
  expect(
    within(screen.getByRole("table"))
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent),
  ).toEqual(columns);
});

describe("the keys housekeeping suggests revoking", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    held = ["api_keys:create"];
    Object.assign(review, {
      shown: null,
      findings: [finding()],
      planned: [],
      isLoading: false,
      error: null,
    });
  });

  it("marks a suggested key with why and who made it, and revokes it from the review menu", async () => {
    const revoke = mutation();
    useApiKeysMock.mockReturnValue(
      state({ revoke, keys: [key(), key({ id: "k2", name: "Used" })] }),
    );
    render(<ApiKeysManager />);
    const table = screen.getByRole("table");

    expect(within(table).getByText("Never used in 58 days")).toBeInTheDocument();
    expect(
      within(table).getByText(/Never used · created .* by ada@example\.com/),
    ).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: "Revoke" })).toHaveLength(2);

    const suggested = within(table).getByText("Nightly import").closest("tr") as HTMLElement;
    await userEvent.click(within(suggested).getByRole("button", { name: "Revoke" }));
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Revoke" }),
    );
    expect(revoke.mutate).toHaveBeenCalledWith("k1", expect.anything());
  });

  it("puts the chip on the key's name line", () => {
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const name = within(screen.getByRole("table")).getByText("Nightly import");
    expect(name.parentElement).toHaveTextContent("Never used in 58 days");
  });

  it("says beside the chip on which day a warned key is revoked", () => {
    review.findings = [
      finding({
        planned_action: {
          kind: "revoke",
          warned_at: "2026-12-01T09:00:00Z",
          due_at: "2026-12-08T09:00:00Z",
        },
      }),
    ];
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const name = within(screen.getByRole("table")).getByText("Nightly import");
    expect(name.parentElement).toHaveTextContent(/Revokes Dec 8/);
  });

  it("says the revocation day on a phone card too", () => {
    review.findings = [
      finding({
        planned_action: {
          kind: "revoke",
          warned_at: "2026-12-01T09:00:00Z",
          due_at: "2026-12-08T09:00:00Z",
        },
      }),
    ];
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const card = screen
      .getAllByRole("listitem")
      .find((item) => within(item).queryByText("Nightly import")) as HTMLElement;
    expect(card).toHaveTextContent(/Revokes Dec 8/);
  });

  it("opens the review from the banner and lists only the suggested keys", async () => {
    useApiKeysMock.mockReturnValue(state({ keys: [key(), key({ id: "k2", name: "Used" })] }));
    const { rerender } = render(<ApiKeysManager />);

    await userEvent.click(screen.getByRole("button", { name: "review suggestions" }));
    expect(review.setShown).toHaveBeenCalledWith("review");

    review.shown = "review";
    rerender(<ApiKeysManager />);
    expect(within(screen.getByRole("table")).getByText("Nightly import")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).queryByText("Used")).toBeNull();
  });

  it("offers no review on a key that no longer works", () => {
    review.shown = "review";
    useApiKeysMock.mockReturnValue(state({ keys: [key({ status: "revoked" })] }));
    render(<ApiKeysManager />);

    expect(screen.getByText("Nothing to review")).toBeInTheDocument();
    expect(
      screen.getByText("None of your keys has gone unused long enough to suggest revoking it."),
    ).toBeInTheDocument();
  });

  it("names a key's last use when it was used once", () => {
    review.findings = [finding({ reason_key: "unused", params: { days: 120 } })];
    useApiKeysMock.mockReturnValue(
      state({ keys: [key({ last_used_at: "2026-08-01T10:00:00Z" })] }),
    );
    render(<ApiKeysManager />);

    expect(within(screen.getByRole("table")).getByText("Unused for 120 days")).toBeInTheDocument();
    expect(
      within(screen.getByRole("table")).getByText(/^Last used .* by ada@example\.com$/),
    ).toBeInTheDocument();
  });

  it("tells a failed read of the suggestions apart from nothing to review, and retries both", async () => {
    const refetch = vi.fn();
    review.shown = "review";
    review.error = new Error("502");
    useApiKeysMock.mockReturnValue(state({ refetch }));
    render(<ApiKeysManager />);

    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
    expect(review.refetch).toHaveBeenCalled();
  });

  it("holds the table in its loading shape while the suggestions are read", () => {
    review.shown = "review";
    review.isLoading = true;
    useApiKeysMock.mockReturnValue(state());
    render(<ApiKeysManager />);

    expect(screen.queryByText("Nightly import")).toBeNull();
    expect(screen.queryByText("Nothing to review")).toBeNull();
  });

  it("switches back to every key from the filter", async () => {
    review.shown = "review";
    useApiKeysMock.mockReturnValue(state());
    render(<ApiKeysManager />);

    await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
    await userEvent.click(await screen.findByRole("option", { name: "All keys" }));
    expect(review.setShown).toHaveBeenCalledWith(null);
  });

  it("puts the review menu on a phone card in place of its revoke button", async () => {
    const revoke = mutation();
    useApiKeysMock.mockReturnValue(state({ revoke }));
    render(<ApiKeysManager />);
    const card = screen
      .getByRole("heading", { name: "Nightly import" })
      .closest("li") as HTMLElement;

    expect(within(card).getByText("Never used in 58 days")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Revoke" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});

describe("a revocation housekeeping announced on somebody else's key", () => {
  const revocation: PlannedPause = {
    id: "k1",
    kind: "revoke",
    resource_type: "api_key",
    resource_id: "k1",
    warned_at: "2026-12-01T09:00:00Z",
    due_at: "2026-12-08T09:00:00Z",
    done_at: null,
    source_ids: [],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    held = ["api_keys:create", "api_keys:manage"];
    Object.assign(review, { shown: null, findings: [], planned: [revocation] });
    useAuthStore.setState({ user: { id: "u-admin" } as User });
  });

  it("tells a key manager the day and lets them keep it for the organization", async () => {
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const name = within(screen.getByRole("table")).getByText("Nightly import");
    await userEvent.click(
      within(name.parentElement!).getByRole("button", { name: /Revokes Dec 8/ }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Keep it…" }));

    expect(await screen.findByRole("dialog")).toHaveTextContent(
      "Nobody in the organization is asked about it again",
    );
  });

  it("shows the day on a phone card too", () => {
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const card = screen
      .getAllByRole("listitem")
      .find((item) => within(item).queryByText("Nightly import")) as HTMLElement;
    expect(within(card).getByRole("button", { name: /Revokes Dec 8/ })).toBeVisible();
  });

  it("leaves a key with its owner's own suggestion to that suggestion's badge", () => {
    review.findings = [
      finding({
        planned_action: {
          kind: "revoke",
          warned_at: revocation.warned_at,
          due_at: revocation.due_at,
        },
      }),
    ];
    useApiKeysMock.mockReturnValue(state({ keys: [key()] }));
    render(<ApiKeysManager />);

    const name = within(screen.getByRole("table")).getByText("Nightly import");
    expect(name.parentElement).toHaveTextContent(/Revokes Dec 8/);
    expect(within(name.parentElement!).queryByRole("button", { name: /Revokes/ })).toBeNull();
  });

  it("says nothing on a revoked key", () => {
    useApiKeysMock.mockReturnValue(state({ keys: [key({ status: "revoked" })] }));
    render(<ApiKeysManager />);

    expect(screen.queryAllByText(/Revokes Dec 8/)).toEqual([]);
  });
});
