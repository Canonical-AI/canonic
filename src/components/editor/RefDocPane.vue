<template>
    <div
        ref="rootRef"
        class="ref-pane"
        :class="{
            'ref-pane--dragover': dragOver,
            'ref-pane--stacked': store.splitStacked,
            'ref-pane--active': isActive,
        }"
        @focusin="store.setActivePane(filePath)"
        @dragover.capture="onDragOver"
        @dragleave="dragOver = false"
        @drop.capture="onDrop"
    >
        <div class="ref-topbar">
            <DocSwitcher :current-path="filePath" @select="onSwitch" />
            <span class="ref-save-state" :class="saveStateClass">{{ saveStateLabel }}</span>
            <button
                class="ref-close"
                :disabled="navigationBlocked"
                :title="navigationBlocked ? 'Resolve the conflict or save this pane first' : 'Close pane'"
                @click="close"
            >
                <X :size="13" />
            </button>
        </div>

        <div v-if="saveError" class="ref-save-error" role="alert">
            <span class="ref-error-text">{{ saveError }}</span>
            <button class="ref-save-retry" title="Try saving again" @click="retrySave">
                Retry save
            </button>
        </div>

        <div v-if="conflict" class="ref-conflict" role="alert">
            <span class="ref-conflict-text">
                This file changed on disk while you had unsaved edits.
            </span>
            <button
                class="ref-conflict-btn"
                :disabled="!dirty"
                title="Write your version over the external edit"
                @click="keepMine"
            >
                Keep my edits
            </button>
            <button
                class="ref-conflict-btn ref-conflict-btn--primary"
                title="Discard your unsaved edits and load the version on disk"
                @click="reloadFromDisk"
            >
                Reload from disk
            </button>
        </div>

        <div class="ref-body">
            <div v-if="error" class="ref-message">{{ error }}</div>
            <div v-else-if="!loaded" class="ref-message">Loading…</div>
            <div v-else class="ref-content">
                <ProsemirrorAdapterProvider>
                    <MilkdownProvider :key="`${filePath}:${reloadKey}`">
                        <MilkdownEditor
                            :content="content"
                            :comments="[]"
                            :readonly="false"
                            @update="onUpdate"
                        />
                    </MilkdownProvider>
                </ProsemirrorAdapterProvider>
            </div>
        </div>
    </div>
</template>

<script>
// Session-scoped conflict drafts. Module scope on purpose: a pane can be closed,
// torn down by a layout change, or remounted, and an unresolved conflict must not
// take the user's unsaved text with it. Keyed by workspace + file path so a draft
// only ever resurfaces for the same document in the same workspace.
const conflictDrafts = new Map();
const MAX_CONFLICT_DRAFTS = 50;

function draftKeyFor(workspace, path) {
    return `${workspace || ""}::${path}`;
}

function rememberDraft(key, text, diskText, at) {
    conflictDrafts.delete(key); // re-insert so eviction removes the oldest entry
    conflictDrafts.set(key, { text, diskText, at: at ?? Date.now() });
    while (conflictDrafts.size > MAX_CONFLICT_DRAFTS) {
        conflictDrafts.delete(conflictDrafts.keys().next().value);
    }
}

function forgetDraft(key) {
    conflictDrafts.delete(key);
}
</script>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from "vue";
import { MilkdownProvider } from "@milkdown/vue";
import { ProsemirrorAdapterProvider } from "@prosemirror-adapter/vue";
import { X } from "lucide-vue-next";
import { useAppStore } from "../../store";
import MilkdownEditor from "./MilkdownEditor.vue";
import DocSwitcher from "./DocSwitcher.vue";

const props = defineProps({
    filePath: { type: String, required: true },
    index: { type: Number, required: true },
});

const store = useAppStore();
const rootRef = ref(null);
const content = ref("");
// editBaseline: last serialized markdown we accepted — used to detect real edits.
// diskBaseline: what we believe is on disk — used to detect *external* changes so a
// pane ignores the file-watcher event triggered by its own save.
const editBaseline = ref("");
const diskBaseline = ref("");
const loaded = ref(false);
const error = ref("");
const dragOver = ref(false);

