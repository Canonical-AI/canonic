// Shared harness for mounting the real MilkdownEditor (with wiki-link node
// views) against an in-memory `window.canonic` bridge.
//
// The harness deliberately imports the Vue component graph lazily: the store
// reads `window.canonic` when actions run, so the fake bridge must be installed
// before any test dynamically imports the store/editor modules.

import { vi } from "vitest";
import { h, defineComponent } from "vue";
import { mount } from "@vue/test-utils";

export const mem = Object.create(null);

export const calls = {
  newDoc: [],
  write: [],
  read: [],
  aiPrompts: [],
};

export const aiState = {
  chunkCb: null,
  doneCb: null,
  errorCb: null,
  response: "generated starter",
  fail: false,
};

function resetAiState() {
  aiState.chunkCb = null;
  aiState.doneCb = null;
  aiState.errorCb = null;
  aiState.response = "generated starter";
  aiState.fail = false;
}

export function resetWorkspace() {
  for (const key of Object.keys(mem)) delete mem[key];
  calls.newDoc.length = 0;
  calls.write.length = 0;
  calls.read.length = 0;
  calls.aiPrompts.length = 0;
  resetAiState();
  document.body.innerHTML = "";
}

const mockApi = {
  config: {
    read: vi.fn(async () => ({})),
    write: vi.fn(),
    exists: vi.fn(),
    validate: vi.fn(),
  },
  telemetry: { log: vi.fn() },
  files: {
    list: vi.fn(async () =>
      Object.keys(mem).map((p) => ({
        path: p,
        name: p.replace(/\.md$/, ""),
        type: "file",
      })),
    ),
    read: vi.fn(async (_ws, p) => {
      calls.read.push(p);
      return mem[p] ?? null;
    }),
    write: vi.fn(async (_ws, p, content) => {
      calls.write.push([p, content]);
      mem[p] = content;
    }),
    newDoc: vi.fn(async (_ws, name) => {
      calls.newDoc.push(name);
      const path = `${name}.md`;
      if (path in mem) throw new Error("File already exists");
      mem[path] = `# ${name}\n`;
      return path;
    }),
    getIndex: vi.fn(async () => ({})),
    onIndexUpdate: vi.fn(() => () => {}),
  },
  git: {
    status: vi.fn().mockResolvedValue({ modified: [], untracked: [] }),
    branches: vi
      .fn()
      .mockResolvedValue({ branches: ["main"], current: "main" }),
    fileStatus: vi.fn().mockResolvedValue({ isUncommitted: false }),
    log: vi.fn().mockResolvedValue([]),
  },
  comments: { get: vi.fn().mockResolvedValue([]) },
  search: { query: vi.fn().mockResolvedValue([]), index: vi.fn() },
  peers: { list: vi.fn().mockResolvedValue([]) },
  docBranches: { get: vi.fn().mockResolvedValue({}), set: vi.fn() },
  versions: { list: vi.fn().mockResolvedValue([]) },
  ai: {
    chat: vi.fn(async (req) => {
      calls.aiPrompts.push(req?.messages?.[0]?.content ?? "");
      if (aiState.fail) {
        aiState.errorCb?.(new Error("ai failed"));
        return;
      }
      aiState.chunkCb?.(aiState.response);
      await aiState.doneCb?.();
    }),
    onChunk: vi.fn((cb) => {
      aiState.chunkCb = cb;
    }),
    onDone: vi.fn((cb) => {
      aiState.doneCb = cb;
    }),
    onError: vi.fn((cb) => {
      aiState.errorCb = cb;
    }),
    removeListeners: vi.fn(() => {
      aiState.chunkCb = null;
      aiState.doneCb = null;
      aiState.errorCb = null;
    }),
  },
  update: { check: vi.fn().mockResolvedValue(null) },
  app: {
    platform: vi.fn().mockResolvedValue("macos"),
    getVersion: vi.fn().mockResolvedValue("0.0.0"),
  },
  share: { openLink: vi.fn() },
  dialog: { confirm: vi.fn().mockResolvedValue(true) },
};

function autoStub() {
  const fn = () => Promise.resolve(null);
  return new Proxy(fn, {
    get: (target, key) =>
      key === "then" || typeof key === "symbol" ? undefined : autoStub(),
  });
}

// Unknown bridge endpoints resolve to null instead of throwing, mirroring the
// real bridge's no-op surface for namespaces a test does not exercise.
const apiProxy = (function wrap(obj) {
  return new Proxy(obj, {
    get: (target, key) => {
      if (typeof key === "symbol") return undefined;
      if (key in target) {
        const value = target[key];
        return value && typeof value === "object" ? wrap(value) : value;
      }
      return autoStub();
    },
  });
})(mockApi);

