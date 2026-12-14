import React, { useCallback, useEffect, useState } from "react";
import type { FocusSession, Habit } from "../types/models";

const FOCUS_PRESETS = [25, 50, 5] as const;
type FocusPreset = (typeof FOCUS_PRESETS)[number];

const DAY_LABELS = ["M", "T", "W", "T", "F", "S", "S"] as const;
const RING_RADIUS = 72;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

interface TodayViewProps {
  focusSessions: FocusSession[];
  habits: Habit[];
  paletteOpen: boolean;
  onCompleteSession: (durationMinutes: FocusPreset, label: string) => void;
  onAddHabit: (title: string) => void;
  onToggleHabitDay: (habitId: string, dayIndex: number) => void;
}

function formatCountdown(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export const TodayView: React.FC<TodayViewProps> = ({
  focusSessions,
  habits,
  paletteOpen,
  onCompleteSession,
  onAddHabit,
  onToggleHabitDay,
}) => {
  const [preset, setPreset] = useState<FocusPreset>(25);
  const [remainingSeconds, setRemainingSeconds] = useState<number>(25 * 60);
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [sessionLabel, setSessionLabel] = useState<string>("Deep Focus");
  const [newHabitTitle, setNewHabitTitle] = useState<string>("");

  const totalSeconds = preset * 60;
  const progress = totalSeconds > 0 ? remainingSeconds / totalSeconds : 0;
  const strokeDashoffset = RING_CIRCUMFERENCE * (1 - progress);

  const handleSelectPreset = useCallback((minutes: FocusPreset) => {
    setIsRunning(false);
    setPreset(minutes);
    setRemainingSeconds(minutes * 60);
  }, []);

  const handleToggleRunning = useCallback(() => {
    setIsRunning((prev) => !prev);
  }, []);

  const handleReset = useCallback(() => {
    setIsRunning(false);
    setRemainingSeconds(preset * 60);
  }, [preset]);

  const handleLogSession = useCallback(() => {
    setIsRunning(false);
    onCompleteSession(preset, sessionLabel.trim() || "Deep Focus");
    setRemainingSeconds(preset * 60);
  }, [onCompleteSession, preset, sessionLabel]);

  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      setRemainingSeconds((prev) => {
        if (prev <= 1) {
          setIsRunning(false);
          onCompleteSession(preset, sessionLabel.trim() || "Deep Focus");
          return preset * 60;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isRunning, onCompleteSession, preset, sessionLabel]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (paletteOpen) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.code === "Space" || event.key === " ") {
        event.preventDefault();
        handleToggleRunning();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleToggleRunning, paletteOpen]);

  const handleCreateHabit = (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = newHabitTitle.trim();
    if (!trimmed) return;
    onAddHabit(trimmed);
    setNewHabitTitle("");
  };

  return (
    <section
      data-testid="today-view"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
        gap: "var(--space-6)",
        marginTop: "var(--space-6)",
      }}
    >
      {/* Focus Timer Card */}
      <div
        data-testid="focus-timer-card"
        style={{
          background: "var(--bg-surface)",
          border: "1px solid var(--border-subtle)",
          borderRadius: "var(--radius-lg)",
          padding: "var(--space-6)",
          boxShadow: "var(--shadow-sm)",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: "var(--space-4)",
        }}
      >
        <div style={{ width: "100%", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0, fontFamily: "var(--font-serif)", fontSize: "1.15rem" }}>
            Focus Timer
          </h2>
          <span style={{ color: "var(--text-muted)", fontSize: "0.78rem" }}>
            <kbd className="atlas-kbd">Space</kbd> {isRunning ? "Pause" : "Start"}
          </span>
        </div>

        <div style={{ display: "flex", gap: "var(--space-2)" }} role="group" aria-label="Timer Presets">
          {FOCUS_PRESETS.map((minutes) => (
            <button
              key={minutes}
              type="button"
              data-testid={`preset-${minutes}m`}
              onClick={() => handleSelectPreset(minutes)}
              style={{
                padding: "6px 14px",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--border-subtle)",
                background: preset === minutes ? "var(--accent-primary)" : "var(--bg-elevated)",
                color: preset === minutes ? "#ffffff" : "var(--text-primary)",
                fontFamily: "var(--font-mono)",
                fontSize: "0.82rem",
                cursor: "pointer",
              }}
            >
              {minutes}m
            </button>
          ))}
        </div>

        <div style={{ position: "relative", width: 176, height: 176, display: "grid", placeItems: "center" }}>
          <svg
            width="176"
            height="176"
            viewBox="0 0 176 176"
            aria-label="Focus Timer Progress Ring"
          >
            <circle
              cx="88"
              cy="88"
              r={RING_RADIUS}
              fill="none"
              stroke="var(--border-subtle)"
              strokeWidth="8"
            />
            <circle
              cx="88"
              cy="88"
              r={RING_RADIUS}
              fill="none"
              stroke="var(--accent-primary)"
              strokeWidth="8"
              strokeLinecap="round"
              strokeDasharray={RING_CIRCUMFERENCE}
              strokeDashoffset={strokeDashoffset}
              transform="rotate(-90 88 88)"
            />
          </svg>
          <span
            data-testid="focus-timer-display"
            style={{
              position: "absolute",
              fontFamily: "var(--font-mono)",
              fontSize: "2rem",
              fontWeight: 600,
              color: "var(--text-primary)",
            }}
          >
            {formatCountdown(remainingSeconds)}
          </span>
        </div>

        <input
          type="text"
          value={sessionLabel}
          onChange={(e) => setSessionLabel(e.target.value)}
          placeholder="Focus session label..."
          aria-label="Focus session label"
          style={{
            width: "100%",
            padding: "8px 12px",
            borderRadius: "var(--radius-sm)",
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-canvas)",
            color: "var(--text-primary)",
            fontSize: "0.85rem",
          }}
        />

        <div style={{ display: "flex", gap: "var(--space-2)", width: "100%" }}>
          <button
            type="button"
            data-testid="focus-toggle-btn"
            onClick={handleToggleRunning}
            style={{
              flex: 1,
              padding: "8px 14px",
              borderRadius: "var(--radius-sm)",
              border: "none",
              background: "var(--accent-primary)",
              color: "#ffffff",
              cursor: "pointer",
              fontWeight: 600,
            }}
          >
            {isRunning ? "Pause" : "Start"}
          </button>
          <button
            type="button"
            onClick={handleReset}
            style={{
              padding: "8px 12px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              cursor: "pointer",
            }}
          >
            Reset
          </button>
          <button
            type="button"
            data-testid="focus-complete-btn"
            onClick={handleLogSession}
            style={{
              padding: "8px 12px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--status-success)",
              cursor: "pointer",
            }}
          >
            Log
          </button>
        </div>

        <div style={{ width: "100%", fontSize: "0.8rem", color: "var(--text-muted)" }}>
          Completed today: {focusSessions.length}
        </div>
      </div>

      {/* Daily Habit Tracker Card */}
      <div
        data-testid="habit-tracker-card"
        style={{
          background: "var(--bg-surface)",
          border: "1px solid var(--border-subtle)",
          borderRadius: "var(--radius-lg)",
          padding: "var(--space-6)",
          boxShadow: "var(--shadow-sm)",
          display: "flex",
          flexDirection: "column",
          gap: "var(--space-4)",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0, fontFamily: "var(--font-serif)", fontSize: "1.15rem" }}>
            Daily Habit Tracker
          </h2>
          <span style={{ color: "var(--text-muted)", fontSize: "0.78rem" }}>
            7-day rhythm
          </span>
        </div>

        <form onSubmit={handleCreateHabit} style={{ display: "flex", gap: "var(--space-2)" }}>
          <input
            type="text"
            value={newHabitTitle}
            onChange={(e) => setNewHabitTitle(e.target.value)}
            placeholder="Add daily habit..."
            aria-label="New habit title"
            style={{
              flex: 1,
              padding: "8px 12px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-canvas)",
              color: "var(--text-primary)",
              fontSize: "0.85rem",
            }}
          />
          <button
            type="submit"
            style={{
              padding: "8px 14px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              cursor: "pointer",
            }}
          >
            Add
          </button>
        </form>

        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-3)" }}>
          {habits.length === 0 ? (
            <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "0.85rem" }}>
              No habits yet. Add one above to start your 7-day rhythm.
            </p>
          ) : (
            habits.map((habit) => (
              <div
                key={habit.id}
                data-testid={`habit-row-${habit.id}`}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "var(--space-3)",
                  padding: "10px 12px",
                  borderRadius: "var(--radius-md)",
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-canvas)",
                }}
              >
                <div>
                  <div style={{ fontWeight: 500, fontSize: "0.9rem" }}>{habit.title}</div>
                  <div style={{ color: "var(--status-success)", fontSize: "0.75rem", fontFamily: "var(--font-mono)" }}>
                    {habit.streak}d streak
                  </div>
                </div>
                <div style={{ display: "flex", gap: "6px" }} role="group" aria-label={`${habit.title} 7-day rhythm`}>
                  {DAY_LABELS.map((dayLabel, dayIdx) => {
                    const active = Boolean(habit.rhythmDays[dayIdx]);
                    return (
                      <button
                        key={dayIdx}
                        type="button"
                        aria-pressed={active}
                        onClick={() => onToggleHabitDay(habit.id, dayIdx)}
                        title={`Day ${dayIdx + 1} (${dayLabel})`}
                        style={{
                          width: 26,
                          height: 26,
                          borderRadius: "999px",
                          border: active ? "1px solid var(--status-success)" : "1px solid var(--border-subtle)",
                          background: active ? "var(--status-success)" : "var(--bg-elevated)",
                          color: active ? "#ffffff" : "var(--text-muted)",
                          fontFamily: "var(--font-mono)",
                          fontSize: "0.7rem",
                          cursor: "pointer",
                        }}
                      >
                        {dayLabel}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
};
