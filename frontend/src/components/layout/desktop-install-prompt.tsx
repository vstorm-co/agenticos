"use client";

import { useState } from "react";
import { ArrowUpRight, MonitorDown } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, IconTooltip, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";

const RELEASES = "https://github.com/vstorm-co/agenticos/releases/latest";

/**
 * The desktop app offer as an icon beside the bell: a row of its own in the
 * sidebar sat on every page and pushed the navigation up. The panel says what
 * the app is for, links the release and snoozes the offer on the server.
 */
export function DesktopInstallButton({
  dismiss,
  dismissing = false,
}: {
  dismiss: () => void;
  dismissing?: boolean;
}) {
  const t = useTranslations("layout.desktopInstall");
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <IconTooltip label={t("download")}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label={t("download")}
            className="text-muted-foreground hover:text-foreground size-9 shrink-0 rounded-lg p-0"
          >
            <MonitorDown className="size-4 shrink-0" strokeWidth={1.75} aria-hidden />
          </Button>
        </PopoverTrigger>
      </IconTooltip>
      <PopoverContent
        side="top"
        align="start"
        collisionPadding={12}
        aria-label={t("title")}
        className="w-[min(18rem,calc(100vw-1.5rem))] rounded-xl p-3"
      >
        <p className="text-sm font-medium">{t("title")}</p>
        <p className="text-muted-foreground mt-1 text-xs leading-relaxed">{t("description")}</p>
        {/* Stacked at the panel's full width: side by side they did not fit,
            and wrapped into two buttons of different widths. */}
        <div className="mt-3 grid gap-1.5">
          <Button asChild size="sm" className="w-full">
            <a href={RELEASES} target="_blank" rel="noopener noreferrer">
              {t("download")}
              <ArrowUpRight className="size-3.5" aria-hidden />
            </a>
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-foreground w-full"
            disabled={dismissing}
            onClick={() => {
              dismiss();
              setOpen(false);
            }}
          >
            {t("dismiss")}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
