"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { pathInCurrentLocale } from "@/lib/locale-routing";

export function RoomsDisabled({ showChatLink = false }: { showChatLink?: boolean }) {
  const t = useTranslations("rooms");
  const nav = useTranslations("nav");
  const pathname = usePathname();
  return (
    <div className="grid min-h-0 flex-1 place-content-center justify-items-center gap-3 p-6 text-center">
      <h1 className="text-lg font-semibold">{t("disabled")}</h1>
      {showChatLink && (
        <Button asChild variant="outline">
          <Link href={pathInCurrentLocale(pathname, "/chat")}>{nav("chat")}</Link>
        </Button>
      )}
    </div>
  );
}
