import { apiClient } from "@/lib/api-client";

export interface MfaChallenge {
  mfa_required: true;
  challenge: string;
}

interface TotpEnrollment {
  enrollment: string;
  provisioning_uri: string;
  manual_key: string;
}

export const mfaApi = {
  status: () => apiClient.get<{ available: boolean; enabled: boolean }>("/auth/mfa"),
  enroll: (password: string, signal?: AbortSignal) =>
    apiClient.post<TotpEnrollment>("/auth/mfa/totp/enroll", { password }, { signal }),
  confirm: (enrollment: string, code: string, signal?: AbortSignal) =>
    apiClient.post<{ recovery_codes: string[]; access_token: string }>(
      "/auth/mfa/totp/confirm",
      { enrollment, code },
      { signal },
    ),
  disable: (password: string, code: string, signal?: AbortSignal) =>
    apiClient.post<{ access_token: string }>(
      "/auth/mfa/totp/disable",
      { password, code },
      { signal },
    ),
};
