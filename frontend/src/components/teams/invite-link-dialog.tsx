"use client";

import { isLoopbackAddress } from "@/lib/local-server";
import { useState } from "react";
import { Link2 } from "lucide-react";
import { CopyIcon } from "@/components/ui/copy-icon";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useAssignableRoles, useInvitations, useRoleCatalog, useRoleLabel } from "@/hooks";
import { roleChoice, selectedAssignable } from "@/lib/assignable-roles";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { useTranslations } from "next-intl";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { serverOrigin } from "@/lib/server-origin";

interface InviteLinkDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  orgId: string;
}

/**
 * A link that admits whoever holds it.
 *
 * The flow it replaces is twenty individual invitations, each needing an
 * address somebody has to collect first. This is one URL to paste into a
 * channel.
 *
 * That convenience is exactly the risk, so the two guards are on the same
 * screen as the button rather than buried in settings: how many people it
 * admits, and whose addresses. A link with neither only holds while the URL
 * itself is treated as a secret - which a link in a channel is not - and the
 * dialog says so instead of leaving it to be worked out later.
 */
export function InviteLinkDialog({ open, onOpenChange, orgId }: InviteLinkDialogProps) {
  const t = useTranslations("teams");
  const start = useTranslations("start");
  const { createLink } = useInvitations(orgId);
  const { copy, copied } = useCopyToClipboard();
  const assignable = useAssignableRoles();
  // Said rather than left to an empty picker (#1028).
  const { error: rolesError } = useRoleCatalog();

  const [chosen, setChosen] = useState("");
  const roleLabel = useRoleLabel();
  const [maxUses, setMaxUses] = useState("25");
  const [domain, setDomain] = useState("");
  const [link, setLink] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  // Member where this caller may offer it, and never a role their own does not
  // outrank: the link is minted with whatever this says (#1028).
  const role = selectedAssignable(assignable, chosen);

  const close = () => {
    onOpenChange(false);
    // Cleared on the way out: reopening should not show a link somebody may
    // already have revoked, and the token is not fetchable again anyway.
    setChosen("");
    setLink(null);
    setDomain("");
    setMaxUses("25");
  };

  const submit = async () => {
    if (role === "") return;
    setPending(true);
    const created = await createLink({
      ...roleChoice(role),
      max_uses: maxUses.trim() === "" ? null : Number(maxUses),
      email_domain: domain.trim() || null,
    });
    setPending(false);
    if (created) setLink(created);
  };

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : close())}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Link2 className="h-4 w-4" />
            {t("inviteWithLink")}
          </DialogTitle>
          <DialogDescription>{t("oneUrlAnybodyCan")}</DialogDescription>
        </DialogHeader>

        {typeof window !== "undefined" && isLoopbackAddress(serverOrigin()) && (
          <p role="note" className="text-muted-foreground text-sm">
            {start("localTeamWarning")}
          </p>
        )}
        {link === null ? (
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="link-role">{t("joinAs")}</Label>
              {rolesError ? (
                <p className="text-destructive-ink text-sm">{t("rolesUnavailable")}</p>
              ) : (
                <Select value={role} onValueChange={setChosen}>
                  <SelectTrigger id="link-role" className="capitalize">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {assignable.map((option) => (
                      <SelectItem key={option} value={option} className="capitalize">
                        {roleLabel(option)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="link-uses">{t("howManyPeople")}</Label>
                <Input
                  id="link-uses"
                  type="number"
                  min="1"
                  max="500"
                  value={maxUses}
                  onChange={(event) => setMaxUses(event.target.value)}
                  placeholder={t("unlimited")}
                />
                <p className="text-muted-foreground text-xs">{t("emptyMeansUnlimited")}</p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="link-domain">{t("onlyEmailDomain")}</Label>
                <Input
                  id="link-domain"
                  value={domain}
                  onChange={(event) => setDomain(event.target.value)}
                  placeholder={t("acmeCom")}
                  className="font-mono"
                />
                <p className="text-muted-foreground text-xs">{t("optionalWorthSetting")}</p>
              </div>
            </div>

            {maxUses.trim() === "" && domain.trim() === "" && (
              <p className="text-muted-foreground border-border rounded-md border border-dashed p-3 text-xs">
                {t.rich("openLinkWarning", {
                  role: roleLabel(role),
                  as: (chunks) => <span className="font-medium capitalize">{chunks}</span>,
                })}
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <p className="text-muted-foreground text-sm">{t("copyNowShownOnce")}</p>
            <div className="flex items-start gap-2">
              <code className="bg-muted min-w-0 flex-1 overflow-x-auto rounded-md p-2 font-mono text-xs">
                {link}
              </code>
              <Button
                variant="outline"
                size="sm"
                onClick={() => copy(link)}
                aria-label={t("copyLink")}
              >
                <CopyIcon copied={copied} className="h-4 w-4" />
              </Button>
            </div>
          </div>
        )}

        <DialogFooter>
          {link === null ? (
            <>
              <Button variant="ghost" onClick={close}>
                {t("cancel2")}
              </Button>
              <Button onClick={submit} disabled={pending || role === ""}>
                {t("createLink")}
              </Button>
            </>
          ) : (
            <Button onClick={close}>{t("done")}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
