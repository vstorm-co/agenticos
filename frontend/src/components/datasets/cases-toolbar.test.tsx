import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { CasesToolbar } from "./cases-toolbar";

it("keeps creation and generation beside the cases table", async () => {
  const add = vi.fn();
  const generate = vi.fn();
  render(<CasesToolbar onAdd={add} onGenerate={generate} />);
  await userEvent.click(screen.getByRole("button", { name: "Add case" }));
  expect(add).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Generate cases" }));
  expect(generate).toHaveBeenCalledOnce();
});
