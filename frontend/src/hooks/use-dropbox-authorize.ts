"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { SecretVisibility } from "@/types/secrets";

/** What `GET /secrets/dropbox/redirect-uri` answers. */
export interface DropboxRedirectUri {
  redirect_uri: string;
  /** False when Dropbox will refuse it: it takes `http` only for localhost. */
  accepted_by_dropbox: boolean;
}

/** What a new credential's authorization is started with. */
export interface DropboxAuthorizeFields {
  app_key: string;
  app_secret: string;
  name: string;
  description: string | null;
  visibility: SecretVisibility;
}

interface Started {
  authorization_url: string;
}

/** Where Dropbox should send the browser back to the page that started the consent. */
function here(): string {
  return window.location.pathname;
}

/**
 * Authorizing a Dropbox app from the vault, instead of pasting a refresh token.
 *
 * Both starts answer with the address at Dropbox where the person approves the
 * app, and the browser goes there. The Next routes behind them keep the nonce
 * that ties the return to this browser; Dropbox's redirect then lands on the
 * callback route, which finishes it and sends the browser back to the vault with
 * the outcome in the URL (`useDropboxOutcome`).
 */
export function useDropboxAuthorize(options: { redirectUri?: boolean } = {}) {
  const redirect = useQuery({
    queryKey: qk.secrets.dropboxRedirectUri(),
    queryFn: () => apiClient.get<DropboxRedirectUri>("/secrets/dropbox/redirect-uri"),
    enabled: options.redirectUri === true,
    // `FRONTEND_URL` changes with a redeploy, never while a dialog is open.
    staleTime: Infinity,
  });

  const go = ({ authorization_url }: Started) => window.location.assign(authorization_url);

  const start = useMutation({
    mutationFn: (fields: DropboxAuthorizeFields) =>
      apiClient.post<Started>("/secrets/dropbox/authorize", { ...fields, return_to: here() }),
    onSuccess: go,
  });

  const reauthorize = useMutation({
    mutationFn: (secretId: string) =>
      apiClient.post<Started>("/secrets/dropbox/reauthorize", {
        secret_id: secretId,
        return_to: here(),
      }),
    onSuccess: go,
  });

  return { redirect: redirect.data ?? null, start, reauthorize };
}
