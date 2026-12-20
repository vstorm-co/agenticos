"use client";

import { useTranslations } from "next-intl";
import { Slice } from "prosemirror-model";
import { Selection } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import { useLayoutEffect, useRef, useState, type ReactPortal, type RefObject } from "react";
import { createPortal } from "react-dom";

import { ViewportVisualFrame } from "@/components/chat/viewport-visual-frame";
import { DocumentActions } from "./document-actions";
import { documentDecorations, type DocumentOverlays } from "./document-decorations";
import { editorState, formatStatus } from "./document-format";
import {
  asMarkdown,
  parseDocument,
  quoteMarkdown,
  snapshotOf,
  visualNode,
} from "./document-markdown";
import { DocumentToolbar } from "./document-toolbar";

import "prosemirror-view/style/prosemirror.css";
import "./document-editor.css";

interface Props extends DocumentOverlays {
  value: string;
  exportSource?: string | null;
  onChange: (value: string) => void;
  onSelectText?: (text: string) => void;
  onCursor?: (offset: number) => void;
  insertField?: RefObject<((token: string) => void) | null>;
}

function applyCommand(
  editor: EditorView | null,
  command: (view: EditorView) => void,
  focus = true,
) {
  // A field picker can retain the command after the owning editor has been destroyed.
  if (editor && !editor.isDestroyed) {
    command(editor);
    if (focus) editor.focus();
  }
}

export function DocumentEditor(props: Props) {
  const t = useTranslations("appDocuments");
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const current = useRef(props);
  const lastValue = useRef(props.value);
  const [initial] = useState(() => editorState(parseDocument(props.value)));
  const [status, setStatus] = useState(() => formatStatus(initial));
  const [portals, setPortals] = useState<ReactPortal[]>([]);
  const { editors, resolveText, insertField } = props;
  const label = t("body");
  const placeholder = t("write");

  useLayoutEffect(() => {
    current.current = props;
  });
  useLayoutEffect(() => {
    const editor = new EditorView(host.current, {
      state: initial,
      attributes: { role: "textbox", "aria-multiline": "true" },
      nodeViews: {
        visual(node) {
          const dom = document.createElement("figure");
          const visual = snapshotOf(node);
          const portal = createPortal(<ViewportVisualFrame {...visual} done height={384} />, dom);
          setPortals((prev) => [...prev, portal]);
          return {
            dom,
            ignoreMutation: () => true,
            stopEvent: () => true,
            destroy() {
              setPortals((prev) => prev.filter((p) => p !== portal));
            },
          };
        },
      },
      dispatchTransaction(this: EditorView, transaction) {
        const state = this.state.apply(transaction);
        this.updateState(state);
        setStatus(formatStatus(state));
        const { doc, selection } = state;
        const { onChange, onSelectText, onCursor } = current.current;
        if (transaction.docChanged) {
          const next = asMarkdown(doc);
          lastValue.current = next;
          onChange(next);
        }
        if (transaction.selectionSet || transaction.docChanged) {
          onCursor?.(doc.textBetween(0, selection.head, "\n").length);
          if (!selection.empty && onSelectText) {
            onSelectText(quoteMarkdown(doc, lastValue.current, selection.from, selection.to));
          }
        }
      },
    });
    view.current = editor;
    return () => {
      editor.destroy();
      view.current = null;
    };
  }, [initial]);
  useLayoutEffect(() => {
    const editor = view.current;
    if (!editor || !insertField) return;
    insertField.current = (token) =>
      applyCommand(
        editor,
        (active) => active.dispatch(active.state.tr.insertText(token).scrollIntoView()),
        false,
      );
    return () => {
      insertField.current = null;
    };
  }, [insertField]);
  useLayoutEffect(() => {
    view.current?.setProps({
      decorations: documentDecorations({ editors, resolveText }),
      attributes: {
        role: "textbox",
        "aria-label": label,
        "aria-multiline": "true",
        "data-placeholder": placeholder,
      },
    });
  }, [label, placeholder, editors, resolveText]);

  useLayoutEffect(() => {
    const editor = view.current;
    if (!editor || props.value === lastValue.current) return;
    // Replace the history on a remote revision. Undo must never revert another editor.
    const state = editorState(parseDocument(props.value));
    const pos = Math.min(state.doc.content.size, editor.state.selection.head);
    lastValue.current = props.value;
    editor.updateState(state);
    editor.dispatch(state.tr.setSelection(Selection.near(state.doc.resolve(pos))));
  }, [props.value]);

  return (
    <div className="group/document flex min-h-0 min-w-0 flex-1 flex-col">
      <DocumentToolbar
        status={status}
        dismissKeyboard={() => view.current?.dom.blur()}
        execute={(command) =>
          applyCommand(view.current, (editor) => command(editor.state, editor.dispatch, editor))
        }
      >
        <DocumentActions
          content={props.exportSource === undefined ? props.value : props.exportSource}
          insert={(text) =>
            applyCommand(view.current, (editor) =>
              editor.dispatch(
                editor.state.tr
                  .replaceSelection(new Slice(parseDocument(text).content, 0, 0))
                  .scrollIntoView(),
              ),
            )
          }
          embed={(visual) =>
            applyCommand(view.current, (editor) =>
              editor.dispatch(
                editor.state.tr.replaceSelectionWith(visualNode(visual)).scrollIntoView(),
              ),
            )
          }
        />
      </DocumentToolbar>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
        <div className="app-document mx-auto min-h-full max-w-3xl max-md:flex" ref={host} />
        {portals}
      </div>
    </div>
  );
}
