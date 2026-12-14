import { describe, expect, it } from "vitest";
import type { AtlasWorkspaceState, FieldNote } from "../types/models";
import {
  buildJsonExport,
  buildMarkdownExport,
  filterSynthesisNotes,
} from "./exportUtils";

const SAMPLE_NOTES: FieldNote[] = [
  {
    id: "fn-1",
    kind: "source",
    title: "Local-First Software Paper",
    body: "CRDTs and offline resilience.",
    x: 100,
    y: 120,
    tags: ["source", "architecture"],
    updatedAt: "2026-12-14T10:00:00Z",
  },
  {
    id: "fn-2",
    kind: "hypothesis",
    title: "Spatial Synthesis Speeds Recall",
    body: "2D placement improves recall of connected insights.",
    x: 340,
    y: 220,
    tags: ["hypothesis", "memory"],
    updatedAt: "2026-12-14T10:05:00Z",
  },
];

const SAMPLE_STATE: AtlasWorkspaceState = {
  theme: "warm-paper",
  activeView: "synthesis",
  focusSessions: [
    {
      id: "fs-1",
      label: "Deep Reading",
      durationMinutes: 25,
      completedAt: "2026-12-14T09:00:00Z",
      status: "completed",
    },
  ],
  habits: [],
  fieldNotes: SAMPLE_NOTES,
  noteConnections: [
    {
      id: "nc-1",
      fromNoteId: "fn-1",
      toNoteId: "fn-2",
      label: "supports",
    },
  ],
};

describe("PR 5.0 synthesis filtering and export builders", () => {
  it("filters notes by query and kind", () => {
    expect(filterSynthesisNotes(SAMPLE_NOTES, "", "all")).toHaveLength(2);
    expect(filterSynthesisNotes(SAMPLE_NOTES, "", "source")).toHaveLength(1);
    expect(filterSynthesisNotes(SAMPLE_NOTES, "crdt", "all")[0].id).toBe("fn-1");
    expect(filterSynthesisNotes(SAMPLE_NOTES, "memory", "hypothesis")[0].id).toBe(
      "fn-2"
    );
    expect(filterSynthesisNotes(SAMPLE_NOTES, "missing", "all")).toHaveLength(0);
  });

  it("builds Markdown export with notes and connections", () => {
    const md = buildMarkdownExport(SAMPLE_STATE);
    expect(md).toContain("# AtlasDesk Workspace Export");
    expect(md).toContain("### [SOURCE] Local-First Software Paper");
    expect(md).toContain(
      "- Local-First Software Paper -> Spatial Synthesis Speeds Recall — supports"
    );
  });

  it("builds valid JSON export matching workspace state", () => {
    const raw = buildJsonExport(SAMPLE_STATE);
    const parsed = JSON.parse(raw) as AtlasWorkspaceState;
    expect(parsed.theme).toBe("warm-paper");
    expect(parsed.fieldNotes).toHaveLength(2);
    expect(parsed.noteConnections).toHaveLength(1);
  });
});
