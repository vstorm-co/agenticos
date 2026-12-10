"use client";

import { useTranslations } from "next-intl";

import { BuildSection } from "@/components/agents/build-section";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useServiceConnections } from "@/hooks";
import { PARSER_STYLE_LABELS, readerChoiceOf, readerOfChoice } from "@/lib/attachment-reader";
import { isDocumentParserStyle } from "@/lib/service-connections-api";
import type { AttachmentReaderSpec } from "@/types/agents";

/** The select value for "as the organization reads them": the spec field left out. */
const ORGANIZATION = "organization";

/**
 * What reads the documents people attach in this agent's chats, when it should
 * differ from the organization's choice: a scan-heavy agent on a vision model,
 * a code agent on nothing at all. Checked when the agent is published, so a
 * connection the organization cannot use is refused there rather than at the
 * first upload.
 */
export function AttachmentReaderSection({
  value,
  onChange,
  disabled,
}: {
  value: AttachmentReaderSpec | null | undefined;
  onChange: (value: AttachmentReaderSpec | null) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  const tKb = useTranslations("kb");
  const { connections } = useServiceConnections();
  const parsers = connections.filter(
    (service) =>
      service.kind === "document_parser" &&
      service.is_active &&
      isDocumentParserStyle(service.provider),
  );
  const current = value ? readerChoiceOf(value.kind, value.connection_id ?? null) : ORGANIZATION;
  const named = value?.kind === "connection" ? value.connection_id : null;
  const missing = named != null && !parsers.some((service) => service.id === named);
  const label = (choice: string) => {
    if (choice === ORGANIZATION) return t("attachmentReaderOrganization");
    const reader = readerOfChoice(choice);
    if (reader.kind === "builtin") return t("attachmentReaderBuiltin");
    if (reader.kind === "none") return t("attachmentReaderNone");
    const service = parsers.find((entry) => entry.id === reader.connectionId);
    return service
      ? t("attachmentReaderConnection", {
          name: service.name,
          style: tKb(PARSER_STYLE_LABELS[service.provider]),
        })
      : t("attachmentReaderMissing");
  };

  return (
    <BuildSection
      framed={false}
      data-tour="agent-attachment-reader"
      title={t("attachmentReader")}
      summary={label(current)}
      description={t("attachmentReaderHint")}
    >
      <Select
        value={current}
        disabled={disabled}
        onValueChange={(choice) => {
          if (choice === ORGANIZATION) return onChange(null);
          const reader = readerOfChoice(choice);
          onChange({ kind: reader.kind, connection_id: reader.connectionId });
        }}
      >
        <SelectTrigger className="w-full sm:w-80" aria-label={t("attachmentReader")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ORGANIZATION}>{label(ORGANIZATION)}</SelectItem>
          <SelectItem value="builtin">{label("builtin")}</SelectItem>
          {parsers.map((service) => {
            const choice = readerChoiceOf("connection", service.id);
            return (
              <SelectItem key={service.id} value={choice} textValue={service.name}>
                {label(choice)}
              </SelectItem>
            );
          })}
          {missing && <SelectItem value={current}>{label(current)}</SelectItem>}
          <SelectItem value="none">{label("none")}</SelectItem>
        </SelectContent>
      </Select>
    </BuildSection>
  );
}
