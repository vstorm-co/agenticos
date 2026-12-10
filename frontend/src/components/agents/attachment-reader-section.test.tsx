import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AttachmentReaderSection } from "./attachment-reader-section";
import type { ServiceConnectionRecord } from "@/lib/service-connections-api";

const { connections } = vi.hoisted(() => ({
  connections: { list: [] as Partial<ServiceConnectionRecord>[] },
}));
vi.mock("@/hooks", () => ({
  useServiceConnections: () => ({ connections: connections.list }),
}));

beforeEach(() => {
  connections.list = [
    {
      id: "m-1",
      kind: "document_parser",
      provider: "markdown_http",
      name: "MinerU",
      is_active: true,
    },
  ];
});

async function open() {
  // The section folds its control away, as every Build section does.
  await userEvent.click(screen.getByText("Reading chat attachments"));
  return screen.getByRole("combobox", { name: "Reading chat attachments" });
}

describe("an agent's own attachment reader", () => {
  it("follows the organization until one is chosen", async () => {
    render(<AttachmentReaderSection value={null} onChange={vi.fn()} />);

    expect(await open()).toHaveTextContent("As the organization reads them");
  });

  it("names a parser server for the spec", async () => {
    const onChange = vi.fn();
    render(<AttachmentReaderSection value={null} onChange={onChange} />);

    await userEvent.click(await open());
    await userEvent.click(screen.getByRole("option", { name: "MinerU · Markdown server" }));

    expect(onChange).toHaveBeenCalledWith({ kind: "connection", connection_id: "m-1" });
  });

  it("goes back to the organization's choice by leaving the field out", async () => {
    const onChange = vi.fn();
    render(<AttachmentReaderSection value={{ kind: "none" }} onChange={onChange} />);

    await userEvent.click(await open());
    await userEvent.click(screen.getByRole("option", { name: "As the organization reads them" }));

    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("names a chosen server that is gone", async () => {
    render(
      <AttachmentReaderSection
        value={{ kind: "connection", connection_id: "gone" }}
        onChange={vi.fn()}
      />,
    );

    expect(await open()).toHaveTextContent("A parser server that is no longer available");
  });
});
