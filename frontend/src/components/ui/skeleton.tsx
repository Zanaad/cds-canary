import * as React from "react";
import { cn } from "@/lib/utils";

// shadcn/ui Skeleton
export const Skeleton = ({
  className,
  ...p
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn("animate-pulse rounded-md bg-border/60", className)}
    {...p}
  />
);
