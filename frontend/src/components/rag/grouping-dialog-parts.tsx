"use client";

import { Spinner } from "@/components/ui/spinner";
import { useState } from "react";
import { Search } from "lucide-react";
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
export function GroupingProblem({
  error,
  outdated,
  onRetry,
}: {
  error: string | null;
  outdated: boolean;
  /** Ask again about what is on the screen: what went wrong may be over. */
  onRetry: () => void;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  if (!error && !outdated) return null;
  return (
    <Alert variant={error ? "destructive" : "default"}>
      <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
        {error ?? t("outdated")}
        {error && (
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            {tc("retry")}
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

/** Cancel, and one next step: a check, where one has to be asked for, and then Save. */
export function GroupingActions({
  current,
  checking,
  saving,
  onClose,
  onCheck,
  checkDisabled = false,
  onSave,
  children,
}: {
  /** Whether what is on the screen was checked, so that it can be saved. */
  current: boolean;
  checking: boolean;
  saving: boolean;
  onClose: () => void;
  /** Ask for the first check. Without it, every edit is checked by itself. */
  onCheck?: () => void;
  checkDisabled?: boolean;
  onSave: () => void;
  children?: React.ReactNode;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  const working = checking || saving;
  return (
    <div className="shrink-0 space-y-2">
      {children}
      {current && <p className="text-muted-foreground text-xs">{t("liveNotice")}</p>}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={saving} onClick={onClose}>
          {tc("cancel")}
        </Button>
        {onCheck ? (
          <Button type="button" disabled={working || checkDisabled} onClick={onCheck}>
            {working && <Spinner className="size-4" aria-hidden />}
            {t("preview")}
          </Button>
        ) : (
          <Button type="button" disabled={working || !current} onClick={onSave}>
            {working && <Spinner className="size-4" aria-hidden />}
            {tc("save")}
          </Button>
        )}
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
            <Spinner className="size-4" aria-hidden />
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
