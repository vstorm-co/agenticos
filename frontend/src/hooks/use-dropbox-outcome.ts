"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { clearDropboxDraft } from "@/lib/dropbox-draft";
import { DROPBOX_PARAMS, readDropboxOutcome, type DropboxOutcome } from "@/lib/dropbox-outcome";

/**
 * Announces how an authorization with Dropbox ended, once, on arrival.
 *
 * Dropbox's redirect ends on the callback route, which sends the browser back to
 * the vault with `?dropbox=<outcome>` - the query string is the only place the
 * outcome can be told. The parameters are stripped as they are read, so a reload
 * does not announce it again; `window.location` is read rather than
 * `useSearchParams` because stripping them is also what stops React's second pass
 * from saying it twice.
 */
export function useDropboxOutcome(
  options: {
    onHeld?: () => void | Promise<void>;
    /** A new credential's authorization failed: the page reopens its dialog with the reason. */
    onCreateFailed?: (outcome: DropboxOutcome) => void;
  } = {},
): void {
  const t = useTranslations("vault");
  // Read when the outcome arrives, so a new callback does not run the effect again.
  const onHeld = useRef(options.onHeld);
  const onCreateFailed = useRef(options.onCreateFailed);
  useEffect(() => {
    onHeld.current = options.onHeld;
    onCreateFailed.current = options.onCreateFailed;
  });

  useEffect(() => {
    const result = readDropboxOutcome(window.location.search);
    if (result === null) return;
    const url = new URL(window.location.href);
    for (const param of DROPBOX_PARAMS) url.searchParams.delete(param);
    window.history.replaceState({}, "", url.toString());
    // What was typed before leaving is kept only to come back to after a failure.
    if (result.outcome === "authorized" || result.outcome === "held") clearDropboxDraft();
    if (
      result.flow === "create" &&
      onCreateFailed.current !== undefined &&
      result.outcome !== "authorized" &&
      result.outcome !== "held"
    ) {
      onCreateFailed.current(result.outcome);
      return;
    }
    switch (result.outcome) {
      case "authorized":
        toast.success(t("dropboxAuthorized"));
        break;
      case "held":
        // A new credential's grant waits for its name; the page reopens its form.
        void onHeld.current?.();
        break;
      case "declined":
        toast.info(t("dropboxDeclined"));
        break;
      case "expired":
        toast.error(t("dropboxExpired"));
        break;
      case "other_account":
        toast.error(t("dropboxOtherAccount"));
        break;
      case "no_refresh_token":
        toast.error(t("dropboxNoRefreshToken"));
        break;
      case "refused":
        toast.error(t("dropboxRefused"));
        break;
      case "unreachable":
        toast.error(t("dropboxUnreachable"));
        break;
      case "missing":
        toast.error(t("dropboxMissing"));
        break;
      case "failed":
        toast.error(t("dropboxFailed"));
        break;
    }
    if (result.outcome !== "authorized") return;
    if (result.previous === "revoked") toast.info(t("dropboxPreviousRevoked"));
    else if (result.previous === "not_revoked") toast.warning(t("dropboxPreviousNotRevoked"));
    else if (result.previous === "kept") toast.info(t("dropboxPreviousKept"));
  }, [t]);
}
