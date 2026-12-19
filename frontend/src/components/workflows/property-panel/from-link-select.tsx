"use client";

import { useTranslations } from "next-intl";

import {
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { FROM_LINK, type InputField } from "@/lib/workflows/input-fields";

interface FromLinkSelectProps {
  field: InputField;
  index: number;
  disabled?: boolean;
  onChange: (patch: Partial<InputField>) => void;
}

/**
 * Whether a form's page fills one field from its link. A field sent without a box
 * cannot be required - the visitor could not supply it - so choosing that clears
 * Required, as the server would refuse it otherwise.
 */
export function FromLinkSelect({ field, index, disabled, onChange }: FromLinkSelectProps) {
  const t = useTranslations("workflows.inputFields");
  return (
    <div className="space-y-1">
      <Label htmlFor={`input-from-link-${index}`}>{t("fromLink")}</Label>
      <Select
        value={field.from_link}
        disabled={disabled}
        onValueChange={(value) => {
          const fromLink = FROM_LINK.find((mode) => mode === value);
          if (fromLink === undefined) return;
          onChange(
            fromLink === "hidden"
              ? { from_link: fromLink, required: false }
              : { from_link: fromLink },
          );
        }}
      >
        <SelectTrigger id={`input-from-link-${index}`}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {FROM_LINK.map((option) => (
            <SelectItem key={option} value={option}>
              {t(`fromLinkOptions.${option}`)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {field.from_link !== "never" && (
        <p className="text-muted-foreground text-xs">{t("fromLinkHint", { name: field.name })}</p>
      )}
    </div>
  );
}
