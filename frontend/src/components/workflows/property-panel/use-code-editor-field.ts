import {
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
  type RefObject,
  type SyntheticEvent,
} from "react";

import { scrollWithin } from "@/lib/scroll-within";
import {
  type CodeLanguage,
  type Edit,
  argKeyAt,
  completeArg,
  erasePair,
  indent,
  matchingBracket,
  newline,
  typePair,
} from "@/lib/workflows/code-editing";

export type OfferedArgument = { key: string; edit: Edit };

/** Manages edits and caret-driven features for one textarea. */
export function useCodeEditorField({
  area,
  argKeys,
  expanded,
  language,
  onChange,
  value,
}: {
  area: RefObject<HTMLTextAreaElement | null>;
  argKeys: readonly string[];
  expanded: boolean;
  language: CodeLanguage;
  onChange: (value: string) => void;
  value: string;
}) {
  const suggestions = useRef<HTMLUListElement>(null);
  const pending = useRef<{ start: number; end: number } | null>(null);
  const [released, setReleased] = useState(false);
  const [caret, setCaret] = useState<number | null>(null);
  const [activeKey, setActiveKey] = useState<string | null>(null);

  const typing = caret === null ? null : argKeyAt(value, caret, language);
  const pair = caret === null ? null : matchingBracket(value, caret);
  // Each key carries the edit that completes it at the current caret.
  const offered: OfferedArgument[] =
    typing === null || caret === null
      ? []
      : argKeys
          .filter((key) => key.startsWith(typing.prefix) && key !== typing.prefix)
          .map((key) => ({ key, edit: completeArg(value, caret, typing, key) }));
  const active = Math.max(
    0,
    offered.findIndex(({ key }) => key === activeKey),
  );

  useLayoutEffect(() => {
    const target = pending.current;
    if (target === null || area.current === null) return;
    area.current.setSelectionRange(target.start, target.end);
    pending.current = null;
  }, [area, value]);

  const apply = (edit: Edit) => {
    setCaret(edit.end);
    if (edit.text === value) {
      // Stepping over a closer changes no text, so no render will place the caret.
      area.current?.setSelectionRange(edit.start, edit.end);
      return;
    }
    pending.current = { start: edit.start, end: edit.end };
    onChange(edit.text);
  };

  const pick = (edit: Edit) => {
    apply(edit);
    setActiveKey(null);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    const { selectionStart: start, selectionEnd: end } = event.currentTarget;
    const edit: Edit = { text: value, start, end };
    if (offered.length > 0 && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (active + step + offered.length) % offered.length;
      setActiveKey(offered[next]?.key ?? null);
      const option = expanded ? suggestions.current?.children[next] : undefined;
      if (option instanceof HTMLElement) scrollWithin(option, "nearest", "instant");
      return;
    }
    const chosen = offered[active];
    if (chosen && (event.key === "Enter" || event.key === "Tab")) {
      event.preventDefault();
      pick(chosen.edit);
      return;
    }
    // Give the next Tab back to browser focus navigation.
    if (event.key === "Escape") {
      setReleased(true);
      setCaret(null);
      setActiveKey(null);
      return;
    }
    if (event.key === "Tab" && !released && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      apply(indent(edit, language, event.shiftKey));
      return;
    }
    setReleased(false);
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const next =
      event.key === "Enter"
        ? newline(edit, language)
        : event.key === "Backspace"
          ? erasePair(edit)
          : event.key.length === 1
            ? typePair(edit, event.key)
            : null;
    if (next === null) return;
    event.preventDefault();
    apply(next);
  };

  return {
    active,
    apply,
    offered,
    pair,
    pick,
    suggestions,
    onKeyDown,
    onBlur: () => {
      setCaret(null);
      setActiveKey(null);
    },
    onChange: (event: ChangeEvent<HTMLTextAreaElement>) => {
      setCaret(event.target.selectionEnd);
      onChange(event.target.value);
    },
    onSelect: (event: SyntheticEvent<HTMLTextAreaElement>) =>
      setCaret(event.currentTarget.selectionEnd),
  };
}
