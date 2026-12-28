import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const source = readFileSync(
  join(process.cwd(), "..", "backend", "app", "core", "catalog", "artifact_files.js"),
  "utf8",
);
const id = "39b68ecb-8586-40da-a8e3-dc4a60a21b05";
const pageUrl = "https://example.test/artifact-content/version";

function renderFile(mime: string, name: string, slide: boolean) {
  const doc = document.implementation.createHTMLDocument();
  const host = doc.createElement("div");
  if (slide) {
    const deck = doc.createElement("script");
    deck.id = "agenticos-slides";
    deck.type = "application/json";
    doc.head.append(deck);
    host.className = "object";
  }
  const block = doc.createElement("figure");
  Object.assign(block.dataset, { appFile: "app-file:" + id, display: "embed", name, mime });
  host.append(block);
  doc.body.append(host);
  new Function("document", "location", source)(doc, new URL(pageUrl + "?preview=1#detail"));
  doc.dispatchEvent(new Event("DOMContentLoaded"));
  return block;
}

it("reserves a line for the original file under media in a fixed-height slide", () => {
  const block = renderFile("video/mp4", "Walkthrough.mp4", true);
  const clip = block.querySelector("video");
  const link = block.querySelector("a");
  expect(clip?.src).toBe(pageUrl + "/files/" + id);
  expect(clip?.controls).toBe(true);
  expect(link?.textContent).toBe("Walkthrough.mp4");
  expect(block.style.display).toBe("flex");
  expect(block.style.flexDirection).toBe("column");
  expect(clip?.style.minHeight).toBe("0px");
  expect(link?.style.flexShrink).toBe("0");
  expect(link?.style.textOverflow).toBe("ellipsis");
});

it("keeps the original PDF link when a document cover fails", () => {
  const block = renderFile("application/pdf", "Report <final>.pdf", false);
  const cover = block.querySelector("img");
  expect(cover?.src).toBe(pageUrl + "/files/" + id + "?cover=true");
  const link = block.querySelector("a");
  expect(link?.style.whiteSpace).toBe("");
  cover?.dispatchEvent(new Event("error"));
  expect(block.querySelector("img")).toBeNull();
  expect(link?.textContent).toBe("⚠ Report <final>.pdf");
  expect(link?.childElementCount).toBe(0);
  expect(link?.href).toBe(pageUrl + "/files/" + id);
});
