import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { ErrorNotice } from "./error-notice";

it("says what failed, and keeps what to do about it at the end of the row", () => {
  render(
    <ErrorNotice id="why" title="Not saved" action={<button>Retry</button>}>
      The server did not answer
    </ErrorNotice>,
  );
  const notice = screen.getByRole("alert");
  expect(notice).toHaveAttribute("id", "why");
  expect(notice).toHaveTextContent("Not savedThe server did not answer");
  expect(notice).toHaveClass("border");
  expect(notice.lastElementChild).toContainElement(screen.getByRole("button"));
});

it("has no surface inside an answer, where its action follows the text", () => {
  render(
    <ErrorNotice frameless action={<button>Retry</button>}>
      Did not finish
    </ErrorNotice>,
  );
  expect(screen.getByRole("alert")).not.toHaveClass("border");
  expect(screen.getByText("Did not finish").parentElement).toContainElement(
    screen.getByRole("button"),
  );
});

it("leaves out what it was not given", () => {
  render(<ErrorNotice title="Not saved" />);
  expect(screen.getByRole("alert")).toHaveTextContent(/^Not saved$/);
});
