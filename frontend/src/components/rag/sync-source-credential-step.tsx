"use client";

import { CheckCircle2, ExternalLink, KeyRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { Button, Label } from "@/components/ui";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { usePermissions, useSecrets } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type {
  ConnectorInfo,
  SyncSourceCheck,
  SyncSourceCheckResult,
  SyncSourceCreate,
} from "@/lib/rag-api";
import { Perm } from "@/types/permissions";

/**
 * Which vault credential this source authenticates with.
 *
 * A step of its own because the credential is no longer part of the connector's
 * configuration. It used to be a `secret: true` field in the configure step - a
 * textarea for a service account JSON, two password inputs for an AWS pair -
 * pasted into a JSONB column and encrypted with one deployment-wide key, per
 * source, so one Drive credential feeding five collections was the same JSON
 * pasted five times and rotated in five places (#937).
 *
 * **No inline form.** `InlineSecret` exists for exactly this - adding a key
 * without leaving the page - and it takes `api_key` only, deliberately: an AWS
 * pair and a service-account JSON are multi-field forms with their own
 * validation, and its own docstring says the honest place for those is the
 * Vault. So this offers what the organization holds and a link to go and add
 * one, which is the same answer that component gives for the shapes it does not
 * handle.
 */
export function CredentialStep({
  connector,
  form,
  setForm,
  error,
  onCheck,
}: {
  connector: ConnectorInfo;
  form: SyncSourceCreate;
  setForm: React.Dispatch<React.SetStateAction<SyncSourceCreate>>;
  /** What the server said about `secret_id`, if it refused one. */
  error?: string;
  /** Tests the connection with the chosen credential; absent, no test is offered. */
  onCheck?: (data: SyncSourceCheck) => Promise<SyncSourceCheckResult>;
}) {
  const t = useTranslations("rag");
  const { secrets, isLoading, listError } = useSecrets();
  const { can } = usePermissions();

  if (connector.secret_kind === "none") {
    return (
      <div className="border-foreground/10 bg-foreground/[0.03] rounded-xl border p-5 text-center">
        <KeyRound className="text-muted-foreground mx-auto h-6 w-6" />
        <p className="text-foreground/70 mt-3 text-sm">
          {t("credentialNoneNeeded", { name: connector.name })}
        </p>
      </div>
    );
  }

  // Before the picker, not as an empty one: a member who cannot see the
  // organization's credentials is not looking at a list that happens to be
  // empty, and saying so is the difference between "ask somebody" and "add one".
  if (!can(Perm.secretsView)) {
    return <p className="text-muted-foreground text-sm">{t("credentialNeedsPermission")}</p>;
  }

  // Three states, not two. `secrets` is `[]` while the request is in flight and
  // `[]` when it failed, so deriving straight from it tells somebody the vault
  // holds no credential when the truth is that it could not be read - and sends
  // them to add a duplicate. `.claude/rules/frontend.md` has the rule: an empty
  // page is ambiguous.
  if (isLoading) {
    return <p className="text-muted-foreground text-sm">{t("credentialLoading")}</p>;
  }
  if (listError) {
    return <p className="text-destructive text-sm">{t("credentialUnreadable")}</p>;
  }

  const usable = secrets.filter((secret) => secret.kind === connector.secret_kind);
  const chosen = form.secret_id ?? "";

  return (
    <div className="space-y-4">
      <p className="text-foreground/65 text-sm">{t("credentialIntro", { name: connector.name })}</p>

      <div className="space-y-1.5">
        <Label htmlFor="sync-credential">
          {t("credentialLabel")}
          <span className="text-destructive ml-0.5">*</span>
        </Label>
        <Select
          value={chosen}
          onValueChange={(value) => setForm((f) => ({ ...f, secret_id: value }))}
          disabled={usable.length === 0}
        >
          <SelectTrigger
            id="sync-credential"
            {...(error === undefined
              ? {}
              : { "aria-invalid": true, "aria-describedby": "sync-credential-error" })}
          >
            <SelectValue placeholder={t("credentialPlaceholder")} />
          </SelectTrigger>
          <SelectContent>
            {usable.map((secret) => (
              <SelectItem key={secret.id} value={secret.id} textValue={secret.name}>
                <span className="flex items-center gap-2">
                  <KeyRound className="text-muted-foreground h-3.5 w-3.5" />
                  <span>{secret.name}</span>
                  <span className="text-muted-foreground font-mono text-xs">··{secret.hint}</span>
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {error !== undefined && (
          <p id="sync-credential-error" className="text-destructive text-xs">
            {error}
          </p>
        )}
      </div>

      {/* A picker with nothing in it and no way to fill it is a dead end, which
          is the state this whole step replaced - the credential was a textarea
          and every source got its own copy. Opened in a new tab so the
          half-filled wizard behind it survives. */}
      {connector.can_check && onCheck && form.secret_id && (
        <ConnectionTest
          key={`${form.secret_id}:${JSON.stringify(form.config)}`}
          onTest={() =>
            onCheck({
              connector_type: connector.type,
              config: form.config,
              secret_id: form.secret_id as string,
            })
          }
        />
      )}

      <p className="text-muted-foreground text-sm">
        {usable.length === 0
          ? t("credentialNoneStored", { name: connector.name })
          : t("credentialAddAnother")}{" "}
        <a
          href={ROUTES.VAULT}
          target="_blank"
          rel="noreferrer"
          className="text-foreground inline-flex items-center gap-1 underline underline-offset-2"
        >
          {t("credentialOpenVault")}
          <ExternalLink className="h-3 w-3" />
        </a>
      </p>
    </div>
  );
}

/** The Test button and what it found. Remounted when the credential or config changes. */
function ConnectionTest({ onTest }: { onTest: () => Promise<SyncSourceCheckResult> }) {
  const t = useTranslations("rag");
  const tErrors = useTranslations("errors");
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<SyncSourceCheckResult | string | null>(null);

  const run = async () => {
    setTesting(true);
    setResult(null);
    try {
      setResult(await onTest());
    } catch (cause) {
      setResult(getErrorMessage(cause, tErrors, t("credentialTestFailed")));
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="space-y-2">
      <Button type="button" variant="outline" size="sm" onClick={run} disabled={testing}>
        {testing ? t("credentialTesting") : t("credentialTest")}
      </Button>
      {typeof result === "string" && <p className="text-destructive text-xs">{result}</p>}
      {result !== null && typeof result !== "string" && result.ok && (
        <p className="text-foreground/70 flex items-center gap-1.5 text-xs">
          <CheckCircle2 className="h-3.5 w-3.5" />
          {t("credentialTestOk")}
        </p>
      )}
      {result !== null && typeof result !== "string" && !result.ok && (
        <ul className="text-destructive list-disc space-y-1 pl-4 text-xs">
          {result.findings.map((finding, index) => (
            <li key={index}>{finding}</li>
          ))}
        </ul>
      )}
      {result !== null && typeof result !== "string" && result.notes.length > 0 && (
        <ul className="text-muted-foreground list-disc space-y-1 pl-4 text-xs">
          {result.notes.map((note, index) => (
            <li key={index}>{note}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
