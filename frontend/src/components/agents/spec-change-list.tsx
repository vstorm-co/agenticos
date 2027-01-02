"use client";

import { useCallback } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { useCapabilityCatalog, useModelProfiles } from "@/hooks";
import type { SpecChange } from "@/lib/spec-changes";

/** The longest line of instructions quoted whole; the comparison has the rest. */
const QUOTED = 3;

/** A change in the words the console uses for what changed. */
export function useChangeSentence(): (change: SpecChange) => string {
  const t = useTranslations("specChanges");
  const locale = useLocale();
  const { format } = useMoney();
  const { capabilities } = useCapabilityCatalog();
  const { profiles } = useModelProfiles();
  return useCallback(
    (change) => {
      switch (change.kind) {
        case "instructions":
          return t("instructions");
        case "model": {
          const model = profiles.find((profile) => profile.id === change.after);
          return model ? t("modelTo", { name: model.label }) : t("model");
        }
        case "budget":
          return change.after === null
            ? t("limitRemoved")
            : t("limitTo", { amount: format(change.after, locale) });
        case "capability":
          return t(`capability.${change.change}`, {
            name: capabilities.find((entry) => entry.id === change.id)?.name ?? change.id,
          });
        case "linked":
          return t(`linked.${change.field}`);
        case "other":
          return t("other", { count: change.count });
      }
    },
    [t, locale, format, capabilities, profiles],
  );
}

/** Each change on a line of its own, instructions quoted as they were written. */
export function ChangeList({ changes }: { changes: readonly SpecChange[] }) {
  const t = useTranslations("specChanges");
  const say = useChangeSentence();
  if (changes.length === 0) return <p className="text-muted-foreground text-sm">{t("nothing")}</p>;
  return (
    <ul className="space-y-2 text-sm">
      {changes.map((change, index) => (
        <li key={index} className="min-w-0 wrap-anywhere">
          {say(change)}
          {change.kind === "linked" && (
            <span className="text-muted-foreground ml-2 tabular-nums">
              {change.added > 0 && `+${change.added}`} {change.removed > 0 && `−${change.removed}`}
            </span>
          )}
          {change.kind === "instructions" && (
            <ul className="mt-1 space-y-0.5">
              {change.removed.slice(0, QUOTED).map((line, at) => (
                <li key={`-${at}`} className="text-muted-foreground line-clamp-2">
                  <del>{line}</del>
                </li>
              ))}
              {change.added.slice(0, QUOTED).map((line, at) => (
                <li key={`+${at}`} className="line-clamp-2">
                  <ins className="no-underline">“{line}”</ins>
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}