export { mockApi };
export function installBridge() {
  window.canonic = apiProxy;
  return apiProxy;
}

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function waitFor(predicate, timeoutMs = 4000, label = "condition") {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const value = await predicate();
    if (value) return value;
    await sleep(25);
  }
  throw new Error(`Timed out waiting for ${label}`);
}

let modulesPromise = null;
export function loadEditorModules() {
  if (!modulesPromise) {
    modulesPromise = (async () => {
      const { useAppStore } = await import("../../src/store/index.js");
      const MilkdownEditor = (
        await import("../../src/components/editor/MilkdownEditor.vue")
      ).default;
      const { MilkdownProvider } = await import("@milkdown/vue");
      const { ProsemirrorAdapterProvider } = await import(
        "@prosemirror-adapter/vue"
      );
      const { editorViewCtx } = await import("@milkdown/core");
      const { TextSelection } = await import("prosemirror-state");
      return {
        useAppStore,
        MilkdownEditor,
        MilkdownProvider,
        ProsemirrorAdapterProvider,
        editorViewCtx,
        TextSelection,
      };
    })();
  }
  return modulesPromise;
}

function makeHarness(modules, onUpdate) {
  return defineComponent({
    props: {
      content: { type: String, default: "" },
      readonly: { type: Boolean, default: false },
    },
    setup(props) {
      return () =>
        h(modules.ProsemirrorAdapterProvider, null, {
          default: () =>
            h(modules.MilkdownProvider, null, {
              default: () =>
                h(modules.MilkdownEditor, {
                  content: props.content,
                  readonly: props.readonly,
                  onUpdate,
                }),
            }),
        });
    },
  });
}

/**
 * Mount the real editor and wait until ProseMirror has rendered.
 * Returns { wrapper, view, modules, destroy }.
 */
export async function mountWikiEditor({
  content = "",
  readonly = false,
  onUpdate = () => {},
  store,
} = {}) {
  installBridge();
  const modules = await loadEditorModules();

  // Seed the store the way the app does when a document is open.
  if (store) {
    store.workspacePath = "/ws";
    store.workspaceName = "ws";
  }

  const Harness = makeHarness(modules, onUpdate);
  const wrapper = mount(Harness, {
    props: { content, readonly },
    attachTo: document.body,
  });

  await waitFor(() => document.querySelector(".ProseMirror"), 5000, "editor");
  // Let the node views and listener plugin settle.
  await sleep(250);

  const vm = wrapper.findComponent(modules.MilkdownEditor).vm;
  const get = vm.get || vm.$?.setupState?.get;
  const view = get().action((ctx) => ctx.get(modules.editorViewCtx));

  return {
    wrapper,
    view,
    modules,
    destroy() {
      try {
        wrapper.unmount();
      } catch {}
      document.body.innerHTML = "";
    },
  };
}

export function typeChar(view, ch) {
  const { from, to } = view.state.selection;
  const handled = view.someProp("handleTextInput", (f) =>
    f(view, from, to, ch),
  );
  if (!handled) view.dispatch(view.state.tr.insertText(ch, from, to));
}

export function placeCaretAtEnd(view, TextSelection) {
  const end = view.state.doc.content.size - 1;
  view.dispatch(
    view.state.tr.setSelection(TextSelection.create(view.state.doc, end)),
  );
}

export function caretAt(view, pos, TextSelection) {
  view.dispatch(
    view.state.tr.setSelection(TextSelection.create(view.state.doc, pos)),
  );
}

export function wikiChips() {
  return [...document.querySelectorAll(".wiki-link-chip")];
}

export function clickChip(chip) {
  chip.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
}

export function docText(view) {
  return view.state.doc.textBetween(0, view.state.doc.content.size, "\n");
}

export function wikiAttrs(view) {
  const attrs = [];
  view.state.doc.descendants((node) => {
    if (node.type.name === "wiki_link") attrs.push(node.attrs);
  });
  return attrs;
}

export function seedStore(store, { files = {}, indexed = {}, current = null }) {
  for (const [path, content] of Object.entries(files)) mem[path] = content;
  store.workspacePath = "/ws";
  store.workspaceName = "ws";
  if (current) {
    store.currentFile = current;
    store.currentContent = mem[current] ?? "";
    store.isDirty = false;
  }
  store.fileIndex = { ...indexed };
}
