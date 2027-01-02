"use client";

import { useState } from "react";
import { useOnboardingStore } from "@/stores/onboarding-store";
import { Code2, FileText, Plus, Presentation } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
} from "@/components/ui";
import { useCreateAppDraft } from "@/hooks/use-create-app-draft";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { ROUTES } from "@/lib/constants";
import { getErrorMessage } from "@/lib/api-error";

const kinds = [
  ["document", FileText],
  ["slides", Presentation],
  ["html", Code2],
] as const;

export function CreateApp() {
  const t = useTranslations("appWorkspace");
  const errors = useTranslations("errors");
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<(typeof kinds)[number][0]>("document");
  const create = useCreateAppDraft();
  const router = useConsoleRouter();
  async function submit() {
    const name = title.trim() || t(kind);
    try {
      const content =
        kind === "slides"
          ? (await import("./slide-format")).createDeck(name)
          : kind === "html"
            ? "<!doctype html>\n<html>\n  <body>\n    <h1></h1>\n  </body>\n</html>"
            : "";
      const result = await create.mutateAsync({
        title: name,
        media_type: kind === "document" ? "text/markdown" : "text/html",
        content,
      });
      // The standalone editor has no dashboard coach. Finish before leaving its layout.
      const walk = useOnboardingStore.getState();
      if (walk.isOpen && walk.mode === "flow" && walk.flowId === "create-app") walk.close();
      setOpen(false);
      router.push(ROUTES.ARTIFACT_DETAIL(result.id));
    } catch (error) {
      toast.error(getErrorMessage(error, errors));
    }
  }
  return (
    <>
      <Button size="sm" data-phone-create data-tour="app-create" onClick={() => setOpen(true)}>
        <Plus aria-hidden />
        <span className="max-md:sr-only">{t("create")}</span>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent mobilePresentation="sheet" className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t("create")}</DialogTitle>
            <DialogDescription>{t("private")}</DialogDescription>
          </DialogHeader>
          <form
            className="space-y-6"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <div className="space-y-6" data-tour="app-create-fields">
              <div className="grid grid-cols-3 gap-2">
                {kinds.map(([key, Icon]) => (
                  <button
                    type="button"
                    className="border-border text-muted-foreground hover:bg-muted aria-pressed:border-foreground aria-pressed:text-foreground aria-pressed:bg-muted flex flex-col items-center gap-3 rounded-xl border py-6 text-xs font-medium"
                    key={key}
                    aria-pressed={kind === key}
                    onClick={() => setKind(key)}
                  >
                    <Icon aria-hidden className="size-6" />
                    {t(key)}
                  </button>
                ))}
              </div>
              <div className="space-y-2">
                <Label htmlFor="app-title">{t("title")}</Label>
                <Input
                  id="app-title"
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  placeholder={t(kind)}
                  maxLength={200}
                />
              </div>
            </div>
            <Button
              className="w-full"
              data-tour="app-create-submit"
              disabled={create.isPending}
              type="submit"
            >
              {t("create")}
            </Button>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
