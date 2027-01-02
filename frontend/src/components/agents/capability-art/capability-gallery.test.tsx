import { afterEach, describe, expect, it, vi } from "vitest";

import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { CapabilityCatalogEntry } from "@/types/agents";
import { BRAND_GLYPHS, type BrandName } from "@/lib/brand-glyphs.generated";

import { CAPABILITY_ART } from "./art.generated";
import { CapabilityArt, CapabilityArtDefs, CapabilityCard } from "./capability-card";
import { CapabilityGallery, type CapabilityShelf } from "./capability-gallery";

const CHARTS: CapabilityCatalogEntry = {
  recommended: null,
  id: "charts",
  name: "Charts",
  category: "analysis",
  description: "Draw a chart so the user can see the numbers rather than read them.",
  side_effecting: false,
  scopes: [],
  tools: [{ id: "create_chart", name: "create_chart", description: "Draw a chart." }],
  contracts: [],
  config_schema: null,
  requires_secret: null,
  voice: "live",
};

const SANDBOX: CapabilityCatalogEntry = {
  ...CHARTS,
  id: "sandbox",
  name: "Sandbox",
  side_effecting: true,
  description: "Read, write and run things in a workspace.",
  tools: [],
};

const CLOCK: CapabilityCatalogEntry = {
  ...CHARTS,
  id: "clock",
  name: "Date and time",
  category: "utility",
  tools: [],
};

