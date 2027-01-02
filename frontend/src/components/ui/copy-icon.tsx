import type { SVGProps } from "react";

import { cn } from "@/lib/utils";

/**
 * The face of every copy button: two sheets that fade as a tick draws itself in
 * their place, and come back the same way. One drawing rather than two icons
 * swapped, so nothing on the button jumps.
 */
export function CopyIcon({
  copied,
  className,
  ...props
}: SVGProps<SVGSVGElement> & { copied: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      data-copied={copied || undefined}
      className={cn("size-4", className)}
      {...props}
    >
      <g
        className={cn(
          "origin-center transition duration-200 ease-out motion-reduce:transition-none",
          copied && "scale-75 opacity-0",
        )}
      >
        <rect width="14" height="14" x="8" y="8" rx="2" ry="2" />
        <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
      </g>
      <path
        d="M4 12.5 9 17.5 20 6.5"
        pathLength={1}
        strokeDasharray={1}
        className={cn(
          "text-success ease-out motion-reduce:transition-none",
          copied
            ? "opacity-100 transition-[stroke-dashoffset] delay-75 duration-300 [stroke-dashoffset:0]"
            : "opacity-0 transition-opacity duration-150 [stroke-dashoffset:1]",
        )}
      />
    </svg>
  );
}
