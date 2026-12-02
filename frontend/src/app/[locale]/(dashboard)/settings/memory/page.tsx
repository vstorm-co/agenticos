import { getTranslations } from "next-intl/server";
import { SettingsHeading } from "@/components/settings/settings-heading";
import { MyMemory } from "@/components/memory/my-memory";

/** The caller's own memory; organization roles do not gate access to it. */
export default async function MemoryPage() {
  const t = await getTranslations("pages.memory");
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <SettingsHeading title={t("title")} description={t("description")} />
      <MyMemory />
    </div>
  );
}
