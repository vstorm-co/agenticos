"use client";

import { CircleCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import { Input, Label } from "@/components/ui";
import type { DropboxHeld } from "@/hooks/use-dropbox-hold";

/**
 * The state of the Add dialog once Dropbox has authorized the app.
 *
 * The grant is on the server, so the app key is shown for reference and the app
 * secret is not shown at all: its field is an empty, disabled one that says where it is.
 * What is left to do is name the credential and save it, or cancel, which discards the
 * grant and has Dropbox revoke it.
 */
export function DropboxAuthorized({ held }: { held: DropboxHeld }) {
  const t = useTranslations("vault");
  return (
    <div className="space-y-3 rounded-lg border p-3">
      <p className="flex items-center gap-2 text-sm font-medium">
        <CircleCheck className="size-4 text-green-600" aria-hidden />
        {t("dropboxAuthorizedTitle")}
      </p>
      <p className="text-muted-foreground text-xs">{t("dropboxAuthorizedBody")}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="dropbox-held-app-key">{t("dropboxAppKey")}</Label>
          <Input id="dropbox-held-app-key" readOnly value={held.app_key} />
        </div>
        <div className="space-y-2">
          <Label htmlFor="dropbox-held-app-secret">{t("dropboxAppSecret")}</Label>
          <Input
            id="dropbox-held-app-secret"
            disabled
            value=""
            placeholder={t("dropboxAppSecretKept")}
          />
        </div>
      </div>
    </div>
  );
}
