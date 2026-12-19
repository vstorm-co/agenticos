import { useId, type ReactElement, type ReactNode, type RefObject } from "react";
import { useTranslations } from "next-intl";

import { NativeSelect } from "@/components/ui/native-select";
import { cn } from "@/lib/utils";
import type { CodeLanguage, Edit } from "@/lib/workflows/code-editing";

import { CodeEditorInput } from "./code-editor-input";
import { useCodeEditorField, type OfferedArgument } from "./use-code-editor-field";

export type CodeEditorProps = {
  id: string;
  language: CodeLanguage;
  value: string;
  onChange: (next: string) => void;
  label: string;
  placeholder?: string;
  disabled?: boolean;
  actionCalls?: readonly ReactElement[];
  /** Keep room for the action setup shown above the script. */
  compact?: boolean;
  /** The keys of the bound `args`, offered as a key is typed. */
  argKeys: readonly string[];
};

export function CodeEditorField({
  id,
  language,
  value,
  onChange,
  label,
  placeholder,
  disabled,
  argKeys,
  actionCalls,
  compact = false,
  area,
  underlay,
  highlighted,
}: CodeEditorProps & {
  area: RefObject<HTMLTextAreaElement | null>;
  underlay: RefObject<HTMLPreElement | null>;
  highlighted: ReactNode;
}) {
  const t = useTranslations("workflows");
  const listId = useId();
  const editor = useCodeEditorField({ area, argKeys, language, onChange, value });
  const open = editor.offered.length > 0;

  const insertCall = (call: string) => {
    const target = area.current;
    if (!target || !call) return;
    const { selectionStart: start, selectionEnd: end } = target;
    const replacement = call.indexOf("...");
    const cursor = start + (replacement >= 0 ? replacement : call.length);
    target.focus();
    editor.apply({
      text: value.slice(0, start) + call + value.slice(end),
      start: cursor,
      end: cursor + (replacement >= 0 ? 3 : 0),
    });
  };

  return (
    <div className="space-y-1.5">
      <CodeEditorInput
        area={area}
        underlay={underlay}
        highlighted={highlighted}
        pair={editor.pair}
        value={value}
        compact={compact}
        disabled={disabled}
        textareaProps={{
          id,
          placeholder,
          "aria-label": label,
          "aria-controls": open ? listId : undefined,
          "aria-activedescendant": open ? `${listId}-${editor.active}` : undefined,
          onChange: editor.onChange,
          onSelect: disabled ? undefined : editor.onSelect,
          onKeyDown: disabled ? undefined : editor.onKeyDown,
          onBlur: editor.onBlur,
        }}
      />
      {open && (
        <ArgumentSuggestions
          id={listId}
          label={t("codeArgKeys")}
          offered={editor.offered}
          active={editor.active}
          pick={editor.pick}
        />
      )}
      {actionCalls && actionCalls.length > 0 && (
        <NativeSelect
          aria-label={t("pythonInsertCall")}
          value=""
          disabled={disabled}
          onChange={(event) => insertCall(event.target.value)}
        >
          <option value="">{t("pythonInsertCall")}</option>
          {actionCalls}
        </NativeSelect>
      )}
      <p className="text-muted-foreground text-xs">{t("codeKeysHint")}</p>
    </div>
  );
}

function ArgumentSuggestions({
  id,
  label,
  offered,
  active,
  pick,
}: {
  id: string;
  label: string;
  offered: readonly OfferedArgument[];
  active: number;
  pick: (edit: Edit) => void;
}) {
  return (
    <ul
      id={id}
      role="listbox"
      aria-label={label}
      className="border-border bg-popover flex flex-wrap gap-1 rounded-md border p-1"
    >
      {offered.map(({ key, edit }, index) => (
        <li
          key={key}
          id={`${id}-${index}`}
          role="option"
          aria-selected={index === active}
          className={cn(
            "cursor-pointer rounded px-2 py-0.5 font-mono text-xs",
            index === active ? "bg-accent text-accent-foreground" : "text-muted-foreground",
          )}
          // Before the textarea blurs, so the caret the key completes at is kept.
          onMouseDown={(event) => {
            event.preventDefault();
            pick(edit);
          }}
        >
          {key}
        </li>
      ))}
    </ul>
  );
}
