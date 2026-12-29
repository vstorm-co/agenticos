import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { PageHeader } from "@/components/dashboard/page-header";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { ListCard } from "./list-card";
import { PageToolbar } from "./page-toolbar";

afterEach(() => vi.unstubAllGlobals());

const page = (
  <>
    <PageHeader title="Tables" actions={<button>New table</button>} />
    <PageToolbar>
      <button>Mine</button>
    </PageToolbar>
    <ListCard
      namedByPage
      title="Tables"
      counted="3 tables"
      controls={<input aria-label="Search" />}
    >
      rows
    </ListCard>
  </>
);
const header = () => document.querySelector<HTMLElement>("[data-page-heading]")!;

it("draws tabs, search and the count on the title's line, before the page's action", () => {
  render(page);
  const line = within(header());
  const search = line.getByRole("textbox", { name: "Search" });
  expect(line.getByRole("button", { name: "Mine" })).toBeInTheDocument();
  expect(line.getByText("3 tables")).toBeInTheDocument();
  expect(
    search.compareDocumentPosition(line.getByRole("button", { name: "New table" })) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("keeps them over the list on a phone", () => {
  const matchMedia = window.matchMedia.bind(window);
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...matchMedia(query),
    matches: query === PHONE_QUERY,
  }));
  render(page);
  expect(within(header()).queryByRole("textbox")).toBeNull();
  expect(screen.getByRole("textbox", { name: "Search" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Mine" })).toBeInTheDocument();
});

it("keeps a list's own toolbar where the page has no header, and drops an empty list's", () => {
  const { rerender } = render(
    <ListCard namedByPage title="Runs" controls={<input aria-label="Search" />}>
      rows
    </ListCard>,
  );
  expect(screen.getByRole("textbox", { name: "Search" })).toBeInTheDocument();
  rerender(
    <>
      <PageHeader title="Runs" />
      <ListCard namedByPage empty title="Runs" controls={<input aria-label="Search" />}>
        none
      </ListCard>
    </>,
  );
  expect(screen.queryByRole("textbox", { name: "Search" })).toBeNull();
});
