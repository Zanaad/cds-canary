import type { RuleStatus, Severity } from "@/api/types";
import { Badge, type BadgeVariant } from "@/components/ui/badge";

// Status pills always show text plus color (§13).
const RULE: Record<RuleStatus, [BadgeVariant, string]> = {
  HEALTHY: ["healthy", "Healthy"],
  DEGRADED: ["degraded", "Degraded"],
  AT_RISK: ["degraded", "At risk"],
  MALFUNCTION: ["malfunction", "Malfunction"],
};
const SEVERITY: Record<Severity, BadgeVariant> = {
  SEV1: "malfunction",
  SEV2: "degraded",
  SEV3: "outline",
  NOTICE: "notice",
};
export const SEVERITY_COLOR: Record<Severity, string> = {
  SEV1: "var(--color-malfunction)",
  SEV2: "var(--color-degraded)",
  SEV3: "var(--color-muted)",
  NOTICE: "var(--color-notice)",
};

export function RulePill({ status }: { status: RuleStatus }) {
  const [variant, text] = RULE[status];
  return (
    <Badge variant={variant}>
      <span className="size-1.5 rounded-full bg-current" />
      {text}
    </Badge>
  );
}

export function SeverityPill({ severity }: { severity: Severity }) {
  return <Badge variant={SEVERITY[severity]}>{severity}</Badge>;
}

export function Mono({ children }: { children: React.ReactNode }) {
  return <span className="font-mono">{children}</span>;
}
