"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";

import { BrandIcon, type BrandName } from "@/components/icons/brand-icon";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { ConnectedAccountSetup } from "@/components/vault/connected-account-setup";
import { useConnectedAccounts } from "@/hooks/use-connected-accounts";
import { useIntegrationSetup } from "@/hooks/use-integration-setup";
import { hereForMcpOAuthReturn } from "@/lib/mcp-oauth";

type CalendarProvider = "google" | "microsoft";

const CALENDARS: { provider: CalendarProvider; product: string; brand: BrandName }[] = [
  { provider: "google", product: "google_calendar", brand: "googlecalendar" },
  { provider: "microsoft", product: "outlook_calendar", brand: "outlookcalendar" },
];

/**
 * The calendars a person can connect for meeting bots, from the Meetings page itself:
 * connecting one goes straight to the provider's consent for its calendar alone and
 * back here. A deployment with no sign-in app for the provider opens its setup instead.
 */
export function CalendarConnect({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("meetings.calendar.connectDialog");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("body")}</DialogDescription>
        </DialogHeader>
        <ul className="divide-border divide-y rounded-lg border">
          {CALENDARS.map((calendar) => (
            <CalendarRow key={calendar.provider} {...calendar} />
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  );
}

function CalendarRow({
  provider,
  product,
  brand,
}: {
  provider: CalendarProvider;
  product: string;
  brand: BrandName;
}) {
  const t = useTranslations("meetings.calendar.connectDialog");
  const pathname = usePathname();
  const setup = useIntegrationSetup(provider);
  const { connect, isConnecting } = useConnectedAccounts("personal", { provider });
  const [configuring, setConfiguring] = useState(false);
  const info = setup.data;
  // The deployment's own sign-in app, or the AgenticOS bridge when that is the ready one.
  const bridge = info?.bridge_status === "ready";
  const ready = bridge || info?.oauth_client_status === "ready";

  const start = () => {
    if (!ready) {
      setConfiguring(true);
      return;
    }
    connect(hereForMcpOAuthReturn() ?? pathname, {
      ...(bridge ? { credentials_source: "agenticos" as const } : {}),
      provider,
      products: [product],
      write: false,
    });
  };

  return (
    <li className="flex items-center gap-3 px-3 py-2.5">
      <BrandIcon name={brand} aria-hidden className="size-5 shrink-0" />
      <span className="min-w-0 flex-1 text-sm font-medium">{t(provider)}</span>
      <Button size="sm" variant="outline" disabled={!info} loading={isConnecting} onClick={start}>
        {t("connect")}
      </Button>
      {configuring && (
        <ConnectedAccountSetup
          target={{
            owner: "personal",
            provider,
            products: [product],
            returnTo: hereForMcpOAuthReturn(),
          }}
          onClose={() => setConfiguring(false)}
        />
      )}
    </li>
  );
}
