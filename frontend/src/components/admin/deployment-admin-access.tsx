"use client";

import { useId, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Shield } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { MfaCodeField } from "@/components/auth/mfa-code-field";
import { useBranding } from "@/components/branding/branding-provider";
import {
  Button,
  DetailAction,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
} from "@/components/ui";
import { useMfaSettings } from "@/hooks/use-mfa-settings";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import type { AdminUser } from "@/types";

const GRANT_ADMIN_COMMAND = "agenticos cmd create-app-admin EMAIL";
// i18n-exempt: --revoke is a literal CLI option in every locale.
const REVOKE_ADMIN_COMMAND = `${GRANT_ADMIN_COMMAND} --revoke`;

export function DeploymentAdminAccess({
  subject,
  onChanged,
}: {
  subject: AdminUser;
  onChanged: () => void;
}) {
  const t = useTranslations("admin");
  const mfa = useTranslations("auth.mfa");
  const errors = useTranslations("errors");
  const queryClient = useQueryClient();
  const actor = useAuthStore((state) => state.user);
  const { passwordSignInEnabled } = useBranding();
  const canConfirm = !!actor?.is_app_admin && !actor.impersonation && passwordSignInEnabled;
  const { status } = useMfaSettings(actor?.id ?? "", canConfirm);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const passwordId = useId();
  if (!canConfirm || !status.data?.available) {
    return (
      <div className="space-y-2 px-4 py-3 text-xs leading-5">
        <p className="text-muted-foreground">
          {subject.is_app_admin ? t("revokeAdminCli") : t("grantAdminCli")}
        </p>
        <code className="bg-muted block rounded-md px-2 py-1 break-words select-all" dir="ltr">
          {subject.is_app_admin ? REVOKE_ADMIN_COMMAND : GRANT_ADMIN_COMMAND}
        </code>
        <p className="text-muted-foreground">{t("adminCliEmail")}</p>
      </div>
    );
  }
  const enabled = !subject.is_app_admin;
  const label = t(enabled ? "grantAdmin" : "revokeAdmin");
  const hint = t("adminChangeHint", { email: subject.email });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setPending(true);
    setError("");
    try {
      await apiClient.put(`/admin/users/${subject.id}/deployment-admin`, {
        enabled,
        password: data.get("password"),
        code: data.get("code"),
      });
      void queryClient.resetQueries({ queryKey: qk.admin.userDetail(subject.id), exact: true });
      toast.success(t("userUpdated"));
      onChanged();
    } catch (cause) {
      setError(getErrorMessage(cause, errors));
    } finally {
      setPending(false);
    }
  }

  return (
    <DetailAction description={hint}>
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          setError("");
          setOpen(true);
        }}
      >
        <Shield aria-hidden />
        {label}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className={DIALOG_FORM} dismissible={!pending}>
          <DialogHeader>
            <DialogTitle>{label}</DialogTitle>
            <DialogDescription>{hint}</DialogDescription>
          </DialogHeader>
          <form key={String(pending)} className="space-y-4" onSubmit={submit}>
            <div className="space-y-2">
              <Label htmlFor={passwordId}>{mfa("currentPassword")}</Label>
              <Input
                id={passwordId}
                type="password"
                name="password"
                autoComplete="current-password"
                required
                disabled={pending}
              />
            </div>
            {status.data.enabled && <MfaCodeField recovery disabled={pending} />}
            {error && (
              <p role="alert" className="text-destructive-ink text-sm">
                {error}
              </p>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={pending}
                onClick={() => setOpen(false)}
              >
                {t("cancel")}
              </Button>
              <Button
                type="submit"
                variant={enabled ? "default" : "destructive"}
                loading={pending}
                disabled={pending}
              >
                {label}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </DetailAction>
  );
}
