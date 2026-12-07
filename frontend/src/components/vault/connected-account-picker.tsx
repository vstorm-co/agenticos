"use client";

import { useId, useState } from "react";
import { ChevronRight, Mail } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { INTEGRATION_PROVIDERS, type AccountOwner } from "@/hooks/use-connected-accounts";
import type { AccountSetupTarget } from "./connected-account-setup";
import { ProviderIcon } from "./provider-icon";
import { PROVIDER_PRODUCTS } from "./provider-products";
import { ConnectedAccountDialog } from "./connected-account-dialog";

/** Start with the service people recognize, then request its provider's consent. */
export function ConnectedAccountPicker({
  allowOrganization = false,
  initialOwner = "personal",
  onSelect,
  onClose,
}: {
  allowOrganization?: boolean;
  initialOwner?: AccountOwner;
  onSelect: (target: Pick<AccountSetupTarget, "owner" | "provider" | "products">) => void;
  onClose: () => void;
}) {
  const t = useTranslations("pages.vault.connectedAccounts");
  const productName = useTranslations("capabilityGuide");
  const id = useId();
  const [owner, setOwner] = useState<AccountOwner>(allowOrganization ? initialOwner : "personal");
  return (
    <ConnectedAccountDialog
      title={t("picker.title")}
      description={t("picker.description")}
      onClose={onClose}
    >
      {allowOrganization && (
        <fieldset className="bg-muted mx-auto mb-4 grid w-full max-w-md grid-cols-2 rounded-lg p-1">
          <legend className="sr-only">{t("accountOwner")}</legend>
          {(["personal", "organization"] as const).map((value) => (
            <label key={value} className="min-w-0 cursor-pointer">
              <input
                type="radio"
                className="peer sr-only"
                name={`${id}-owner`}
                checked={owner === value}
                onChange={() => setOwner(value)}
              />
              <span className="peer-checked:bg-background peer-focus-visible:outline-foreground/60 touch:min-h-11 flex h-full items-center justify-center rounded-xl px-2 py-2 text-center text-sm wrap-anywhere peer-checked:shadow-sm peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 sm:px-3">
                {t(`picker.${value}`)}
              </span>
            </label>
          ))}
        </fieldset>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {INTEGRATION_PROVIDERS.flatMap((provider) =>
          (PROVIDER_PRODUCTS[provider] ?? [{ id: null, brand: provider }]).map((product) => {
            const name = product.id
              ? productName(`${product.id}.name`)
              : t(`setup.provider.${provider}`);
            return (
              <Button
                type="button"
                variant="outline"
                key={product.id ?? provider}
                aria-labelledby={`${id}-${product.id ?? provider}-name`}
                aria-describedby={`${id}-${product.id ?? provider}-hint`}
                onClick={() =>
                  onSelect({
                    owner,
                    provider,
                    ...(product.id ? { products: [product.id] } : {}),
                  })
                }
                className="h-auto min-h-14 justify-start gap-3 p-3 text-left whitespace-normal"
              >
                {provider === "imap" ? (
                  <Mail className="size-6 shrink-0" aria-hidden />
                ) : (
                  <ProviderIcon
                    provider={provider}
                    brand={product.brand}
                    className="size-6 shrink-0"
                  />
                )}
                <span className="min-w-0 flex-1">
                  <span
                    id={`${id}-${product.id ?? provider}-name`}
                    className="block text-sm font-medium"
                  >
                    {name}
                  </span>
                  <span
                    id={`${id}-${product.id ?? provider}-hint`}
                    className="text-muted-foreground mt-0.5 block text-xs"
                  >
                    {product.id
                      ? t(`setup.provider.${provider}`)
                      : t(`picker.products.${provider}`)}
                  </span>
                </span>
                <ChevronRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
              </Button>
            );
          }),
        )}
      </div>
    </ConnectedAccountDialog>
  );
}
