const FLASH_MS = 900;

/** Lights up a message for a moment, where it is read - after its words were copied. */
export function flashMessage(id: string): void {
  const row = document.querySelector<HTMLElement>(`[data-message-id="${CSS.escape(id)}"]`);
  if (!row) return;
  row.setAttribute("data-flashed", "");
  setTimeout(() => row.removeAttribute("data-flashed"), FLASH_MS);
}
