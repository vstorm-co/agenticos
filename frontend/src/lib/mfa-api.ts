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
  // Both replace the session, so a deadline only bounds the wait for the session
  // lock: a request that has gone out answers with the cookies and codes it made.
  confirm: (enrollment: string, code: string, lockWaitDeadline?: AbortSignal) =>
    apiClient.post<{ recovery_codes: string[]; access_token: string }>(
      "/auth/mfa/totp/confirm",
      { enrollment, code },
      { lockWaitDeadline },
    ),
  disable: (password: string, code: string, lockWaitDeadline?: AbortSignal) =>
    apiClient.post<{ access_token: string }>(
      "/auth/mfa/totp/disable",
      { password, code },
      { lockWaitDeadline },
    ),
};
