"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { ChevronRight, Plus } from "lucide-react";
import {
  Button,
  ChoiceGroup,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  FormField,
  Input,
  NativeDisclosure,
  NativeSelect,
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

const KINDS = ["fact", "preference", "decision"] as const;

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
        <Button size="sm" variant="outline" data-phone-create data-tour={tourTarget}>
          <Plus className="md:hidden" aria-hidden />
          <span className="max-md:sr-only">{title}</span>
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
            <NativeSelect id={`${id}-agent`} name="agent" required>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </NativeSelect>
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
        <p role="alert" className="text-destructive-ink text-sm">
          {getErrorMessage(save.error, errors)}
        </p>
      )}
      <DialogFooter className="md:mt-0 md:border-0 md:pt-0">
        <Button type="button" variant="outline" onClick={close} disabled={save.isPending}>
          {common("cancel")}
        </Button>
        <Button
          type="submit"
          disabled={save.isPending || !content.trim() || content === note?.content}
        >
          {common("save")}
        </Button>
      </DialogFooter>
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
  const [kind, setKind] = useState<ManualMemoryClaim["kind"]>("fact");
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
      kind,
      subject: String(data.get("subject") ?? "").trim() || undefined,
      object_id: objectId,
      value,
      effective_from: day ? `${day}T00:00:00Z` : undefined,
    });
  }

  return (
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={save.isPending} className="space-y-4">
        <FormField label={browser("rememberWhat")} htmlFor={`${id}-statement`}>
          <Textarea
            id={`${id}-statement`}
            name="statement"
            maxLength={600}
            rows={3}
            placeholder={browser("rememberExample")}
            required
          />
        </FormField>
        <div className="space-y-2">
          <p id={`${id}-kind`} className="text-sm font-medium">
            {browser("typeLabel")}
          </p>
          <ChoiceGroup
            labelledBy={`${id}-kind`}
            value={kind}
            onChange={setKind}
            options={KINDS.map((value) => ({ value, label: browser(`type.${value}`) }))}
          />
        </div>
        {/* What a person adding one memory by hand rarely needs: a property to
            group it by, a typed value for workflows, the day it starts to hold. */}
        <NativeDisclosure className="group/details border-border border-t pt-3">
          <summary className="focus-visible:outline-ring text-muted-foreground hover:text-foreground flex cursor-pointer list-none items-center gap-2 rounded-md py-1 text-sm [&::-webkit-details-marker]:hidden">
            <ChevronRight
              className="size-4 transition-transform group-open/details:rotate-90"
              aria-hidden
            />
            {browser("moreDetails")}
          </summary>
          <div className="grid gap-3 pt-3 sm:grid-cols-2">
            <FormField label={browser("memorySubject")} htmlFor={`${id}-subject`}>
              <Input id={`${id}-subject`} name="subject" maxLength={60} />
            </FormField>
            <FormField label={t("effectiveFrom")} htmlFor={`${id}-date`}>
              <Input id={`${id}-date`} type="date" name="date" />
            </FormField>
            <FormField label={browser("valueType")} htmlFor={`${id}-value-type`}>
              <NativeSelect
                id={`${id}-value-type`}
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
              </NativeSelect>
            </FormField>
            {valueType && (
              <FormField label={t("typedValue")} htmlFor={`${id}-value`}>
                {valueType === "boolean" ? (
                  <NativeSelect
                    id={`${id}-value`}
                    value={valueInput}
                    onChange={(event) => setValueInput(event.target.value)}
                  >
                    <option value="true">{cells("true")}</option>
                    <option value="false">{cells("false")}</option>
                  </NativeSelect>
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
          </div>
        </NativeDisclosure>
      </fieldset>
      {save.error && (
        <p role="alert" className="text-destructive-ink text-sm">
          {getErrorMessage(save.error, errors)}
        </p>
      )}
      <DialogFooter className="md:mt-0 md:border-0 md:pt-0">
        <Button type="button" variant="outline" onClick={close} disabled={save.isPending}>
          {common("cancel")}
        </Button>
        <Button type="submit" disabled={save.isPending || invalidNumber}>
          {common("save")}
        </Button>
      </DialogFooter>
    </form>
  );
}
