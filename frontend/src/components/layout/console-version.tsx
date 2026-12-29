"use client";

import { ArrowUpRight } from "lucide-react";
import { useTranslations } from "next-intl";

import { version } from "../../../package.json";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useReleaseUpdate } from "@/hooks/use-release-update";
import { isNewerRelease } from "@/lib/releases";
import { isAppAdmin } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";

/** The console's version, for an operator, as the account menu's last lines. */
export function ConsoleVersionLine() {
  const operator = useAuthStore((state) => isAppAdmin(state.user));
  return operator ? <OperatorVersion /> : null;
}

function OperatorVersion() {
  const t = useTranslations("nav");
  const { data } = useReleaseUpdate();
  const release = data?.latest;
  return (
    <>
      {release && isNewerRelease(version, release.version) && (
        <DropdownMenuItem asChild>
          <a href={release.url} target="_blank" rel="noopener noreferrer">
            <ArrowUpRight className="h-4 w-4" aria-hidden />
            {t("updateAvailable", { version: release.version })}
          </a>
        </DropdownMenuItem>
      )}
      <p className="text-muted-foreground px-2 pt-1 pb-1.5 text-xs tabular-nums select-all">
        {t("consoleVersion", { version })}
      </p>
    </>
  );
}
