"use client";

import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { IconButton } from "@/components/ui";
import { ROUTES } from "@/lib/constants";

/**
 * What a page header would hold, floating over the canvas: the way back, the
 * workflow's name and where it stands on the left, what is done with it on the
 * right. A phone keeps the ordinary header, which has the room this one saves.
 */
export function EditorBars({
  name,
  icon,
  status,
  children,
}: {
  name: string;
  icon: ReactNode;
  status: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("pages.workflows");
  return (
    <header className="pointer-events-none absolute inset-x-4 top-4 z-20 flex flex-wrap items-start justify-between gap-3">
      <div className="panel pointer-events-auto flex min-w-0 items-center gap-2 rounded-2xl p-1.5 pr-3">
        <IconButton asChild aria-label={t("title")} title={t("title")}>
          <Link href={ROUTES.WORKFLOWS}>
            <ArrowLeft />
          </Link>
        </IconButton>
        {icon}
        <h1 className="max-w-72 truncate text-sm font-semibold" title={name}>
          {name}
        </h1>
        {status}
      </div>
      <div className="panel pointer-events-auto flex items-center gap-2 rounded-2xl p-1.5 empty:hidden">
        {children}
      </div>
    </header>
  );
}
