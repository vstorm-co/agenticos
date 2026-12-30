import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui/skeleton";

/** The library's grid, the same before and after its lists are read. */
export const MODEL_LIBRARY_GRID =
  "grid h-[440px] min-h-0 flex-1 grid-cols-1 grid-rows-[auto_minmax(0,1fr)] sm:grid-cols-[196px_minmax(0,1fr)] sm:grid-rows-[minmax(0,1fr)]";

const PROVIDERS = ["w-20", "w-16", null, "w-24", "w-28", "w-14", "w-24", "w-20"];
const MODELS = ["w-28", "w-36", "w-32", "w-40", "w-24"];

/** Rows of the library before they are known: the marks and names where they will be. */
export function ModelRowsSkeleton() {
  return (
    <>
      {MODELS.map((width) => (
        <div key={width} className="flex h-10 items-center gap-2 px-3 max-md:h-14">
          <Skeleton className="size-6 shrink-0 rounded-md" />
          <Skeleton className={`h-3.5 rounded-md ${width}`} />
          <Skeleton className="ms-auto h-3 w-7 rounded-md" />
        </div>
      ))}
    </>
  );
}

/**
 * The model library while its code, the providers and what is connected are read.
 *
 * One picture for all of it: the providers are grouped by what is connected, so a
 * list drawn before that is known would be put in another order a moment later.
 */
export function ChatModelLibrarySkeleton() {
  const t = useTranslations("chat.modelPicker");
  return (
    <div className={`${MODEL_LIBRARY_GRID} motion-late`} role="status" data-model-library-skeleton>
      <span className="sr-only">{t("loadingModels")}</span>
      <div className="border-border border-b p-2 sm:hidden">
        <Skeleton className="h-11 w-full rounded-lg" />
      </div>
      <div className="border-border bg-muted/20 hidden min-h-0 overflow-hidden border-r p-1.5 sm:block">
        <div className="flex h-8 items-center px-2">
          <Skeleton className="h-3 w-16 rounded-md" />
        </div>
        {PROVIDERS.map((width, index) =>
          width === null ? (
            <div key={index} className="mt-3 flex h-8 items-center px-2">
              <Skeleton className="h-3 w-20 rounded-md" />
            </div>
          ) : (
            <div key={index} className="flex h-10 items-center gap-2 px-2">
              <Skeleton className="size-6 shrink-0 rounded-md" />
              <Skeleton className={`h-3 rounded-md ${width}`} />
            </div>
          ),
        )}
      </div>
      <div className="flex min-h-0 min-w-0 flex-col">
        <div className="border-border hidden h-[33px] shrink-0 items-center border-b px-4 md:flex">
          <Skeleton className="h-3.5 w-14 rounded-md" />
        </div>
        <div className="p-1.5">
          <ModelRowsSkeleton />
        </div>
      </div>
    </div>
  );
}
