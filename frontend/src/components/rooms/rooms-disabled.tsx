"use client";

import { useTranslations } from "next-intl";

export function RoomsDisabled() {
  const t = useTranslations("rooms");
  return (
    <div className="grid min-h-0 flex-1 place-content-center p-6 text-center">
      <h1 className="text-lg font-semibold">{t("disabled")}</h1>
    </div>
  );
}
