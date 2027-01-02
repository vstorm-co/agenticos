"use client";

import { useRef, useState } from "react";
import { Lock, X } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import {
  ArtifactThemeToggle,
  useArtifactTheme,
} from "@/components/artifacts/artifact-theme-toggle";
import { ArtifactFrameView } from "@/components/artifacts/artifact-frame";
import { AgenticosAttribution } from "@/components/shared/agenticos-attribution";
import { Button, FormField, Input } from "@/components/ui";
import { useAskingGate } from "@/hooks/use-artifact-actions";
import { usePublicArtifactUnlock } from "@/hooks/use-artifacts";
import { usePublicForm, type SentValues } from "@/hooks/use-public-form";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import type { OpenPublicArtifact, PublicArtifact as PublicArtifactData } from "@/types/artifact";

/**
 * What a stranger holding the link sees: the page, its title, and when it was
 * last published. Nothing about who made it or which organization it is from.
 *
 * The window's height, not at least it: the frame fills what is left below the
 * header, which only resolves against a definite height. Under `min-h-dvh` the
 * frame fell back to its own minimum and the page scrolled inside a box half
 * the window tall.
 */
export function OpenedArtifact({
  artifact,
  publicKey,
  password,
}: {
  artifact: OpenPublicArtifact;
  publicKey: string;
  /** The password the visitor opened the link with, which a send to its form repeats. */
  password?: string;
}) {
  const t = useTranslations("artifacts");
  const format = useFormatter();
  const [theme, setTheme] = useArtifactTheme();
  const frame = useRef<HTMLIFrameElement>(null);
  const asking = useAskingGate();
  const { sent, dismiss } = usePublicForm({
    frame,
    nonce: artifact.view.nonce,
    publicKey,
    version: artifact.view.version.number,
    password,
    enabled: !artifact.interactive_url && artifact.view.form_enabled === true,
  });
  return (
    <main className="bg-background h-app-view flex flex-col gap-3 p-4 pb-[max(1rem,var(--safe-bottom))]">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-foreground max-w-full min-w-0 text-base font-medium wrap-anywhere">
          {artifact.title}
        </h1>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <p className="text-muted-foreground text-xs wrap-anywhere">
            {t("publicUpdated", {
              when: format.dateTime(new Date(artifact.published_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </p>
          <ArtifactThemeToggle theme={theme} onChange={setTheme} />
        </div>
      </header>
      <div className="relative flex min-h-0 flex-1 flex-col">
        {/* No minimum: on a short window the frame shrinks with it rather than
            pushing the page into a scroll. */}
        {artifact.interactive_url ? (
          // The trusted embed host serves the App in its own opaque sandbox.
          <iframe
            title={artifact.title}
            referrerPolicy="no-referrer"
            className="h-full min-h-0 w-full rounded-lg border"
            style={{ colorScheme: theme }}
            src={artifact.interactive_url}
          />
        ) : (
          <ArtifactFrameView
            url={artifact.view.url}
            title={artifact.title}
            className="min-h-0"
            theme={theme}
            bridge={{ frame, onLoad: dismiss, asking }}
          />
        )}
        <div className="pointer-events-none absolute right-3 bottom-3 left-3 flex justify-end sm:left-auto">
          <AgenticosAttribution visible={artifact.show_agenticos_attribution} />
        </div>
      </div>
      <SentToForm sent={sent} onClose={dismiss} />
    </main>
  );
}

/**
 * What the page sent to its form, and how it went: the visitor reads every value,
 * since nothing asked them first. Announced politely; closed by them.
 */
function SentToForm({ sent, onClose }: { sent: SentValues | null; onClose: () => void }) {
  const t = useTranslations("artifacts");
  return (
    <div role="status" aria-live="polite">
      {sent !== null && (
        <div className="bg-muted text-foreground flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
          <p className="min-w-0 flex-1 wrap-anywhere">
            {sent.result === null
              ? t("formSending", { values: sent.text })
              : sent.result.status === "sent"
                ? t("formSent", { values: sent.text })
                : t("formNotSent", { values: sent.text })}
          </p>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label={t("formClose")}>
            <X className="h-4 w-4" aria-hidden />
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * A link behind a password: one field, and the page once it is right.
 *
 * Nothing is shown before - not the title, not when it was published - because
 * the server sent nothing. A wrong password is said in the form, not in a toast,
 * and every attempt counts against the link's own limit on the server.
 */
function PasswordGate({ publicKey }: { publicKey: string }) {
  const t = useTranslations("artifacts");
  const tErrors = useTranslations("errors");
  const unlock = usePublicArtifactUnlock(publicKey);
  const [password, setPassword] = useState("");

  if (unlock.data !== undefined)
    return (
      <OpenedArtifact artifact={unlock.data} publicKey={publicKey} password={unlock.variables} />
    );
  const refusal =
    unlock.error instanceof ApiError && unlock.error.status === 403
      ? t("wrongPassword")
      : unlock.error
        ? getErrorMessage(unlock.error, tErrors)
        : null;

  return (
    <main className="bg-background min-h-app-view flex items-center justify-center p-4">
      <form
        className="w-full max-w-sm space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          unlock.mutate(password);
        }}
      >
        <div className="space-y-1 text-center">
          <Lock className="text-muted-foreground mx-auto h-5 w-5" aria-hidden />
          <h1 className="text-foreground text-2xl font-semibold">{t("passwordTitle")}</h1>
          <p className="text-muted-foreground text-sm">{t("passwordWhy")}</p>
        </div>
        <FormField htmlFor="public-artifact-password" label={t("linkPassword")} error={refusal}>
          <Input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </FormField>
        <Button type="submit" className="w-full" disabled={password === "" || unlock.isPending}>
          {t("openPage")}
        </Button>
      </form>
    </main>
  );
}

/** The public link's page: the artifact, or the password it asks for first. */
export function PublicArtifact({
  artifact,
  publicKey,
}: {
  artifact: PublicArtifactData;
  publicKey: string;
}) {
  if (artifact.password_required) return <PasswordGate key={publicKey} publicKey={publicKey} />;
  return <OpenedArtifact key={artifact.view.nonce} artifact={artifact} publicKey={publicKey} />;
}
