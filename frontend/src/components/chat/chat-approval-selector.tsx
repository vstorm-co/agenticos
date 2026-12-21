"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ShieldCheck,
  ShieldAlert,
  ChevronDown,
  ChevronRight,
  Check,
  Hand,
  ArrowUpRight,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useOrganizationList, usePermissions } from "@/hooks";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useOrgStore } from "@/stores/org-store";
import type { ApprovalMode } from "@/stores/chat-controls-store";
import { cn } from "@/lib/utils";
import { ActionSheetHeader } from "@/components/ui/action-sheet";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Perm } from "@/types/permissions";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuLabel,
  DropdownMenuRadioItem,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";

const MODES: readonly ApprovalMode[] = ["follow_agent", "ask_all", "approve_everything"];
const MODE_ICONS = { follow_agent: ShieldCheck, ask_all: Hand, approve_everything: ShieldAlert };
function isMode(value: string): value is ApprovalMode {
  return MODES.some((mode) => mode === value);
}

/** The active standing-consent mode remains visible before a message is sent. */
export function ChatApprovalSelector({
  onChange,
  disabled = false,
  inMenu = false,
  iconOnly = false,
  askAllLocked = false,
  tour,
}: {
  onChange?: (mode: ApprovalMode) => void;
  disabled?: boolean;
  inMenu?: boolean;
  iconOnly?: boolean;
  /** The selected agent hides calls this person may not see; see `locksAskAll`. */
  askAllLocked?: boolean;
  /** The page tour's name for this control, where the tour points at it. */
  tour?: string;
}) {
  const t = useTranslations("chat.controls");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data: orgs } = useOrganizationList();
  const org = orgs?.find((org) => org.id === orgId);
  const mayDecide = can(Perm.approvalsDecide);
  const mayOpenSettings = can(Perm.orgSettings) || can(Perm.budgetsManage) || mayDecide;
  const mayWaive = mayDecide && org?.chat_may_waive_approvals === true;
  const { approvalMode, update } = useSavedChatControls(mayWaive, askAllLocked);
  const Icon = MODE_ICONS[approvalMode];
  const common = useTranslations("common");
  const [open, setOpen] = useState(false);
  const DisclosureIcon = inMenu ? ChevronRight : ChevronDown;
  const unavailable = (mode: ApprovalMode) =>
    disabled ||
    (mode === "approve_everything" && !mayWaive) ||
    (mode === "ask_all" && askAllLocked);

  const choose = (value: string) => {
    if (!isMode(value) || unavailable(value)) return;
    update({ approvalMode: value });
    onChange?.(value);
    setOpen(false);
  };

  const trigger = (
    <button
      type="button"
      data-chat-permission-mode
      {...(inMenu && {
        "aria-haspopup": "dialog" as const,
        "aria-expanded": open,
        onClick: () => setOpen(true),
      })}
      data-tour={tour}
      data-icon-only={iconOnly}
      data-approval-mode={approvalMode}
      title={t("activeApprovalMode", { mode: t(`mode.${approvalMode}`) })}
      disabled={disabled}
      aria-label={t("activeApprovalMode", { mode: t(`mode.${approvalMode}`) })}
      className={cn(
        "group/approval text-muted-foreground hover:bg-muted hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground focus-visible:ring-ring touch:min-h-10 inline-flex h-8 max-w-full min-w-0 items-center gap-1.5 rounded-lg px-2 text-xs transition-colors outline-none focus-visible:ring-2 disabled:opacity-50",
        inMenu && "text-foreground h-auto min-h-12 w-full gap-3 rounded-none px-4 py-2 text-sm",
        iconOnly && "size-9 shrink-0 justify-center px-0",
        iconOnly && approvalMode === "approve_everything" && "text-warning-ink",
        iconOnly && approvalMode === "ask_all" && "text-foreground",
      )}
    >
      <Icon className={cn("size-3.5 shrink-0", inMenu && "size-5")} aria-hidden />
      {inMenu && (
        <span className="me-auto min-w-0 text-start leading-tight">{t("approvalMode")}</span>
      )}
      {!iconOnly && (
        <>
          <span className={cn("truncate", inMenu && "text-muted-foreground text-xs")}>
            {t(`compactMode.${approvalMode}`)}
          </span>
          <DisclosureIcon
            className="size-3 shrink-0 transition-transform group-data-[state=open]/approval:rotate-180 motion-reduce:transition-none"
            aria-hidden
          />
        </>
      )}
    </button>
  );
  const items = MODES.map((mode) => {
    const ModeIcon = MODE_ICONS[mode];
    const title = mode === "ask_all" && askAllLocked ? t("askAllLocked") : undefined;
    const label = (
      <>
        {/* Waiving approvals is marked by its icon alone; the words stay
                    readable in the menu's own colours. */}
        <span
          className={cn(
            "mt-0.5 shrink-0",
            mode === "approve_everything" && mayWaive && "text-warning-ink",
          )}
          aria-hidden
        >
          <ModeIcon className="size-4" />
        </span>
        <span className="min-w-0">
          <span className="block text-sm font-medium">{t(`mode.${mode}`)}</span>
          <span className="text-muted-foreground mt-0.5 block text-xs leading-5 font-normal">
            {t(`modeHint.${mode}`)}
          </span>
        </span>
      </>
    );
    return inMenu ? (
      <button
        key={mode}
        type="button"
        title={title}
        disabled={unavailable(mode)}
        aria-pressed={approvalMode === mode}
        onClick={() => choose(mode)}
        className="phone-press aria-pressed:bg-control active:bg-control flex min-h-11 w-full items-start gap-3 rounded-xl px-3 py-3 text-start disabled:opacity-60"
      >
        {label}
        {approvalMode === mode && (
          <Check className="phone-choice-check ms-auto mt-0.5 size-4 shrink-0" aria-hidden />
        )}
      </button>
    ) : (
      <DropdownMenuRadioItem
        key={mode}
        value={mode}
        indicator="check"
        disabled={unavailable(mode)}
        title={title}
        className="data-[state=checked]:bg-control items-start gap-2.5 px-2.5 py-2 pr-8"
      >
        {label}
      </DropdownMenuRadioItem>
    );
  });

  const settings = org && mayOpenSettings && org.chat_may_waive_approvals === false && (
    <Link
      className={
        inMenu
          ? "text-brand inline-flex min-h-11 items-center gap-2 text-sm underline underline-offset-4"
          : undefined
      }
      href={`/orgs/${org.id}/members?tab=governance`}
    >
      {t("waiverSettings")}
      <ArrowUpRight className="size-4" aria-hidden />
    </Link>
  );
  const notices = (
    <>
      {askAllLocked && (
        <p className="text-muted-foreground mx-2.5 mt-1 text-xs leading-5">{t("askAllLocked")}</p>
      )}
      {!mayWaive && (
        <div className="border-border/60 mx-2.5 mt-1 border-t pt-2 pb-1">
          <p className="text-muted-foreground text-xs leading-5">
            {t(!org ? "waiverUnknown" : !mayDecide ? "waiverPermission" : "waiverOrg")}
          </p>
          {settings &&
            (inMenu ? (
              settings
            ) : (
              <DropdownMenuItem
                asChild
                className="text-brand mt-1 gap-2 px-0 text-xs underline underline-offset-4"
              >
                {settings}
              </DropdownMenuItem>
            ))}
        </div>
      )}
    </>
  );

  if (inMenu) {
    return (
      <>
        {trigger}
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent
            side="bottom"
            dimBackground={false}
            focusContent
            className="overflow-hidden rounded-t-3xl"
          >
            <ActionSheetHeader
              title={t("approvalMode")}
              back
              closeLabel={common("back")}
              onClose={() => setOpen(false)}
            />
            <div className="min-h-0 overflow-y-auto overscroll-contain px-4 pb-4">
              {items}
              {notices}
            </div>
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent
        side="top"
        align="end"
        collisionPadding={12}
        className="w-[23rem] max-w-[calc(100vw-1.5rem)] p-1.5"
      >
        <DropdownMenuLabel className="px-2.5 py-1.5 text-xs font-normal">
          {t("approvalMode")}
        </DropdownMenuLabel>
        <DropdownMenuRadioGroup
          value={approvalMode}
          aria-label={t("approvalMode")}
          onValueChange={choose}
        >
          {items}
        </DropdownMenuRadioGroup>
        {notices}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
