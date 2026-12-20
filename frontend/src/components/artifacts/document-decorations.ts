import type { Node as DocNode } from "prosemirror-model";
import type { EditorState } from "prosemirror-state";
import { Decoration, DecorationSet } from "prosemirror-view";

export interface DocumentOverlays {
  editors?: readonly { id: string; name: string; position: number | null }[];
  resolveText?: (text: string) => string;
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

function collect(doc: DocNode, { editors = [], resolveText }: DocumentOverlays): DecorationSet {
  const cursors = editors
    .flatMap(({ position, id, name }) =>
      position !== null && Number.isSafeInteger(position) && position >= 0
        ? [{ position, id, name }]
        : [],
    )
    .sort((a, b) => a.position - b.position);
  if (!cursors.length && !resolveText) return DecorationSet.empty;

  const decorations: Decoration[] = [];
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
