import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

// shadcn/ui Badge; variants are the §13 status tokens
const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
  {
    variants: {
      variant: {
        outline: "border-border text-muted",
        healthy: "border-healthy/40 bg-healthy/10 text-healthy",
        degraded: "border-degraded/40 bg-degraded/10 text-degraded",
        malfunction: "border-malfunction/40 bg-malfunction/10 text-malfunction",
        notice: "border-notice/40 bg-notice/10 text-notice",
        fault: "border-fault/40 bg-fault/10 text-fault",
      },
    },
    defaultVariants: { variant: "outline" },
  },
);

export type BadgeVariant = NonNullable<
  VariantProps<typeof badgeVariants>["variant"]
>;

export const Badge = ({
  className,
  variant,
  ...p
}: React.HTMLAttributes<HTMLSpanElement> &
  VariantProps<typeof badgeVariants>) => (
  <span className={cn(badgeVariants({ variant }), className)} {...p} />
);
