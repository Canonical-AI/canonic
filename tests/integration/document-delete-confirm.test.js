import { describe, it, expect, beforeEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { useAppStore } from "../../src/store/index.js";
import ConfirmModal from "../../src/components/modals/ConfirmModal.vue";

// Every delete entry point (editor action menu, tree row, Ctrl+D, Trash purge)
// funnels through the store helpers below, so these tests cover the whole
// decision path without mounting the heavy editor.

const mockFiles = {};
let trashEntries = [];

async function flush() {
  for (let i = 0; i < 5; i++) {
    await nextTick();
    await new Promise((r) => setTimeout(r, 0));
  }
}

const mockApi = {
  config: {
    read: vi.fn().mockResolvedValue({ displayName: "Test" }),
    write: vi.fn(),
    exists: vi.fn(),
    validate: vi.fn(),
  },
  workspace: {
    init: vi.fn().mockResolvedValue({ path: "/ws" }),
    getDefault: vi.fn(),
    openDialog: vi.fn(),
    openDirectoryDialog: vi.fn(),
  },
  files: {
    list: vi.fn(async () =>
      Object.keys(mockFiles).map((p) => ({
        path: p,
        name: p.split("/").pop().replace(".md", ""),
        type: "file",
      })),
    ),
    read: vi.fn(async (_, p) => mockFiles[p] ?? null),
    write: vi.fn(async (_, p, content) => {
      mockFiles[p] = content;
    }),
    delete: vi.fn(async (_, p) => {
      delete mockFiles[p];
    }),
    newDoc: vi.fn(async (_, name) => {
      const p = `${name}.md`;
      mockFiles[p] = `# ${name}\n`;
      return p;
    }),
    move: vi.fn(async (_, oldPath, newPath) => {
      if (mockFiles[oldPath]) {
        mockFiles[newPath] = mockFiles[oldPath];
        delete mockFiles[oldPath];
      }
    }),
    trash: {
      list: vi.fn(async () => trashEntries),
      // Mirrors files_trash_delete's native payload.
      delete: vi.fn(async (_, itemPath, isDirectory) => {
        delete mockFiles[itemPath];
        const entry = {
          success: true,
          id: `id-${itemPath.replace(/\W+/g, "-")}`,
          originalPath: itemPath,
          isDirectory: !!isDirectory,
          deletedAt: "2026-12-03T00:00:00Z",
        };
        trashEntries = [entry, ...trashEntries];
        return entry;
      }),
      restore: vi.fn(async (_, id) => {
        const entry = trashEntries.find((e) => e.id === id);
        if (!entry) throw new Error("Trash item not found");
        trashEntries = trashEntries.filter((e) => e.id !== id);
        mockFiles[entry.originalPath] = `# restored\n`;
        return {
          success: true,
          id,
          originalPath: entry.originalPath,
          isDirectory: entry.isDirectory,
        };
      }),
      purge: vi.fn(async (_, id) => {
        trashEntries = trashEntries.filter((e) => e.id !== id);
        return true;
      }),
    },
  },
  git: {
    commit: vi.fn().mockResolvedValue({ success: true }),
    log: vi.fn().mockResolvedValue([]),
    branches: vi.fn().mockResolvedValue({ branches: ["main"], current: "main" }),
    createBranch: vi.fn(),
    checkout: vi.fn(),
    merge: vi.fn(),
    diff: vi.fn(),
    readCommit: vi.fn(),
    status: vi.fn(),
    logAll: vi.fn().mockResolvedValue([]),
    fileStatus: vi.fn().mockResolvedValue({ isUncommitted: false }),
  },
  comments: { get: vi.fn().mockResolvedValue([]), save: vi.fn(), move: vi.fn() },
  search: { query: vi.fn().mockResolvedValue([]), index: vi.fn() },
  share: { start: vi.fn(), stop: vi.fn(), onStats: vi.fn() },
  peers: { list: vi.fn().mockResolvedValue([]) },
  update: {
    onAvailable: undefined,
    onProgress: undefined,
    onDownloaded: undefined,
    onError: undefined,
  },
  docBranches: { get: vi.fn().mockResolvedValue({}), set: vi.fn() },
  versions: { list: vi.fn().mockResolvedValue([]), save: vi.fn(), delete: vi.fn() },
  ai: { removeListeners: vi.fn() },
};

const mockLocalStorage = {
  store: {},
  getItem(key) {
    return this.store[key] || null;
  },
  setItem(key, val) {
    this.store[key] = String(val);
  },
  removeItem(key) {
    delete this.store[key];
  },
  clear() {
    this.store = {};
  },
};
vi.stubGlobal("localStorage", mockLocalStorage);
vi.stubGlobal("window", {
  canonic: mockApi,
  localStorage: mockLocalStorage,
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
});

describe("confirmed document deletion", () => {
  let store;

  beforeEach(async () => {
    setActivePinia(createPinia());
    Object.keys(mockFiles).forEach((k) => delete mockFiles[k]);
    trashEntries = [];
    mockFiles["Lifecycle.md"] = "# Lifecycle\n";
    mockFiles["Neighbor.md"] = "# Neighbor\n";

    store = useAppStore();
    store.workspacePath = "/ws";
    store.workspaceName = "ws";
    store.files = [
      { path: "Lifecycle.md", name: "Lifecycle", type: "file" },
      { path: "Neighbor.md", name: "Neighbor", type: "file" },
    ];
    store.currentFile = "Lifecycle.md";
    store.currentContent = "# Lifecycle\n";
    store.isDirty = false;
    await flush();
    vi.clearAllMocks();
    mockApi.files.trash.list.mockImplementation(async () => trashEntries);
  });

  it("asks before deleting: Cancel is a no-op that keeps the document", async () => {
    const pending = store.confirmDelete("Lifecycle.md");
    await flush();

    expect(store.confirmDialog).toMatchObject({
      title: "Delete document?",
      confirmText: "Move to Trash",
      danger: true,
    });
    expect(store.confirmDialog.message).toContain('"Lifecycle.md"');

    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);

    expect(mockApi.files.trash.delete).not.toHaveBeenCalled();
    expect(store.currentFile).toBe("Lifecycle.md");
    expect(store.files.map((f) => f.path)).toContain("Lifecycle.md");
    expect(trashEntries).toHaveLength(0);
    expect(store.confirmDialog).toBeNull();
  });

  it("names the folder and asks before deleting a directory", async () => {
    const pending = store.confirmDelete("Archive", { isDirectory: true });
    await flush();

    expect(store.confirmDialog.title).toBe("Delete folder?");
    expect(store.confirmDialog.message).toContain('"Archive"');

    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);
    expect(mockApi.files.trash.delete).not.toHaveBeenCalled();
  });

  it("deletes with the native trash payload only after Confirm", async () => {
    const pending = store.confirmDelete("Lifecycle.md");
    await flush();
    store.resolveConfirm(true);
    await expect(pending).resolves.toBe(true);

    expect(mockApi.files.trash.delete).toHaveBeenCalledWith(
      "/ws",
      "Lifecycle.md",
      false,
    );
    expect(store.currentFile).toBeNull();
    expect(mockFiles["Lifecycle.md"]).toBeUndefined();
    // The native entry is reloaded into the sidebar Trash.
    expect(store.trashItems).toHaveLength(1);
    expect(store.trashItems[0]).toMatchObject({
      originalPath: "Lifecycle.md",
      isDirectory: false,
    });
  });

  it("deletes a directory with isDirectory=true", async () => {
    const pending = store.confirmDelete("Archive", { isDirectory: true });
    await flush();
    store.resolveConfirm(true);
    await expect(pending).resolves.toBe(true);

    expect(mockApi.files.trash.delete).toHaveBeenCalledWith(
      "/ws",
      "Archive",
      true,
    );
    expect(store.trashItems[0].isDirectory).toBe(true);
  });

  it("surfaces a bridge failure in-app and keeps the document", async () => {
    mockApi.files.trash.delete.mockRejectedValueOnce(
      new Error("Failed to move to Trash: permission denied"),
    );

    const pending = store.confirmDelete("Lifecycle.md");
    await flush();
    store.resolveConfirm(true);
    await flush();

    // Failure feedback is the in-app dialog, not a swallowed rejection.
    expect(store.confirmDialog).toMatchObject({
      title: "Delete failed",
      alertOnly: true,
      confirmText: "OK",
    });
    expect(store.confirmDialog.message).toContain("permission denied");
    expect(store.currentFile).toBe("Lifecycle.md");
    expect(store.files.map((f) => f.path)).toContain("Lifecycle.md");

    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);
    await flush();
    expect(store.confirmDialog).toBeNull();
  });

  it("ConfirmModal's Cancel button resolves the pending delete as false", async () => {
    const pending = store.confirmDelete("Lifecycle.md");
    await flush();

    const wrapper = mount(ConfirmModal);
    expect(wrapper.text()).toContain("Lifecycle.md");
    wrapper.find(".modal-actions .btn-ghost").element.click();
    await flush();

    await expect(pending).resolves.toBe(false);
    expect(mockApi.files.trash.delete).not.toHaveBeenCalled();
    expect(wrapper.find(".modal-backdrop").exists()).toBe(false);
    wrapper.unmount();
  });

  it("Ctrl+D path asks first, then records the native id for undo", async () => {
    store.focusTree();
    store.treeFocusIndex = 0; // Lifecycle.md

    const pending = store.confirmTrashFocused();
    await flush();
    expect(store.confirmDialog.message).toContain('"Lifecycle.md"');
    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);
    expect(mockApi.files.trash.delete).not.toHaveBeenCalled();

    const confirmed = store.confirmTrashFocused();
    await flush();
    store.resolveConfirm(true);
    await expect(confirmed).resolves.toBe(true);

    expect(store.treeUndoStack).toHaveLength(1);
    expect(store.treeUndoStack[0]).toMatchObject({
      path: "Lifecycle.md",
      isDirectory: false,
    });
    expect(store.treeUndoStack[0].id).toBe("id-Lifecycle-md");
  });

  it("undoLastTrash restores by the id returned from Delete", async () => {
    store.focusTree();
    store.treeFocusIndex = 0;
    const pending = store.confirmTrashFocused();
    await flush();
    store.resolveConfirm(true);
    await pending;

    await store.undoLastTrash();

    expect(mockApi.files.trash.restore).toHaveBeenCalledWith(
      "/ws",
      "id-Lifecycle-md",
    );
    expect(store.treeUndoStack).toHaveLength(0);
    expect(mockFiles["Lifecycle.md"]).toBeDefined();
  });

  it("trashFocused propagates bridge failures instead of hiding them", async () => {
    store.focusTree();
    store.treeFocusIndex = 0;
    mockApi.files.trash.delete.mockRejectedValueOnce(new Error("disk full"));

    await expect(store.trashFocused()).rejects.toThrow("disk full");

    expect(store.treeUndoStack).toHaveLength(0);
    expect(store.files.map((f) => f.path)).toContain("Lifecycle.md");
  });

  it("Ctrl+D failure keeps the item and shows the in-app alert", async () => {
    store.focusTree();
    store.treeFocusIndex = 0;
    mockApi.files.trash.delete.mockRejectedValueOnce(
      new Error("Failed to move to Trash: read-only workspace"),
    );

    const pending = store.confirmTrashFocused();
    await flush();
    store.resolveConfirm(true);
    await flush();

    expect(store.confirmDialog).toMatchObject({
      title: "Delete failed",
      alertOnly: true,
    });
    expect(store.confirmDialog.message).toContain("read-only workspace");

    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);
    expect(store.treeUndoStack).toHaveLength(0);
    expect(store.files.map((f) => f.path)).toContain("Lifecycle.md");
  });

  it("permanent delete asks first and purges exactly the chosen entry", async () => {
    store.trashItems = [
      { id: "id-1", originalPath: "Old.md", name: "Old.md", isDirectory: false },
    ];

    const pending = store.confirmPurgeTrashItem("id-1");
    await flush();
    expect(store.confirmDialog).toMatchObject({
      title: "Delete permanently?",
      danger: true,
    });
    expect(store.confirmDialog.message).toContain("Old.md");
    store.resolveConfirm(true);
    await expect(pending).resolves.toBe(true);

    expect(mockApi.files.trash.purge).toHaveBeenCalledWith("/ws", "id-1");
    expect(store.trashItems).toHaveLength(0);
  });

  it("cancelled permanent delete leaves the Trash entry alone", async () => {
    store.trashItems = [
      { id: "id-1", originalPath: "Old.md", name: "Old.md", isDirectory: false },
    ];

    const pending = store.confirmPurgeTrashItem("id-1");
    await flush();
    store.resolveConfirm(false);
    await expect(pending).resolves.toBe(false);

    expect(mockApi.files.trash.purge).not.toHaveBeenCalled();
    expect(store.trashItems).toHaveLength(1);
  });
});
