"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { ServiceCard } from "@/components/settings/service-card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useOrganizations, usePermissions, useServiceConnections } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { isDocumentParserStyle } from "@/lib/service-connections-api";
import type { AttachmentReaderKind, Organization } from "@/types";
import { Perm } from "@/types/permissions";

import { PARSER_STYLE_LABELS, readerChoiceOf, readerOfChoice } from "@/lib/attachment-reader";

/**
 * What reads the documents attached to the organization's chats: the built-in
 * reader, one of its document parser connections, or nothing at all, in which
 * case an agent gets the file and no text. Saved as it is picked; an agent's
 * spec may choose otherwise.
 */
export function OrgAttachmentReader({ org }: { org: Organization }) {
  const { can } = usePermissions();
  return can(Perm.orgSettings) ? <AttachmentReader org={org} /> : null;
}

function AttachmentReader({ org }: { org: Organization }) {
  const t = useTranslations("teams");
  const tKb = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const { setAttachmentReader } = useOrganizations();
  const { connections } = useServiceConnections();
  const [saving, setSaving] = useState(false);
  const reader: AttachmentReaderKind = org.attachment_reader ?? "builtin";
  const connectionId = org.attachment_reader_connection_id ?? null;
  const parsers = connections.filter(
    (service) =>
      service.kind === "document_parser" &&
      service.is_active &&
      isDocumentParserStyle(service.provider),
  );
  // A connection since paused or removed stays the choice until somebody picks
  // another: reads fail by its name, which is what tells the reader it is gone.
  const missing = reader === "connection" && !parsers.some((p) => p.id === connectionId);

  const change = async (choice: string) => {
    const next = readerOfChoice(choice);
    setSaving(true);
    try {
      await setAttachmentReader(org.id, next.kind, next.connectionId);
      toast.success(t("attachmentReaderSaved"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("attachmentReaderFailed")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ServiceCard
      responsiveAction
      title={t("attachmentReader")}
      description={t("attachmentReaderDescription")}
      action={
        <Select
          value={readerChoiceOf(reader, connectionId)}
          disabled={saving}
          onValueChange={(v) => void change(v)}
        >
          <SelectTrigger className="w-60 max-w-full" aria-label={t("attachmentReader")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="builtin">{t("attachmentReaderBuiltin")}</SelectItem>
            {parsers.map((service) => (
              <SelectItem
                key={service.id}
                value={readerChoiceOf("connection", service.id)}
                textValue={service.name}
              >
                {t("attachmentReaderConnection", {
                  name: service.name,
                  style: tKb(PARSER_STYLE_LABELS[service.provider]),
                })}
              </SelectItem>
            ))}
            {missing && (
              <SelectItem value={readerChoiceOf("connection", connectionId)}>
                {t("attachmentReaderMissing")}
              </SelectItem>
            )}
            <SelectItem value="none">{t("attachmentReaderNone")}</SelectItem>
          </SelectContent>
        </Select>
      }
    >
      <p className="text-muted-foreground text-[13px] leading-5">{t("attachmentReaderHint")}</p>
    </ServiceCard>
  );
}
