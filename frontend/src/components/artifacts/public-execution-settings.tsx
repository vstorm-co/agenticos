"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import {
  Badge,
  Button,
  FormField,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import type { ArtifactPublicLink, PublicAppExecution } from "@/types/artifact";

type Props = {
  link: ArtifactPublicLink;
  saving: boolean;
  problem?: string;
  onSave: (value: PublicAppExecution | null) => Promise<boolean>;
};

export function PublicExecutionSettings({ link, saving, problem, onSave }: Props) {
  const t = useTranslations("artifacts");
  const choices = link.execution_choices ?? [];
  const active = link.execution;
  const [selected, setSelected] = useState(
    active?.workflow_version_id ?? choices[0]?.workflow_version_id,
  );
  const [results, setResults] = useState(active?.results ?? false);
  const [uploads, setUploads] = useState((active?.max_files ?? 0) > 0);
  const choice = choices.find((c) => c.workflow_version_id === selected) ?? choices[0];
  if (!choices.length && !active) return null;
  const current = choices.some(
    (c) =>
      c.workflow_version_id === active?.workflow_version_id &&
      c.app_version_id === active?.app_version_id,
  );
  return (
    <section className="space-y-3 border-t pt-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{t("visitorTitle")}</h3>
        <Badge variant={current ? "secondary" : "outline"}>
          {current ? t("visitorEnabled") : t("visitorViewer")}
        </Badge>
      </div>
      {active && (
        <Button
          type="button"
          disabled={saving}
          variant="outline"
          size="sm"
          onClick={() => void onSave(null)}
        >
          {t("visitorStop")}
        </Button>
      )}
      {!active && (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!choice) return;
            const data = new FormData(event.currentTarget);
            void onSave({
              app_version_id: choice.app_version_id,
              workflow_id: choice.workflow_id,
              workflow_version_id: choice.workflow_version_id,
              results,
              retention_hours: Number(data.get("hours")),
              runs_per_minute: Number(data.get("rate")),
              max_files: uploads ? Number(data.get("count")) : 0,
              max_mb: uploads ? Number(data.get("mb")) : 5,
              suffixes: uploads
                ? String(data.get("suffixes")).toLowerCase().split(/[ ,]+/).filter(Boolean)
                : [],
            });
          }}
        >
          <p className="text-muted-foreground text-xs leading-relaxed">{t("visitorWarning")}</p>
          <FormField label={t("visitorAction")} htmlFor="visitor-workflow">
            <Select value={choice?.workflow_version_id} onValueChange={setSelected}>
              <SelectTrigger id="visitor-workflow">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {choices.map((c) => (
                  <SelectItem key={c.workflow_version_id} value={c.workflow_version_id}>
                    {c.name} · {t("versionBadge", { version: c.version })}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label={t("visitorRate")} htmlFor="visitor-rate">
              <Input
                type="number"
                id="visitor-rate"
                min={1}
                max={30}
                name="rate"
                defaultValue={3}
                required
              />
            </FormField>
            <FormField label={t("visitorRetention")} htmlFor="visitor-hours">
              <Input
                type="number"
                id="visitor-hours"
                name="hours"
                min={1}
                max={168}
                defaultValue={24}
                required
              />
            </FormField>
          </div>
          <label className="flex items-center justify-between gap-2 text-sm">
            {t("visitorUpload")}
            <Switch checked={uploads} onCheckedChange={setUploads} />
          </label>
          {uploads && (
            <div className="grid grid-cols-2 gap-3 rounded-xl border p-3">
              <div className="col-span-2">
                <FormField label={t("visitorTypes")} htmlFor="visitor-types">
                  <Input
                    id="visitor-types"
                    name="suffixes"
                    defaultValue="pdf, docx, png"
                    required
                  />
                </FormField>
              </div>
              <FormField label={t("visitorCount")} htmlFor="visitor-count">
                <Input
                  type="number"
                  id="visitor-count"
                  name="count"
                  min={1}
                  max={10}
                  defaultValue={3}
                  required
                />
              </FormField>
              <FormField label={t("visitorLimit")} htmlFor="visitor-limit">
                <Input
                  type="number"
                  id="visitor-limit"
                  name="mb"
                  min={1}
                  max={25}
                  defaultValue={5}
                  required
                />
              </FormField>
            </div>
          )}
          <label className="flex items-center justify-between gap-2 text-sm">
            {t("visitorResults")}
            <Switch checked={results} onCheckedChange={setResults} />
          </label>
          <Button type="submit" disabled={!choice || saving}>
            {t("visitorEnable")}
          </Button>
        </form>
      )}
      {problem && (
        <p role="alert" className="text-destructive text-xs">
          {problem}
        </p>
      )}
    </section>
  );
}
