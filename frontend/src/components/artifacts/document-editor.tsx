"use client";

import { useTranslations } from "next-intl";
import { Slice } from "prosemirror-model";
import { Selection } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import {
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactPortal,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";

import { ViewportVisualFrame } from "@/components/chat/viewport-visual-frame";
import { EntityAvatar } from "@/components/ui";
import { EditableFile, InsertFile } from "./app-file";
import { appFile, type AppFile } from "@/types/app-file";
import { DocumentActions } from "./document-actions";
import { documentDecorations, type DocumentOverlays } from "./document-decorations";
import { editorState, formatStatus } from "./document-format";
import {
  asMarkdown,
  parseDocument,
  quoteMarkdown,
  snapshotOf,
  visualNode,
  attachmentNode,
} from "./document-markdown";
import { DocumentToolbar } from "./document-toolbar";

import "prosemirror-view/style/prosemirror.css";
import "./document-editor.css";

interface Props extends Omit<DocumentOverlays, "anchors"> {
  previewing?: boolean;
  threads?: readonly { id: string; quote: string; author: string; author_id: string | null }[];
  onOpenThread?: (id: string) => void;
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
  const review = useTranslations("appWorkspace");
  const host = useRef<HTMLDivElement>(null);
  const gutter = useRef<HTMLDivElement>(null);
  const { threads, selectedThread, previewing } = props;
  const anchors = useMemo(
    () =>
      threads?.map(({ id, quote }) => {
        const doc = parseDocument(quote);
        return { id, text: doc.textBetween(0, doc.content.size, "\n") };
      }),
    [threads],
  );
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
        attachment(node, editor, getPos) {
          const file = appFile.parse(JSON.parse(node.attrs.snapshot));
          const dom = document.createElement("figure");
          function change(next?: AppFile) {
            const pos = editor.isDestroyed ? undefined : getPos();
            if (pos !== undefined && editor.state.doc.nodeAt(pos) === node) {
              const tr = editor.state.tr;
              const end = pos + node.nodeSize;
              editor.dispatch(
                next ? tr.replaceWith(pos, end, attachmentNode(next)) : tr.delete(pos, end),
              );
            }
          }
          const portal = createPortal(
            <EditableFile file={file} change={change} remove={() => change()} />,
            dom,
          );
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
      editable: () => !previewing,
      decorations: documentDecorations({ editors, resolveText, anchors, selectedThread }),
      attributes: {
        role: "textbox",
        "aria-label": label,
        "aria-readonly": String(!!previewing),
        "aria-multiline": "true",
        "data-placeholder": placeholder,
      },
    });
  }, [label, placeholder, editors, resolveText, anchors, selectedThread, previewing]);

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

  // Keep the clickable avatars outside contenteditable. Their positions follow
  // wrapping, resized embeds and the drawer without moving the caret or prose.
  useLayoutEffect(() => {
    const root = host.current;
    const rail = gutter.current;
    if (!root || !rail) return;
    function align(content: HTMLElement, margin: HTMLElement) {
      const top = content.getBoundingClientRect().top;
      const pins = new Map(
        Array.from(
          content.querySelectorAll<HTMLElement>("[data-thread-anchor]"),
          (pin) => [pin.dataset.threadAnchor, pin.getBoundingClientRect().top - top] as const,
        ),
      );
      const buttons = Array.from(margin.querySelectorAll("button")).map((button) => ({
        button,
        y: pins.get(button.dataset.thread),
      }));
      let bottom = 0;
      for (const { button, y } of buttons.sort((a, b) => (a.y ?? 0) - (b.y ?? 0))) {
        button.hidden = y === undefined;
        if (y === undefined) continue;
        const position = Math.max(y - 4, bottom);
        button.style.top = position + "px";
        bottom = position + 34;
      }
    }
    align(root, rail);
    const observer = new ResizeObserver(() => align(root, rail));
    observer.observe(root);
    return () => observer.disconnect();
  }, [anchors, props.value, resolveText, selectedThread]);

  return (
    <div data-preview={previewing} className="group/document flex min-h-0 min-w-0 flex-1 flex-col">
      {!previewing && (
        <DocumentToolbar
          status={status}
          dismissKeyboard={() => view.current?.dom.blur()}
          execute={(command) =>
            applyCommand(view.current, (editor) => command(editor.state, editor.dispatch, editor))
          }
        >
          <InsertFile
            onInsert={(file) =>
              applyCommand(view.current, (editor) =>
                editor.dispatch(
                  editor.state.tr.replaceSelectionWith(attachmentNode(file)).scrollIntoView(),
                ),
              )
            }
          />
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
      )}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
        <div className="relative mx-auto min-h-full max-w-[50rem]">
          <div className="app-document min-h-full max-md:flex" ref={host} />
          {!!threads?.length && (
            <div ref={gutter} className="absolute inset-y-0 end-1 w-9">
              {threads.map((thread) => {
                const name = thread.author || review("anonymous");
                return (
                  <button
                    type="button"
                    key={thread.id}
                    data-thread={thread.id}
                    aria-label={[review("comments"), name, thread.quote].join(" · ")}
                    title={name}
                    aria-pressed={thread.id === selectedThread}
                    className="bg-background ring-background absolute rounded-full p-0.5 shadow-sm ring-2 hover:scale-110 active:scale-95 aria-pressed:ring-amber-400 motion-safe:transition-[scale,top,box-shadow] motion-safe:duration-200"
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => props.onOpenThread?.(thread.id)}
                  >
                    <EntityAvatar
                      size="sm"
                      name={name}
                      seed={thread.author_id ?? thread.id}
                      ariaHidden
                      imageSrc={
                        thread.author_id ? "/api/users/avatar/" + thread.author_id : undefined
                      }
                    />
                  </button>
                );
              })}
            </div>
          )}
        </div>
        {portals}
      </div>
    </div>
  );
}
