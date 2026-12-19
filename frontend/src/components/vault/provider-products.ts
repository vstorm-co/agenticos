import type { BrandName } from "@/components/icons/brand-icon";
import type { IntegrationProvider } from "@/hooks/use-connected-accounts";

export const PROVIDER_PRODUCTS: Readonly<
  Partial<Record<IntegrationProvider, readonly { id: string; brand: BrandName }[]>>
> = {
  google: [
    { id: "gmail", brand: "gmail" },
    { id: "google_calendar", brand: "googlecalendar" },
    { id: "google_drive", brand: "gdrive" },
    { id: "google_docs", brand: "gdocs" },
    { id: "google_sheets", brand: "gsheets" },
    { id: "google_slides", brand: "gslides" },
  ],
  microsoft: [
    { id: "outlook_mail", brand: "outlook" },
    { id: "outlook_calendar", brand: "outlookcalendar" },
    { id: "microsoft_files", brand: "onedrive" },
    { id: "excel", brand: "excel" },
    { id: "word", brand: "word" },
    { id: "teams", brand: "microsoftteams" },
  ],
};
