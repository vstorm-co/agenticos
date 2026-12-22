"use client";

import { useState } from "react";
import { Loader2, Search } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Alert,
  AlertDescription,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
} from "@/components/ui";
import { DIALOG_BODY, DIALOG_BROAD, DIALOG_COLUMN } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";

/** The frame both grouping dialogs share. It cannot be dismissed while it saves. */
export function GroupingDialogFrame({
  title,
  description,
  busy,
  onClose,
  children,
  footer,
}: {
  title: string;
  description: string;
  busy: boolean;
  onClose: () => void;
  children: React.ReactNode;
  footer: React.ReactNode;
}) {
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_BROAD)} dismissible={!busy}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "scrollbar-thin space-y-4")}>{children}</div>
        {footer}
      </DialogContent>
    </Dialog>
  );
}

/** Why the last preview or save did not happen. */
export function GroupingProblem({ error, outdated }: { error: string | null; outdated: boolean }) {
  const t = useTranslations("editions");
  if (!error && !outdated) return null;
  return (
    <Alert variant={error ? "destructive" : "default"}>
      <AlertDescription>{error ?? t("outdated")}</AlertDescription>
    </Alert>
  );
}

/** Cancel, and one next step: a preview until it is of what is on the screen, then Save. */
export function GroupingActions({
  current,
  hasPreview,
  busy,
  disabled = false,
  onClose,
  onPreview,
  onSave,
  children,
}: {
  current: boolean;
  hasPreview: boolean;
  busy: "preview" | "save" | null;
  /** Nothing to preview yet. */
  disabled?: boolean;
  onClose: () => void;
  onPreview: () => void;
  onSave: () => void;
  children?: React.ReactNode;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  return (
    <div className="shrink-0 space-y-2">
      {children}
      {current && <p className="text-muted-foreground text-xs">{t("liveNotice")}</p>}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy !== null} onClick={onClose}>
          {tc("cancel")}
        </Button>
        {hasPreview && !current && (
          // Kept in sight and off, so it is clear what the preview is for.
          <Button type="button" variant="outline" disabled>
            {tc("save")}
          </Button>
        )}
        <Button
          type="button"
          disabled={busy !== null || disabled}
          onClick={current ? onSave : onPreview}
        >
          {busy !== null && <Loader2 className="size-4 animate-spin" aria-hidden />}
          {current ? tc("save") : t(hasPreview ? "updatePreview" : "preview")}
        </Button>
      </DialogFooter>
    </div>
  );
}

/** Search by name and pick one: a file to add, or the document to add files to. */
export function NamePicker({
  label,
  disabled,
  asked,
  onAsk,
  items,
  isLoading,
  isError,
  onPick,
}: {
  label: string;
  disabled: boolean;
  /** The text `items` were found for; "" while nothing was asked. */
  asked: string;
  onAsk: (text: string) => void;
  items: { id: string; name: string; hint?: string }[];
  isLoading: boolean;
  isError: boolean;
  onPick: (id: string) => void;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  const [text, setText] = useState("");
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        // The form of a dialog may be inside another one's React tree.
        event.stopPropagation();
        onAsk(text.trim());
      }}
    >
      <div className="flex gap-2">
        <Input
          type="search"
          aria-label={label}
          placeholder={label}
          maxLength={255}
          value={text}
          disabled={disabled}
          onChange={(event) => setText(event.target.value)}
        />
        <Button
          type="submit"
          variant="outline"
          size="icon"
          className="shrink-0"
          aria-label={tc("search")}
          disabled={disabled || text.trim() === ""}
        >
          {isLoading ? (
            <Loader2 className="size-4 animate-spin" aria-hidden />
          ) : (
            <Search className="size-4" aria-hidden />
          )}
        </Button>
      </div>
      {asked !== "" && !isLoading && (isError || items.length === 0) && (
        <p className="text-muted-foreground text-xs" role="status">
          {t(isError ? "searchFailed" : "noMatch")}
        </p>
      )}
      {asked !== "" && items.length > 0 && (
        <ul className="divide-y rounded-xl border">
          {items.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                className="hover:bg-muted touch:min-h-11 flex w-full items-center gap-2 px-3 py-2 text-start text-sm"
                disabled={disabled}
                title={item.name}
                onClick={() => {
                  onPick(item.id);
                  setText("");
                  onAsk("");
                }}
              >
                <span className="truncate">{item.name}</span>
                {item.hint && (
                  <span className="text-muted-foreground ms-auto shrink-0 text-xs">
                    {item.hint}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}
