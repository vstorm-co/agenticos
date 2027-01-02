"use client";

import { PhoneResourceRow, PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { ContextIcon } from "@/components/icons/product-icons";
import { LibraryCard } from "@/components/agents/library-card";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import type { ContextFileSummary } from "@/types/providers";

interface ContextCardProps {
  file: ContextFileSummary;
  onOpen: () => void;
}

export function ContextCard({ file, onOpen }: ContextCardProps) {
  const access = useAudienceAccess(file.visibility, file.shared_groups);
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={file.name}
        onOpen={onOpen}
        access={access}
        avatar={
          <PhoneResourceIcon>
            <ContextIcon />
          </PhoneResourceIcon>
        }
      />
    );
  }
  return (
    <LibraryCard
      resource={{ kind: "context", id: file.id }}
      name={file.name}
      description={file.description}
      icon={ContextIcon}
      excerpt={file.excerpt}
      format={file.format === "md" || file.format === "markdown" ? "markdown" : "plain"}
      visibility={file.visibility}
      groups={file.shared_groups}
      usedBy={file.used_by}
      onOpen={onOpen}
    />
  );
}
