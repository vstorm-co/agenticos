import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AccountPreferences } from "./account-preferences";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useThemeStore } from "@/stores/theme-store";

const env = vi.hoisted(() => ({ mounted: true, phone: false, push: vi.fn() }));

vi.mock("./status-menu", () => ({
  StatusMenu: ({ expanded, toggle }: { expanded: boolean; toggle: () => void }) => (
    <button type="button" aria-expanded={expanded} onClick={toggle}>
      Status
    </button>
  ),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => env.phone }));
vi.mock("@/hooks/use-mounted", () => ({ useMounted: () => env.mounted }));
vi.mock("@/lib/locale-navigation", () => ({
  usePathname: () => "/agents",
  useRouter: () => ({ push: env.push }),
}));

/** The account menu, open, holding one submenu. */
function inMenu(submenu: ReactNode) {
  return render(
    <DropdownMenu open>
      <DropdownMenuTrigger>account</DropdownMenuTrigger>
      <DropdownMenuContent>{submenu}</DropdownMenuContent>
    </DropdownMenu>,
  );
}

async function openSubmenu(name: RegExp) {
  await userEvent.click(screen.getByRole("menuitem", { name }));
}

beforeEach(() => {
  env.mounted = true;
  env.phone = false;
  env.push.mockClear();
  useThemeStore.setState({ theme: "system", look: "standard", palette: "soft", chatFont: "sans" });
});

describe("AppearanceMenu", () => {
  it.each([true, false])(
    "allows repeated palette and mode changes without closing Appearance (phone %s)",
    async (phone) => {
      env.phone = phone;
      inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
      await openSubmenu(/Appearance/);
      const option = (name: string) => screen.getByRole("menuitemradio", { name });
      expect(screen.queryByRole("menuitem", { name: /Compare shades/i })).not.toBeInTheDocument();
      expect(option("Soft")).toBeChecked();
      await userEvent.click(option("Classic"));
      expect(option("Classic")).toBeChecked();
      await userEvent.click(option("Deep"));
      await userEvent.click(option("Dark"));
      expect(option("Deep")).toBeChecked();
      await userEvent.click(option("Soft"));
      expect(option("Soft")).toBeChecked();
      expect(useThemeStore.getState()).toMatchObject({
        palette: "soft",
        look: "standard",
        theme: "dark",
      });
    },
  );

  it.each([false, true])("changes the reply font in the open menu (phone %s)", async (phone) => {
    env.phone = phone;
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Appearance/);
    expect(screen.getByRole("menuitemradio", { name: "Inter" })).toBeChecked();
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Serif" }));
    expect(screen.getByRole("menuitemradio", { name: "Serif" })).toBeChecked();
    expect(useThemeStore.getState().chatFont).toBe("serif");
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Mono" }));
    expect(useThemeStore.getState().chatFont).toBe("mono");
  });

  it("keeps the phone theme choices inside the account menu", async () => {
    env.phone = true;
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Appearance/);
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));
    expect(useThemeStore.getState().theme).toBe("dark");
  });

  it("collapses Status when a different phone preference opens", async () => {
    env.phone = true;
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    const status = screen.getByRole("button", { name: "Status" });
    await userEvent.click(status);
    expect(status).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(status);
    expect(status).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(status);
    await userEvent.click(screen.getByRole("menuitem", { name: /Language/ }));
    expect(status).toHaveAttribute("aria-expanded", "false");
  });

  it("shows only one preference panel at a time on a phone", async () => {
    env.phone = true;
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Appearance/);
    await openSubmenu(/Language/);
    expect(screen.queryByRole("menuitemradio", { name: "Dark" })).toBeNull();
    expect(screen.getByRole("menuitemradio", { name: /Polski/ })).toBeVisible();
    await openSubmenu(/Appearance/);
    expect(screen.queryByRole("menuitemradio", { name: /Polski/ })).toBeNull();
  });

  it("switches the theme", async () => {
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    expect(screen.getByRole("menuitem", { name: /Appearance/ })).toHaveTextContent("Standard");
    await openSubmenu(/Appearance/);

    await userEvent.click(await screen.findByRole("menuitemradio", { name: "Dark" }));

    expect(useThemeStore.getState().theme).toBe("dark");
  });

  it("names no theme before mount", () => {
    env.mounted = false;
    useThemeStore.setState({ theme: "dark" });
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);

    expect(screen.getByRole("menuitem", { name: /Appearance/ })).not.toHaveTextContent("Dark");
  });

  it.each(["Standard", "Glass", "Graphite", "Midnight", "Paper"])(
    "selects %s without changing the light/dark preference",
    async (name) => {
      useThemeStore.setState({ theme: "dark", look: "paper" });
      inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
      expect(screen.getByRole("menuitem", { name: /Appearance/ })).toHaveTextContent("Paper");
      await openSubmenu(/Appearance/);
      expect(screen.getByRole("menuitemradio", { name: "Paper" })).toBeChecked();

      await userEvent.click(screen.getByRole("menuitemradio", { name }));

      expect(useThemeStore.getState().look).toBe(name.toLowerCase());
      expect(useThemeStore.getState().theme).toBe("dark");
    },
  );

  it("lets the keyboard select a style", async () => {
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Appearance/);
    screen.getByRole("menuitemradio", { name: "Standard" }).focus();
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(useThemeStore.getState().look).toBe("glass");
  });

  it("checks no style before mount", async () => {
    env.mounted = false;
    useThemeStore.setState({ look: "midnight" });
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Appearance/);
    for (const item of screen.getAllByRole("menuitemradio")) expect(item).not.toBeChecked();
  });
});

describe("LanguageMenu", () => {
  it("switches the language through the locale-aware router", async () => {
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    expect(screen.getByRole("menuitem", { name: /Language/ })).toHaveTextContent("English");
    await openSubmenu(/Language/);

    await userEvent.click(await screen.findByRole("menuitemradio", { name: /Polski/ }));

    expect(env.push).toHaveBeenCalledWith("/agents", { locale: "pl" });
  });

  it("keeps the flag's place for a language with no flag, so the names line up", async () => {
    inMenu(<AccountPreferences userId="me" onCustom={vi.fn()} />);
    await openSubmenu(/Language/);

    const flagSlot = (name: string) =>
      screen.getByRole("menuitemradio", { name }).querySelector("span[aria-hidden].shrink-0");
    expect(flagSlot("繁體中文")).toBeEmptyDOMElement();
    expect(flagSlot("简体中文")).toHaveTextContent("🇨🇳");
    expect(flagSlot("繁體中文")?.className).toBe(flagSlot("简体中文")?.className);
  });
});
