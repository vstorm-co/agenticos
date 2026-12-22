"use client";

import { KeyRound, Mail, Trash2, UserX } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  Button,
  DetailAction,
  DetailActions,
} from "@/components/ui";
import type { AdminUser } from "@/types";

import { UserPasswordReset } from "./user-password-reset";

const GRANT_ADMIN_COMMAND = "agenticos cmd create-app-admin EMAIL";
// i18n-exempt: --revoke is a literal CLI option in every locale.
const REVOKE_ADMIN_COMMAND = `${GRANT_ADMIN_COMMAND} --revoke`;

export function UserAccountActions({
  subject,
  isSelf,
  open,
  onClose,
  onUpdate,
  onDelete,
  onImpersonate,
}: {
  subject: AdminUser;
  isSelf: boolean;
  open: boolean;
  onClose: () => void;
  onUpdate: (userId: string, patch: Pick<AdminUser, "is_active">) => void;
  onDelete: (userId: string) => void;
  onImpersonate: (userId: string) => Promise<boolean>;
}) {
  const t = useTranslations("admin");
  const [resetOpen, setResetOpen] = useState(false);

  const handleImpersonate = async () => {
    if (await onImpersonate(subject.id)) onClose();
  };

  return (
    <DetailActions>
      {subject.is_active && (
        <DetailAction description={t("passwordResetHint", { email: subject.email })}>
          <Button variant="outline" size="sm" onClick={() => setResetOpen(true)}>
            <KeyRound aria-hidden />
            {t("passwordReset")}
          </Button>
        </DetailAction>
      )}
      {open && resetOpen && (
        <UserPasswordReset user={subject} onClose={() => setResetOpen(false)} />
      )}
      {!isSelf && (
        <>
          <DetailAction description={t("impersonateHint")}>
            <Button variant="outline" size="sm" onClick={handleImpersonate}>
              <KeyRound className="mr-1.5 h-3.5 w-3.5" />
              {t("impersonate")}
            </Button>
          </DetailAction>
          {subject.is_active ? (
            <DetailAction description={t("suspendSignsThemOutImmediately")}>
              <Confirm
                title={t("suspendUserNamed", { email: subject.email })}
                description={t("suspendSignsThemOutImmediately")}
                confirmLabel={t("suspendUser")}
                onConfirm={() => onUpdate(subject.id, { is_active: false })}
              >
                <Button variant="outline" size="sm">
                  <UserX className="mr-1.5 h-3.5 w-3.5" />
                  {t("suspend")}
                </Button>
              </Confirm>
            </DetailAction>
          ) : (
            // Reactivating gives access back, which is the recoverable
            // direction: no confirmation for the button that undoes one.
            <DetailAction description={t("reactivateHint")}>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onUpdate(subject.id, { is_active: true })}
              >
                <Mail className="mr-1.5 h-3.5 w-3.5" />
                {t("reactivate")}
              </Button>
            </DetailAction>
          )}
          <div className="space-y-2 px-4 py-3 text-xs leading-5">
            <p className="text-muted-foreground">
              {subject.is_app_admin ? t("revokeAdminCli") : t("grantAdminCli")}
            </p>
            <code className="bg-muted block rounded-md px-2 py-1 break-words select-all" dir="ltr">
              {subject.is_app_admin ? REVOKE_ADMIN_COMMAND : GRANT_ADMIN_COMMAND}
            </code>
            <p className="text-muted-foreground">{t("adminCliEmail")}</p>
          </div>
        </>
      )}

      <DetailAction description={t("permanentlyRemovesUserTheir")}>
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button variant="destructive-ghost" size="sm">
              <Trash2 className="mr-1.5 h-3.5 w-3.5" />
              {t("deleteUser")}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{t("deleteUserNamed", { email: subject.email })}</AlertDialogTitle>
              <AlertDialogDescription>{t("permanentlyRemovesUserTheir")}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
              <AlertDialogAction
                onClick={() => {
                  onDelete(subject.id);
                  onClose();
                }}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                {t("deleteUser")}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </DetailAction>
    </DetailActions>
  );
}

function Confirm({
  title,
  description,
  confirmLabel,
  onConfirm,
  children,
}: {
  title: string;
  description: string;
  confirmLabel: string;
  onConfirm: () => void;
  children: React.ReactNode;
}) {
  const t = useTranslations("admin");
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{children}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
          <AlertDialogAction onClick={onConfirm}>{confirmLabel}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
