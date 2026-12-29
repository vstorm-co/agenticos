import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

/** Opens the "…" of the row or card named `resource` and answers with its menu. */
export async function openRowActions(resource: string, scope: HTMLElement = document.body) {
  // i18n-exempt: finds the English label a test renders.
  const name = `More actions for ${resource}`;
  await userEvent.click(await within(scope).findByRole("button", { name }));
  return within(await screen.findByRole("menu"));
}

/** Picks `action` from the "…" of the row or card named `resource`. */
export async function chooseRowAction(
  resource: string,
  action: string | RegExp,
  scope?: HTMLElement,
) {
  const menu = await openRowActions(resource, scope);
  await userEvent.click(menu.getByRole("menuitem", { name: action }));
}
