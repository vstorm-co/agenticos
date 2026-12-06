import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import * as haptics from "@/lib/mobile/haptics";
import { Switch } from "./switch";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./tooltip";

it("preserves the switch state when a tooltip supplies its own data-state", async () => {
  render(
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <Switch aria-label="Pause routine" />
        </TooltipTrigger>
        <TooltipContent>Pause</TooltipContent>
      </Tooltip>
    </TooltipProvider>,
  );
  const control = screen.getByRole("switch", { name: "Pause routine" });
  expect(control).toHaveAttribute("aria-checked", "false");
  await userEvent.click(control);
  expect(control).toHaveAttribute("aria-checked", "true");
  await userEvent.keyboard(" ");
  expect(control).toHaveAttribute("aria-checked", "false");
});

it("ticks under the finger as it flips, and still says so", async () => {
  const tick = vi.spyOn(haptics, "haptic").mockImplementation(() => {});
  const changed = vi.fn();
  render(<Switch aria-label="Notify me" onCheckedChange={changed} />);
  await userEvent.click(screen.getByRole("switch", { name: "Notify me" }));
  expect(tick).toHaveBeenCalledWith("selection");
  expect(changed).toHaveBeenCalledWith(true);
  tick.mockRestore();
});
