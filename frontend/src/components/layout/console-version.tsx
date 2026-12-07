"use client";

import { ArrowUpRight, CircleArrowUp } from "lucide-react";
import { useTranslations } from "next-intl";
import { version } from "../../../package.json";
import { useReleaseUpdate } from "@/hooks/use-release-update";
import { isNewerRelease } from "@/lib/releases";
import { cn, isAppAdmin } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

export function ConsoleVersion({ collapsed = false }: { collapsed?: boolean }) {
  const operator = useAuthStore((state) => isAppAdmin(state.user));
  return operator ? <OperatorVersion collapsed={collapsed} /> : null;
}

function OperatorVersion({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const { data } = useReleaseUpdate();
  const release = data?.latest;
  const update = release && isNewerRelease(version, release.version) ? release : null;
  const label = t("consoleVersion", { version });
  const classes = cn("font-mono text-[11px] tabular-nums", !collapsed && "ml-auto");
  // The rail is 56px wide and "v1.104.0" is not: it ran past the edge. The
  // number is one expand away, so the rail keeps only what asks for a hand -
  // an update, as an arrow with its green dot.
  if (collapsed && !update) return null;
  return (
    <span className={classes}>
      <span role="status" className="sr-only">
        {update ? t("updateAvailable", { version: update.version }) : ""}
      </span>
      {update ? (
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={t("updateAvailable", { version: update.version })}
              title={`${label} · ${t("updateAvailable", { version: update.version })}`}
              className={cn(
                "bg-success/10 text-foreground ring-success/25 focus-visible:ring-ring hover:bg-success/15 relative inline-flex min-h-8 items-center gap-1.5 rounded-md ring-1 transition-colors outline-none focus-visible:ring-2",
                collapsed ? "size-8 justify-center" : "px-2",
              )}
            >
              <span
                className={cn(
                  "bg-success size-1.5 shrink-0 rounded-full",
                  collapsed && "absolute top-1 right-1",
                )}
                aria-hidden
              />
              {collapsed ? <CircleArrowUp className="size-4" aria-hidden /> : `v${version}`}
            </button>
          </PopoverTrigger>
          <PopoverContent side="top" align="end" className="w-72 space-y-3 font-sans">
            <h2 className="text-sm font-semibold">{t("updateTitle")}</h2>
            <p className="text-muted-foreground text-sm">
              {t("updateDescription", { current: version, latest: update.version })}
            </p>
            <a
              href={update.url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-foreground focus-visible:ring-ring inline-flex min-h-9 items-center gap-1.5 rounded-md text-sm font-medium underline underline-offset-4 outline-none focus-visible:ring-2"
            >
              {t("viewRelease")}
              <ArrowUpRight className="size-4" aria-hidden />
            </a>
          </PopoverContent>
        </Popover>
      ) : (
        <span
          aria-label={label}
          title={label}
          className={cn(
            "text-muted-foreground inline-flex min-h-8 items-center select-all",
            !collapsed && "pr-2",
          )}
        >
          v{version}
        </span>
      )}
    </span>
  );
}
