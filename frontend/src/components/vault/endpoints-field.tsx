"use client";

import { useTranslations } from "next-intl";

import { FormField, Textarea } from "@/components/ui";
import type { SecretKind } from "@/types/secrets";

/** The lines typed into the field, as the list the vault stores. */
export function endpointsOf(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

/**
 * What the server said about the endpoints, wherever it put it.
 *
 * A refusal of one address comes back on `endpoints.<index>`, so it is shown with
 * the line it is about.
 */
export function endpointsError(
  errors: Readonly<Record<string, string>>,
  t: (key: string, values: Record<string, string | number>) => string,
): string | undefined {
  if (errors.endpoints) return errors.endpoints;
  const entry = Object.entries(errors).find(([field]) => field.startsWith("endpoints."));
  if (entry === undefined) return undefined;
  const index = Number(entry[0].split(".")[1]);
  return Number.isInteger(index)
    ? t("endpointsLine", { line: index + 1, message: entry[1] })
    : entry[1];
}

/**
 * Whether a key of this kind is stored with the addresses it may be sent to: an
 * API key, and the key a model profile signs its member assertions with, whose
 * tokens vouch for a member as surely as the key for as long as they live.
 */
export function storedWithEndpoints(kind: SecretKind): boolean {
  return kind === "api_key" || kind === "member_assertion_key";
}

/** Every field name a form holding this field can be refused on. */
export const ENDPOINT_FIELDS = [
  "endpoints",
  ...Array.from({ length: 20 }, (_, i) => `endpoints.${i}`),
];

/**
 * Where a key may be sent when a member types the address beside it.
 *
 * Typed here, with the value, because pairing a key with an address later would
 * let somebody who cannot read the key have it sent where they can. A provider's
 * own API needs nothing here.
 */
export function EndpointsField({
  value,
  onChange,
  error,
  disabled,
  idPrefix,
}: {
  value: string;
  onChange: (value: string) => void;
  error?: string;
  disabled?: boolean;
  idPrefix: string;
}) {
  const t = useTranslations("vault");
  return (
    <FormField
      label={t("endpointsLabel")}
      htmlFor={`${idPrefix}-endpoints`}
      description={t("endpointsHelp")}
      error={error}
    >
      <Textarea
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        rows={2}
        spellCheck={false}
        autoComplete="off"
        // i18n-exempt: an example address, not copy
        placeholder="https://gateway.example.com/v1"
        className="font-mono text-xs"
      />
    </FormField>
  );
}
