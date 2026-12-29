import { cn } from "@/lib/utils";

function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("skeleton bg-foreground/8 max-w-full animate-pulse rounded-md", className)}
      {...props}
    />
  );
}

export { Skeleton };
