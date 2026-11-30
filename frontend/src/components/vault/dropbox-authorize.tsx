"use client";

import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, Input, Label } from "@/components/ui";
import { useCopyToClipboard, usePermissions } from "@/hooks";
import { useDropboxAuthorize, type DropboxAuthorizeFields } from "@/hooks/use-dropbox-authorize";
import { getErrorMessage } from "@/lib/api-error";
import { saveDropboxDraft } from "@/lib/dropbox-draft";
import { useAuthStore, useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

/** Dropbox's own minimum for an app secret is longer; this is what the backend takes. */
const MIN_APP_SECRET = 8;

interface DropboxAuthorizeProps {
  fields: DropboxAuthorizeFields;
  disabled?: boolean;
  /** Why the last authorization failed, shown beside the button until the person acts. */
  error?: string | null;
  /** Called when the person starts authorizing, so the page can forget the last failure. */
  onStart?: () => void;
}

/**
 * Authorize a new Dropbox credential at Dropbox, beside the form that pastes a token.
 *
 * Shows the address to register on the app first - Dropbox redirects only to an
 * address registered exactly, and shows its own error page otherwise - and says so
 * when Dropbox will not take it. The button needs the app key, the app secret and
 * a name, and leaves for Dropbox: the credential is stored when the person comes
 * back. Hidden from anyone who cannot add a credential.
 */
export function DropboxAuthorize({
  fields,
  disabled = false,
  error = null,
  onStart,
}: DropboxAuthorizeProps) {
  const t = useTranslations("vault");
  const tErrors = useTranslations("errors");
  const { can } = usePermissions();
  const { redirect, start } = useDropboxAuthorize({ redirectUri: true });
  const { copy, copied } = useCopyToClipboard();
  if (!can(Perm.secretsEdit)) return null;

  const ready =
    /^[A-Za-z0-9]{1,64}$/.test(fields.app_key) &&
    fields.app_secret.length >= MIN_APP_SECRET &&
    fields.name.trim() !== "";

  return (
    <div className="space-y-3 rounded-lg border p-3">
      <p className="text-muted-foreground text-xs">{t("dropboxAuthorizeHelp")}</p>
      {redirect && (
        <div className="space-y-2">
          <Label htmlFor="dropbox-redirect-uri">{t("dropboxRedirectUri")}</Label>
          <div className="flex gap-2">
            <Input
              id="dropbox-redirect-uri"
              readOnly
              value={redirect.redirect_uri}
              className="font-mono text-xs"
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              aria-label={t("dropboxRedirectUriCopy")}
              onClick={() => void copy(redirect.redirect_uri)}
            >
              {copied ? <Check className="size-4" /> : <Copy className="size-4" />}
            </Button>
          </div>
          <p className="text-muted-foreground text-xs">{t("dropboxRedirectUriHelp")}</p>
          {!redirect.accepted_by_dropbox && (
            <p role="alert" className="text-destructive text-xs">
              {t("dropboxRedirectUriHttp")}
            </p>
          )}
        </div>
      )}
      <Button
        type="button"
        variant="outline"
        loading={start.isPending}
        disabled={disabled || !ready}
        onClick={() => {
          onStart?.();
          // What is not secret is kept in this tab, so a failed return can reopen the
          // dialog as it was; the app secret is not part of it.
          saveDropboxDraft(
            {
              name: fields.name,
              description: fields.description,
              visibility: fields.visibility,
              app_key: fields.app_key,
            },
            {
              userId: useAuthStore.getState().user?.id ?? null,
              orgId: useOrgStore.getState().activeOrgId,
            },
          );
          start.mutate(fields, {
            onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
          });
        }}
      >
        {t("dropboxAuthorize")}
      </Button>
      {error !== null && (
        <p role="alert" className="text-destructive text-xs">
          {error}
        </p>
      )}
      {!ready && <p className="text-muted-foreground text-xs">{t("dropboxAuthorizeNeeds")}</p>}
    </div>
  );
}
