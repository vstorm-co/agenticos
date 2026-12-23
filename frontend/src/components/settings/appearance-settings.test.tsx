import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useMotionStore } from "@/stores/motion-store";
import { useThemeStore } from "@/stores/theme-store";
import { useVoiceGlowStore } from "@/stores/voice-glow-store";
import { useWorkflowNodeStyleStore } from "@/stores/workflow-node-style-store";

import { AppearanceSettings } from "./appearance-settings";

const env = vi.hoisted(() => ({ reduced: false, mounted: true }));

vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => env.reduced }));
vi.mock("@/hooks/use-mounted", () => ({ useMounted: () => env.mounted }));

function group(name: string) {
  return screen.getByRole("radiogroup", { name });
}

beforeEach(() => {
  env.reduced = false;
  env.mounted = true;
  useThemeStore.setState({ theme: "system", look: "standard", palette: "soft", chatFont: "sans" });
  useVoiceGlowStore.setState({ style: "subtle" });
  useMotionStore.setState({ motion: "system" });
  useWorkflowNodeStyleStore.setState({ style: "colour" });
});

describe("AppearanceSettings", () => {
  it("anchors its tour stop on the card", () => {
    const { container } = render(<AppearanceSettings />);

    expect(container.querySelector('[data-tour="settings-appearance"]')).toHaveTextContent(
      "Appearance",
    );
  });

  it("shows a separate palette picker with keyboard navigation and a reset", async () => {
    render(<AppearanceSettings />);
    expect(screen.queryByRole("button", { name: /Compare shades/i })).not.toBeInTheDocument();
    const picker = within(group("Shades"));
    const initial = picker.getByRole("radio", { name: "Soft" });
    expect(initial).toBeChecked();
    expect(picker.getAllByRole("radio")).toHaveLength(4);
    initial.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(picker.getByRole("radio", { name: "Deep" })).toBeChecked();
    await userEvent.click(picker.getByRole("radio", { name: "Contrast" }));
    expect(useThemeStore.getState()).toMatchObject({
      theme: "system",
      look: "standard",
      palette: "contrast",
    });
    await userEvent.click(picker.getByRole("radio", { name: "Classic" }));
    expect(useThemeStore.getState().palette).toBe("classic");
    await userEvent.click(initial);
    expect(useThemeStore.getState().palette).toBe("soft");
  });

  it("lets a reader preview and pick a reply font with the keyboard", async () => {
    render(<AppearanceSettings />);
    const picker = within(group("Reply font"));
    const initial = picker.getByRole("radio", { name: "Inter" });
    expect(initial).toBeChecked();
    initial.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(picker.getByRole("radio", { name: "Serif" })).toBeChecked();
    expect(useThemeStore.getState().chatFont).toBe("serif");
    await userEvent.click(picker.getByRole("radio", { name: "Mono" }));
    expect(useThemeStore.getState().chatFont).toBe("mono");
  });

  it("switches the theme the account menu also switches", async () => {
    render(<AppearanceSettings />);
    expect(within(group("Theme")).getByRole("radio", { name: "System" })).toBeChecked();

    await userEvent.click(within(group("Theme")).getByRole("radio", { name: "Dark" }));

    expect(useThemeStore.getState().theme).toBe("dark");
    expect(within(group("Theme")).getByRole("radio", { name: "Dark" })).toBeChecked();
  });

  it("keeps the voice glow style the person picks, and says what it is", async () => {
    render(<AppearanceSettings />);
    await userEvent.click(screen.getByText("Interface details"));
    expect(screen.queryByText("How the chat box reacts to your voice while dictating")).toBeNull();
    await userEvent.click(
      within(group("Voice glow").parentElement!).getByRole("button", { name: "More information" }),
    );
    expect(screen.getByText("How the chat box reacts to your voice while dictating")).toBeVisible();
    await userEvent.keyboard("{Escape}");

    await userEvent.click(within(group("Voice glow")).getByRole("radio", { name: "Vivid" }));

    expect(useVoiceGlowStore.getState().style).toBe("vivid");
  });

  it("keeps motion with the interface details and sets it there", async () => {
    render(<AppearanceSettings />);
    await userEvent.click(screen.getByText("Interface details"));
    expect(within(group("Motion")).getByRole("radio", { name: "System" })).toBeChecked();

    await userEvent.click(within(group("Motion")).getByRole("radio", { name: "Reduce" }));

    expect(useMotionStore.getState().motion).toBe("reduce");
  });

  it("chooses how workflow steps are drawn, and says what each does", async () => {
    render(<AppearanceSettings />);
    await userEvent.click(screen.getByText("Interface details"));
    expect(within(group("Workflow steps")).getByRole("radio", { name: "In colour" })).toBeChecked();
    expect(screen.queryByText(/Simple keeps the tiles neutral/)).toBeNull();
    await userEvent.click(
      within(group("Workflow steps").parentElement!).getByRole("button", {
        name: "More information",
      }),
    );
    expect(screen.getByText(/Simple keeps the tiles neutral/)).toBeVisible();
    await userEvent.keyboard("{Escape}");

    await userEvent.click(within(group("Workflow steps")).getByRole("radio", { name: "Simple" }));

    expect(useWorkflowNodeStyleStore.getState().style).toBe("simple");
    expect(within(group("Workflow steps")).getByRole("radio", { name: "Simple" })).toBeChecked();
  });

  it("offers no glow under reduced motion, says why, and keeps the stored style", async () => {
    env.reduced = true;
    useVoiceGlowStore.setState({ style: "vivid" });
    render(<AppearanceSettings />);
    await userEvent.click(screen.getByText("Interface details"));

    const glow = group("Voice glow");
    expect(within(glow).getByRole("radio", { name: "Off" })).toBeChecked();
    for (const radio of within(glow).getAllByRole("radio")) expect(radio).toBeDisabled();
    expect(screen.getByText("Off while reduced motion is on")).toBeInTheDocument();
    expect(useVoiceGlowStore.getState().style).toBe("vivid");
    // Motion itself stays reachable - it is how reduced motion is turned off.
    expect(within(group("Motion")).getByRole("radio", { name: "Full" })).toBeEnabled();
  });

  it("checks nothing before mount, when the stored values are not known yet", () => {
    env.mounted = false;
    render(<AppearanceSettings />);

    for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
  });

  it("picks the console's style, which applies at once", async () => {
    render(<AppearanceSettings />);
    await userEvent.click(within(group("Style")).getByRole("radio", { name: /Midnight/ }));
    expect(useThemeStore.getState().look).toBe("midnight");
  });
  it("keeps theme and style visible while motion and the other interface details stay collapsed", async () => {
    render(<AppearanceSettings />);
    expect(group("Theme")).toBeVisible();
    expect(group("Style")).toBeVisible();
    expect(group("Motion")).not.toBeVisible();
    expect(group("Voice glow")).not.toBeVisible();
    expect(group("Workflow steps")).not.toBeVisible();
    await userEvent.click(screen.getByText("Interface details"));
    expect(group("Motion")).toBeVisible();
    expect(group("Voice glow")).toBeVisible();
    expect(group("Workflow steps")).toBeVisible();
  });
});
