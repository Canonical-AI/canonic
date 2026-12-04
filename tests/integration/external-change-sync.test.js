import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useAppStore } from "../../src/store/index.js";
import ExternalChangeToast from "../../src/components/layout/ExternalChangeToast.vue";

// In-memory stand-in for the filesystem + the Tauri event bus. The store wires
// its IPC listeners during setup, so each test grabs the latest callbacks.
const mockFiles = {};
let indexCb = null;
let docExternalCb = null;
let fileSavedCb = null;
let branchCb = null;
let readImpl = null;

function baseRead(_, p) {
  return mockFiles[p] ?? null;
}

const mockApi = {
  config: {
    read: vi.fn().mockResolvedValue({ telemetryEnabled: false }),
    write: vi.fn(),
    exists: vi.fn(),
    validate: vi.fn(),
  },
  app: { getVersion: vi.fn().mockResolvedValue("test") },
  workspace: {
    init: vi.fn(),
    getDefault: vi.fn(),
    openDialog: vi.fn(),
    openDirectoryDialog: vi.fn(),
  },
  files: {
    list: vi.fn(async () =>
      Object.keys(mockFiles).map((p) => ({
        path: p,
        name: p.replace(/\.md$/, ""),
        type: "file",
      })),
    ),
    read: vi.fn((ws, p) =>
      readImpl ? readImpl(ws, p) : Promise.resolve(baseRead(ws, p)),
    ),
    write: vi.fn(async (_, p, content) => {
      mockFiles[p] = content;
    }),
    delete: vi.fn(),
    newDoc: vi.fn(),
    move: vi.fn(),
    onIndexUpdate: (cb) => {
      indexCb = cb;
    },
    onDocExternalUpdate: (cb) => {
      docExternalCb = cb;
    },
    trash: {
      list: vi.fn().mockResolvedValue([]),
      delete: vi.fn(),
      restore: vi.fn(),
      purge: vi.fn(),
    },
  },
  git: {
    commit: vi.fn().mockResolvedValue({ success: true }),
    log: vi.fn().mockResolvedValue([]),
    branches: vi.fn().mockResolvedValue({ branches: ["main"], current: "main" }),
    createBranch: vi.fn(),
    checkout: vi.fn().mockResolvedValue({ success: true }),
    merge: vi.fn(),
    diff: vi.fn(),
    readCommit: vi.fn(),
    status: vi.fn(),
    logAll: vi.fn().mockResolvedValue([]),
    fileStatus: vi.fn().mockResolvedValue({ isUncommitted: false }),
    onBranchUpdate: (cb) => {
      branchCb = cb;
    },
  },
  comments: { get: vi.fn().mockResolvedValue([]), save: vi.fn(), move: vi.fn() },
  search: { query: vi.fn().mockResolvedValue([]), index: vi.fn() },
  share: {
    onStats: vi.fn(),
    listActive: vi.fn().mockResolvedValue([]),
    onNetworkChanged: vi.fn(),
    onDiscoverable: vi.fn(),
  },
  peers: {
    onFound: vi.fn(),
    onLost: vi.fn(),
    listDiscovered: vi.fn().mockResolvedValue([]),
  },
  agentSession: {
    onSessionStart: vi.fn(),
    onComment: vi.fn(),
    onSessionDone: vi.fn(),
    onSessionCancel: vi.fn(),
    onFileSaved: (cb) => {
      fileSavedCb = cb;
    },
  },
  docBranches: { get: vi.fn().mockResolvedValue({}), set: vi.fn() },
  versions: { list: vi.fn().mockResolvedValue([]), save: vi.fn(), delete: vi.fn() },
  update: {
    onAvailable: vi.fn(),
    onProgress: vi.fn(),
    onDownloaded: vi.fn(),
    onError: vi.fn(),
  },
  telemetry: { log: vi.fn().mockResolvedValue() },
};

const mockLocalStorage = {
  store: {},
  getItem(k) {
    return this.store[k] || null;
  },
  setItem(k, v) {
    this.store[k] = String(v);
  },
  removeItem(k) {
    delete this.store[k];
  },
  clear() {
    this.store = {};
  },
};
vi.stubGlobal("localStorage", mockLocalStorage);
// Attach the mock bridge to the real happy-dom window: replacing `window`
// wholesale breaks Event constructors used by @vue/test-utils' trigger().
window.canonic = mockApi;