const dirty = ref(false);
const saving = ref(false);
const reloadKey = ref(0);
// conflict: set when the file changed on disk while this pane holds unsaved edits.
// Autosave stays frozen until the user picks a side — never silently overwrite an
// external write (agent, git checkout, other editor).
const conflict = ref(null); // { diskText, at }
const saveError = ref(""); // last write failed and the buffer is only in memory
let saveTimer = null;
let checkSeq = 0;
let writeSeq = 0; // bumped on every save start; stale reads are discarded
let recheckAfterSave = false;

const isActive = computed(() => store.activePane === props.filePath);
// Navigation (close / switch / drag-drop) is blocked while the pane holds work we
// could not put on disk safely.
const navigationBlocked = computed(() => !!conflict.value || !!saveError.value);

const saveStateLabel = computed(() => {
    if (conflict.value) return "Conflict";
    if (saveError.value) return "Not saved";
    if (saving.value) return "Saving…";
    if (dirty.value) return "Edited";
    return "Saved";
});
const saveStateClass = computed(() => ({
    "is-saving": saving.value,
    "is-dirty": dirty.value && !saving.value,
    "is-conflict": !!conflict.value,
    "is-error": !!saveError.value,
}));

function currentDraftKey() {
    return draftKeyFor(store.workspacePath, props.filePath);
}

function stashConflict(text, diskText) {
    conflict.value = { diskText, at: Date.now() };
    rememberDraft(currentDraftKey(), text, diskText, conflict.value.at);
}

// Load content fresh before mounting Milkdown so the editor receives final text.
// A draft left by an earlier instance of this pane (close/remount) is restored with
// its conflict so the user can finish choosing; it is never written implicitly.
async function load(path) {
    loaded.value = false;
    error.value = "";
    content.value = "";
    dirty.value = false;
    saveError.value = "";
    clearTimeout(saveTimer);
    conflict.value = null;
    checkSeq += 1; // invalidate any in-flight external check for the old path
    recheckAfterSave = false;
    const key = draftKeyFor(store.workspacePath, path);
    try {
        const text = await window.canonic.files.read(store.workspacePath, path);
        const diskText = text || "";
        const draft = conflictDrafts.get(key);
        if (draft && draft.text !== diskText) {
            // Restore the unsaved buffer *and* the unresolved conflict.
            content.value = draft.text;
            editBaseline.value = diskText;
            diskBaseline.value = diskText;
            dirty.value = true;
            conflict.value = { diskText, at: draft.at };
        } else {
            if (draft) forgetDraft(key); // nothing left to protect
            content.value = diskText;
            editBaseline.value = diskText;
            diskBaseline.value = diskText;
        }
        loaded.value = true;
    } catch (err) {
        error.value = "Could not load document";
        if (import.meta.env.DEV) console.error("[RefDocPane] read failed:", err);
    }
}

watch(() => props.filePath, (path) => load(path), { immediate: true });

// Swap in the version now on disk and remount the editor around it.
function applyExternal(text) {
    clearTimeout(saveTimer);
    content.value = text;
    editBaseline.value = text;
    diskBaseline.value = text;
    dirty.value = false;
    conflict.value = null;
    saveError.value = "";
    forgetDraft(currentDraftKey());
    reloadKey.value += 1; // remount editor with fresh content
}

// External change (agent edit, git checkout, another editor). Clean panes reload
// quietly; dirty panes freeze autosave and surface an explicit conflict choice.
async function checkExternal() {
    if (!loaded.value || error.value) return;
    // Our own save is mid-flight — let it finish, then re-check. Its write (and the
    // fs event it raises) must not be mistaken for an external change.
    if (saving.value) {
        recheckAfterSave = true;
        return;
    }
    const path = props.filePath;
    const seq = ++checkSeq;
    const writeSeqAtRead = writeSeq;
    const text = await window.canonic.files
        .read(store.workspacePath, path)
        .catch(() => null);
    // A newer event or a path switch superseded this read.
    if (seq !== checkSeq || path !== props.filePath) return;
    if (writeSeqAtRead !== writeSeq) {
        // A save landed while this read was in flight, so the snapshot is stale.
        // Re-read rather than letting old disk text clobber (or conflict with) the
        // text we just stored.
        if (saving.value) recheckAfterSave = true;
        else void checkExternal();
        return;
    }
    if (saving.value) {
        recheckAfterSave = true;
        return;
    }
    if (text == null) return;
    if (text === diskBaseline.value) {
        // Disk still matches what we last wrote/loaded: this is the watcher event
        // caused by our own save (or the external write was reverted). Nothing to do.
        if (conflict.value) conflict.value = null;
        return;
    }
    if (dirty.value) {
        // Never autosave over an external edit — stop the pending timer, keep the
        // buffer in the session draft, and let the user choose which version wins.
        clearTimeout(saveTimer);
        stashConflict(content.value, text);
        return;
    }
    applyExternal(text);
}

