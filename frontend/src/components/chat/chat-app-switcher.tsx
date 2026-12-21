"use client";

import { useCallback, useMemo, useRef } from "react";
import { ChevronDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { AppIcon } from "@/components/icons/product-icons";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAppPreview } from "./chat-app-preview";
import { latestApps, type ChatApp } from "./chat-apps";
import { useRequiredChatWorkspace } from "./chat-workspace-context";

/** Leave the header mounted so the menu can restore focus after a switch. */
export function ChatAppSwitcher({ app, label }: { app: ChatApp; label: string }) {
  const t = useTranslations("chat.workspace");
  const { apps, showApp } = useRequiredChatWorkspace();
  const choices = useMemo(() => latestApps(apps), [apps]);
  const trigger = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const bindTrigger = useCallback((button: HTMLButtonElement | null) => {
    // Publishing a revision of the only App can remove the focused menu.
    if (!button && trigger.current?.matches(':focus, [data-state="open"]')) {
      heading.current?.focus({ preventScroll: true });
    }
    trigger.current = button;
  }, []);
  return (
    <h2 ref={heading} tabIndex={-1} className="text-[0.9375rem] leading-5 font-medium">
      {choices.length < 2 ? (
        <span className="block truncate" title={label}>
          {label}
        </span>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger
            ref={bindTrigger}
            aria-label={`${label} · ${t("switchApp")}`}
            title={label}
            data-press-feedback="quiet"
            className="group hover:after:bg-foreground/5 focus-visible:after:ring-ring data-[state=open]:after:bg-foreground/5 flex max-w-full items-center gap-1 text-start outline-none select-none after:absolute after:-inset-1 after:rounded-lg focus-visible:after:ring-2"
          >
            <span className="truncate">{label}</span>
            <ChevronDown
              aria-hidden
              className="text-muted-foreground size-4 shrink-0 group-data-[state=open]:rotate-180"
            />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" sideOffset={24} className="w-72" data-phone-actions>
            <DropdownMenuLabel>
              {t("apps")} · {choices.length}
            </DropdownMenuLabel>
            <DropdownMenuRadioGroup
              value={app.id}
              onValueChange={(id) => showApp(id, trigger.current ?? undefined)}
            >
              {choices.map((choice) => (
                <AppOption
                  key={choice.id}
                  app={
                    choice.published && choice.published.artifactId === app.published?.artifactId
                      ? app
                      : choice
                  }
                />
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </h2>
  );
}

function AppOption({ app }: { app: ChatApp }) {
  const t = useTranslations("chat");
  const { title } = useAppPreview(app);
  const label = title || t("workspace.livePreview");
  return (
    <DropdownMenuRadioItem value={app.id} indicator="check" textValue={label} className="gap-3">
      <AppIcon aria-hidden className="text-muted-foreground" />
      <span className="min-w-0">
        <span className="line-clamp-2 font-medium wrap-anywhere" title={label}>
          {label}
        </span>
        <span className="text-muted-foreground block text-xs">
          {app.published
            ? t("tools.artifactVersion", { version: app.published.version })
            : t(app.call.status === "pending" ? "workspace.writing" : "workspace.publishing")}
        </span>
      </span>
    </DropdownMenuRadioItem>
  );
}
