"use client";

import { AssistantSettings } from "@/components/assistant/assistant-settings";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { ROUTES } from "@/lib/constants";
import { useState } from "react";
import { Lock } from "lucide-react";
import { toast } from "sonner";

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
  FormField,
  Input,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { ActiveSessions } from "@/components/dashboard/active-sessions";
import { ForgetMyself } from "@/components/memory/forget-me";
import {
  ActingCredentialsSection,
  RevokeCredentialsChoice,
} from "@/components/settings/acting-credentials";
import { BlockedMembersSection } from "@/components/settings/blocked-members";
import { SecurityActivitySection } from "@/components/settings/account-activity";
import { PreConfirmationReview } from "@/components/settings/pre-confirmation-review";
import { TotpSettings } from "@/components/settings/totp-settings";
import { SectionCard, SettingsFold } from "@/components/settings/settings-section";
import { useAuth } from "@/hooks";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import { apiClient, ApiError } from "@/lib/api-client";
import { useTranslations } from "next-intl";

export default function AccountSettingsPage() {
  const tErrors = useTranslations("errors");

  const t = useTranslations("pages.settings");
  const nav = useTranslations("nav");
  const tf = useTranslations("settingsFold");
  const tc = useTranslations("actingCredentials");
  // Changing a password is rare: one row with a button until somebody means to.
  const [changingPassword, setChangingPassword] = useState(false);
  const { user, logout } = useAuth();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [revokeCredentials, setRevokeCredentials] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const handleChangePassword = async () => {
    if (newPassword.length < 8) {
      toast.error(t("newPasswordMustBe"));
      return;
    }
    if (newPassword !== confirmPassword) {
      toast.error(t("passwordsDoNotMatch"));
      return;
    }
    setSaving(true);
    try {
      await apiClient.post("/auth/password/change", {
        current_password: currentPassword,
        new_password: newPassword,
        revoke_credentials: revokeCredentials,
      });
      toast.success(revokeCredentials ? tc("passwordChangedAndRevoked") : t("passwordUpdated"));
      setCurrentPassword("");
      setChangingPassword(false);
      setNewPassword("");
      setConfirmPassword("");
      setRevokeCredentials(false);
      if (!revokeCredentials) {
        // What the change left acting as the person is shown by the console's layout.
        const me = await apiClient.get<User>("/users/me");
        const current = useAuthStore.getState().user;
        if (current) {
          useAuthStore
            .getState()
            .setUser({ ...current, credential_review_at: me.credential_review_at ?? null });
        }
      }
    } catch (err) {
      toast.error(
        err instanceof ApiError ? getErrorMessage(err, tErrors) : t("failedUpdatePassword"),
      );
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (!user) return;
    setDeleting(true);
    try {
      await apiClient.delete("/users/me");
      toast.success(t("accountDeleted"));
      logout();
    } catch (err) {
      toast.error(
        err instanceof ApiError ? getErrorMessage(err, tErrors) : t("failedDeleteAccount"),
      );
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="flex min-w-0 flex-col gap-4">
      {user && !user.impersonation && <TotpSettings key={user.id} userId={user.id} />}
      <SectionCard
        framed
        title={tf("passwordTitle")}
        description={t("useStrongUniquePassword")}
        action={
          !changingPassword && (
            <Button variant="outline" onClick={() => setChangingPassword(true)}>
              {t("changePassword")}
            </Button>
          )
        }
      >
        {changingPassword && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void handleChangePassword();
            }}
          >
            <div className="grid max-w-2xl items-start gap-4 sm:grid-cols-2">
              <FormField label={t("currentPassword")} htmlFor="current-pw">
                <Input
                  id="current-pw"
                  disabled={saving}
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  autoComplete="current-password"
                />
              </FormField>
              <FormField label={t("newPassword")} htmlFor="new-pw" className="sm:col-start-1">
                <Input
                  id="new-pw"
                  disabled={saving}
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  autoComplete="new-password"
                />
              </FormField>
              <FormField label={t("confirmNewPassword")} htmlFor="confirm-pw">
                <Input
                  id="confirm-pw"
                  disabled={saving}
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  autoComplete="new-password"
                />
              </FormField>
              <div className="sm:col-span-2">
                <RevokeCredentialsChoice
                  checked={revokeCredentials}
                  onCheckedChange={setRevokeCredentials}
                  disabled={saving || Boolean(user?.impersonation)}
                />
              </div>
            </div>
            <div className="mt-5 flex gap-2">
              <Button
                type="submit"
                loading={saving}
                disabled={saving || !currentPassword || !newPassword || !confirmPassword}
              >
                {t("updatePassword")}
              </Button>
              <Button type="button" variant="ghost" onClick={() => setChangingPassword(false)}>
                {t("cancel")}
              </Button>
            </div>
          </form>
        )}
      </SectionCard>
      <ActiveSessions framed />
      <SettingsFold title={tf("accountMoreTitle")} summary={tf("accountMoreSummary")}>
        <SectionCard
          framed
          title={t("signOutEverywhere")}
          description={t("revokeEveryActiveSession")}
          action={
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="outline" size="sm">
                  <Lock className="mr-2 h-3.5 w-3.5" />
                  {t("signOutEverywhere")}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t("signOutFromAll")}</AlertDialogTitle>
                  <AlertDialogDescription>{t("revokesEveryActiveSession")}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
                  <AlertDialogAction
                    onClick={async () => {
                      try {
                        await apiClient.delete("/sessions");
                        toast.success(t("signedOutFromAll"));
                        logout();
                      } catch {
                        toast.error(t("failedSignOutEverywhere"));
                      }
                    }}
                  >
                    {t("signOutEverywhere2")}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          }
        />

        <ActingCredentialsSection />
        <PreConfirmationReview />
        <SecurityActivitySection />
        <BlockedMembersSection />
        <SectionCard
          framed
          title={nav("mobileApp")}
          description={t("mobileAccountHint")}
          action={
            <Button asChild variant="outline">
              <Link href={ROUTES.SETTINGS_MOBILE}>
                {t("openMobileApp")}
                <ArrowUpRight aria-hidden className="size-4" />
              </Link>
            </Button>
          }
        />

        <AssistantSettings />
      </SettingsFold>
      <SectionCard
        danger
        title={t("deleteAccount")}
        description={t("permanentlyRemoveYourAccount")}
        action={
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="destructive" size="sm">
                {t("deleteMyAccount")}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("deleteYourAccount")}</AlertDialogTitle>
                <AlertDialogDescription>
                  {t("yourConversationsKnowledgeBase")}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("cancel2")}</AlertDialogCancel>
                <AlertDialogAction
                  disabled={deleting}
                  onClick={handleDeleteAccount}
                  className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                >
                  {deleting ? t("deleting") : t("yesDeleteMyAccount")}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        }
      />
      {/* Erasing what agents noted about you, beside erasing the account itself:
          both are "remove me" decisions, and the memory list has no room for it. */}
      <ForgetMyself />
    </div>
  );
}
