"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  Button,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { publishPersonalServer, withdrawPersonalServer } from "@/lib/mcp-connections-api";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import type { McpCatalogEntry } from "@/types/mcp";

type Field = NonNullable<McpCatalogEntry["personal_fields"]>[number];
const blank: Field = {
  name: "",
  label: "",
  description: "",
  header: "X-Service-",
  required: true,
  sensitive: true,
  type: "password",
};
const identifier = /^org-([a-z0-9][a-z0-9-]{0,25})-[a-f0-9]{32}$/;

export function McpTemplateDialog({
  servers,
  close,
}: {
  servers: McpCatalogEntry[];
  close: () => void;
}) {
  const templates = servers.filter(
    (server) => server.field_revision && identifier.test(server.key),
  );
  const [selected, setSelected] = useState("new");
  const [busy, setBusy] = useState(false);
  const t = useTranslations("mcp.personalTemplates");
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) close();
      }}
    >
      <DialogContent dismissible={!busy} className={cn(DIALOG_FORM, DIALOG_SCROLL)}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
        </DialogHeader>
        {templates.length > 0 && (
          <Select disabled={busy} value={selected} onValueChange={setSelected}>
            <SelectTrigger aria-label={t("title")} className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="new">{t("new")}</SelectItem>
              {templates.map((server) => (
                <SelectItem key={server.key} value={server.key}>
                  {server.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <TemplateForm
          key={selected}
          original={templates.find((server) => server.key === selected)}
          close={close}
          busy={busy}
          setBusy={setBusy}
        />
      </DialogContent>
    </Dialog>
  );
}

function TemplateForm({
  original,
  close,
  busy,
  setBusy,
}: {
  original?: McpCatalogEntry;
  close: () => void;
  busy: boolean;
  setBusy: (value: boolean) => void;
}) {
  const t = useTranslations("mcp");
  const labels = useTranslations("mcp.personalTemplates");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const client = useQueryClient();
  const [name, setName] = useState(original?.name ?? "");
  const [slug, setSlug] = useState(original?.key.match(identifier)?.[1] ?? "");
  const [url, setUrl] = useState(original?.url ?? "");
  const [fields, setFields] = useState<Field[]>(original?.personal_fields ?? [blank]);
  const [confirm, setConfirm] = useState(false);
  const revise = (index: number, patch: Partial<Field>) =>
    setFields((items) => items.map((item, i) => (index === i ? { ...item, ...patch } : item)));
  const save = async (remove: boolean) => {
    if (remove && !confirm) {
      setConfirm(true);
      return;
    }
    setBusy(true);
    try {
      if (remove && original?.field_revision)
        await withdrawPersonalServer(slug, original.field_revision);
      else
        await publishPersonalServer(slug, original?.field_revision ?? null, {
          name,
          url,
          description: original?.description ?? "",
          personal_fields: fields,
        });
      await Promise.all(
        [qk.mcpServers.catalog(), qk.mcpServers.entries(), qk.mcpServers.lists()].map((queryKey) =>
          client.invalidateQueries({ queryKey }),
        ),
      );
      close();
    } catch (error) {
      toast.error(getErrorMessage(error, errors, t("couldNotSaveServer")));
      setBusy(false);
    }
  };
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void save(false);
      }}
      className="space-y-4"
    >
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        <p className="text-muted-foreground text-sm">{labels("hint")}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Label className="grid gap-1.5">
            {t("displayName")}
            <Input
              required
              maxLength={80}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Label>
          <Label className="grid gap-1.5">
            {t("name")}
            <Input
              required
              readOnly={!!original}
              pattern="[a-z0-9][a-z0-9\-]{0,25}"
              maxLength={26}
              value={slug}
              onChange={(event) => setSlug(event.target.value)}
            />
          </Label>
        </div>
        <Label className="grid gap-1.5">
          {t("serverUrl")}
          <Input
            type="url"
            required
            pattern="https://.+"
            placeholder="https://example.com/mcp"
            maxLength={2048}
            value={url}
            onChange={(event) => setUrl(event.target.value)}
          />
        </Label>
        {fields.map((field, index) => (
          <div key={index} className="bg-muted/25 space-y-3 rounded-xl border p-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Label className="grid gap-1.5">
                {labels("variable")}
                <Input
                  required
                  placeholder="ACCOUNT_ID"
                  maxLength={48}
                  pattern="[A-Z][A-Z0-9_]*"
                  value={field.name}
                  onChange={(event) => revise(index, { name: event.target.value.toUpperCase() })}
                />
              </Label>
              <Label className="grid gap-1.5">
                {labels("header")}
                <Input
                  required
                  maxLength={80}
                  value={field.header}
                  onChange={(event) => revise(index, { header: event.target.value })}
                />
              </Label>
              <Label className="grid gap-1.5">
                {t("displayName")}
                <Input
                  required
                  maxLength={80}
                  value={field.label}
                  onChange={(event) => revise(index, { label: event.target.value })}
                />
              </Label>
              <Label className="grid gap-1.5">
                {labels("help")}
                <Input
                  maxLength={240}
                  value={field.description}
                  onChange={(event) => revise(index, { description: event.target.value })}
                />
              </Label>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <Label className="flex items-center gap-2">
                <Switch
                  checked={field.required}
                  onCheckedChange={(required) => revise(index, { required })}
                />
                {labels("required")}
              </Label>
              <Label className="flex items-center gap-2">
                <Switch
                  checked={field.sensitive}
                  onCheckedChange={(sensitive) =>
                    revise(index, { sensitive, type: sensitive ? "password" : "text" })
                  }
                />
                {labels("masked")}
              </Label>
              {fields.length > 1 && (
                <Button
                  type="button"
                  className="ml-auto"
                  variant="ghost"
                  aria-label={common("delete")}
                  onClick={() => setFields((items) => items.filter((_, i) => i !== index))}
                >
                  <Trash2 className="size-4" />
                </Button>
              )}
            </div>
          </div>
        ))}
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={fields.length >= 12}
          onClick={() => setFields([...fields, blank])}
        >
          <Plus className="size-4" />
          {labels("add")}
        </Button>
        {original && <p className="text-muted-foreground text-sm">{labels("reauthorize")}</p>}
      </fieldset>
      <DialogFooter>
        {original && (
          <Button
            type="button"
            className="mr-auto"
            variant="destructive"
            disabled={busy}
            onClick={() => void save(true)}
          >
            {confirm ? common("confirm") : common("delete")}
          </Button>
        )}
        <Button type="button" variant="ghost" disabled={busy} onClick={close}>
          {t("cancel")}
        </Button>
        <Button type="submit" disabled={busy || !fields.some((field) => field.required)}>
          {busy ? t("saving") : labels("publish")}
        </Button>
      </DialogFooter>
    </form>
  );
}
