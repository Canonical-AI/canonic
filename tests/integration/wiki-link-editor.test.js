import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import {
  aiState,
  caretAt,
  calls,
  clickChip,
  docText,
  installBridge,
  loadEditorModules,
  mem,
  mountWikiEditor,
  placeCaretAtEnd,
  resetWorkspace,
  seedStore,
  sleep,
  typeChar,
  waitFor,
  wikiAttrs,
  wikiChips,
} from "../helpers/wikiEditor.js";

installBridge();

const { useAppStore } = await loadEditorModules();

let store;
let mounted = null;

beforeEach(() => {
  resetWorkspace();
  installBridge();
  setActivePinia(createPinia());
  store = useAppStore();
});

afterEach(() => {
  mounted?.destroy();
  mounted = null;
});

async function openEditor(options) {
  mounted = await mountWikiEditor({ store, ...options });
  return mounted;
}

async function openTooltip(view, modules) {
  placeCaretAtEnd(view, modules.TextSelection);
  typeChar(view, "[");
  typeChar(view, "[");
  await waitFor(
    () => document.querySelector(".wiki-tooltip"),
    2000,
    "wiki tooltip",
  );
  return document.querySelector(".wiki-tooltip");
}

describe("wiki links in the real editor", () => {
  it("inserts a wiki-link node from the picker and round-trips it", async () => {
    mem["design.md"] = "# Design\n";
    const updates = [];
    const { view, modules } = await openEditor({
      content: "# Doc\n\nStart here.\n",
      onUpdate: (md) => updates.push(md),
    });
    store.fileIndex = { design: "design.md" };
    store.currentFile = "doc.md";
    store.currentContent = "# Doc\n\nStart here.\n";

    await openTooltip(view, modules);
    const item = [...document.querySelectorAll(".wiki-tooltip-item")].find(
      (el) => el.textContent.includes("design"),
    );
    expect(item).toBeTruthy();
    item.dispatchEvent(
      new window.MouseEvent("mousedown", { bubbles: true, cancelable: true }),
    );

    await waitFor(() => wikiAttrs(view).length === 1, 2000, "wiki node");
    expect(wikiAttrs(view)).toEqual([{ name: "design", anchor: null }]);
    const chip = wikiChips()[0];
    expect(chip.className).toContain("chip-resolved");

    await waitFor(
      () => updates.some((md) => md.includes("[[design]]")),
      2000,
      "markdown update",
    );
    const emitted = updates.find((md) => md.includes("[[design]]"));
    expect(emitted).toContain("# Doc");
    expect(emitted).toContain("Start here.");

    // Round-trip: load the emitted markdown into a fresh editor instance.
    mounted.destroy();
    const remount = await openEditor({ content: emitted });
    await waitFor(() => wikiChips().length === 1, 3000, "round-trip chip");
    expect(wikiChips()[0].textContent).toContain("design");
    expect(wikiAttrs(remount.view)).toEqual([{ name: "design", anchor: null }]);
  });

  it("inserts at the start of a paragraph without consuming its text", async () => {
    mem["design.md"] = "# Design\n";
    const updates = [];
    const { view, modules } = await openEditor({
      content: "# Heading\n\nSome para\n",
      onUpdate: (md) => updates.push(md),
    });
    store.fileIndex = { design: "design.md" };

    // Position the caret at the first offset inside the paragraph.
    const headingSize = view.state.doc.child(0).nodeSize;
    caretAt(view, headingSize + 1, modules.TextSelection);
    typeChar(view, "[");
    typeChar(view, "[");
    await waitFor(
      () => document.querySelector(".wiki-tooltip"),
      2000,
      "wiki tooltip",
    );

    const item = [...document.querySelectorAll(".wiki-tooltip-item")].find(
      (el) => el.textContent.includes("design"),
    );
    item.dispatchEvent(
      new window.MouseEvent("mousedown", { bubbles: true, cancelable: true }),
    );

    await waitFor(() => wikiAttrs(view).length === 1, 2000, "wiki node");
    await waitFor(
      () => updates.some((md) => md.includes("[[design]]")),
      2000,
      "markdown update",
    );
    expect(wikiAttrs(view)).toEqual([{ name: "design", anchor: null }]);
    expect(updates.at(-1)).toContain("# Heading\n\n[[design]]Some para");
  });

  it("dismissing the picker keeps literal [[ in the document", async () => {
    const updates = [];
    const { view, modules } = await openEditor({
      content: "# Doc\n\nBody \n",
      onUpdate: (md) => updates.push(md),
    });

    await openTooltip(view, modules);
    const input = document.querySelector(".wiki-tooltip-input");
    input.dispatchEvent(
      new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
    );
    await waitFor(
      () => !document.querySelector(".wiki-tooltip"),
      1000,
      "tooltip close",
    );

    expect(docText(view).endsWith("[[")).toBe(true);
    await waitFor(
      () => updates.some((md) => md.includes("[[")),
      1500,
      "literal brackets saved",
    );
    expect(updates.at(-1)).toContain("[[");
    expect(wikiChips()).toHaveLength(0);
  });

  it("creates and opens a document when an unresolved chip is clicked", async () => {
    mem["doc.md"] = "# Doc\n\nSee [[new-idea]].\n";
    seedStore(store, {
      files: { "doc.md": mem["doc.md"] },
      indexed: {},
      current: "doc.md",
    });

    await openEditor({ content: mem["doc.md"] });
    const chip = wikiChips()[0];
    expect(chip.className).toContain("chip-new");
    expect(chip.title).toContain('Create "new-idea"');

    clickChip(chip);
    await waitFor(
      () => store.currentFile === "new-idea.md",
      2000,
      "new document opened",
    );

    expect(calls.newDoc).toEqual(["new-idea"]);
    expect(mem["new-idea.md"]).toBeTruthy();
    expect(store.currentFile).toBe("new-idea.md");
  });

  it("captures the parent document as AI context before navigating away", async () => {
    const parent = "# Doc\n\nParent body text here. See [[brand-new]].\n";
    mem["doc.md"] = parent;
    seedStore(store, {
      files: { "doc.md": parent },
      indexed: {},
      current: "doc.md",
    });
    store.config = {
      providers: [{ id: "p1", apiKey: "key", baseUrl: "http://localhost" }],
      assistant: { providerId: "p1", model: "test-model" },
    };
    aiState.response = "generated starter body";

    await openEditor({ content: parent });
    clickChip(wikiChips()[0]);

    await waitFor(() => calls.aiPrompts.length === 1, 2000, "ai prompt");
    const prompt = calls.aiPrompts[0];
    expect(prompt).toContain("Parent body text here.");
    expect(prompt).not.toContain("Parent document context:\n# brand-new");

    await waitFor(
      () => mem["brand-new.md"]?.includes("generated starter body"),
      2000,
      "generated document saved",
    );
    expect(mem["doc.md"]).toBe(parent);
  });

  it("does not create documents from a read-only editor", async () => {
    const peerDoc = "# Peer\n\nSee [[from-peer]].\n";
    mem["peer-doc.md"] = peerDoc;
    seedStore(store, {
      files: { "peer-doc.md": peerDoc },
      indexed: {},
      current: "peer-doc.md",
    });

    const { view } = await openEditor({ content: peerDoc, readonly: true });
    expect(view.editable).toBe(false);
    const chip = wikiChips()[0];
    expect(chip.className).toContain("chip-new");

    clickChip(chip);
    await sleep(300);

    expect(calls.newDoc).toEqual([]);
    expect(mem["from-peer.md"]).toBeUndefined();
    expect(store.currentFile).toBe("peer-doc.md");
  });

  it("opens an existing file when the index is stale instead of failing creation", async () => {
    mem["doc.md"] = "# Doc\n\nSee [[exists]].\n";
    mem["exists.md"] = "# exists\n\nAlready on disk.\n";
    seedStore(store, {
      files: { "doc.md": mem["doc.md"], "exists.md": mem["exists.md"] },
      indexed: {},
      current: "doc.md",
    });
    const unhandled = [];
    const onUnhandled = (event) => unhandled.push(String(event.reason));
    window.addEventListener("unhandledrejection", onUnhandled);

    try {
      const { view } = await openEditor({ content: mem["doc.md"] });
      const chip = wikiChips()[0];
      expect(chip.className).toContain("chip-new");

      clickChip(chip);
      await waitFor(
        () => store.currentFile === "exists.md",
        2000,
        "existing doc opened",
      );

      expect(store.currentFile).toBe("exists.md");
      expect(store.currentContent).toContain("Already on disk.");
      expect(mem["exists.md"]).toContain("Already on disk.");
      expect(unhandled).toEqual([]);
      expect(view).toBeTruthy();
    } finally {
      window.removeEventListener("unhandledrejection", onUnhandled);
    }
  });
});