watch(() => store.externalReloadAt, () => { void checkExternal(); });

// Milkdown emits serialized markdown on every doc change. We only treat it as a
// real edit when it diverges from the last loaded/saved text AND the editor has
// focus — that filters out background normalization passes (which would otherwise
// rewrite a doc the user merely opened beside their work).
function onUpdate(markdown) {
    content.value = markdown;
    if (markdown === editBaseline.value) {
        dirty.value = false;
        return;
    }
    const focused = rootRef.value?.contains(document.activeElement);
    if (focused) {
        dirty.value = true;
        // While a conflict is unresolved autosave stays frozen: saving would clobber
        // the external write before the user has chosen a version. The draft is kept
        // current so a remount still restores the latest buffer.
        if (conflict.value) {
            stashConflict(content.value, conflict.value.diskText);
        } else {
            scheduleSave();
        }
    }
}

function scheduleSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => flush(), 800);
}

// Returns true when the buffer is safely on disk (or there was nothing to write).
async function flush({ force = false } = {}) {
    clearTimeout(saveTimer);
    if (saving.value) return false;
    if (!dirty.value) return true;
    if (conflict.value && !force) return false; // frozen until the user chooses
    const snapshot = content.value;
    writeSeq += 1; // any external-check read started before this write is stale
    saving.value = true;
    let ok = false;
    try {
        const saved = await store.savePaneFile(props.filePath, snapshot);
        editBaseline.value = snapshot;
        diskBaseline.value = saved ?? snapshot; // normalized text now on disk
        if (content.value === snapshot) dirty.value = false;
        saveError.value = "";
        ok = true;
    } catch (err) {
        saveError.value = "Couldn’t save your edits to disk.";
        if (import.meta.env.DEV) console.error("[RefDocPane] save failed:", err);
    } finally {
        saving.value = false;
    }
    if (ok && !conflict.value && !dirty.value) forgetDraft(currentDraftKey());
    if (recheckAfterSave) {
        recheckAfterSave = false;
        void checkExternal();
    }
    return ok && !dirty.value;
}

function retrySave() {
    saveError.value = "";
    void flush();
}

// Explicit choice: the user's buffer wins. The conflict (and its draft) stay in
// place until the write actually succeeds, so a failed save cannot lose the text.
async function keepMine() {
    if (!conflict.value) return;
    if (content.value === editBaseline.value) return; // no local edits; nothing to write
    dirty.value = true;
    const saved = await flush({ force: true });
    if (saved) {
        conflict.value = null;
        forgetDraft(currentDraftKey());
    }
}

// Explicit choice: discard the local buffer and load the version on disk.
async function reloadFromDisk() {
    if (!conflict.value) return;
    const path = props.filePath;
    const pendingText = conflict.value.diskText;
    const fresh = await window.canonic.files
        .read(store.workspacePath, path)
        .catch(() => null);
    if (path !== props.filePath || !conflict.value) return;
    applyExternal(fresh ?? pendingText);
}

// Navigation is refused while a conflict is unresolved or the last save failed —
// the pane keeps the user's text rather than dropping it on the way out.
async function onSwitch(path) {
    if (navigationBlocked.value) return;
    const saved = await flush();
    if (!saved || navigationBlocked.value) return;
    store.setRefPaneFile(props.index, path);
}

async function close() {
    if (navigationBlocked.value) return;
    const saved = await flush();
    if (!saved || navigationBlocked.value) return;
    store.removeRefPane(props.index);
}

