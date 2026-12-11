"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Plus, Trash2 } from "lucide-react";
import { SETTINGS_ROWS, SectionCard } from "@/components/settings/settings-section";
import { cn } from "@/lib/utils";
import {
  Button,
  FormField,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import type { CurrencySettings } from "@/lib/currency-api";

export function CurrencySettingsEditor({
  value,
  effective,
  disabled,
  onChange,
}: {
  value: CurrencySettings | null;
  effective: CurrencySettings;
  disabled?: boolean;
  onChange: (value: CurrencySettings | null) => void;
}) {
  const t = useTranslations("currencies");
  const id = useId();
  const [code, setCode] = useState("");
  const [rate, setRate] = useState("");
  const current = value ?? effective;
  const entries = Object.entries(current.rates);
  const canAdd =
    /^[A-Z]{3}$/.test(code) &&
    !(code in current.rates) &&
    Number(rate) > 0 &&
    Number.isFinite(Number(rate));
  return (
    <SectionCard
      framed
      title={t("title")}
      description={t("manualRates")}
      action={
        value !== null && (
          <Button type="button" variant="ghost" disabled={disabled} onClick={() => onChange(null)}>
            {t("reset")}
          </Button>
        )
      }
    >
      <fieldset disabled={disabled} className={cn("min-w-0", SETTINGS_ROWS)}>
        <legend className="sr-only">{t("title")}</legend>
        <FormField layout="row" label={t("deploymentDefault")} htmlFor={`${id}-default`}>
          <Select
            value={current.default_currency}
            disabled={disabled}
            onValueChange={(currency) => onChange({ ...current, default_currency: currency })}
          >
            <SelectTrigger id={`${id}-default`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {entries.map(([currency]) => (
                <SelectItem key={currency} value={currency}>
                  {currency}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>
        {entries.map(([currency, amount]) => (
          <FormField
            key={currency}
            layout="row"
            label={t("rate", { currency })}
            htmlFor={`${id}-${currency}`}
            // USD is the unit every rate is in, so it has no remove at all
            // rather than a greyed-out one.
            aside={
              currency !== "USD" && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("remove", { currency })}
                  disabled={disabled || currency === current.default_currency}
                  onClick={() =>
                    onChange({
                      ...current,
                      rates: Object.fromEntries(entries.filter(([key]) => key !== currency)),
                    })
                  }
                >
                  <Trash2 aria-hidden />
                </Button>
              )
            }
          >
            <Input
              id={`${id}-${currency}`}
              type="number"
              min="0"
              step="any"
              disabled={currency === "USD"}
              value={amount}
              onChange={(event) =>
                onChange({
                  ...current,
                  rates: { ...current.rates, [currency]: event.target.value },
                })
              }
            />
          </FormField>
        ))}
        <FormField
          layout="row"
          label={t("add")}
          htmlFor={`${id}-code`}
          aside={
            <>
              <Input
                id={`${id}-rate`}
                className="w-36"
                type="number"
                min="0"
                step="any"
                placeholder={t("newRate")}
                aria-label={t("newRate")}
                value={rate}
                onChange={(event) => setRate(event.target.value)}
              />
              <Button
                type="button"
                variant="outline"
                size="icon"
                aria-label={t("add")}
                disabled={disabled || !canAdd}
                onClick={() => {
                  onChange({ ...current, rates: { ...current.rates, [code]: rate } });
                  setCode("");
                  setRate("");
                }}
              >
                <Plus aria-hidden />
              </Button>
            </>
          }
        >
          <Input
            id={`${id}-code`}
            maxLength={3}
            placeholder={t("code")}
            aria-label={t("code")}
            value={code}
            onChange={(event) => setCode(event.target.value.toUpperCase())}
          />
        </FormField>
      </fieldset>
    </SectionCard>
  );
}
