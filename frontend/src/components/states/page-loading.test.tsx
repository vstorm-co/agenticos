import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { CatalogLoading } from "./catalog-loading";
import { DocumentLoading, FieldsLoading, PageLoading } from "./page-loading";

const cards = (box: HTMLElement) => box.querySelectorAll('[data-slot="preview-band"]').length;

it("stands in for a whole page as one announcement, with nothing inside to reach", () => {
  render(
    <PageLoading section={{ label: "Skills", href: "/skills" }} icon="round" badge summary tabs={3}>
      <DocumentLoading />
      <FieldsLoading />
    </PageLoading>,
  );
  expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByRole("heading")).toBeNull();
});

it("draws a gallery as large as it was last time", () => {
  localStorage.setItem("agenticos:list-size:app", "3");
  const { container, rerender } = render(<CatalogLoading kind="app" />);
  expect(cards(container)).toBe(3);
  rerender(<CatalogLoading kind="explore" count={2} />);
  expect(cards(container)).toBe(2);
  localStorage.clear();
});
