"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useState } from "react";
import { KeyRound } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { toast } from "sonner";

import { PublicExecutionSettings } from "@/components/artifacts/public-execution-settings";
import { CopyButton } from "@/components/chat/copy-button";
import {
  Badge,
  Button,
  ConfirmDialog,
  FormField,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/components/ui";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import type {
  ArtifactPublicLink,
  ArtifactPublicLinkUpdate,
  ArtifactVersion,
} from "@/types/artifact";

/** Stands for "the newest version" in the select, which a version id never is. */
const LATEST = "latest";

// i18n-exempt: an example origin, the same in every language.
const ORIGIN_EXAMPLE = "https://intranet.example.com";

/** `YYYY-MM-DD` in the reader's own time zone, which is what a date input holds. */
export function localDate(iso: string | null): string {
  if (iso === null) return "";
  const date = new Date(iso);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** The end of that day, in the reader's time zone: a link "until the 14th" opens on the 14th. */
export function endOfDay(value: string): string | null {
  return value === "" ? null : new Date(`${value}T23:59:59`).toISOString();
}

/** One site per line, blanks dropped - the server normalises and refuses the rest. */
export function originLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

/**
 * A version the link may show: one the page's audience could be served. A version
 * waiting for its owner's consent, or declined, is never shown to strangers before
 * members, and the server refuses the pin.
 */
export function pinnable(version: ArtifactVersion): boolean {
  return version.consent_state !== "pending" && version.consent_state !== "declined";
}

/** A site as the server compares it: no case, no trailing slash. */
function siteKey(origin: string): string {
  return origin.toLowerCase().replace(/\/+$/, "");
}

/** Whether `next` holds a site the saved list does not - one more place to frame the page. */
export function addsOrigin(saved: string[], next: string[]): boolean {
  const known = new Set(saved.map(siteKey));
  return next.some((origin) => !known.has(siteKey(origin)));
}

interface PublicLinkSettingsProps {
  link: ArtifactPublicLink;
  /** The page's data is confirmed for the public link: a new site then clears that. */
  publicDataConfirmed: boolean;
  /** The kept versions, newest first - what the link may be pinned to. */
  versions: ArtifactVersion[];
  saving: boolean;
  onSave: (changes: ArtifactPublicLinkUpdate) => Promise<unknown>;
}

/**
 * What else a manager decides about the public link: until when it opens, which
 * version it shows, whether it asks for a password, and which sites may frame it.
 *
 * A refusal names its field, so it is shown under that field rather than as a
 * toast somebody has to match to a box.
 */
export function PublicLinkSettings({
  link,
  publicDataConfirmed,
  versions,
  saving,
  onSave,
}: PublicLinkSettingsProps) {
  const t = useTranslations("artifacts");
  const tErrors = useTranslations("errors");
  const format = useFormatter();
  const [expiry, setExpiry] = useState(localDate(link.expires_at));
  const [pinned, setPinned] = useState(link.pinned_version_id ?? LATEST);
  const [password, setPassword] = useState("");
  const [origins, setOrigins] = useState(link.embed_origins.join("\n"));
  const [problems, setProblems] = useState<Record<string, string>>({});
  // The save that waits for the answer to "stop showing the data?".
  const [asking, setAsking] = useState<ArtifactPublicLinkUpdate | null>(null);
  const [removingPassword, setRemovingPassword] = useState(false);

  const save = async (changes: ArtifactPublicLinkUpdate) => {
    setProblems({});
    try {
      await onSave(changes);
      return true;
    } catch (error) {
      const named = fieldProblems(error);
      if (named.length === 0) toast.error(getErrorMessage(error, tErrors));
      setProblems(Object.fromEntries(named.map((problem) => [problem.field, problem.message])));
      return false;
    }
  };

  return (
    <div className="space-y-3">
      {(link.password_protected ||
        link.expires_at ||
        link.pinned_version ||
        link.embed_origins.length > 0) && (
        <div className="flex flex-wrap gap-1.5">
          {link.password_protected && <Badge variant="secondary">{t("passwordProtected")}</Badge>}
          {link.expires_at && (
            <Badge variant="outline">
              {t("expiresOn", {
                date: format.dateTime(new Date(link.expires_at), { dateStyle: "medium" }),
              })}
            </Badge>
          )}
          {link.pinned_version && (
            <Badge variant="outline">{t("versionBadge", { version: link.pinned_version })}</Badge>
          )}
          {link.embed_origins.length > 0 && (
            <Badge variant="outline">
              {t("embedSiteCount", { count: link.embed_origins.length })}
            </Badge>
          )}
        </div>
      )}
      <NativeDisclosure className="group/link-options border-t pt-3">
        <summary
          className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-10 flex min-h-9 cursor-pointer list-none items-center gap-2 rounded-md text-[13px] font-medium outline-none focus-visible:ring-2 aria-disabled:cursor-wait [&::-webkit-details-marker]:hidden"
          aria-disabled={saving || undefined}
          onClick={(event) => {
            if (saving) event.preventDefault();
          }}
        >
          {t("linkSettings")}
        </summary>
        <fieldset disabled={saving} className="mt-3 min-w-0 space-y-4">
          <legend className="sr-only">{t("linkSettings")}</legend>
          <EmbedSnippet link={link} />
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField
              htmlFor="public-link-expiry"
              label={t("linkExpiry")}
              description={t("linkExpiryWhy")}
              error={problems.expires_at}
            >
              <Input
                type="date"
                value={expiry}
                onChange={(event) => setExpiry(event.target.value)}
              />
            </FormField>
            <FormField
              htmlFor="public-link-version"
              label={t("linkVersion")}
              description={`${t("linkVersionWhy")} ${t("linkLatestWhy")}`}
              error={problems.pinned_version_id}
            >
              <Select value={pinned} onValueChange={setPinned}>
                <SelectTrigger id="public-link-version">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={LATEST}>{t("latestVersion")}</SelectItem>
                  {versions.filter(pinnable).map((version) => (
                    <SelectItem key={version.id} value={version.id}>
                      {t("versionBadge", { version: version.number })}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FormField>
          </div>
          <FormField
            htmlFor="public-link-origins"
            label={t("embedSites")}
            description={link.password_protected ? t("embedNeedsNoPassword") : t("embedSitesWhy")}
            error={problems.embed_origins}
          >
            <Textarea
              rows={2}
              value={origins}
              onChange={(event) => setOrigins(event.target.value)}
              placeholder={ORIGIN_EXAMPLE}
              className="font-mono text-base md:text-xs"
            />
          </FormField>
          <Button
            size="sm"
            disabled={saving}
            onClick={() => {
              const changes = {
                expires_at: endOfDay(expiry),
                pinned_version_id: pinned === LATEST ? null : pinned,
                embed_origins: originLines(origins),
              };
              if (publicDataConfirmed && addsOrigin(link.embed_origins, changes.embed_origins)) {
                setAsking(changes);
              } else {
                void save(changes);
              }
            }}
          >
            {t("saveLinkSettings")}
          </Button>

          <div className="space-y-2">
            <FormField
              htmlFor="public-link-password"
              label={t("linkPassword")}
              description={link.password_protected ? t("linkPasswordOn") : t("linkPasswordWhy")}
              error={problems.password}
            >
              <Input
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="sm:w-56"
              />
            </FormField>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={saving || password === ""}
                onClick={async () => {
                  if (await save({ password })) setPassword("");
                }}
              >
                <KeyRound className="h-3.5 w-3.5" />
                {link.password_protected ? t("changePassword") : t("setPassword")}
              </Button>
              {link.password_protected && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={saving}
                  onClick={() =>
                    publicDataConfirmed ? setRemovingPassword(true) : void save({ password: null })
                  }
                >
                  {t("removePassword")}
                </Button>
              )}
            </div>
          </div>
          <PublicExecutionSettings
            link={link}
            saving={saving}
            problem={problems.execution}
            onSave={(execution) => save({ execution })}
          />
        </fieldset>
      </NativeDisclosure>
      <ConfirmDialog
        open={removingPassword}
        onOpenChange={setRemovingPassword}
        title={t("removePasswordTitle")}
        description={t("removePasswordWhy")}
        confirmLabel={t("removePasswordConfirm")}
        destructive
        loading={saving}
        onConfirm={async () => {
          await save({ password: null });
          setRemovingPassword(false);
        }}
      />
      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={t("addSiteTitle")}
        description={t("addSiteWhy")}
        confirmLabel={t("addSiteConfirm")}
        destructive
        loading={saving}
        onConfirm={async () => {
          if (asking !== null) await save(asking);
          setAsking(null);
        }}
      />
    </div>
  );
}

/** The `<iframe>` to paste into an allowed site, while the link is on and embeddable. */
export function EmbedSnippet({ link }: { link: ArtifactPublicLink }) {
  const t = useTranslations("artifacts");
  if (link.embed_url === null || link.embed_origins.length === 0 || link.password_protected) {
    return null;
  }
  const snippet = `<iframe src="${link.embed_url}" width="100%" height="600" style="border:0" loading="lazy"></iframe>`;
  return (
    <div className="space-y-1.5">
      <p className="text-sm font-medium">{t("embedSnippet")}</p>
      <div className="flex items-start gap-2">
        <code className="bg-muted block flex-1 rounded p-2 font-mono text-xs break-all">
          {snippet}
        </code>
        <CopyButton text={snippet} className="h-8 w-8 opacity-100" />
      </div>
    </div>
  );
}
