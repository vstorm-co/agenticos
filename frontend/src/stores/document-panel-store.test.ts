import { beforeEach, describe, expect, it } from "vitest";

import type { DraftCard } from "@/lib/drafts";
import { documentKey, useDocumentPanelStore } from "./document-panel-store";

const draft = (id: string): DraftCard => ({ id, title: id, kind: "email", versions: [] });
const answer = {
  kind: "answer" as const,
  messageId: "m-1",
  title: "Review",
  markdown: "Sign it.",
  sources: [],
};

describe("the document panel", () => {
  beforeEach(() => useDocumentPanelStore.getState().close());

  it("keeps a draft as a tab behind the answer being read", () => {
    const { open, keep } = useDocumentPanelStore.getState();
    open(answer);
    keep({ kind: "draft", card: draft("d-1") });
    const state = useDocumentPanelStore.getState();
    expect(state.doc).toBe(answer);
    expect(state.tabs.map(documentKey)).toEqual(["answer:m-1", "draft:d-1"]);
  });

  it("shows a kept draft when nothing else is open, and opens each tab once", () => {
    const { keep, open } = useDocumentPanelStore.getState();
    keep({ kind: "draft", card: draft("d-1") });
    open({ kind: "draft", card: draft("d-1") });
    const state = useDocumentPanelStore.getState();
    expect(state.doc && documentKey(state.doc)).toBe("draft:d-1");
    expect(state.tabs).toHaveLength(1);
  });
});
