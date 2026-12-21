import { baseKeymap, lift, setBlockType, toggleMark, wrapIn } from "prosemirror-commands";
import { history, redo, undo } from "prosemirror-history";
import {
  inputRules,
  textblockTypeInputRule,
  undoInputRule,
  wrappingInputRule,
} from "prosemirror-inputrules";
import { keymap } from "prosemirror-keymap";
import { liftListItem, splitListItem, wrapInList } from "prosemirror-schema-list";
import { EditorState, type Command } from "prosemirror-state";
import type { Node as DocNode } from "prosemirror-model";

import { documentSchema as schema } from "./document-markdown";

const { strong, em, code } = schema.marks;
const { heading, paragraph, bullet_list, ordered_list, list_item, blockquote } = schema.nodes;

export const commands = {
  bold: toggleMark(strong),
  italic: toggleMark(em),
  code: toggleMark(code),
  quote: wrapIn(blockquote),
  bullets: wrapInList(bullet_list),
  numbers: wrapInList(ordered_list),
  undo,
  redo,
};

export function blockStyle(level: number): Command {
  return level ? setBlockType(heading, { level }) : setBlockType(paragraph);
}

export function formatStatus(state: EditorState) {
  const { $from, from, to, empty } = state.selection;
  const marks = state.storedMarks || $from.marks();
  const active = (mark: typeof strong) =>
    empty ? !!mark.isInSet(marks) : state.doc.rangeHasMark(from, to, mark);
  const inside = (type: typeof heading) => {
    for (let i = $from.depth; i > 0; i--) if ($from.node(i).type === type) return true;
    return false;
  };
  return {
    level: $from.parent.type === heading ? Number($from.parent.attrs.level) : 0,
    bold: active(strong),
    italic: active(em),
    code: active(code),
    quote: inside(blockquote),
    bullets: inside(bullet_list),
    numbers: inside(ordered_list),
    undo: undo(state),
    redo: redo(state),
  };
}

export function commandFor(name: keyof typeof commands, active: boolean): Command {
  if (active && name === "quote") return lift;
  if (active && (name === "bullets" || name === "numbers")) return liftListItem(list_item);
  return commands[name];
}

export function editorState(doc: DocNode): EditorState {
  return EditorState.create({
    doc,
    plugins: [
      history(),
      inputRules({
        rules: [
          textblockTypeInputRule(/^(#{1,6})\s$/, heading, (match) => ({ level: match[1]?.length })),
          wrappingInputRule(/^[-+*]\s$/, bullet_list),
          wrappingInputRule(/^1\.\s$/, ordered_list),
          wrappingInputRule(/^>\s$/, blockquote),
        ],
      }),
      keymap({
        "Mod-b": commands.bold,
        "Mod-i": commands.italic,
        "Mod-z": undo,
        "Mod-y": redo,
        "Mod-Shift-z": redo,
        Enter: splitListItem(list_item),
        Backspace: undoInputRule,
      }),
      keymap(baseKeymap),
    ],
  });
}
