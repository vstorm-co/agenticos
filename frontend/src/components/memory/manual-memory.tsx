"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  FormField,
  Input,
  Textarea,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import {
  createMemoryClaim,
  createPersonalNote,
  createSharedNote,
  editSharedNote,
  type ManualMemoryClaim,
  type MemoryLibrary,
  type SharedMemoryNote,
} from "@/lib/memory-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import type { AgentUsage } from "@/types/agents";

const SELECT_CLASS = "border-input bg-background h-9 w-full rounded-md border px-3 text-sm";

function MemoryEditorDialog({
  title,
  library,
  tourTarget,
  children,
}: {
  title: string;
  library: MemoryLibrary;
  tourTarget?: string;
  children: (close: () => void) => ReactNode;
}) {
  const t = useTranslations("pages.memory.library");
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" data-tour={tourTarget}>
          {title}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{t(library)}</DialogDescription>
        </DialogHeader>
        {open && children(() => setOpen(false))}
      </DialogContent>
    </Dialog>
  );
}

function useMemoryWrite<Input>(write: (input: Input) => Promise<unknown>, onSaved: () => void) {
  const org = useOrgStore((state) => state.activeOrgId) ?? "current";
  const client = useQueryClient();
  return useMutation({
    mutationFn: write,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: qk.memory.all(org) });
      onSaved();
    },
  });
}

export function ManualNoteButton({
  library,
  agents = [],
  note,
}: {
  library: MemoryLibrary;
  agents?: AgentUsage[];
  note?: SharedMemoryNote;
}) {
  const t = useTranslations("pages.memory.browser");
  return (
    <MemoryEditorDialog
      title={t(note ? "editSharedNote" : "addNote")}
      library={library}
      tourTarget={note ? undefined : "memory-create-note"}
    >
      {(close) => <ManualNoteForm library={library} agents={agents} note={note} close={close} />}
    </MemoryEditorDialog>
  );
}

function ManualNoteForm({
  library,
  agents,
  note,
  close,
}: {
  library: MemoryLibrary;
  agents: AgentUsage[];
  note?: SharedMemoryNote;
  close: () => void;
}) {
  const id = useId();
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const labels = useTranslations("agents");
  const contentLabel = useTranslations("context");
  const [content, setContent] = useState(note?.content ?? "");
  const save = useMemoryWrite((data: FormData) => {
    if (note) return editSharedNote(note, content);
    const name = String(data.get("name") ?? "").trim();
    return library === "personal"
      ? createPersonalNote({ agent_id: String(data.get("agent") ?? ""), name, content })
      : createSharedNote({ name, content });
  }, close);

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate(new FormData(event.currentTarget));
      }}
    >
      <fieldset disabled={save.isPending} className="space-y-4">
        {library === "personal" && (
          <FormField label={labels("agent")} htmlFor={`${id}-agent`}>
            <select id={`${id}-agent`} name="agent" className={SELECT_CLASS} required>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </FormField>
        )}
        {note ? (
          <p className="text-sm font-medium">{note.name}</p>
        ) : (
          <FormField label={labels("name")} htmlFor={`${id}-name`}>
            <Input id={`${id}-name`} name="name" maxLength={64} required />
          </FormField>
        )}
        <FormField label={contentLabel("content")} htmlFor={`${id}-content`}>
          <Textarea
            id={`${id}-content`}
            value={content}
            maxLength={100_000}
            rows={8}
            onChange={(event) => setContent(event.target.value)}
            required
          />
        </FormField>
      </fieldset>
      {save.error && (
        <p role="alert" className="text-destructive text-sm">
          {getErrorMessage(save.error, errors)}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={close} disabled={save.isPending}>
          {common("cancel")}
        </Button>
        <Button
          type="submit"
          disabled={save.isPending || !content.trim() || content === note?.content}
        >
          {common("save")}
        </Button>
      </div>
    </form>
  );
}

export function ManualClaimButton({
  library,
  objectId,
}: {
  library: MemoryLibrary;
  objectId?: string;
}) {
  const t = useTranslations("pages.memory.browser");
  return (
    <MemoryEditorDialog title={t("addMemory")} library={library} tourTarget="memory-create-claim">
      {(close) => <ManualClaimForm library={library} objectId={objectId} close={close} />}
    </MemoryEditorDialog>
  );
}

