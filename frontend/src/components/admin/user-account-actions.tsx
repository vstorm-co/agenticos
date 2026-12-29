"use client";

import { KeyRound, Mail, Trash2, UserX } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button, DetailAction, DetailActions } from "@/components/ui";
import type { AdminUser } from "@/types";

import { DeploymentAdminAccess } from "./deployment-admin-access";
import { UserPasswordReset } from "./user-password-reset";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

export function UserAccountActions({
  subject,
  isSelf,
  open,
  onClose,
  onUpdate,
  onAccessChanged,
  onDelete,
  onImpersonate,
}: {
  subject: AdminUser;
  isSelf: boolean;
  open: boolean;
  onClose: () => void;
  onAccessChanged: () => void;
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
          {open && (subject.is_active || subject.is_app_admin) && (
            <DeploymentAdminAccess
              key={String(subject.is_app_admin)}
              subject={subject}
              onChanged={() => {
                onAccessChanged();
                onClose();
              }}
            />
          )}
        </>
      )}

      <DetailAction description={t("permanentlyRemovesUserTheir")}>
        <ConfirmDialog
          trigger={
            <Button variant="destructive-ghost" size="sm">
              <Trash2 className="mr-1.5 h-3.5 w-3.5" />
              {t("deleteUser")}
            </Button>
          }
          title={t("deleteUserNamed", { email: subject.email })}
          description={t("permanentlyRemovesUserTheir")}
          cancelLabel={t("cancel")}
          confirmLabel={t("deleteUser")}
          destructive
          onConfirm={() => {
            onDelete(subject.id);
            onClose();
          }}
        />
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
    <ConfirmDialog
      trigger={children}
      title={title}
      description={description}
      cancelLabel={t("cancel")}
      confirmLabel={confirmLabel}
      destructive
      onConfirm={onConfirm}
    />
  );
}
