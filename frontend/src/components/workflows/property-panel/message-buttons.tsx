"use client";

import type { ReactNode } from "react";
import { Plus, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button, Input } from "@/components/ui";
import { isRecord } from "./schema-model";

type Item = { label: string; url?: string | null; value?: string | null };

export function editableButtons(value: unknown): value is Item[] | undefined {
  return (
    value === undefined ||
    (Array.isArray(value) &&
      value.every(
        (item) =>
          isRecord(item) &&
          typeof item.label === "string" &&
          (item.url == null || typeof item.url === "string") &&
          (item.value == null || typeof item.value === "string") &&
          !(item.url != null && item.value != null),
      ))
  );
}

export function MessageButtons({
  items = [],
  actions,
  disabled,
  error,
  onChange,
}: {
  items?: Item[];
  actions: ReactNode;
  disabled?: boolean;
  error?: string;
  onChange: (items: Item[]) => void;
}) {
  const t = useTranslations("workflows.messageButtons");
  const change = (index: number, item: Item) =>
    onChange(items.map((old, i) => (i === index ? item : old)));
  return (
    <fieldset disabled={disabled} className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">{t("title")}</span>
        {actions}
      </div>
      {items.map((item, index) => (
        <div key={index} className="space-y-2 rounded-md border p-2">
          <div className="flex items-center gap-1">
            <Input
              aria-label={t("label")}
              placeholder={t("label")}
              value={item.label}
              maxLength={75}
              onChange={(event) => change(index, { ...item, label: event.target.value })}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("remove")}
              onClick={() => onChange(items.filter((_, i) => i !== index))}
            >
              <X className="size-4" />
            </Button>
          </div>
          {item.url != null ? (
            <Input
              type="url"
              aria-label={t("url")}
              placeholder={t("url")}
              value={item.url}
              maxLength={2000}
              onChange={(event) => change(index, { ...item, url: event.target.value })}
            />
          ) : (
            <Input
              aria-label={t("choice")}
              placeholder={t("choice")}
              value={item.value ?? ""}
              maxLength={255}
              onChange={(event) =>
                change(index, { ...item, value: event.target.value || undefined })
              }
            />
          )}
        </div>
      ))}
      {items.length < 3 && (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onChange([...items, { label: "" }])}
          >
            <Plus />
            {t("reply")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onChange([...items, { label: "", url: "" }])}
          >
            <Plus />
            {t("link")}
          </Button>
        </div>
      )}
      {items.some((item) => item.url == null) && (
        <p className="text-muted-foreground text-xs">{t("hint")}</p>
      )}
      {error && (
        <p role="alert" className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </fieldset>
  );
}
