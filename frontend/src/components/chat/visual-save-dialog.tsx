"use client";

import { useTranslations } from "next-intl";
import { useState, type RefObject } from "react";
import { toast } from "sonner";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
} from "@/components/ui";
import { usePublishVisual } from "@/hooks/use-publish-visual";
import { submitFailure } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { rememberSavedVisual } from "@/stores/visual-stream-store";
import { visualToastOptions } from "./visual-actions";

interface VisualSaveDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  conversationId: string;
  visualId: string;
  title: string;
  /** The app an earlier version of this visual was saved as, which this updates. */
  updates: string | null;
  workspaceRef?: RefObject<HTMLDivElement | null>;
}

/**
 * Save a visual as an app, asking only for its title.
 *
 * Enter is enough. A new app gets a name the server makes from the title, one
 * the agent has no app under yet; a visual saved before updates that app under
 * its own name, which is how a revision updates the page it was shared as.
 */
export function VisualSaveDialog({
  open,
  onOpenChange,
  conversationId,
  visualId,
  title: initialTitle,
  updates,
  workspaceRef,
}: VisualSaveDialogProps) {
  const t = useTranslations("chat.visuals");
  const tErrors = useTranslations("errors");
  const publish = usePublishVisual();
  const router = useRouter();
  const [title, setTitle] = useState(initialTitle);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});

  async function save() {
    if (publish.isPending || title.trim() === "") return;
    try {
      const app = await publish.mutateAsync({
        conversationId,
        visualId,
        data: { name: updates ?? undefined, title: title.trim() },
      });
      rememberSavedVisual(visualId, {
        artifactId: app.artifact_id,
        name: app.name,
        version: app.version,
        url: app.url,
      });
      toast.success(
        app.unchanged ? t("savedUnchanged") : t("savedToast", { version: app.version }),
        {
          ...visualToastOptions(workspaceRef?.current),
          action: { label: t("openApp"), onClick: () => router.push(app.url) },
        },
      );
      onOpenChange(false);
    } catch (error) {
      const failure = submitFailure(error, { fields: ["title"] }, tErrors);
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast, visualToastOptions(workspaceRef?.current));
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!publish.isPending) onOpenChange(next);
      }}
    >
      <DialogContent className={DIALOG_CONFIRM} dismissible={!publish.isPending}>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
          className="flex flex-col gap-4"
        >
          <DialogHeader>
            <DialogTitle>{updates ? t("updateApp") : t("saveToApps")}</DialogTitle>
            <DialogDescription>{t("saveDescription")}</DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-2">
            <Label htmlFor="visual-app-title">{t("saveTitleLabel")}</Label>
            <Input
              disabled={publish.isPending}
              id="visual-app-title"
              value={title}
              maxLength={200}
              data-initial-focus
              onChange={(event) => {
                setTitle(event.target.value);
                setErrors({});
              }}
              aria-invalid={Boolean(errors.title)}
            />
            {errors.title && <p className="text-destructive-ink text-xs">{errors.title}</p>}
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              disabled={publish.isPending}
              onClick={() => onOpenChange(false)}
            >
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={publish.isPending || title.trim() === ""}>
              {publish.isPending ? t("saving") : t("save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
