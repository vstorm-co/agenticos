"use client";

import { useTranslations } from "next-intl";

import { Input } from "@/components/ui";
import { Label } from "@/components/ui/label";

const NUMBER_PREFIX = /^[A-Za-z][A-Za-z0-9]{0,9}$/;

/** An empty prefix, or a few letters and digits; `NumberPrefix` in the service. */
export function prefixReady(prefix: string): boolean {
  return prefix === "" || NUMBER_PREFIX.test(prefix);
}

/** What an automatic number is shown after: `AOS` makes `AOS-431`. Optional. */
export function NumberPrefixField({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const t = useTranslations("tables.columnMenu");
  const invalid = !prefixReady(value);
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{t("prefix")}</Label>
      <Input
        id={id}
        value={value}
        maxLength={10}
        placeholder="AOS"
        aria-invalid={invalid || undefined}
        aria-describedby={`${id}-hint`}
        onChange={(event) => onChange(event.target.value.toUpperCase())}
      />
      <p
        id={`${id}-hint`}
        className={invalid ? "text-destructive-ink text-xs" : "text-muted-foreground text-xs"}
      >
        {t(invalid ? "prefixInvalid" : "prefixHint", { example: `${value || "AOS"}-431` })}
      </p>
    </div>
  );
}
