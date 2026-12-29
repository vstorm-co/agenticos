"use client";

import * as React from "react";

import { Button } from "./button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "./dialog";
import { Input } from "./input";
import { Label } from "./label";
import { useChanged } from "@/hooks/use-changed";
import { useTranslations } from "next-intl";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";

export interface ConfirmDialogProps {
  /** With a `trigger` the dialog keeps its own state; both are for a caller that opens it itself. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The button that asks. Confirming closes the dialog. */
  trigger?: React.ReactNode;
  title: string;
  description?: React.ReactNode;
  /** Shown between the description and the buttons, e.g. why a confirm was refused. */
  children?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Style the confirm button as destructive (red). */
  destructive?: boolean;
  /**
   * When set, the user must type this exact string (e.g. the org name or
   * "DELETE") to enable the confirm button - for high-stakes actions.
   */
  confirmText?: string;
  /** Show a busy state on the confirm button while the action runs. */
  loading?: boolean;
  onConfirm: () => void | Promise<void>;
}

/**
 * Reusable confirmation dialog for destructive / irreversible actions.
 * Optionally requires typing a phrase to confirm. Replaces ad-hoc one-click
 * deletes across KB / orgs / collections / account.
 */
export function ConfirmDialog({
  open: openedByCaller,
  onOpenChange,
  trigger,
  title,
  description,
  children,
  confirmLabel,
  cancelLabel,
  destructive,
  confirmText,
  loading,
  onConfirm,
}: ConfirmDialogProps) {
  const t = useTranslations("ui");
  const tCommon = useTranslations("common");
  // Resolved in the body, not as a default parameter: the translator is declared here,
  // and a default cannot reach a value that does not exist yet.
  const confirmWords = confirmLabel ?? tCommon("confirm");
  const cancelWords = cancelLabel ?? t("cancel");
  const [ownOpen, setOwnOpen] = React.useState(false);
  const open = openedByCaller ?? ownOpen;
  const setOpen = onOpenChange ?? setOwnOpen;
  const [typed, setTyped] = React.useState("");

  // Cleared as the dialog closes, during render rather than in an effect: an
  // effect commits the typed value once more before clearing it.
  if (useChanged(open) && !open) setTyped("");

  const canConfirm = !loading && (!confirmText || typed.trim() === confirmText);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {trigger && <DialogTrigger asChild>{trigger}</DialogTrigger>}
      <DialogContent dismissible={!loading} className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>

        {children}

        {confirmText && (
          <div className="space-y-2">
            <Label
              htmlFor="confirm-phrase"
              className="text-muted-foreground block text-xs leading-6 [overflow-wrap:anywhere]"
            >
              {t.rich("typeToConfirm", {
                phrase: confirmText,
                mono: (chunks) => (
                  <span className="bg-muted text-foreground rounded px-1 py-0.5 font-mono font-semibold">
                    {chunks}
                  </span>
                ),
              })}
            </Label>
            <Input
              id="confirm-phrase"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              data-initial-focus
            />
          </div>
        )}

        <DialogFooter className={confirmText ? "max-md:flex-col" : undefined}>
          <Button variant="outline" onClick={() => setOpen(false)} disabled={loading}>
            {cancelWords}
          </Button>
          <Button
            variant={destructive ? "destructive" : "default"}
            loading={loading}
            disabled={!canConfirm}
            onClick={() => {
              if (trigger) setOpen(false);
              void onConfirm();
            }}
          >
            {confirmWords}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
