"use client";

import { IconTooltip } from "@/components/ui/tooltip";
import { useRef, useState, type ReactNode } from "react";
import { Plus, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  ActionSheetButton,
  ActionSheetGroup,
  ActionSheetHeader,
} from "@/components/ui/action-sheet";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { MENU_BUTTON_HOVER, MENU_ITEM_FOCUS, MENU_ROW } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";

interface ComposerAction {
  key: string;
  icon: LucideIcon;
  label: string;
  /** A line under a muted row saying why it is muted. */
  description?: string;
  muted?: boolean;
  disabled?: boolean;
  run: () => void;
}

/**
 * Secondary controls use a small anchored panel, not an always-visible toolbar.
 * On a phone the panel is an action sheet from the bottom edge instead: the
 * actions and the controls as grouped rows a thumb can reach.
 */
export function ChatComposerMenu({
  actions,
  disabled,
  marked,
  children,
}: {
  actions: readonly ComposerAction[];
  disabled?: boolean;
  /** Something is chosen behind the `+` - the chat's project - named as the trigger's title. */
  marked?: string;
  children?: ReactNode;
}) {
  const input = useTranslations("chat.input");
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const phone = usePhoneLayout();
  const trigger = (
    <button
      type="button"
      disabled={disabled}
      data-chat-attach-trigger
      aria-label={input("addToMessage")}
      title={marked}
      onClick={phone ? () => setOpen(true) : undefined}
      className="chat-attach-trigger focus-visible:ring-ring hover:bg-muted relative grid size-9 shrink-0 place-items-center rounded-full outline-none focus-visible:ring-2"
    >
      <Plus className="size-5 transition-transform duration-150" aria-hidden />
      {marked && (
        <span
          data-testid="composer-project-mark"
          aria-hidden
          className="bg-foreground absolute top-1.5 right-1.5 size-1.5 rounded-full"
        />
      )}
    </button>
  );

  if (phone) {
    return (
      <>
        {trigger}
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="bottom" className="bg-background rounded-t-3xl">
            <ActionSheetHeader
              title={input("addToMessage")}
              closeLabel={input("closeSheet")}
              onClose={() => setOpen(false)}
            />
            <div className="flex flex-col gap-3 px-4 pt-2 pb-4">
              {actions.length > 0 && (
                <ActionSheetGroup>
                  {actions.map((action) => (
                    <ActionSheetButton
                      key={action.key}
                      icon={action.icon}
                      label={action.label}
                      hint={action.muted ? action.description : undefined}
                      muted={action.muted}
                      disabled={action.disabled}
                      onClick={() => {
                        setOpen(false);
                        action.run();
                      }}
                    />
                  ))}
                </ActionSheetGroup>
              )}
              {children && <ActionSheetGroup>{children}</ActionSheetGroup>}
            </div>
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <IconTooltip label={input("addToMessage")}>
        <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      </IconTooltip>
      <PopoverContent
        ref={panel}
        tabIndex={-1}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          panel.current?.focus({ preventScroll: true });
        }}
        data-chat-popover
        aria-label={input("addToMessage")}
        side="bottom"
        align="start"
        sideOffset={8}
        collisionPadding={12}
        className="max-h-[min(480px,var(--radix-popover-content-available-height))] w-72 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-2xl p-1.5"
        onInteractOutside={(event) => {
          if (
            document.querySelector(".driver-popover") ||
            (event.target instanceof Element &&
              event.target.closest("[data-coding-account-connect]"))
          )
            event.preventDefault();
        }}
      >
        {actions.map((action) => (
          <button
            type="button"
            key={action.key}
            disabled={action.disabled}
            className={cn(
              MENU_ITEM_FOCUS,
              MENU_BUTTON_HOVER,
              MENU_ROW,
              "focus-visible:ring-ring hover:bg-foreground/[0.09] min-h-10 w-full gap-3 px-3 text-left text-sm focus-visible:ring-2 focus-visible:ring-inset disabled:opacity-50",
              action.muted && "text-muted-foreground py-2",
            )}
            onClick={() => {
              setOpen(false);
              action.run();
            }}
          >
            <action.icon className="text-muted-foreground size-4 shrink-0" aria-hidden />
            {action.muted && action.description ? (
              <span className="min-w-0">
                <span className="block">{action.label}</span>
                <span className="block text-xs">{action.description}</span>
              </span>
            ) : (
              action.label
            )}
          </button>
        ))}
        {children && <div className="border-border mt-1 border-t pt-1">{children}</div>}
      </PopoverContent>
    </Popover>
  );
}