// Capture phase so we intercept before the ProseMirror view.
const hasType = (types, type) => types && (types.includes ? types.includes(type) : types.contains(type));

function onDragOver(e) {
    if (!hasType(e.dataTransfer.types, "application/canonic-path")) return;
    e.preventDefault();
    e.stopPropagation();
    dragOver.value = true;
    e.dataTransfer.dropEffect = "move";
}

async function onDrop(e) {
    if (!hasType(e.dataTransfer.types, "application/canonic-path")) return;
    e.preventDefault();
    e.stopPropagation();
    dragOver.value = false;
    if (navigationBlocked.value) return;
    const path = e.dataTransfer.getData("application/canonic-path");
    if (path && path.endsWith(".md")) {
        const saved = await flush();
        if (!saved || navigationBlocked.value) return;
        store.setRefPaneFile(props.index, path);
    }
}

// Persist non-conflicted edits on teardown. A conflict (or a failing save) is left
// untouched on disk and its buffer stays in the session draft, so remounting the
// pane brings the user's work back instead of dropping it.
onBeforeUnmount(() => {
    // The parent can remove this pane without using close(). Keep the latest
    // text in memory before starting a write that might fail after unmount.
    if (dirty.value && !conflict.value) {
        rememberDraft(currentDraftKey(), content.value, diskBaseline.value, Date.now());
    }
    void flush();
});
</script>

<style scoped>
.ref-pane {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    border-left: 1px solid var(--border);
    background: var(--bg-editor);
}

.ref-pane--stacked {
    border-left: none;
    border-top: 1px solid var(--border);
}

.ref-pane--dragover {
    box-shadow: inset 0 0 0 2px var(--accent);
}

.ref-pane--active {
    box-shadow: inset 2px 0 0 var(--accent);
}
.ref-pane--active.ref-pane--stacked {
    box-shadow: inset 0 2px 0 var(--accent);
}

.ref-topbar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
}

.ref-save-state {
    margin-left: auto;
    font-size: 0.6875rem;
    color: var(--text-muted);
    white-space: nowrap;
}
.ref-save-state.is-dirty { color: var(--accent); }
.ref-save-state.is-saving { color: var(--text-muted); font-style: italic; }
.ref-save-state.is-conflict { color: #d19a66; }

.ref-conflict {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    background: rgba(209, 154, 102, 0.12);
    flex-shrink: 0;
}

.ref-conflict-text {
    flex: 1;
    min-width: 160px;
    font-size: 0.75rem;
    color: var(--text-primary);
}

.ref-conflict-btn {
    padding: 4px 10px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text-primary);
    font-size: 0.75rem;
    cursor: pointer;
    white-space: nowrap;
}

.ref-conflict-btn:hover:not(:disabled) {
    background: var(--bg-hover);
}

.ref-conflict-btn:disabled {
    opacity: 0.5;
    cursor: default;
}

.ref-conflict-btn--primary {
    border-color: var(--accent);
    color: var(--accent);
}

.ref-save-error {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    background: rgba(224, 108, 117, 0.14);
    flex-shrink: 0;
}

.ref-error-text {
    flex: 1;
    min-width: 160px;
    font-size: 0.75rem;
    color: var(--text-primary);
}

.ref-save-retry {
    padding: 4px 10px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text-primary);
    font-size: 0.75rem;
    cursor: pointer;
    white-space: nowrap;
}

.ref-save-retry:hover {
    background: var(--bg-hover);
}

.ref-save-state.is-error { color: #e06c75; }

.ref-close {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    border-radius: 5px;
    border: none;
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
    transition: background 0.12s, color 0.12s;
}

.ref-close:hover {
    background: var(--bg-hover);
    color: var(--text-primary);
}

.ref-close:disabled {
    opacity: 0.45;
    cursor: default;
}

.ref-close:disabled:hover {
    background: transparent;
    color: var(--text-muted);
}

.ref-body {
    flex: 1;
    overflow-y: auto;
}

.ref-content {
    padding: 24px 32px;
}

.ref-message {
    padding: 32px;
    text-align: center;
    color: var(--text-muted);
    font-size: 0.8125rem;
}
</style>
