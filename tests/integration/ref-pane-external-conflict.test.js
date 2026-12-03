import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useAppStore } from "../../src/store/index.js";
import RefDocPane from "../../src/components/editor/RefDocPane.vue";

// Regression tests for the reference pane's external-edit handling:
//   * a dirty pane must never autosave over a write it did not make
//   * the user gets an explicit "mine vs disk" choice
//   * clean panes keep reloading silently, and a pane's own save events are not
//     mistaken for external changes.

const mockFiles = {};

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
      Object.keys(mockFiles).map((p) => ({ path: p, name: p.replace(/\.md$/, ""), type: "file" })),
    ),
    read: vi.fn(async (_, p) => mockFiles[p] ?? null),
    write: vi.fn(async (_, p, content) => {
      mockFiles[p] = content;
    }),
    delete: vi.fn(),
    newDoc: vi.fn(),
    move: vi.fn(),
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
  },
  comments: { get: vi.fn().mockResolvedValue([]), save: vi.fn(), move: vi.fn() },
  search: { query: vi.fn().mockResolvedValue([]), index: vi.fn() },
  share: {
    onStats: vi.fn(),
    listActive: vi.fn().mockResolvedValue([]),
    onNetworkChanged: vi.fn(),
    onDiscoverable: vi.fn(),
  },
  peers: { onFound: vi.fn(), onLost: vi.fn(), listDiscovered: vi.fn().mockResolvedValue([]) },
  agentSession: {
    onSessionStart: vi.fn(),
    onComment: vi.fn(),
    onSessionDone: vi.fn(),
    onSessionCancel: vi.fn(),
    onFileSaved: vi.fn(),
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
  getItem(k) { return this.store[k] || null; },
  setItem(k, v) { this.store[k] = String(v); },
  removeItem(k) { delete this.store[k]; },
  clear() { this.store = {}; },
};
vi.stubGlobal("localStorage", mockLocalStorage);
// Attach the IPC bridge without replacing `window` itself (test-utils needs the
// real DOM Event constructors to dispatch clicks).
window.canonic = mockApi;
window.localStorage = mockLocalStorage;

const SlotStub = { template: "<div><slot /></div>" };
const EditorStub = {
  name: "MilkdownEditor",
  props: ["content", "comments", "readonly"],
  emits: ["update"],
  template: '<div class="md-body">{{ content }}</div>',
};
const DocSwitcherStub = {
  name: "DocSwitcher",
  props: ["currentPath"],
  emits: ["select"],
  template: '<button class="doc-switcher" @click="$emit(\'select\', \'other.md\')">switch</button>',
};
const paneStubs = {
  DocSwitcher: DocSwitcherStub,
  MilkdownProvider: SlotStub,
  ProsemirrorAdapterProvider: SlotStub,
  MilkdownEditor: EditorStub,
};

async function flush(ms = 0) {
  await vi.advanceTimersByTimeAsync(ms);
  for (let i = 0; i < 6; i++) await Promise.resolve();
}

let externalTick = 0;
function bumpExternal() {
  externalTick += 1;
  store.externalReloadAt = Date.now() + externalTick;
}

let store;
let wrapper = null;

function mountPane(filePath = "r.md", index = 0) {
  wrapper = mount(RefDocPane, {
    props: { filePath, index },
    attachTo: document.body,
    global: { stubs: paneStubs },
  });
  return wrapper;
}

// Simulate the user typing in the pane: focus something inside it (so onUpdate
// treats the doc change as a real edit) and emit the editor's update event.
async function typeInPane(text) {
  let focusTarget = wrapper.element.querySelector("[data-test-focus]");
  if (!focusTarget) {
    focusTarget = document.createElement("button");
    focusTarget.setAttribute("data-test-focus", "");
    wrapper.element.appendChild(focusTarget);
  }
  focusTarget.focus();
  wrapper.findComponent(EditorStub).vm.$emit("update", text);
  await flush(10);
}

function conflictButtons() {
  return wrapper.findAll(".ref-conflict-btn");
}

function buttonWithLabel(label) {
  return conflictButtons().find((b) => b.text().includes(label));
}

async function enterConflict() {
  store.refPanes = ["r.md"];
  store.activePane = "r.md";
  mountPane();
  await flush(10);
  await typeInPane("pane unsaved");
  mockFiles["r.md"] = "agent external";
  bumpExternal();
  await flush(50);
}