function ManualClaimForm({
  library,
  objectId,
  close,
}: {
  library: MemoryLibrary;
  objectId?: string;
  close: () => void;
}) {
  const id = useId();
  const t = useTranslations("pages.memory.claims");
  const browser = useTranslations("pages.memory.browser");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const types = useTranslations("tables.schema.types");
  const cells = useTranslations("tables.cells");
  const [valueType, setValueType] = useState("");
  const [valueInput, setValueInput] = useState("");
  const numeric = Number(valueInput);
  const invalidNumber =
    valueType === "number" && (!valueInput.trim() || !Number.isSafeInteger(numeric));
  const save = useMemoryWrite((data: ManualMemoryClaim) => createMemoryClaim(library, data), close);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const statement = String(data.get("statement") ?? "").trim();
    if (!statement || invalidNumber) return;
    const kind = data.get("kind");
    const day = String(data.get("date") ?? "");
    const value =
      valueType === "number"
        ? numeric
        : valueType === "boolean"
          ? valueInput === "true"
          : valueType === "text"
            ? valueInput
            : undefined;
    save.mutate({
      statement,
      kind: kind === "preference" || kind === "decision" ? kind : "fact",
      subject: String(data.get("subject") ?? "").trim() || undefined,
      object_id: objectId,
      value,
      effective_from: day ? `${day}T00:00:00Z` : undefined,
    });
  }

  return (
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={save.isPending} className="space-y-4">
        <FormField label={t("statement")} htmlFor={`${id}-statement`}>
          <Textarea id={`${id}-statement`} name="statement" maxLength={600} required />
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label={browser("typeLabel")} htmlFor={`${id}-kind`}>
            <select id={`${id}-kind`} name="kind" className={SELECT_CLASS}>
              <option value="fact">{browser("type.fact")}</option>
              <option value="preference">{browser("type.preference")}</option>
              <option value="decision">{browser("type.decision")}</option>
            </select>
          </FormField>
          <FormField label={browser("memorySubject")} htmlFor={`${id}-subject`}>
            <Input id={`${id}-subject`} name="subject" maxLength={60} />
          </FormField>
          <FormField label={browser("valueType")} htmlFor={`${id}-value-type`}>
            <select
              id={`${id}-value-type`}
              className={SELECT_CLASS}
              value={valueType}
              onChange={(event) => {
                setValueType(event.target.value);
                setValueInput(event.target.value === "boolean" ? "true" : "");
              }}
            >
              <option value="">{cells("noneSelected")}</option>
              <option value="text">{types("text")}</option>
              <option value="number">{types("number")}</option>
              <option value="boolean">{types("boolean")}</option>
            </select>
          </FormField>
          {valueType && (
            <FormField label={t("typedValue")} htmlFor={`${id}-value`}>
              {valueType === "boolean" ? (
                <select
                  id={`${id}-value`}
                  className={SELECT_CLASS}
                  value={valueInput}
                  onChange={(event) => setValueInput(event.target.value)}
                >
                  <option value="true">{cells("true")}</option>
                  <option value="false">{cells("false")}</option>
                </select>
              ) : (
                <Input
                  id={`${id}-value`}
                  type={valueType}
                  value={valueInput}
                  onChange={(event) => setValueInput(event.target.value)}
                  aria-invalid={invalidNumber}
                  required
                />
              )}
            </FormField>
          )}
          <FormField label={t("effectiveFrom")} htmlFor={`${id}-date`}>
            <Input id={`${id}-date`} type="date" name="date" />
          </FormField>
        </div>
      </fieldset>
      {save.error && (
        <p role="alert" className="text-destructive text-sm">
          {getErrorMessage(save.error, errors)}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={close} disabled={save.isPending}>
          {common("cancel")}
        </Button>
        <Button type="submit" disabled={save.isPending || invalidNumber}>
          {common("save")}
        </Button>
      </div>
    </form>
  );
}
