"use client";

import type { ReactNode } from "react";
import { BrandMark } from "@/components/branding/brand-mark";
import { ErrorState } from "@/components/states";

/**
 * A start page that could not load, on its own: the page has no other content
 * yet, so the failure sits centred under the brand instead of stretching
 * across the top of an empty screen.
 */
export function StartFailure({
  title,
  description,
  retryLabel,
  onRetry,
  children,
}: {
  title: string;
  description?: string;
  retryLabel: string;
  onRetry: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="min-h-app-view flex flex-col items-center justify-center gap-6 p-6">
      <BrandMark size={36} />
      <ErrorState
        className="w-full max-w-md"
        title={title}
        description={description}
        cta={{ label: retryLabel, onClick: onRetry }}
      />
      {children}
    </div>
  );
}
