"use client";

import { KeyRound, Mail, Shield, ShieldOff, Trash2, UserX } from "lucide-react";
import { useState, type ReactNode } from "react";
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
} from "@/components/ui";
import type { AdminUser } from "@/types";

import { UserPasswordReset } from "./user-password-reset";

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
  onUpdate: (userId: string, patch: Partial<AdminUser>) => void;
  onDelete: (userId: string) => void;
  onImpersonate: (userId: string) => Promise<boolean>;
}) {
  const t = useTranslations("admin");
  const [resetOpen, setResetOpen] = useState(false);

  const handleImpersonate = async () => {
    if (await onImpersonate(subject.id)) onClose();
  };

  return (
    <div className="divide-border bg-card @container/account-actions divide-y rounded-xl border">
      {subject.is_active && (
        <AccountAction description={t("passwordResetHint", { email: subject.email })}>
          <Button variant="outline" size="sm" onClick={() => setResetOpen(true)}>
            <KeyRound aria-hidden />
            {t("passwordReset")}
          </Button>
        </AccountAction>
      )}
      {open && resetOpen && (
        <UserPasswordReset user={subject} onClose={() => setResetOpen(false)} />
      )}
      {!isSelf && (
        <>
          <AccountAction description={t("impersonateHint")}>
            <Button variant="outline" size="sm" onClick={handleImpersonate}>
              <KeyRound className="mr-1.5 h-3.5 w-3.5" />
              {t("impersonate")}
            </Button>
          </AccountAction>
          {subject.is_active ? (
            <AccountAction description={t("suspendSignsThemOutImmediately")}>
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
            </AccountAction>
          ) : (
            // Reactivating gives access back, which is the recoverable
            // direction: no confirmation for the button that undoes one.
            <AccountAction description={t("reactivateHint")}>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onUpdate(subject.id, { is_active: true })}
              >
                <Mail className="mr-1.5 h-3.5 w-3.5" />
                {t("reactivate")}
              </Button>
            </AccountAction>
          )}
          {subject.is_app_admin ? (
            <AccountAction description={t("demoteLosesEveryAdminSurface")}>
              <Confirm
                title={t("demoteUserNamed", { email: subject.email })}
                description={t("demoteLosesEveryAdminSurface")}
                confirmLabel={t("demoteUser")}
                onConfirm={() => onUpdate(subject.id, { is_app_admin: false })}
              >
                <Button variant="outline" size="sm">
                  <ShieldOff className="mr-1.5 h-3.5 w-3.5" />
                  {t("demote")}
                </Button>
              </Confirm>
            </AccountAction>
          ) : (
            <AccountAction description={t("promoteGrantsEveryTenant")}>
              <Confirm
                title={t("promoteUserNamed", { email: subject.email })}
                description={t("promoteGrantsEveryTenant")}
                confirmLabel={t("promoteAdmin")}
                onConfirm={() => onUpdate(subject.id, { is_app_admin: true })}
              >
                <Button variant="outline" size="sm">
                  <Shield className="mr-1.5 h-3.5 w-3.5" />
                  {t("promoteAdmin")}
                </Button>
              </Confirm>
            </AccountAction>
          )}
        </>
      )}

      <AccountAction description={t("permanentlyRemovesUserTheir")}>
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
      </AccountAction>
    </div>
  );
}

function AccountAction({ description, children }: { description: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-x-4 gap-y-2 px-4 py-3 @min-[26rem]/account-actions:flex-row @min-[26rem]/account-actions:items-center">
      <p className="text-muted-foreground min-w-0 text-xs leading-5 @min-[26rem]/account-actions:flex-1">
        {description}
      </p>
      <div className="ms-auto flex max-w-full [&>button]:h-auto [&>button]:min-h-9 [&>button]:py-2 [&>button]:whitespace-normal">
        {children}
      </div>
    </div>
  );
}

/**
 * An action that changes somebody's access, behind one question.
 *
 * The same `AlertDialog` Delete already used, given a name so that the two
 * account-level changes beside it can have one too - and so the sentence they
 * are confirmed with is the consequence rather than "are you sure".
 */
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
