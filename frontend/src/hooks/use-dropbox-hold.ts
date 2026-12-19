"use client";

import { useCallback, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ApiError, apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { Secret, SecretVisibility } from "@/types/secrets";

/** What was typed before authorizing: nothing secret, and not the grant itself. */
export interface DropboxHeld {
  name: string;
  description: string | null;
  visibility: SecretVisibility;
  app_key: string;
  /** Names the hold the dialog may save or discard. */
  hold_id: string;
  expires_at: string;
}

/** What Save sends: how the held grant is named and shared. */
export interface DropboxHoldFields {
  name: string;
  description: string | null;
  visibility: SecretVisibility;
}

/** What the Add dialog needs of a Dropbox grant that waits to be saved. */
export interface DropboxHoldControl {
  held: DropboxHeld | null;
  save: { mutateAsync: (fields: DropboxHoldFields) => Promise<unknown>; isPending: boolean };
  /** Drop it, and have Dropbox revoke it. */
  discard: () => void;
  /** Forget it locally, because the server no longer has it. */
  drop: () => void;
}

/**
 * A new Dropbox credential between consent and Save.
 *
 * Dropbox's redirect ends on the callback route, which keeps the grant on the server
 * and sends the browser back with `?dropbox=held`. `load` then reads what was typed
 * before leaving, so the dialog can reopen on it. The reference to the grant is in an
 * HttpOnly cookie and never reaches this code. Save and discard name the displayed hold.
 * `generation` changes when a grant is loaded, which is when the dialog should be
 * made again from what was typed.
 */
export function useDropboxHold(): DropboxHoldControl & {
  generation: number;
  load: () => Promise<boolean>;
} {
  const t = useTranslations("vault");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const [held, setHeld] = useState<DropboxHeld | null>(null);
  const [generation, setGeneration] = useState(0);

  const load = useCallback(async () => {
    try {
      setHeld(await apiClient.get<DropboxHeld>("/secrets/dropbox/held"));
      setGeneration((current) => current + 1);
      return true;
    } catch (error) {
      // Nothing is held any more - it expired, or a newer authorization replaced it -
      // or the read itself failed, which is its own sentence.
      toast.error(
        error instanceof ApiError && error.status !== 404
          ? getErrorMessage(error, tErrors)
          : t("dropboxExpired"),
      );
      return false;
    }
  }, [t, tErrors]);

  const save = useMutation({
    mutationFn: (fields: DropboxHoldFields) =>
      apiClient.post<Secret>("/secrets/dropbox/held", { ...fields, hold_id: held?.hold_id }),
    onSuccess: async (secret) => {
      setHeld(null);
      await queryClient.cancelQueries({ queryKey: qk.secrets.list() });
      await queryClient.invalidateQueries({ queryKey: qk.secrets.list() });
      toast.success(t("secretStored", { name: secret.name, hint: secret.hint }));
    },
  });

  const revoke = useMutation({
    mutationFn: (holdId: string) =>
      apiClient.post("/secrets/dropbox/held/discard", { hold_id: holdId }),
  });

  const discard = useCallback(() => {
    if (held === null) return;
    setHeld(null);
    revoke.mutate(held.hold_id);
  }, [held, revoke]);

  const drop = useCallback(() => setHeld(null), []);

  return { held, generation, load, save, discard, drop };
}
