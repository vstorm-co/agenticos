"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { getErrorMessage } from "@/lib/api-error";
import { useChanged } from "@/hooks/use-changed";
import {
  Building2,
  Copy,
  KeyRound,
  Mail,
  MonitorSmartphone,
  Shield,
  ShieldOff,
  Trash2,
  UserX,
} from "lucide-react";
import { toast } from "sonner";

import { UserEmailConfirmation } from "./user-email-confirmation";
import { UserPasswordReset } from "./user-password-reset";
import { LoadingState } from "@/components/states";
import { EntityAvatar } from "@/components/ui/entity-avatar";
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
  Badge,
  Button,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import type { AdminUser } from "@/types";
import { apiClient } from "@/lib/api-client";
import { formatDateTime } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import { useLocale, useTranslations } from "next-intl";

interface UserDetailDrawerProps {
  user: AdminUser | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onUpdate: (userId: string, patch: Partial<AdminUser>) => void;
  onDelete: (userId: string) => void;
  onImpersonate: (userId: string) => Promise<boolean>;
  onEmailConfirmation: (userId: string, confirmed: boolean) => void;
}

interface ConversationStub {
  id: string;
  title?: string | null;
  created_at: string;
  message_count?: number;
}

interface Membership {
  organization_id: string;
  name: string;
  slug: string;
  is_personal: boolean;
  role: string;
}

interface UserDetail {
  memberships: Membership[];
  last_seen_at: string | null;
  active_sessions: number;
  newest_session_at: string | null;
}

