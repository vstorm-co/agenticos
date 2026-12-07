"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { ScopePicker, useScopeChoice } from "@/components/settings/scope-picker";
import { SecretRevealField } from "@/components/triggers/secret-reveal-field";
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { ApiKeyCreateInput, ApiKeyCreated, ApiKeyScopeCatalog } from "@/types/api-keys";

/** How long a new key lives. `never` is a choice, not a default. */
const EXPIRIES = { "30": 30, "90": 90, "365": 365, never: null } as const;
type Expiry = keyof typeof EXPIRIES;

interface CreateApiKeyDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  catalog: ApiKeyScopeCatalog;
  onCreate: (input: ApiKeyCreateInput) => Promise<ApiKeyCreated>;
  busy: boolean;
}

function expiresAt(choice: Expiry): string | null {
  const days = EXPIRIES[choice];
  return days === null ? null : new Date(Date.now() + days * 86_400_000).toISOString();
}

/**
 * Issue an organization API key, then show it - once.
 *
 * A preset picks the scopes for the usual jobs; "Custom" opens the catalog,
 * which holds only what the caller has, because a key never reaches further
 * than its issuer. After creation the form is replaced by the key itself:
 * the server keeps only a hash, so closing this dialog is the last chance to
 * copy it.
 */
export function CreateApiKeyDialog({
  open,
  onOpenChange,
  catalog,
  onCreate,
  busy,
}: CreateApiKeyDialogProps) {
  const t = useTranslations("apiKeys");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  // The API's own origin, not this console's: a key is sent straight to the
  // backend, and the console's `/api` is a proxy that only carries a session.
  const { apiUrl } = usePublicConfig();
  const choice = useScopeChoice(catalog);
  const [name, setName] = useState("");
  const [expiry, setExpiry] = useState<Expiry>("90");
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const scopes = choice.scopes;

  // Opened from outside only - there is no trigger in here - so the dialog only
  // ever asks to close, and closing forgets the key it showed.
  const close = () => {
    if (!busy) {
      setName("");
      choice.reset();
      setExpiry("90");
      setCreated(null);
      onOpenChange(false);
    }
  };

  const submit = async () => {
    if (busy || !name.trim() || scopes.length === 0) return;
    try {
      setCreated(await onCreate({ name: name.trim(), scopes, expires_at: expiresAt(expiry) }));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)} dismissible={!busy}>
        <DialogHeader>
          <DialogTitle>{created ? t("createdTitle") : t("createTitle")}</DialogTitle>
          <DialogDescription>{created ? t("createdWhy") : t("createWhy")}</DialogDescription>
        </DialogHeader>
        <form
          aria-label={created ? t("createdTitle") : t("createTitle")}
          className="flex min-h-0 flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (!created) void submit();
          }}
        >
          {created ? (
            <div className={cn(DIALOG_BODY, "space-y-4")}>
              <SecretRevealField
                id="api-key-secret"
                secret={created.key}
                label={created.name}
                note={t("shownOnce")}
              />
              <div className="text-muted-foreground space-y-1 text-xs">
                <p>{t("useItLikeThis")}</p>
                {/* i18n-exempt: a command line, identical in every language */}
                <code className="bg-muted block rounded px-2 py-1.5 font-mono break-all">
                  {`curl -H "Authorization: Bearer ${created.prefix}…" ${apiUrl}/api/v1/me/permissions`}
                </code>
              </div>
            </div>
          ) : (
            <div className={DIALOG_BODY}>
              <fieldset disabled={busy} className="min-w-0 space-y-5">
                <legend className="sr-only">{t("createTitle")}</legend>
                <div className="space-y-1.5">
                  <Label htmlFor="api-key-name">{t("name")}</Label>
                  <Input
                    id="api-key-name"
                    name="name"
                    required
                    value={name}
                    maxLength={100}
                    placeholder={t("namePlaceholder")}
                    onChange={(event) => setName(event.target.value)}
                  />
                </div>
                <ScopePicker
                  catalog={catalog}
                  choice={choice}
                  id="api-key-preset"
                  disabled={busy}
                />
                <div className="space-y-1.5">
                  <Label htmlFor="api-key-expiry">{t("expires")}</Label>
                  <Select
                    value={expiry}
                    disabled={busy}
                    onValueChange={(value) => {
                      if (value === "30" || value === "90" || value === "365" || value === "never")
                        setExpiry(value);
                    }}
                  >
                    <SelectTrigger id="api-key-expiry">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.keys(EXPIRIES).map((choice) => (
                        <SelectItem key={choice} value={choice}>
                          {t(`expiry.${choice}`)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </fieldset>
            </div>
          )}
          <DialogFooter>
            {created ? (
              <Button type="button" onClick={close}>
                {t("done")}
              </Button>
            ) : (
              <>
                <Button type="button" variant="outline" onClick={close} disabled={busy}>
                  {tc("cancel")}
                </Button>
                <Button
                  loading={busy}
                  disabled={name.trim() === "" || scopes.length === 0}
                  type="submit"
                >
                  {t("create")}
                </Button>
              </>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
