<template>
  <div v-if="notice" class="ext-change-toast" role="status" aria-live="polite">
    <FileWarning :size="14" aria-hidden="true" />
    <div class="msg">
      <strong>{{ fileName }}</strong> changed on disk. Your unsaved edits are preserved.
    </div>
    <button
      v-if="isActive"
      class="reload"
      @click="reload"
      :disabled="reloading"
      title="Discard this document's unsaved edits and load the on-disk version"
    >
      Reload from disk
    </button>
    <button
      v-else
      class="open"
      @click="openChangedFile"
      title="Open the changed document (its unsaved edits are kept)"
    >
      Open
    </button>
    <button class="dismiss" @click="dismiss" aria-label="Dismiss">×</button>
  </div>
</template>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { useAppStore } from '../../store'
import { FileWarning } from 'lucide-vue-next'

const store = useAppStore()
const reloading = ref(false)
let timer = null

const notice = computed(() => store.externalChangeNotice)
const fileName = computed(() => {
  const f = notice.value?.file || ''
  return f.split('/').pop() || f
})
// The notice outlives tab switches, so the action must follow the notice's
// file — reloading "the active doc" here would clobber a different document.
const isActive = computed(
  () => !!notice.value?.file && notice.value.file === store.currentFile,
)

function dismiss() {
  store.externalChangeNotice = null
}

async function reload() {
  if (reloading.value) return
  const file = notice.value?.file
  if (!file || file !== store.currentFile) return
  reloading.value = true
  try {
    const reloaded = await store.reloadCurrentFromDisk(file)
    // Keep the toast when the reload was aborted (typing during the read, read
    // failure) so the user can retry instead of silently losing the warning.
    if (reloaded) dismiss()
  } finally {
    reloading.value = false
  }
}

function openChangedFile() {
  const file = notice.value?.file
  if (!file) return
  // Never reload another document's bytes into the editor; opening keeps that
  // doc's buffered edits and lets the user reconcile once it is active.
  store.openFile(file)
}

watch(
  () => notice.value?.at,
  (at) => {
    if (timer) clearTimeout(timer)
    timer = null
    if (at) timer = setTimeout(dismiss, 8000)
  },
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
  timer = null
})
</script>

<style scoped>
.ext-change-toast {
  position: fixed;
  top: 64px;
  right: 24px;
  z-index: 60;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  background: var(--surface, #1a1a2e);
  border: 1px solid var(--border, #2a2a4a);
  border-left: 3px solid var(--accent, #f5a623);
  border-radius: 8px;
  font-size: 0.8rem;
  color: var(--text, #ddd);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
  max-width: 380px;
}

.msg { flex: 1; }
.msg strong { font-weight: 600; }

.reload,
.open {
  padding: 4px 10px;
  background: var(--accent, #7c8cf8);
  color: white;
  border: none;
  border-radius: 4px;
  font-size: 0.75rem;
  cursor: pointer;
}

.reload:disabled { opacity: 0.5; cursor: not-allowed; }

.dismiss {
  background: none;
  border: none;
  color: var(--text-muted, #888);
  font-size: 1.1rem;
  cursor: pointer;
  padding: 0 4px;
}
</style>