// Each test gets its own workspace so the session-scoped conflict drafts (keyed by
// workspace + path) can never leak from one case into another.
let workspaceCounter = 0;
let testWorkspace = "";

describe("RefDocPane external-edit conflict", () => {
  beforeEach(async () => {
    vi.useFakeTimers();
    Object.keys(mockFiles).forEach((k) => delete mockFiles[k]);
    setActivePinia(createPinia());
    store = useAppStore();
    workspaceCounter += 1;
    testWorkspace = `/ws-${workspaceCounter}`;
    store.workspacePath = testWorkspace;
    store.workspaceName = "ws";
    await flush(10);
    mockFiles["r.md"] = "pane old";
  });

  afterEach(() => {
    if (wrapper) {
      wrapper.unmount();
      wrapper = null;
    }
    vi.useRealTimers();
  });

  it("stops autosave and offers an explicit choice when an external edit lands on a dirty pane", async () => {
    await enterConflict();

    expect(wrapper.text()).toContain("pane unsaved");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
    expect(wrapper.text()).toContain("changed on disk");
    expect(wrapper.find(".ref-save-state").text()).toBe("Conflict");

    // Let far more than the 800ms autosave window pass: the external write survives.
    await flush(2000);
    expect(mockFiles["r.md"]).toBe("agent external");
    expect(wrapper.text()).toContain("pane unsaved");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
  });

  it("writes the local buffer only after the user picks 'Keep my edits'", async () => {
    await enterConflict();

    await buttonWithLabel("Keep my edits").trigger("click");
    await flush(50);

    expect(mockFiles["r.md"]).toBe("pane unsaved\n");
    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
    expect(wrapper.find(".ref-save-state").text()).toBe("Saved");
    expect(wrapper.text()).toContain("pane unsaved");
  });

  it("loads the disk version and drops the local buffer on 'Reload from disk'", async () => {
    await enterConflict();

    await buttonWithLabel("Reload from disk").trigger("click");
    await flush(50);

    expect(wrapper.text()).toContain("agent external");
    expect(wrapper.text()).not.toContain("pane unsaved");
    expect(mockFiles["r.md"]).toBe("agent external");
    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
    expect(wrapper.find(".ref-save-state").text()).toBe("Saved");
  });

  it("still reloads external edits silently when the pane has no unsaved edits", async () => {
    mountPane();
    await flush(10);
    expect(wrapper.text()).toContain("pane old");

    mockFiles["r.md"] = "agent external";
    bumpExternal();
    await flush(20);

    expect(wrapper.text()).toContain("agent external");
    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
  });

  it("does not treat the watcher event from its own autosave as a conflict", async () => {
    mountPane();
    await flush(10);
    await typeInPane("pane unsaved");

    await flush(900); // autosave fires
    expect(mockFiles["r.md"]).toBe("pane unsaved\n");

    bumpExternal(); // fs watcher reports the pane's own write
    await flush(20);

    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
    expect(wrapper.text()).toContain("pane unsaved");
  });

  it("keeps autosave frozen while the user keeps typing during a conflict", async () => {
    await enterConflict();

    await typeInPane("pane unsaved more");
    await flush(2000);
    expect(mockFiles["r.md"]).toBe("agent external");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);

    await buttonWithLabel("Keep my edits").trigger("click");
    await flush(50);
    expect(mockFiles["r.md"]).toBe("pane unsaved more\n");
  });

  it("does not overwrite the external edit when the conflicted pane unmounts", async () => {
    await enterConflict();

    wrapper.unmount();
    wrapper = null;
    await flush(2000);

    expect(mockFiles["r.md"]).toBe("agent external");
  });

  it("refuses to close the pane while a conflict is unresolved", async () => {
    await enterConflict();

    await wrapper.find(".ref-close").trigger("click");
    await flush(2000);

    expect(store.refPanes).toEqual(["r.md"]);
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
    expect(wrapper.text()).toContain("pane unsaved");
    expect(mockFiles["r.md"]).toBe("agent external");
  });

  it("refuses to switch documents while a conflict is unresolved", async () => {
    await enterConflict();

    await wrapper.find(".doc-switcher").trigger("click");
    await flush(2000);

    expect(store.refPanes).toEqual(["r.md"]);
    expect(wrapper.text()).toContain("pane unsaved");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
    expect(mockFiles["r.md"]).toBe("agent external");
  });

  it("restores the draft and conflict when the pane remounts", async () => {
    await enterConflict();

    wrapper.unmount();
    wrapper = null;
    await flush(2000);
    expect(mockFiles["r.md"]).toBe("agent external");

    mountPane();
    await flush(20);

    expect(wrapper.text()).toContain("pane unsaved");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
    expect(wrapper.find(".ref-save-state").text()).toBe("Conflict");
    expect(mockFiles["r.md"]).toBe("agent external");
  });

  it("keeps the conflict and the draft when 'Keep my edits' fails to write", async () => {
    await enterConflict();
    mockApi.files.write.mockRejectedValueOnce(new Error("disk full"));

    await buttonWithLabel("Keep my edits").trigger("click");
    await flush(50);

    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
    expect(wrapper.find(".ref-save-error").exists()).toBe(true);
    expect(wrapper.text()).toContain("pane unsaved");
    expect(mockFiles["r.md"]).toBe("agent external");

    // The draft also survives a remount after the failed write.
    wrapper.unmount();
    wrapper = null;
    mountPane();
    await flush(20);
    expect(wrapper.text()).toContain("pane unsaved");
    expect(wrapper.find(".ref-conflict").exists()).toBe(true);
  });

  it("recovers an unsaved draft after the teardown write is rejected", async () => {
    mountPane();
    await flush(10);
    await typeInPane("teardown draft");
    mockApi.files.write.mockRejectedValueOnce(new Error("disk full"));
    wrapper.unmount();
    wrapper = null;
    await flush(10);
    mountPane();
    await flush(10);
    expect(wrapper.text()).toContain("teardown draft");
    expect(mockFiles["r.md"]).toBe("pane old");
  });

  it("blocks close when a save failed, and retries it", async () => {
    store.refPanes = ["r.md"];
    mountPane();
    await flush(10);
    await typeInPane("local edits");

    mockApi.files.write.mockRejectedValueOnce(new Error("EACCES"));
    await flush(900); // autosave attempt fails

    expect(wrapper.find(".ref-save-error").exists()).toBe(true);
    expect(wrapper.find(".ref-save-state").text()).toBe("Not saved");

    await wrapper.find(".ref-close").trigger("click");
    await flush(50);
    expect(store.refPanes).toEqual(["r.md"]);
    expect(wrapper.text()).toContain("local edits");
    expect(mockFiles["r.md"]).toBe("pane old");

    await wrapper.find(".ref-save-retry").trigger("click");
    await flush(50);
    expect(mockFiles["r.md"]).toBe("local edits\n");
    expect(wrapper.find(".ref-save-error").exists()).toBe(false);
  });

  it("ignores an external-change read that resolves after the pane's own save", async () => {
    mountPane();
    await flush(10);

    let resolveRead;
    mockApi.files.read.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveRead = () => resolve("agent external");
        }),
    );
    bumpExternal();
    await flush(10); // checkExternal's read is now pending
    expect(resolveRead).toBeTypeOf("function");

    await typeInPane("local edit");
    await flush(900); // autosave writes the user's text
    expect(mockFiles["r.md"]).toBe("local edit\n");

    resolveRead(); // stale snapshot taken before the save
    await flush(50);

    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
    expect(wrapper.text()).toContain("local edit");
    expect(mockFiles["r.md"]).toBe("local edit\n");
  });

  it("still closes normally when the pane has no conflict and its edits save", async () => {
    store.refPanes = ["r.md"];
    mountPane();
    await flush(10);
    await typeInPane("local edits");

    await wrapper.find(".ref-close").trigger("click");
    await flush(50);

    expect(mockFiles["r.md"]).toBe("local edits\n");
    expect(store.refPanes).toEqual([]);
  });

  it("scopes a saved draft to its workspace", async () => {
    await enterConflict();

    wrapper.unmount();
    wrapper = null;
    store.workspacePath = `${testWorkspace}-other`;

    mountPane();
    await flush(20);

    expect(wrapper.find(".ref-conflict").exists()).toBe(false);
    expect(wrapper.text()).toContain("agent external");
  });
});
