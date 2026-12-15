import React from "react";
import {
  Ban,
  CheckCircle2,
  CircleDashed,
  ClockAlert,
  FlaskConical,
  HelpCircle,
  Loader2,
  ShieldAlert,
  UserCheck,
  XCircle,
  type LucideIcon,
} from "lucide-react";

export type CanonicalStatus =
  | "verified"
  | "unverified"
  | "simulated"
  | "stale"
  | "in_progress"
  | "waiting_for_approval"
  | "blocked"
  | "failed"
  | "not_run"
  | "unknown";

interface StatusConfig {
  label: string;
  Icon: LucideIcon;
}

const STATUS_MAP: Record<CanonicalStatus, StatusConfig> = {
  verified: { label: "Verified", Icon: CheckCircle2 },
  unverified: { label: "Unverified", Icon: ShieldAlert },
  simulated: { label: "Simulated", Icon: FlaskConical },
  stale: { label: "Stale", Icon: ClockAlert },
  in_progress: { label: "In progress", Icon: Loader2 },
  waiting_for_approval: { label: "Waiting for approval", Icon: UserCheck },
  blocked: { label: "Blocked", Icon: Ban },
  failed: { label: "Failed", Icon: XCircle },
  not_run: { label: "Not run", Icon: CircleDashed },
  unknown: { label: "Unknown", Icon: HelpCircle },
};

export interface StatusBadgeProps {
  status: CanonicalStatus;
  label?: string;
  title?: string;
  className?: string;
}

/**
 * Accessible ENVIOR status badge (UI-03 / Master Spec Section 11.3).
 * Always pairs an explicit text label with an icon so status is never
 * communicated by color alone.
 */
export const StatusBadge: React.FC<StatusBadgeProps> = ({
  status,
  label,
  title,
  className = "",
}) => {
  const cfg = STATUS_MAP[status] ?? STATUS_MAP.unknown;
  const Icon = cfg.Icon;
  const text = label ?? cfg.label;

  return (
    <span
      role="status"
      aria-label={`Status: ${text}`}
      title={title ?? text}
      className={`status-badge status-badge--${status} ${className}`.trim()}
    >
      <Icon size={12} aria-hidden={true} />
      <span>{text}</span>
    </span>
  );
};
