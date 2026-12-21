import type { Node as DocNode } from "prosemirror-model";
import type { EditorState } from "prosemirror-state";
import { Decoration, DecorationSet } from "prosemirror-view";

export interface DocumentOverlays {
  editors?: readonly { id: string; name: string; position: number | null }[];
  resolveText?: (text: string) => string;
  anchors?: readonly { id: string; text: string }[];
  selectedThread?: string | null;
}

function widget(position: number, className: string, value: string, id?: string): Decoration {
  return Decoration.widget(
    position,
    () => {
      const element = document.createElement("span");
      element.className = className;
      element.contentEditable = "false";
      if (id !== undefined) {
        element.setAttribute("aria-hidden", "true");
        const label = document.createElement("span");
        label.textContent = value;
        element.append(label);
      } else {
        element.textContent = value;
      }
      return element;
    },
    { key: JSON.stringify([className, id, value]), side: -1, ignoreSelection: true },
  );
}

// Map the unique visible quote back through mark boundaries. Duplicate and
// removed quotes remain available in the panel without guessing a new anchor.
function addAnchors(
  doc: DocNode,
  decorations: Decoration[],
  { anchors, selectedThread }: DocumentOverlays,
) {
  if (!anchors?.length) return;
  const text = doc.textBetween(0, doc.content.size, "\n");
  const matches = anchors.flatMap((anchor) => {
    const start = text.indexOf(anchor.text);
    if (!anchor.text || start < 0 || text.lastIndexOf(anchor.text) !== start) return [];
    return [{ id: anchor.id, start, end: start + anchor.text.length, marked: false }];
  });
  let offset = -1;
  doc.descendants((node, pos) => {
    if (node.isTextblock) offset++;
    if (!node.text) return;
    const end = offset + node.text.length;
    for (const match of matches) {
      if (match.start >= end || match.end <= offset) continue;
      const from = pos + Math.max(0, match.start - offset);
      const to = pos + Math.min(node.text.length, match.end - offset);
      decorations.push(
        Decoration.inline(from, to, {
          class: match.id === selectedThread ? "app-quote app-quote-active" : "app-quote",
        }),
      );
      if (!match.marked) {
        match.marked = true;
        decorations.push(
          Decoration.widget(
            from,
            () => {
              const pin = document.createElement("span");
              pin.dataset.threadAnchor = match.id;
              pin.setAttribute("aria-hidden", "true");
              return pin;
            },
            { key: "thread-" + match.id, side: -1, ignoreSelection: true },
          ),
        );
      }
    }
    offset = end;
  });
}

function collect(doc: DocNode, overlays: DocumentOverlays): DecorationSet {
  const { editors = [], resolveText, anchors } = overlays;
  const cursors = editors
    .flatMap(({ position, id, name }) =>
      position !== null && Number.isSafeInteger(position) && position >= 0
        ? [{ position, id, name }]
        : [],
    )
    .sort((a, b) => a.position - b.position);
  if (!cursors.length && !resolveText && !anchors?.length) return DecorationSet.empty;

  const decorations: Decoration[] = [];
  addAnchors(doc, decorations, overlays);
  let next = 0;
  let offset = -1;
  // Reverse doc.textBetween(0, head, "\n"): block separators count, markup and
  // atom nodes don't. This also handles empty paragraphs and mixed inline marks.
  function place(start: number, length: number) {
    let cursor = cursors[next];
    while (cursor && cursor.position <= offset + length) {
      const { id, name, position } = cursor;
      decorations.push(widget(start + position - offset, "app-document-cursor", name, id));
      cursor = cursors[++next];
    }
    offset += length;
  }

  doc.descendants((node, pos) => {
    if (node.isTextblock) {
      offset++;
      place(pos + 1, 0);
    }
    const text = node.text;
    if (!text) return;
    place(pos, text.length);
    if (!resolveText) return;
    for (const match of text.matchAll(/\{\{table:[^{}\n]{1,256}\}\}/g)) {
      const value = resolveText(match[0]);
      if (value === match[0]) continue;
      const start = pos + match.index;
      decorations.push(
        Decoration.inline(start, start + match[0].length, {
          class: "app-document-reference",
          contenteditable: "false",
          "aria-hidden": "true",
        }),
        widget(start, "app-document-value", value),
      );
    }
  });
  return DecorationSet.create(doc, decorations);
}

/** Keep overlays out of Markdown, undo history and the text used to anchor comments. */
export function documentDecorations(overlays: DocumentOverlays) {
  let last: DocNode | undefined;
  let result = DecorationSet.empty;
  return ({ doc }: EditorState) => {
    if (last !== doc) {
      result = collect(doc, overlays);
      last = doc;
    }
    return result;
  };
}
