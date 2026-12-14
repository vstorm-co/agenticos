import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OriginalPages, PreviewChunk, UnreadPictures, useSyncedScroll } from "./preview-pages";
import { readKBDocumentPage, readKBDocumentPicture } from "@/lib/rag-api";
import type { KBParsedPicture } from "@/types";

vi.mock("@/lib/rag-api", () => ({ readKBDocumentPage: vi.fn(), readKBDocumentPicture: vi.fn() }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const CHART: KBParsedPicture = {
  page_num: 1,
  fate: "described",
  bbox: [100, 200, 300, 400],
  page_size: [600, 800],
  description: "A bar chart of sales <2025> & costs by quarter, rising each quarter.",
};
const LOGO: KBParsedPicture = {
  page_num: 1,
  fate: "too_small",
  bbox: [10, 10, 20, 20],
  page_size: [600, 800],
  description: "",
};
const WAITING: KBParsedPicture = {
  page_num: 1,
  fate: "pending",
  bbox: [100, 200, 300, 400],
  page_size: [600, 800],
  description: "",
};
const SCAN: KBParsedPicture = {
  page_num: 1,
  fate: "pending",
  bbox: [0, 0, 600, 800],
  page_size: [600, 800],
  description: "",
  scan: true,
};
const BROKEN: KBParsedPicture = {
  page_num: 1,
  fate: "failed",
  bbox: null,
  page_size: null,
  description: "",
};

const GROUPED: KBParsedPicture = {
  page_num: 1,
  fate: "skipped",
  bbox: [120, 220, 200, 300],
  page_size: [600, 800],
  description: "",
  reason: "grouped",
  refers_to: 1,
};
const CLIPPED: KBParsedPicture = {
  page_num: 1,
  fate: "skipped",
  bbox: null,
  page_size: [600, 800],
  description: "",
  reason: "clipped",
  refers_to: null,
};

const RealObserver = global.IntersectionObserver;

/** Every observed element is near the screen as soon as it is observed. */
function nearAtOnce() {
  global.IntersectionObserver = class {
    constructor(private readonly callback: IntersectionObserverCallback) {}
    observe = (target: Element) =>
      this.callback(
        [{ isIntersecting: true, target } as IntersectionObserverEntry],
        this as unknown as IntersectionObserver,
      );
    disconnect = vi.fn();
  } as unknown as typeof IntersectionObserver;
}

beforeEach(() => {
  vi.mocked(readKBDocumentPage).mockResolvedValue(new Blob(["jpeg"], { type: "image/jpeg" }));
  Object.assign(URL, { createObjectURL: () => "blob:page", revokeObjectURL: vi.fn() });
});

afterEach(() => {
  global.IntersectionObserver = RealObserver;
  vi.clearAllMocks();
});

describe("PreviewChunk", () => {
  beforeEach(nearAtOnce);

  it("draws a description apart: its picture, its model and its words", async () => {
    const { container } = render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={
          "Quarterly results.\n\n<image_description>A bar chart of sales &lt;2025&gt; &amp; " +
          "costs by quarter…</image_description>\n\nThe end."
        }
        pageNum={1}
        pictures={[CHART, LOGO]}
        model="openai:gpt-4o"
      />,
      { wrapper },
    );

    const figure = screen.getByText("Described by openai:gpt-4o").closest("figure")!;
    // Unescaped and without the cut's ellipsis: what the model said, not the index's markup.
    expect(
      within(figure).getByText("A bar chart of sales <2025> & costs by quarter"),
    ).toBeVisible();
    expect(screen.getByText("Quarterly results.")).toBeVisible();
    expect(screen.getByText("The end.")).toBeVisible();

    // The crop is the picture's box cut out of its page: the page drawn three
    // times the box's width, shifted left by the box's offset.
    await waitFor(() => expect(figure.querySelector("img")).not.toBeNull());
    const crop = figure.querySelector("img")!;
    expect(crop.style.width).toBe("300%");
    expect(crop.style.left).toBe("-50%");
    expect(readKBDocumentPage).toHaveBeenCalledWith("kb", "doc", 1, 1000);
    expect(container.querySelectorAll("figure")).toHaveLength(1);
  });

  it("shows the picture an indexed description names, as it was kept", async () => {
    vi.mocked(readKBDocumentPicture).mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    const id = "5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17";
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={`<image_description id="${id}">A wiring diagram.</image_description>`}
        pageNum={1}
        pictures={[]}
        model={null}
      />,
      { wrapper },
    );

    const figure = screen.getByText("A wiring diagram.").closest("figure")!;
    await waitFor(() => expect(within(figure).getByRole("img")).toBeVisible());
    expect(within(figure).getByRole("img")).toHaveAccessibleName("The picture this describes");
    expect(readKBDocumentPicture).toHaveBeenCalledWith("kb", "doc", id);
    expect(readKBDocumentPage).not.toHaveBeenCalled();
  });

  it("reads a description whose picture links somewhere as a picture too", async () => {
    vi.mocked(readKBDocumentPicture).mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    const id = "5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17";
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={`<image_description id="${id}" link="https://example.org/a?b=1&amp;c=2">A pump.</image_description>`}
        pageNum={1}
        pictures={[]}
        model={null}
      />,
      { wrapper },
    );

    const figure = screen.getByText("A pump.").closest("figure")!;
    await waitFor(() => expect(within(figure).getByRole("img")).toBeVisible());
    expect(screen.queryByText(/image_description/)).toBeNull();
  });

  it("still reads a description indexed before pictures were kept", () => {
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk="[Image: An old chart.]"
        pageNum={1}
        pictures={[]}
        model={null}
      />,
      { wrapper },
    );

    expect(screen.getByText("An old chart.").closest("figure")).not.toBeNull();
  });

  it("undoes a legacy line's markdown escapes and finds the picture it was cut from", async () => {
    const described: KBParsedPicture = {
      ...WAITING,
      fate: "described",
      description: "Pin [A] | B wired to C:\\ and the rest of a long description",
    };
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={"[Image: Pin \\[A\\] \\| B wired to C:\\\\ and…]"}
        pageNum={1}
        pictures={[described]}
        model={null}
      />,
      { wrapper },
    );

    const figure = screen.getByText("Pin [A] | B wired to C:\\ and").closest("figure")!;
    await waitFor(() => expect(figure.querySelector("img")).not.toBeNull());
    expect(readKBDocumentPage).toHaveBeenCalled();
  });

  it("does not say which model when the preview does not know", () => {
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk="[Image: a photograph of the office]"
        pageNum={1}
        pictures={[]}
        model={null}
      />,
      { wrapper },
    );

    expect(screen.getByText("Described by a model")).toBeVisible();
    expect(screen.getByText("a photograph of the office")).toBeVisible();
    // No picture recorded for that line, so nothing to cut out and nothing fetched.
    expect(readKBDocumentPage).not.toHaveBeenCalled();
  });
  it("draws a picture a preview left for the index where its description will go", async () => {
    const { container } = render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={"Quarterly results.\n\n[Image #2]\n\nThe end."}
        pageNum={1}
        pictures={[LOGO, WAITING]}
        model="openai:gpt-4o"
      />,
      { wrapper },
    );

    const figure = screen.getByText("Picture 2 · described when indexed").closest("figure")!;
    // The model by the name it was picked by; the full one on hover.
    expect(within(figure).getByText("gpt-4o")).toHaveAttribute("title", "openai:gpt-4o");
    await waitFor(() => expect(figure.querySelector("img")).not.toBeNull());
    expect(screen.queryByText("[Image #2]")).toBeNull();
    expect(container.querySelectorAll("figure")).toHaveLength(1);
  });

  it("leaves a numbered line as text when its number names no pending picture", () => {
    render(
      <PreviewChunk
        kbId="kb"
        docId="doc"
        chunk={"[Image #1]\n\n[Image #9]"}
        pageNum={1}
        pictures={[LOGO]}
        model={null}
      />,
      { wrapper },
    );

    expect(screen.getByText(/\[Image #1\]/)).toBeVisible();
    expect(screen.queryByText(/described when indexed/)).toBeNull();
  });
});

it("leaves a crop far from the screen without its page", () => {
  global.IntersectionObserver = class {
    observe = vi.fn();
    disconnect = vi.fn();
  } as unknown as typeof IntersectionObserver;

  render(
    <PreviewChunk
      kbId="kb"
      docId="doc"
      chunk={"<image_description>A bar chart</image_description>"}
      pageNum={1}
      pictures={[CHART]}
      model="openai:gpt-4o"
    />,
    { wrapper },
  );

  expect(screen.getByText("A bar chart")).toBeVisible();
  expect(readKBDocumentPage).not.toHaveBeenCalled();
});

it("leaves a kept picture far from the screen undownloaded", () => {
  global.IntersectionObserver = class {
    observe = vi.fn();
    disconnect = vi.fn();
  } as unknown as typeof IntersectionObserver;

  render(
    <PreviewChunk
      kbId="kb"
      docId="doc"
      chunk={
        '<image_description id="5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17">A pump.</image_description>'
      }
      pageNum={1}
      pictures={[]}
      model={null}
    />,
    { wrapper },
  );

  expect(screen.getByText("A pump.")).toBeVisible();
  expect(readKBDocumentPicture).not.toHaveBeenCalled();
});

describe("UnreadPictures", () => {
  it("counts the pictures no chunk holds a word about, one line per reason", () => {
    render(<UnreadPictures kbId="kb" docId="doc" pictures={[CHART, LOGO, { ...LOGO }, BROKEN]} />, {
      wrapper,
    });

    const list = screen.getByRole("list", { name: "Pictures not read" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByText("2 pictures skipped, too small")).toBeVisible();
    expect(within(list).getByText("1 picture the model could not describe")).toBeVisible();
  });

  it("gives each skipped picture a line with its reason and the picture that describes it", () => {
    render(<UnreadPictures kbId="kb" docId="doc" pictures={[CHART, GROUPED, CLIPPED]} />, {
      wrapper,
    });

    const list = screen.getByRole("list", { name: "Pictures not read" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(
      within(list).getByText("Described together with picture 1, as one picture"),
    ).toBeVisible();
    expect(within(list).getByText("Cut away: nothing of it shows on the page")).toBeVisible();
  });

  it("says nothing when every picture was read or waits for the index", () => {
    render(<UnreadPictures kbId="kb" docId="doc" pictures={[CHART, WAITING, SCAN]} />, {
      wrapper,
    });

    expect(screen.queryByRole("list")).toBeNull();
  });
});

describe("OriginalPages", () => {
  it("draws a page once it is near, and frames the pictures the parser found", async () => {
    nearAtOnce();

    const { container } = render(
      <OriginalPages
        kbId="kb"
        docId="doc"
        pages={[{ page_num: 1, width: 600, height: 800 }]}
        pictures={[CHART, LOGO, BROKEN, WAITING, SCAN]}
      />,
      { wrapper },
    );

    expect(await screen.findByAltText("Page 1 of the original")).toHaveAttribute(
      "src",
      "blob:page",
    );
    const read = screen.getByTitle("Described by the model");
    expect(read.style.left).toBe(`${(100 / 600) * 100}%`);
    expect(read.style.top).toBe("25%");
    expect(screen.getByTitle("Too small to describe")).toBeInTheDocument();
    expect(screen.getByTitle("Described when the document is indexed")).toBeInTheDocument();
    // A scan waiting for the index is framed whole.
    const scan = screen.getByTitle("Scanned page, read when the document is indexed");
    expect(scan.style.width).toBe("100%");
    expect(scan.style.height).toBe("100%");
    // A picture with no box has nowhere to be framed.
    expect(screen.queryByTitle("The model could not describe it")).toBeNull();
    expect(container.querySelector("[data-page='1']")).not.toBeNull();
  });

  it("frames a skipped picture with the reason it is not described on its own", () => {
    render(
      <OriginalPages
        kbId="kb"
        docId="doc"
        pages={[{ page_num: 1, width: 600, height: 800 }]}
        pictures={[CHART, GROUPED, { ...GROUPED, reason: "hidden", refers_to: null }]}
      />,
      { wrapper },
    );

    expect(
      screen.getByTitle("Described together with picture 1, as one picture"),
    ).toBeInTheDocument();
    expect(screen.getByTitle("Covered by a picture laid over it")).toBeInTheDocument();
  });

  it("does not fetch a page that has not come near", () => {
    render(
      <OriginalPages
        kbId="kb"
        docId="doc"
        pages={[{ page_num: 4, width: 600, height: 800 }]}
        pictures={[]}
      />,
      { wrapper },
    );

    expect(readKBDocumentPage).not.toHaveBeenCalled();
    expect(screen.getByText("Page 4")).toBeVisible();
  });
});

describe("useSyncedScroll", () => {
  /** Lays the pages of a pane out `height` pixels apart, moving with its scrollTop. */
  function layOut(pane: HTMLElement, height: number) {
    pane.getBoundingClientRect = () => ({ top: 0, height: 400 }) as DOMRect;
    pane.querySelectorAll<HTMLElement>("[data-page]").forEach((page, index) => {
      page.getBoundingClientRect = () =>
        ({ top: index * height - pane.scrollTop, height }) as DOMRect;
    });
  }

  function Panes({ parsedPages }: { parsedPages: number[] }) {
    const sync = useSyncedScroll();
    return (
      <>
        <div data-testid="original" ref={sync.original} {...sync.lead("original")}>
          {[1, 2, 3].map((page) => (
            <section key={page} data-page={page} />
          ))}
        </div>
        <div data-testid="parsed" ref={sync.parsed} {...sync.lead("parsed")}>
          {parsedPages.map((page) => (
            <section key={page} data-page={page} />
          ))}
        </div>
        <output data-testid="page">{sync.page}</output>
      </>
    );
  }

  beforeEach(() => {
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((step) => {
      step(0);
      return 0;
    });
  });

  it("brings the same place of the same page into the other pane", () => {
    render(<Panes parsedPages={[1, 2, 3]} />);
    const original = screen.getByTestId("original");
    const parsed = screen.getByTestId("parsed");
    layOut(original, 100);
    layOut(parsed, 50);

    fireEvent.pointerEnter(original);
    original.scrollTop = 150;
    fireEvent.scroll(original);

    // Halfway into page 2 there is halfway into page 2 here.
    expect(parsed.scrollTop).toBe(75);
    expect(screen.getByTestId("page")).toHaveTextContent("2");
  });

  it("lands on the end of the page before one that parsed to nothing", () => {
    render(<Panes parsedPages={[1, 3]} />);
    const original = screen.getByTestId("original");
    const parsed = screen.getByTestId("parsed");
    layOut(original, 100);
    layOut(parsed, 50);

    fireEvent.wheel(original);
    original.scrollTop = 120;
    fireEvent.scroll(original);

    expect(parsed.scrollTop).toBe(50);
  });

  it("ignores the follower's own scroll, so the panes never chase each other", () => {
    render(<Panes parsedPages={[1, 2, 3]} />);
    const original = screen.getByTestId("original");
    const parsed = screen.getByTestId("parsed");
    layOut(original, 100);
    layOut(parsed, 50);

    fireEvent.pointerEnter(original);
    parsed.scrollTop = 100;
    fireEvent.scroll(parsed);

    expect(original.scrollTop).toBe(0);
  });
});
