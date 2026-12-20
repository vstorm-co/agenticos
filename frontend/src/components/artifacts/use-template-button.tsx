"use client";

import { useMutation } from "@tanstack/react-query";
import { CopyPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { DropdownMenuItem } from "@/components/ui";
import { useCreateAppDraft } from "@/hooks/use-create-app-draft";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { usePermissions } from "@/hooks/use-permissions";
import { publishedTemplate } from "@/lib/artifact-slides-api";
import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { Perm } from "@/types/permissions";

function useTemplate(artifactId: string) {
  const t = useTranslations("appSlides");
  const router = useRouter();
  const draft = useCreateAppDraft();
  return useMutation({
    mutationFn: async () => draft.mutateAsync(await publishedTemplate(artifactId)),
    onSuccess: ({ id }) => router.push(ROUTES.ARTIFACT_DETAIL(id)),
    onError: () => toast.error(t("copyFailed")),
    retry: false,
  });
}

/** Always copy what the viewer can open. Drafts, grants and bindings stay with the original. */
export function UseTemplateButton({ artifactId }: { artifactId: string }) {
  const { can } = usePermissions();
  const t = useTranslations("appSlides");
  const copy = useTemplate(artifactId);
  const phone = usePhoneLayout();
  if (!can(Perm.artifactsCreate)) return null;
  const label = (
    <>
      <CopyPlus aria-hidden />
      {t("useTemplate")}
    </>
  );
  if (phone)
    return (
      <button
        type="button"
        className="flex [&_svg]:size-4"
        disabled={copy.isPending}
        onClick={() => copy.mutate()}
      >
        {label}
      </button>
    );
  return (
    <DropdownMenuItem
      disabled={copy.isPending}
      onSelect={(event) => {
        event.preventDefault();
        copy.mutate();
      }}
    >
      {label}
    </DropdownMenuItem>
  );
}
