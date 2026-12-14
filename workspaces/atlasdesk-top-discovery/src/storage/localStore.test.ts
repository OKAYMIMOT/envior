import { beforeEach, describe, expect, it } from "vitest";
import {
  loadFieldNotes,
  loadFocusSessions,
  loadHabits,
  loadNoteConnections,
  loadTheme,
  saveFieldNotes,
  saveFocusSessions,
  saveHabits,
  saveNoteConnections,
  saveTheme,
} from "./localStore";

describe("AtlasDesk localStorage persistence (PR 1.0)", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("persists dual theme tokens", () => {
    expect(loadTheme()).toBe("warm-paper");
    saveTheme("deep-ink");
    expect(loadTheme()).toBe("deep-ink");
  });

  it("persists FocusSession, Habit, FieldNote, and NoteConnection records", () => {
    saveFocusSessions([
      {
        id: "fs-1",
        label: "Deep synthesis",
        durationMinutes: 25,
        completedAt: "2026-12-14T12:00:00Z",
        status: "completed",
      },
    ]);
    saveHabits([
      {
        id: "hb-1",
        title: "Daily literature note",
        rhythmDays: [true, true, false, false, false, false, false],
        streak: 2,
        createdAt: "2026-12-14T08:00:00Z",
      },
    ]);
    saveFieldNotes([
      {
        id: "fn-1",
        kind: "insight",
        title: "Local-first speed",
        body: "Zero latency reads from localStorage.",
        x: 120,
        y: 80,
        tags: ["architecture"],
        updatedAt: "2026-12-14T12:05:00Z",
      },
    ]);
    saveNoteConnections([
      {
        id: "nc-1",
        fromNoteId: "fn-1",
        toNoteId: "fn-2",
        label: "supports",
      },
    ]);

    expect(loadFocusSessions()).toHaveLength(1);
    expect(loadHabits()[0].streak).toBe(2);
    expect(loadFieldNotes()[0].kind).toBe("insight");
    expect(loadNoteConnections()[0].fromNoteId).toBe("fn-1");
  });
});