export function UserDetailDrawer({
  user,
  open,
  onOpenChange,
  onUpdate,
  onDelete,
  onImpersonate,
  onEmailConfirmation,
}: UserDetailDrawerProps) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("admin");
  const locale = useLocale();
  const currentUserId = useAuthStore((state) => state.user?.id);
  // Server data through the query layer, which is where `.claude/rules/frontend.md`
  // says it lives. It was three pieces of state and an effect: a list, a loading
  // flag, and a reset when the drawer closed - all of which `useQuery` already
  // has, including not firing at all while `enabled` is false.
  const {
    data: conversations = null,
    isPending: convsLoading,
    error: convsError,
  } = useQuery({
    queryKey: qk.admin.conversations({ userId: user?.id, limit: 8 }),
    queryFn: () =>
      apiClient
        .get<{ items: ConversationStub[] }>(`/admin/conversations?user_id=${user!.id}&limit=8`)
        .then((d) => d.items),
    enabled: open && Boolean(user),
  });

  // Where this person has access, when they were last here, what is still
  // open - three tables the server assembles, because a client doing it makes
  // three round trips to answer one question (#942).
  const {
    data: detail = null,
    isPending: detailLoading,
    error: detailError,
  } = useQuery({
    queryKey: qk.admin.userDetail(user?.id ?? "none"),
    queryFn: () => apiClient.get<UserDetail>(`/admin/users/${user!.id}/detail`),
    enabled: open && Boolean(user),
  });

  // The row the drawer is showing, kept for as long as the sheet is on screen.
  //
  // The page holds the selected user's *id* and derives the row from the list,
  // so deleting one takes the row out from under an open drawer: `user` becomes
  // null while Radix is still animating the sheet closed, and returning null
  // here tore it out mid-slide. Holding the last one it was given lets the
  // animation finish showing what was deleted, which is what the user asked to
  // look at.
  const [shown, setShown] = useState(user);
  const [resetUserId, setResetUserId] = useState<string | null>(null);
  if (useChanged(user) && user) setShown(user);
  const subject = user ?? shown;

  if (!subject) return null;

  // Your own row does not offer Suspend, Demote or Impersonate: suspending or
  // demoting yourself ends your administration of the deployment (#941), and
  // impersonating yourself is meaningless. Delete stays visible and is refused
  // by the API, because "why can I not delete myself" has an answer worth showing.
  const isSelf = subject.id === currentUserId;
  const changeOpen = (next: boolean) => {
    if (!next) setResetUserId(null);
    onOpenChange(next);
  };

  // Closes because the page under the sheet is about to be somebody else's.
  const handleImpersonate = async () => {
    if (await onImpersonate(subject.id)) onOpenChange(false);
  };

  const copy = async (value: string, message: string) => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(message);
    } catch {
      toast.error(t("copyFailed"));
    }
  };

  return (
    <Sheet open={open} onOpenChange={changeOpen}>
      {/* The same drawer dialect as the run detail: SheetHeader with the
          title and its close, the body scrolling under it, standard tokens. */}
      <SheetContent side="right" className="bg-background w-full sm:max-w-xl">
        <SheetHeader className="bg-card px-5 py-4">
          <SheetTitle className="flex min-w-0 items-center gap-3 text-base">
            <EntityAvatar
              seed={subject.id}
              name={subject.full_name || subject.email}
              imageSrc={`/api/users/avatar/${subject.id}`}
              className="size-10 shrink-0 text-sm"
              ariaHidden
            />
            <span className="min-w-0">
              <span className="text-foreground block truncate">
                {subject.full_name || subject.email.split("@")[0]}
              </span>
              <span className="text-muted-foreground block truncate text-xs font-normal">
                {subject.email}
              </span>
            </span>
          </SheetTitle>
          <SheetClose onClick={() => changeOpen(false)} />
        </SheetHeader>

        <div className="flex-1 scrollbar-thin overflow-y-auto p-5">
          <div className="flex flex-wrap gap-1.5">
            <Badge variant={subject.is_active ? "secondary" : "outline"} className="text-xs">
              {subject.is_active ? t("active") : t("suspended")}
            </Badge>
            {/* One privilege, so one badge. There used to be a second one
                printing `users.role`, which said "user" for every account on
                the deployment - including the ones that administered it. */}
            {subject.is_app_admin && (
              <Badge variant="outline" className="text-xs">
                <Shield className="mr-1 h-3 w-3" />
                {t("appAdmin")}
              </Badge>
            )}
          </div>

          {/* Every row always renders, so the block is the same height for
              every account: `display name` used to appear only when set, and
              the layout moved as an admin stepped through the table. The email
              carries a copy because it is the field people paste. */}
          <dl className="border-border divide-border bg-card mt-4 divide-y rounded-xl border">
            <KV
              label={t("email")}
              value={subject.email}
              mono
              onCopy={() => copy(subject.email, t("emailCopied"))}
            />
            <KV label={t("displayName")} value={subject.full_name || "-"} />
            <KV
              label={t("userId")}
              value={subject.id}
              mono
              onCopy={() => copy(subject.id, t("userIdCopied"))}
            />
            <KV label={t("joined")} value={formatDateTime(subject.created_at, locale)} />
            <KV
              label={t("lastSeen")}
              value={
                detailLoading
                  ? "…"
                  : detailError
                    ? // Not "Never signed in": that is a claim about the
                      // account, and the request that would have supported it
                      // failed. The blocks below say what happened.
                      "-"
                    : detail?.last_seen_at
                      ? formatDateTime(detail.last_seen_at, locale)
                      : // Not a date and not blank: an account created and
                        // never used is a different decision from a dormant
                        // one, and this is the field an admin looks for first.
                        t("neverSignedIn")
              }
            />
          </dl>
          <UserEmailConfirmation
            user={subject}
            onChange={(confirmed) => onEmailConfirmation(subject.id, confirmed)}
          />

          <section className="mt-7">
            <h3 className="text-foreground mb-3 flex items-center gap-2 text-sm font-semibold">
              <Building2 className="h-4 w-4" aria-hidden />
              {t("memberships")}
            </h3>
            {detailLoading ? (
              <LoadingState variant="skeleton-list" rows={2} />
            ) : detailError ? (
              // A failed read and an account in no organization are different
              // sentences, and an admin acting on the second when it was the
              // first is acting on nothing.
              <p className="text-destructive text-xs">
                {getErrorMessage(detailError, tErrors, t("membershipsCouldNotBeRead"))}
              </p>
            ) : !detail || detail.memberships.length === 0 ? (
              <p className="text-muted-foreground text-xs">{t("noMemberships")}</p>
            ) : (
              <ul className="space-y-1">
                {/* The organization links to its admin detail page - a tenant an
                    app admin can open without belonging to it, which the target's
                    own personal organization (the common case here) it never does.
                    That page is a dedicated app-admin read, not an `is_app_admin`
                    bypass on `/orgs/{id}`, which would cascade into full access
                    (#1245). The conversation rows below stay non-links. */}
                {detail.memberships.map((membership) => (
                  <li
                    key={membership.organization_id}
                    className="border-border bg-card flex items-center justify-between gap-2 rounded-lg border px-3 py-2"
                  >
                    <Link
                      href={`${ROUTES.ADMIN_ORGANIZATIONS}/${membership.organization_id}`}
                      className="text-foreground hover:text-primary min-w-0 flex-1 truncate text-xs font-medium hover:underline"
                    >
                      {membership.name}
                    </Link>
                    {membership.is_personal && (
                      <Badge variant="outline" className="shrink-0 text-xs">
                        {t("personalOrg")}
                      </Badge>
                    )}
                    <span className="text-muted-foreground shrink-0 text-xs">
                      {membership.role}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="mt-7">
            <h3 className="text-foreground mb-3 flex items-center gap-2 text-sm font-semibold">
              <MonitorSmartphone className="h-4 w-4" aria-hidden />
              {t("sessions")}
            </h3>
            {detailLoading ? (
              <LoadingState variant="skeleton-list" rows={1} />
            ) : detailError ? (
              <p className="text-destructive text-xs">
                {getErrorMessage(detailError, tErrors, t("sessionsCouldNotBeRead"))}
              </p>
            ) : (
              <p className="text-muted-foreground text-xs">
                {t("openSessions", { count: detail?.active_sessions ?? 0 })}
                {detail?.newest_session_at
                  ? ` · ${t("newestSession", { when: formatDateTime(detail.newest_session_at, locale) })}`
                  : ""}
              </p>
            )}
          </section>

          <section className="mt-7">
            <h3 className="text-foreground mb-3 text-sm font-semibold">
              {t("recentConversations")}
            </h3>
            {convsLoading ? (
              <LoadingState variant="skeleton-list" rows={3} />
            ) : convsError ? (
              // Not "No conversations." - a 502 and an account that has never
              // opened a chat are the same sentence, and an admin acting on the
              // second when it was the first is acting on nothing.
              <p className="text-destructive text-xs">
                {getErrorMessage(convsError, tErrors, t("couldnTLoadConversations"))}
              </p>
            ) : !conversations || conversations.length === 0 ? (
              <p className="text-muted-foreground text-xs">{t("noConversationsFound")}</p>
            ) : (
              <ul className="space-y-1">
                {/* Not links, by decision rather than for want of one (#1245): a
                    conversation is deployment-wide here while Activity is scoped to
                    the admin's active organization, and reading one across tenants
                    would relax the boundary docs/architecture.md keeps - "no way to
                    read a conversation across tenants". The organization above links;
                    a conversation stays text. */}
                {conversations.map((c) => (
                  <li
                    key={c.id}
                    className="border-border bg-card flex items-center justify-between gap-2 rounded-lg border px-3 py-2"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-foreground truncate text-xs font-medium">
                        {c.title || t("untitled")}
                      </p>
                      <p className="text-muted-foreground truncate text-xs">
                        {formatDateTime(c.created_at, locale)}
                        {typeof c.message_count === "number" &&
                          ` · ${t("messageCountShort", { count: c.message_count })}`}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        {/* Weighted by consequence, left to right. Impersonate is the everyday
            one and stays plain; the two that change an account go behind a
            confirmation naming what happens; Delete is last, destructive and
            apart. All four used to be the same `outline` button in one row -
            the two most consequential looking exactly like the least. */}
        <footer className="border-border bg-card flex flex-wrap items-center gap-2 border-t px-5 py-4">
          {subject.is_active && (
            <Button variant="outline" size="sm" onClick={() => setResetUserId(subject.id)}>
              <KeyRound aria-hidden />
              {t("passwordReset")}
            </Button>
          )}
          {open && resetUserId === subject.id && (
            <UserPasswordReset user={subject} onClose={() => setResetUserId(null)} />
          )}
          {!isSelf && (
            <>
              <Button variant="outline" size="sm" onClick={handleImpersonate}>
                <KeyRound className="mr-1.5 h-3.5 w-3.5" />
                {t("impersonate")}
              </Button>
              {subject.is_active ? (
                <Confirm
                  title={t("suspendUserNamed", { email: subject.email })}
                  description={t("suspendSignsThemOutImmediately")}
                  confirmLabel={t("suspendUser")}
                  onConfirm={() => onUpdate(subject.id, { is_active: false })}
                >
                  <Button variant="ghost" size="sm">
                    <UserX className="mr-1.5 h-3.5 w-3.5" />
                    {t("suspend")}
                  </Button>
                </Confirm>
              ) : (
                // Reactivating gives access back, which is the recoverable
                // direction: no confirmation for the button that undoes one.
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onUpdate(subject.id, { is_active: true })}
                >
                  <Mail className="mr-1.5 h-3.5 w-3.5" />
                  {t("reactivate")}
                </Button>
              )}
              {subject.is_app_admin ? (
                <Confirm
                  title={t("demoteUserNamed", { email: subject.email })}
                  description={t("demoteLosesEveryAdminSurface")}
                  confirmLabel={t("demoteUser")}
                  onConfirm={() => onUpdate(subject.id, { is_app_admin: false })}
                >
                  <Button variant="ghost" size="sm">
                    <ShieldOff className="mr-1.5 h-3.5 w-3.5" />
                    {t("demote")}
                  </Button>
                </Confirm>
              ) : (
                <Confirm
                  title={t("promoteUserNamed", { email: subject.email })}
                  description={t("promoteGrantsEveryTenant")}
                  confirmLabel={t("promoteAdmin")}
                  onConfirm={() => onUpdate(subject.id, { is_app_admin: true })}
                >
                  <Button variant="ghost" size="sm">
                    <Shield className="mr-1.5 h-3.5 w-3.5" />
                    {t("promoteAdmin")}
                  </Button>
                </Confirm>
              )}
            </>
          )}

          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="destructive-ghost" size="sm" className="ml-auto">
                <Trash2 className="mr-1.5 h-3.5 w-3.5" />
                {t("delete")}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t("deleteUserNamed", { email: subject.email })}
                </AlertDialogTitle>
                <AlertDialogDescription>{t("permanentlyRemovesUserTheir")}</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
                <AlertDialogAction
                  onClick={() => {
                    onDelete(subject.id);
                    onOpenChange(false);
                  }}
                  className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                >
                  {t("deleteUser")}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </footer>
      </SheetContent>
    </Sheet>
  );
}

function KV({
  label,
  value,
  mono,
  onCopy,
}: {
  label: string;
  value: string;
  mono?: boolean;
  onCopy?: () => void;
}) {
  const t = useTranslations("admin");
  return (
    <div className="flex items-center justify-between gap-3 px-4 py-2.5">
      <dt className="text-muted-foreground shrink-0 text-xs">{label}</dt>
      <dd className="flex min-w-0 items-center gap-2 text-right wrap-anywhere">
        <span className={mono ? "text-foreground font-mono text-xs" : "text-foreground text-xs"}>
          {value}
        </span>
        {onCopy && (
          <button
            type="button"
            onClick={onCopy}
            className="text-muted-foreground hover:text-foreground inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md transition-colors"
            title={t("copy")}
          >
            <Copy className="h-3 w-3" />
          </button>
        )}
      </dd>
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
