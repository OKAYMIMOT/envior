import React from "react";
import {
  AlertTriangle,
  ClockAlert,
  Inbox,
  Loader2,
  Lock,
  type LucideIcon,
} from "lucide-react";

export type StateVariant = "loading" | "empty" | "error" | "stale" | "permission";

export interface StatePanelProps {
  variant: StateVariant;
  title: string;
  message: string;
  correlationId?: string;
  actionLabel?: string;
  onAction?: () => void;
}

const VARIANT_ICON: Record<StateVariant, LucideIcon> = {
  loading: Loader2,
  empty: Inbox,
  error: AlertTriangle,
  stale: ClockAlert,
  permission: Lock,
};

/**
 * Shared ENVIOR state panel (UI-03 / Master Spec Section 12 & 13.4).
 * Covers loading, empty, error, stale, and permission-denied states with
 * actionable recovery guidance and optional correlation ID.
 */
export const StatePanel: React.FC<StatePanelProps> = ({
  variant,
  title,
  message,
  correlationId,
  actionLabel,
  onAction,
}) => {
  const Icon = VARIANT_ICON[variant];
  const isAlert = variant === "error" || variant === "permission";

  return (
    <section
      role={isAlert ? "alert" : "status"}
      aria-live={isAlert ? "assertive" : "polite"}
      className={`state-panel state-panel--${variant}`}
    >
      <h3 className="state-panel__title">
        <Icon size={16} aria-hidden={true} />
        <span>{title}</span>
      </h3>
      <p className="state-panel__message">{message}</p>
      {correlationId && (
        <div className="state-panel__meta">Reference ID: {correlationId}</div>
      )}
      {actionLabel && onAction && (
        <div>
          <button type="button" className="btn btn-sm" onClick={onAction}>
            {actionLabel}
          </button>
        </div>
      )}
    </section>
  );
};
