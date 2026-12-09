"use client";

import type { ReactNode } from "react";
import { Loader2, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useAiProcessing, useConsentToAiProcessing } from "@/hooks/use-moderation";
import { useShell } from "@/hooks/use-shell";
import { getErrorMessage } from "@/lib/api-error";
import { isMobileShell } from "@/lib/desktop/shell";

/**
 * In the phone app, the composer waits until the reader has agreed that what they
 * write is sent to the AI providers this organization configured, named here.
 *
 * Asked once per account: the agreement is stored, so another phone or a reinstall
 * does not ask again. The web and desktop consoles do not ask, because the
 * deployment's own terms cover them; App Review requires the question in the app.
 */
export function AiConsentGate({ children }: { children: ReactNode }) {
  const phone = isMobileShell(useShell());
  const processing = useAiProcessing(phone);
  if (!phone || !processing.data || processing.data.consented_at !== null) return children;
  return <ConsentCard providers={processing.data.providers} />;
}

function ConsentCard({ providers }: { providers: { name: string; models: string[] }[] }) {
  const t = useTranslations("chat.aiConsent");
  const tErrors = useTranslations("errors");
  const consent = useConsentToAiProcessing();

  const agree = async () => {
    try {
      await consent.mutateAsync();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors, t("failed")));
    }
  };

  return (
    <div className="bg-card flex flex-col gap-3 rounded-2xl border p-4 text-sm">
      <div className="flex items-center gap-2 font-medium">
        <ShieldCheck className="size-4" aria-hidden />
        {t("title")}
      </div>
      <p className="text-muted-foreground">{t("body")}</p>
      {providers.length > 0 ? (
        <ul className="space-y-1">
          {providers.map((provider) => (
            <li key={provider.name}>
              <span className="font-medium">{provider.name}</span>
              {provider.models.length > 0 && (
                <span className="text-muted-foreground"> · {provider.models.join(", ")}</span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-muted-foreground">{t("noProviders")}</p>
      )}
      <p className="text-muted-foreground">{t("notSold")}</p>
      <Button size="lg" onClick={() => void agree()} disabled={consent.isPending}>
        {consent.isPending && <Loader2 className="animate-spin" aria-hidden />}
        {t("agree")}
      </Button>
    </div>
  );
}
