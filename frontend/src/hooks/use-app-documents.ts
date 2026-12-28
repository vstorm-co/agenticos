"use client";

import { useMutation } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { importDocument, exportDocument } from "@/lib/artifact-documents-api";
import { getVisualPreview } from "@/lib/visuals-api";

export function useAppDocuments() {
  const errors = useTranslations("errors");
  const onError = (error: unknown) => toast.error(getErrorMessage(error, errors));
  const options = { onError, gcTime: 0, retry: false, networkMode: "always" } as const;
  const upload = useMutation({ ...options, mutationFn: importDocument });
  const download = useMutation({ ...options, mutationFn: exportDocument });
  const preview = useMutation({ ...options, mutationFn: getVisualPreview });
  return { upload, download, preview };
}
