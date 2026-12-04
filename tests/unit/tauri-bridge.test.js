import { describe, it, expect, beforeEach, vi } from "vitest";

// The bridge is the single place that maps JS calls onto Tauri command names
// and argument casing. Keep it pinned to src-tauri/src/commands.rs signatures:
//   files_trash_delete(workspace_path, item_path, is_directory)
//   files_trash_list(workspace_path)
//   files_trash_restore(workspace_path, id)
//   files_trash_purge(workspace_path, id)
vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn(async () => () => {}),
}));

import { invoke } from "@tauri-apps/api/core";
import "../../src/tauri-bridge.js";

describe("workspace-trash bridge payloads", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    invoke.mockResolvedValue(undefined);
  });

  it("delete sends the native argument names and a real boolean", async () => {
    invoke.mockResolvedValueOnce({
      success: true,
      id: "abc",
      originalPath: "Notes/Today.md",
      isDirectory: false,
      deletedAt: "2026-12-03T00:00:00Z",
    });

    const result = await window.canonic.files.trash.delete(
      "/ws",
      "Notes/Today.md",
      "yes",
    );

    expect(invoke).toHaveBeenCalledWith("files_trash_delete", {
      workspacePath: "/ws",
      itemPath: "Notes/Today.md",
      isDirectory: true,
    });
    // The metadata the store uses for undo is returned untouched.
    expect(result).toMatchObject({
      id: "abc",
      originalPath: "Notes/Today.md",
      isDirectory: false,
    });
  });

  it("list normalises native rows into the sidebar's metadata shape", async () => {
    invoke.mockResolvedValueOnce([
      {
        id: "a",
        originalPath: "Folder/Note.md",
        name: "Note.md",
        isDirectory: false,
        deletedAt: "2026-12-03T01:00:00Z",
      },
      // Older/partial row: no name, JSON truthy directory flag.
      { id: "b", originalPath: "Archive", isDirectory: 1 },
    ]);

    const items = await window.canonic.files.trash.list("/ws");

    expect(invoke).toHaveBeenCalledWith("files_trash_list", {
      workspacePath: "/ws",
    });
    expect(items).toEqual([
      {
        id: "a",
        originalPath: "Folder/Note.md",
        name: "Note.md",
        isDirectory: false,
        deletedAt: "2026-12-03T01:00:00Z",
      },
      {
        id: "b",
        originalPath: "Archive",
        name: "Archive",
        isDirectory: true,
        deletedAt: null,
      },
    ]);
  });

  it("list returns an empty array when the backend has no trash yet", async () => {
    invoke.mockResolvedValueOnce(null);
    await expect(window.canonic.files.trash.list("/ws")).resolves.toEqual([]);
  });

  it("restore and purge forward the id unchanged", async () => {
    invoke.mockResolvedValueOnce({ success: true, id: "abc" });
    await window.canonic.files.trash.restore("/ws", "abc");
    expect(invoke).toHaveBeenCalledWith("files_trash_restore", {
      workspacePath: "/ws",
      id: "abc",
    });

    invoke.mockResolvedValueOnce(true);
    await expect(
      window.canonic.files.trash.purge("/ws", "abc"),
    ).resolves.toBe(true);
    expect(invoke).toHaveBeenCalledWith("files_trash_purge", {
      workspacePath: "/ws",
      id: "abc",
    });
  });
});
