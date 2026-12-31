"use client";

import { useCallback, useId, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { Pencil } from "lucide-react";
import { useTranslations } from "next-intl";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { useJustSaved } from "@/hooks/use-just-saved";
import { Input } from "./input";
import { SavedTick } from "./saved-tick";

interface InlineRenameProps {
  /** The name as the server holds it. */
  value: string;
  /** The server's own limit, so a longer name is not typed only to be refused. */
  maxLength: number;
  /** Saves the trimmed name; a rejection is shown under the field, which stays open. */
  onRename: (name: string) => Promise<unknown>;
  /** Opened from outside too, by a menu's "Rename"; uncontrolled when left out. */
  editing?: boolean;
  onEditingChange?: (editing: boolean) => void;
  /**
   * The field while it is open. A menu that opens it holds focus until it has
   * closed, so the menu hands focus to the field through this.
   */
  fieldRef?: RefObject<HTMLInputElement | null>;
  className?: string;
}

/**
 * A name its editor changes where it is shown. Clicking the name (a wash and a
 * text cursor mark it, a pencil where there is no hover) opens it as a field: Enter or leaving the field saves, Escape puts
 * it back. A refusal from the server - a name already taken, an empty one - stays
 * under the field with the attempt in it, rather than in a toast.
 *
 * Callers render it only for who may rename; anyone else gets the name as text.
 * Phrasing content only, so it can sit inside a heading.
 */
export function InlineRename({
  value,
  maxLength,
  onRename,
  editing: controlled,
  onEditingChange,
  fieldRef,
  className,
}: InlineRenameProps) {
  const common = useTranslations("common");
  const hint = useId();
  const errors = useTranslations("errors");
  const [own, setOwn] = useState(false);
  const editing = controlled ?? own;
  const setEditing = (next: boolean) => {
    setOwn(next);
    onEditingChange?.(next);
  };
  const [draft, setDraft] = useState(value);
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const saved = useJustSaved(saving, failure !== null);
  // Set once Escape or a save has closed the field: a focused field that is
  // removed can still report a blur, which must not save a second time.
  const closed = useRef(false);
  // The whole name is selected when the field opens, not on every focus: back
  // in the field after a refusal, typing goes on from the attempt.
  const attachField = useCallback(
    (node: HTMLInputElement | null) => {
      node?.select();
      if (fieldRef) fieldRef.current = node;
    },
    [fieldRef],
  );
  // Opened from outside, the field starts from the name as it is now.
  const [opened, setOpened] = useState(editing);
  if (editing !== opened) {
    setOpened(editing);
    if (editing) {
      setDraft(value);
      setFailure(null);
    }
  }

  const close = () => {
    closed.current = true;
    setFailure(null);
    setEditing(false);
  };
  async function save() {
    const name = draft.trim();
    if (name === value) {
      close();
      return;
    }
    setSaving(true);
    setFailure(null);
    try {
      await onRename(name);
      close();
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
    } finally {
      setSaving(false);
    }
  }
  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      void save();
    } else if (event.key === "Escape") {
      // The field's own Escape, not the page's or a dialog's around it.
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  }

  if (!editing) {
    // The name itself is the button, so a heading holding it is still named by
    // the name alone; what the button does is its description.
    return (
      <>
        {/* The negative margin lets the hover wash bleed past the text, so the
            box is 0.5rem wider than the room it is laid out in; capped at
            `max-w-full` it ellipsised a title that fitted. */}
        <button
          type="button"
          aria-describedby={hint}
          title={common("rename")}
          className={cn(
            "hover:bg-foreground/5 focus-visible:outline-ring -mx-1 inline-flex max-w-[calc(100%+0.5rem)] min-w-0 cursor-text items-center gap-2 rounded-md px-1 text-left focus-visible:outline-2",
            className,
          )}
          onClick={() => {
            setDraft(value);
            setFailure(null);
            setEditing(true);
          }}
        >
          <span className="min-w-0 truncate">{value}</span>
          <Pencil
            aria-hidden
            // Not drawn where a pointer hovers: an unseen icon held a gap after every name.
            className="text-muted-foreground touch:block hidden size-3.5 shrink-0"
          />
        </button>
        {saved && <SavedTick saved className="ms-1 self-center" />}
        <span id={hint} hidden>
          {common("rename")}
        </span>
      </>
    );
  }
  return (
    <span className={cn("inline-flex w-full max-w-md min-w-0 flex-col gap-1", className)}>
      <Input
        aria-label={common("renameNamed", { name: value })}
        aria-invalid={failure !== null || undefined}
        autoFocus
        ref={attachField}
        onFocus={() => {
          closed.current = false;
        }}
        value={draft}
        maxLength={maxLength}
        readOnly={saving}
        onChange={(event) => {
          setDraft(event.target.value);
          setFailure(null);
        }}
        onKeyDown={onKeyDown}
        // Leaving the field saves, as Enter does - unless the server just refused
        // this name: the refusal stays in front of the person until they change it.
        onBlur={() => {
          if (!closed.current && !saving && failure === null) void save();
        }}
        className="touch:min-h-0 h-auto min-h-0 px-1.5 py-0.5 font-[inherit] text-[length:inherit] leading-[inherit] max-md:min-h-0 md:text-[length:inherit]"
      />
      {failure !== null && (
        <span role="alert" className="text-destructive-ink text-xs font-normal">
          {failure}
        </span>
      )}
    </span>
  );
}
