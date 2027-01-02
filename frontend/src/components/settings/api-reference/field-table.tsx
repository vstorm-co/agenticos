"use client";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useTranslations } from "next-intl";

import type { FieldRow } from "@/lib/openapi/reference";

/** Parameters or body fields: name, where it goes, its type and what it means. */
export function FieldTable({ rows, showLocation }: { rows: FieldRow[]; showLocation: boolean }) {
  const t = useTranslations("apiReference");
  if (usePhoneLayout())
    return (
      <div className="divide-border border-border divide-y rounded-xl border px-3">
        {rows.map((row) => (
          <details key={JSON.stringify([row.location, row.name])}>
            <summary className="min-h-11 cursor-pointer py-3 text-sm wrap-anywhere">
              <code>{row.name}</code>
              {row.required && (
                <span className="text-destructive-ink ms-1">{t("requiredMark")}</span>
              )}
            </summary>
            <dl className="[&_dt]:text-muted-foreground grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 pb-3 text-xs wrap-anywhere">
              {showLocation && (
                <>
                  <dt>{t("location")}</dt>
                  <dd>{row.location}</dd>
                </>
              )}
              <dt>{t("type")}</dt>
              <dd className="font-mono">{row.type}</dd>
              {row.description && (
                <>
                  <dt>{t("fieldDescription")}</dt>
                  <dd>{row.description}</dd>
                </>
              )}
            </dl>
          </details>
        ))}
      </div>
    );
  return (
    <div className="-mx-1 overflow-x-auto px-1">
      <table className="w-full min-w-[32rem] text-left text-xs">
        <thead className="text-muted-foreground">
          <tr className="border-b">
            <th className="py-1.5 pr-3 font-medium">{t("name")}</th>
            {showLocation && <th className="py-1.5 pr-3 font-medium">{t("location")}</th>}
            <th className="py-1.5 pr-3 font-medium">{t("type")}</th>
            <th className="py-1.5 font-medium">{t("fieldDescription")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.location ?? "body"}-${row.name}`} className="border-b last:border-0">
              <td className="py-1.5 pr-3 align-top font-mono whitespace-nowrap">
                {row.name}
                {row.required && (
                  <span className="text-destructive-ink ml-1">{t("requiredMark")}</span>
                )}
              </td>
              {showLocation && (
                <td className="text-muted-foreground py-1.5 pr-3 align-top">{row.location}</td>
              )}
              <td className="py-1.5 pr-3 align-top font-mono whitespace-nowrap">{row.type}</td>
              <td className="text-muted-foreground py-1.5 align-top">{row.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