async function flush(ms = 0) {
  await vi.advanceTimersByTimeAsync(ms);
  for (let i = 0; i < 8; i++) await Promise.resolve();
}

// Resolve a call that the test controls, so the async window can be probed.
function deferred() {
  let resolve;
  const promise = new Promise((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

describe("external change sync (primary editor)", () => {
  let store;
  let pinia;

  beforeEach(async () => {
    vi.useFakeTimers();
    Object.keys(mockFiles).forEach((k) => delete mockFiles[k]);
    readImpl = null;
    pinia = createPinia();
    setActivePinia(pinia);
    store = useAppStore();
    store.workspacePath = "/ws";
    store.workspaceName = "ws";
    await flush(10);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("reloads a clean doc on files:index-update and remounts the editor", async () => {
    mockFiles["a.md"] = "old";
    await store.openFile("a.md");
    const rev = store.editorRevision;

    mockFiles["a.md"] = "new external";
    await indexCb({});
    await flush(300);

    expect(store.currentContent).toBe("new external");
    expect(store.isDirty).toBe(false);
    expect(store.editorRevision).toBe(rev + 1);
  });

  it("does not remount when a clean buffer differs from disk only by the trailing blank", async () => {
    // `files_new` writes "# Lifecycle\n" and Milkdown serializes it back as
    // "# Lifecycle\n\n" (its synthetic trailing paragraph). The watcher's
    // follow-up index update must not read that as an external edit, or the
    // editor remounts a moment after a new document opens and drops keystrokes.
    mockFiles["Lifecycle.md"] = "# Lifecycle\n";
    await store.openFile("Lifecycle.md");
    store.currentContent = "# Lifecycle\n\n";
    const rev = store.editorRevision;

    await indexCb({});
    await flush(300);

    expect(store.currentContent).toBe("# Lifecycle\n\n");
    expect(store.isDirty).toBe(false);
    expect(store.editorRevision).toBe(rev);
    expect(store.externalChangeNotice).toBe(null);
  });

  it("reloads a clean doc on git:branch-updated (checkout/merge)", async () => {
    mockFiles["a.md"] = "main content";
    await store.openFile("a.md");
    const rev = store.editorRevision;

    mockFiles["a.md"] = "branch content"; // git checkout rewrote the file
    branchCb();
    await flush(300);

    expect(store.currentContent).toBe("branch content");
    expect(store.isDirty).toBe(false);
    expect(store.editorRevision).toBe(rev + 1);
  });

  it("reloads a doc the agent just saved before a branch-only update", async () => {
    mockFiles["a.md"] = "old";
    await store.openFile("a.md");
    store.currentContent = "user edit";
    store.isDirty = true;

    mockFiles["a.md"] = "user edit\n";
    fileSavedCb({ path: "a.md" }); // backend auto-saved + committed the buffer
    mockFiles["a.md"] = "agent content"; // backend overwrote the file
    branchCb(); // watcher emitted git:branch-updated, not files:index-update
    await flush(300);

    expect(store.currentContent).toBe("agent content");
    expect(store.isDirty).toBe(false);
  });

  it("preserves a dirty buffer and shows the notice on index updates", async () => {
    mockFiles["a.md"] = "old";
    await store.openFile("a.md");
    store.currentContent = "my unsaved edit";
    store.isDirty = true;

    mockFiles["a.md"] = "external";
    await indexCb({});
    await flush(300);

    expect(store.currentContent).toBe("my unsaved edit");
    expect(store.isDirty).toBe(true);
    expect(store.externalChangeNotice?.file).toBe("a.md");
  });

  it("preserves a dirty buffer during a branch update", async () => {
    mockFiles["a.md"] = "main";
    await store.openFile("a.md");
    store.currentContent = "my unsaved edit";
    store.isDirty = true;

    mockFiles["a.md"] = "branch content";
    branchCb();
    await flush(300);

    expect(store.currentContent).toBe("my unsaved edit");
    expect(store.isDirty).toBe(true);
    expect(store.externalChangeNotice?.file).toBe("a.md");
  });

  it("does not nag when a dirty buffer already matches disk", async () => {
    mockFiles["a.md"] = "old";
    await store.openFile("a.md");
    store.currentContent = "same text";
    store.isDirty = true;

    mockFiles["a.md"] = "same text"; // watcher fires for an unrelated fs event
    await indexCb({});
    await flush(300);

    expect(store.currentContent).toBe("same text");
    expect(store.isDirty).toBe(true);
    expect(store.externalChangeNotice).toBe(null);
  });

  it("RACE: switching tabs during the read never writes A's content into B", async () => {
    mockFiles["a.md"] = "A old";
    mockFiles["b.md"] = "B content";
    await store.openFile("a.md");

    const readA = deferred();
    readImpl = (_, p) =>
      p === "a.md" ? readA.promise : Promise.resolve(mockFiles[p] ?? null);

    await indexCb({});
    await flush(250);
    expect(readImpl).toBeTypeOf("function");

    await store.openFile("b.md");
    readA.resolve("A external");
    await flush(10);

    expect(store.currentFile).toBe("b.md");
    expect(store.currentContent).toBe("B content");
    expect(store.isDirty).toBe(false);
  });

  it("RACE: typing during the read wins over the disk result", async () => {
    mockFiles["a.md"] = "A old";
    await store.openFile("a.md");

    const readA = deferred();
    readImpl = (_, p) =>
      p === "a.md" ? readA.promise : Promise.resolve(mockFiles[p] ?? null);

    await indexCb({});
    await flush(250);

    store.currentContent = "typed while read pending";
    store.isDirty = true;
    readA.resolve("A external");
    await flush(10);

    expect(store.currentContent).toBe("typed while read pending");
    expect(store.isDirty).toBe(true);
    expect(store.externalChangeNotice?.file).toBe("a.md");
  });

  it("RACE: a save invalidates a watcher read that started before it", async () => {
    mockFiles["a.md"] = "A old";
    await store.openFile("a.md");

    const readA = deferred();
    readImpl = (_, p) =>
      p === "a.md" ? readA.promise : Promise.resolve(mockFiles[p] ?? null);

    await indexCb({});
    await flush(250);

    await store.saveFile("saved text");
    readA.resolve("stale pre-save content");
    await flush(10);

    expect(store.currentContent).toBe("saved text\n");
    expect(store.isDirty).toBe(false);
  });

  it("RACE: an agent doc update invalidates the watcher read in flight", async () => {
    mockFiles["a.md"] = "A old";
    await store.openFile("a.md");

    const readA = deferred();
    readImpl = (_, p) =>
      p === "a.md" ? readA.promise : Promise.resolve(mockFiles[p] ?? null);

    await indexCb({});
    await flush(250);

    docExternalCb({ path: "a.md", workspacePath: store.workspacePath, content: "agent content" });
    await flush(10);
    expect(store.currentContent).toBe("agent content");

    readA.resolve("pre-agent disk content");
    await flush(10);

    expect(store.currentContent).toBe("agent content");
    expect(store.isDirty).toBe(false);
    expect(store.externalChangeNotice).toBe(null);
  });

  it("applies a doc:external-update to the active doc and clears its notice", async () => {
    mockFiles["a.md"] = "old";
    await store.openFile("a.md");
    store.currentContent = "user edit";
    store.isDirty = true;
    store.externalChangeNotice = { file: "a.md", at: Date.now() };

    docExternalCb({ path: "a.md", workspacePath: store.workspacePath, snapshot: "user edit", content: "agent content" });
    await flush(10);

    expect(store.currentContent).toBe("agent content");
    expect(store.isDirty).toBe(false);
    expect(store.externalChangeNotice).toBe(null);
  });

  it("ignores a doc:external-update that targets another document", async () => {
    mockFiles["a.md"] = "A";
    mockFiles["b.md"] = "B";
    await store.openFile("b.md");
    store.currentContent = "B edit";
    store.isDirty = true;

    docExternalCb({ path: "a.md", workspacePath: store.workspacePath, content: "agent wrote A" });
    await flush(10);

    expect(store.currentContent).toBe("B edit");
    expect(store.isDirty).toBe(true);
    expect(store.unsavedBuffer["b.md"]).toBeUndefined();
  });

  describe("reloadCurrentFromDisk", () => {
    it("reloads the notice's own file and clears dirty state + buffer", async () => {
      mockFiles["a.md"] = "old";
      await store.openFile("a.md");
      store.currentContent = "my edit";
      store.isDirty = true;
      mockFiles["a.md"] = "external";
      await indexCb({});
      await flush(300);
      expect(store.externalChangeNotice?.file).toBe("a.md");
      const rev = store.editorRevision;

      const reloaded = await store.reloadCurrentFromDisk("a.md");

      expect(reloaded).toBe(true);
      expect(store.currentContent).toBe("external");
      expect(store.isDirty).toBe(false);
      expect(store.unsavedBuffer["a.md"]).toBeUndefined();
      expect(store.externalChangeNotice).toBe(null);
      expect(store.editorRevision).toBe(rev + 1);
    });

    it("never reloads another doc's bytes into the tab the user switched to", async () => {
      mockFiles["a.md"] = "A old";
      mockFiles["b.md"] = "B disk";
      await store.openFile("a.md");
      store.currentContent = "A edit";
      store.isDirty = true;
      mockFiles["a.md"] = "A external";
      await indexCb({});
      await flush(300);
      expect(store.externalChangeNotice?.file).toBe("a.md");

      await store.openFile("b.md");
      store.currentContent = "B unsaved edit";
      store.isDirty = true;

      const reloaded = await store.reloadCurrentFromDisk();

      expect(reloaded).toBe(false);
      expect(store.currentFile).toBe("b.md");
      expect(store.currentContent).toBe("B unsaved edit");
      expect(store.isDirty).toBe(true);
      // A's unsaved work is still buffered for when the user reopens it.
      expect(store.unsavedBuffer["a.md"]).toBe("A edit");
      expect(store.externalChangeNotice?.file).toBe("a.md");
    });

    it("aborts when the user types while the reload read is pending", async () => {
      mockFiles["a.md"] = "old";
      await store.openFile("a.md");
      store.currentContent = "my edit";
      store.isDirty = true;

      const readA = deferred();
      readImpl = (_, p) =>
        p === "a.md" ? readA.promise : Promise.resolve(mockFiles[p] ?? null);
      store.externalChangeNotice = { file: "a.md", at: Date.now() };

      const pending = store.reloadCurrentFromDisk("a.md");
      store.currentContent = "typed after clicking reload";
      readA.resolve("external");
      const reloaded = await pending;

      expect(reloaded).toBe(false);
      expect(store.currentContent).toBe("typed after clicking reload");
      expect(store.isDirty).toBe(true);
    });
  });

  describe("ExternalChangeToast", () => {
    it("names the changed file and reloads it when it is active", async () => {
      const w = mount(ExternalChangeToast, {
        global: { plugins: [pinia] },
      });
      mockFiles["a.md"] = "old";
      await store.openFile("a.md");
      store.currentContent = "my edit";
      store.isDirty = true;
      mockFiles["a.md"] = "external";
      store.externalChangeNotice = { file: "a.md", at: Date.now() };
      await flush(0);

      expect(w.text()).toContain("a.md");
      await w.find("button.reload").trigger("click");
      await flush(0);

      expect(store.currentContent).toBe("external");
      expect(store.isDirty).toBe(false);
      expect(w.find(".ext-change-toast").exists()).toBe(false);
      w.unmount();
    });

    it("offers Open instead of Reload when the notice is for another doc", async () => {
      mockFiles["a.md"] = "A old";
      mockFiles["b.md"] = "B disk";
      await store.openFile("a.md");
      store.currentContent = "A edit";
      store.isDirty = true;
      mockFiles["a.md"] = "A external";
      await indexCb({});
      await flush(300);
      await store.openFile("b.md");
      store.currentContent = "B unsaved";
      store.isDirty = true;

      const w = mount(ExternalChangeToast, { global: { plugins: [pinia] } });
      await flush(0);

      expect(w.find("button.reload").exists()).toBe(false);
      expect(w.find("button.open").exists()).toBe(true);
      w.unmount();
      // Nothing typed into B; A's buffer survives the toast.
      expect(store.currentFile).toBe("b.md");
      expect(store.currentContent).toBe("B unsaved");
      expect(store.unsavedBuffer["a.md"]).toBe("A edit");
    });

    it("auto-dismisses after 8s and clears the timer on unmount", async () => {
      const w = mount(ExternalChangeToast, { global: { plugins: [pinia] } });
      mockFiles["a.md"] = "old";
      await store.openFile("a.md");
      store.externalChangeNotice = { file: "a.md", at: Date.now() };
      await flush(0);
      expect(w.find(".ext-change-toast").exists()).toBe(true);

      await flush(8100);
      expect(store.externalChangeNotice).toBe(null);
      w.unmount();
    });
  });
});
