import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { RecoveryCodeActions } from "./recovery-code-actions";

const codes = ["first-one-use-code", "second-one-use-code"];
const text = `${codes.join("\n")}\n`;
const writeText = vi.fn<(text: string) => Promise<void>>();
const createUrl = vi.fn<(blob: Blob) => string>();
const revokeUrl = vi.fn<(url: string) => void>();
const fetch = vi.fn();

beforeEach(() => {
  writeText.mockReset().mockResolvedValue(undefined);
  createUrl.mockReset().mockReturnValue("blob:recovery-codes");
  revokeUrl.mockReset();
  fetch.mockReset();
  vi.stubGlobal("fetch", fetch);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = createUrl;
      static revokeObjectURL = revokeUrl;
    },
  );
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("copies every code with its own line without another API request", async () => {
  render(<RecoveryCodeActions codes={codes} />);

  fireEvent.click(screen.getByRole("button", { name: "Copy all codes" }));

  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Copied"));
  expect(writeText).toHaveBeenCalledExactlyOnceWith(text);
  expect(fetch).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Copy all codes" })).toBeEnabled();
});

it("shows a failed copy without claiming success and permits retry", async () => {
  writeText.mockRejectedValueOnce(new Error("denied"));
  render(<RecoveryCodeActions codes={codes} />);
  const copy = screen.getByRole("button", { name: "Copy all codes" });

  fireEvent.click(copy);

  expect(await screen.findByRole("alert")).toHaveTextContent("Copy failed");
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
  expect(copy).toBeEnabled();
  fireEvent.click(copy);
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Copied"));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(writeText).toHaveBeenLastCalledWith(text);
  writeText.mockRejectedValueOnce(new Error("denied again"));
  fireEvent.click(copy);
  expect(await screen.findByRole("alert")).toHaveTextContent("Copy failed");
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
  expect(fetch).not.toHaveBeenCalled();
});

it("downloads only the newline-separated codes as text and then releases the local URL", async () => {
  vi.useFakeTimers();
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  render(<RecoveryCodeActions codes={codes} />);

  fireEvent.click(screen.getByRole("button", { name: "Download .txt" }));

  const anchor = click.mock.instances[0];
  if (!(anchor instanceof HTMLAnchorElement)) throw new Error("Download did not click an anchor");
  expect(anchor.download).toBe("agenticos-recovery-codes.txt");
  expect(anchor.href).toBe("blob:recovery-codes");
  const blob = createUrl.mock.calls[0]?.[0];
  expect(blob).toBeInstanceOf(Blob);
  if (!blob) throw new Error("Download did not create its local file");
  expect(blob.type).toBe("text/plain;charset=utf-8");
  expect(revokeUrl).not.toHaveBeenCalled();
  act(() => vi.runOnlyPendingTimers());
  expect(revokeUrl).toHaveBeenCalledExactlyOnceWith("blob:recovery-codes");
  vi.useRealTimers();
  const saved = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read the generated download"));
    reader.readAsText(blob);
  });
  expect(saved).toBe(text);
  expect(fetch).not.toHaveBeenCalled();
});

it("keeps copying available when a local download cannot be created", async () => {
  createUrl.mockImplementationOnce(() => {
    throw new Error("unavailable");
  });
  render(<RecoveryCodeActions codes={codes} />);

  fireEvent.click(screen.getByRole("button", { name: "Download .txt" }));

  expect(screen.getByRole("alert")).toHaveTextContent("The codes could not be downloaded");
  fireEvent.click(screen.getByRole("button", { name: "Copy all codes" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Copied"));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(writeText).toHaveBeenCalledWith(text);
  expect(fetch).not.toHaveBeenCalled();
});
