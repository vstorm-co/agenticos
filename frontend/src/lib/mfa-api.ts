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
  enroll: (password: string) =>
    apiClient.post<TotpEnrollment>("/auth/mfa/totp/enroll", { password }),
  confirm: (enrollment: string, code: string) =>
    apiClient.post<{ recovery_codes: string[]; access_token: string }>("/auth/mfa/totp/confirm", {
      enrollment,
      code,
    }),
  disable: (password: string, code: string) =>
    apiClient.post<{ access_token: string }>("/auth/mfa/totp/disable", { password, code }),
};