const BINDING = {
  id: "",
  config: {},
  approval: "default" as const,
  tool_approval: {},
  tool_overrides: {},
  secret_id: null,
  enabled: true,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the capability art", () => {
  it.each<[string, BrandName]>([
    ["gmail", "gmail"],
    ["google_calendar", "googlecalendar"],
    ["google_drive", "gdrive"],
    ["google_docs", "gdocs"],
    ["google_sheets", "gsheets"],
    ["google_slides", "gslides"],
    ["outlook_mail", "outlook"],
    ["outlook_calendar", "outlookcalendar"],
    ["microsoft_files", "onedrive"],
    ["excel", "excel"],
    ["word", "word"],
    ["teams", "microsoftteams"],
    ["slack", "slack"],
    ["odoo_contacts", "odoo"],
    ["odoo_crm", "odoo"],
    ["odoo_sales", "odoo"],
    ["odoo_accounting", "odoo"],
    ["odoo_inventory", "odoo"],
    ["odoo_projects", "odoo"],
  ])("draws %s with its product's logo beside the object", (id, brand) => {
    const { container } = render(<CapabilityArt id={id} name={id} />);
    const picture = container.querySelector(".cap-art > svg");
    const logo = picture?.querySelector("svg");
    expect(picture).toHaveAttribute("aria-hidden", "true");
    expect(logo).toHaveAttribute("viewBox", BRAND_GLYPHS[brand].viewBox);
    expect(logo?.querySelector("path")).toHaveAttribute("d", BRAND_GLYPHS[brand].paths[0]?.d);
  });

  it("puts both logos on the capability of two products", () => {
    const { container } = render(<CapabilityArt id="coding_agent" name="Claude Code & Codex" />);
    expect(container.querySelectorAll(".cap-art svg svg")).toHaveLength(2);
  });

  it("draws a capability of no one product without a logo", () => {
    const { container } = render(<CapabilityArt id="imap_mail" name="Email (IMAP)" />);
    expect(container.querySelector(".cap-art > svg")).not.toBeNull();
    expect(container.querySelector(".cap-art svg svg")).toBeNull();
  });

  it("fills only with the page's one set of gradients or its own", () => {
    const { container } = render(<CapabilityArtDefs />);
    const shared = [...container.querySelectorAll("[id]")].map((gradient) => gradient.id);
    for (const art of Object.values(CAPABILITY_ART)) {
      const own = [...art.matchAll(/id="([\w-]+)"/g)].map((match) => match[1]);
      for (const match of art.matchAll(/url\(#([\w-]+)\)/g))
        expect([...shared, ...own]).toContain(match[1]);
    }
  });

  it("falls back to an initial for a capability added after the art", () => {
    const { container } = render(<CapabilityArt id="teleport" name="Teleport" />);
    expect(screen.getByText("T")).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeNull();
  });
});

describe("a capability card", () => {
  function renderCard(props: Partial<Parameters<typeof CapabilityCard>[0]> = {}) {
    const onFocus = vi.fn();
    const onToggle = vi.fn();
    render(
      <CapabilityCard
        entry={CHARTS}
        enabled={false}
        focused={false}
        onFocus={onFocus}
        onToggle={onToggle}
        {...props}
      />,
    );
    return { onFocus, onToggle };
  }

  it("has one settings target and grants independently from its switch", async () => {
    const { onFocus, onToggle } = renderCard();
    expect(screen.getAllByRole("button", { name: "Charts settings" })).toHaveLength(1);
    await userEvent.click(screen.getByRole("switch", { name: /Charts/ }));
    expect(onToggle).toHaveBeenCalledOnce();
    expect(onFocus).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText("Charts"));
    expect(onFocus).toHaveBeenCalledOnce();
    expect(screen.getByText("1 tool")).toBeInTheDocument();
  });

  it("marks a capability that acts on the world, and one being read", () => {
    renderCard({ entry: SANDBOX, enabled: true, focused: true });

    expect(screen.getByLabelText("acts on the world")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sandbox settings" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByText("Built in, no tools")).toBeInTheDocument();
  });

  it("marks a capability the starter agent has as recommended", () => {
    renderCard({ entry: { ...CHARTS, recommended: { ...BINDING, id: "charts" } } });

    expect(screen.getByText(/^Recommended/)).toBeInTheDocument();
  });

  it("recommends nothing the starter agent leaves out", () => {
    renderCard();

    expect(screen.queryByText("Recommended")).not.toBeInTheDocument();
  });

  it("keeps settings available to keyboard users when granting is disabled", async () => {
    const { onFocus } = renderCard({ disabled: true });
    expect(screen.getByRole("switch")).toBeDisabled();
    screen.getByRole("button", { name: "Charts settings" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(onFocus).toHaveBeenCalledOnce();
  });
});

describe("the capability gallery", () => {
  const SHELVES: CapabilityShelf[] = [
    { name: "analysis", label: "Work with data", entries: [CHARTS, SANDBOX] },
    { name: "utility", label: "Everyday", entries: [CLOCK] },
  ];

  function renderGallery(props: Partial<Parameters<typeof CapabilityGallery>[0]> = {}) {
    const handlers = { onOpen: vi.fn(), onClose: vi.fn(), onToggle: vi.fn() };
    render(
      <CapabilityGallery
        shelves={SHELVES}
        enabled={new Set(["charts"])}
        openedId={null}
        detail={<p>the detail</p>}
        {...handlers}
        {...props}
      />,
    );
    return handlers;
  }

  it("shelves each category with how many of it are on", () => {
    renderGallery();

    const data = screen.getByRole("region", { name: "Work with data" });
    expect(within(data).getByText("1 of 2 on")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Everyday" })).getByText("0 of 1 on"),
    ).toBeInTheDocument();
    expect(screen.queryByText("the detail")).not.toBeInTheDocument();
  });

  it("pages a shelf sideways from its arrows", async () => {
    const scrollBy = vi.fn();
    Element.prototype.scrollBy = scrollBy;
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
    renderGallery();

    await userEvent.click(screen.getByRole("button", { name: "More in Work with data" }));
    await userEvent.click(screen.getByRole("button", { name: "Earlier in Work with data" }));

    expect(scrollBy.mock.calls.map(([options]) => options.left)).toEqual([340, -340]);
  });

  it("offers the arrows only on a shelf wider than its row", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
    const width = vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(900);
    renderGallery();
    const arrows = () =>
      screen.getByRole("button", { name: "More in Work with data", hidden: true }).parentElement;
    expect(arrows()).toHaveClass("sm:flex");
    cleanup();
    width.mockReturnValue(400);
    renderGallery();
    expect(arrows()).not.toHaveClass("sm:flex");
  });

  it("opens a card's settings and toggles from the card", async () => {
    const { onOpen, onToggle } = renderGallery();

    await userEvent.click(screen.getByRole("button", { name: "Sandbox settings" }));
    await userEvent.click(screen.getByRole("switch", { name: /Date and time/ }));

    expect(onOpen).toHaveBeenCalledWith("sandbox");
    expect(onToggle).toHaveBeenCalledWith("clock");
  });

  it("holds the opened capability's settings in a panel that closes", async () => {
    const { onClose } = renderGallery({ openedId: "charts" });

    const panel = screen.getByRole("dialog");
    expect(within(panel).getByRole("heading", { name: "Charts settings" })).toBeInTheDocument();
    expect(within(panel).getByText("the detail")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: /close/i }));

    expect(onClose).toHaveBeenCalled();
  });
});
