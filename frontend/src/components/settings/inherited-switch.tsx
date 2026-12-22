"use client";

import { useTranslations } from "next-intl";
import { Button, Switch } from "@/components/ui";

/**
 * One switch for a value that follows a default until somebody sets it. It shows what
 * applies now; flipping it stores the person's choice, and **Use default** clears it.
 * Replaces a three-option select ("Inherit (shown)", "Show", "Hide") whose first option
 * said the same as one of the other two.
 */
export function InheritedSwitch({
  id,
  label,
  override,
  inherited,
  disabled = false,
  describedBy,
  onChange,
}: {
  id: string;
  /** The row's label, so **Use default** says which setting it resets. */
  label: string;
  /** The stored choice; `null` or absent follows the default. */
  override: boolean | null | undefined;
  /** What applies while nothing is stored. */
  inherited: boolean;
  disabled?: boolean;
  describedBy?: string;
  onChange: (value: boolean | null) => void;
}) {
  const t = useTranslations("consoleExperience");
  const following = override == null;
  return (
    <>
      {following ? (
        <span className="text-muted-foreground text-xs">{t("followingDefault")}</span>
      ) : (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="text-muted-foreground h-7 px-2 text-xs"
          disabled={disabled}
          aria-label={t("useDefaultFor", { setting: label })}
          onClick={() => onChange(null)}
        >
          {t("useDefault")}
        </Button>
      )}
      <Switch
        id={id}
        checked={following ? inherited : override}
        disabled={disabled}
        aria-describedby={describedBy}
        onCheckedChange={(next) => onChange(next)}
      />
    </>
  );
}
