import { expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'

// Only the store surface Editor.vue touches.  Kept minimal so a component
// change that needs a new field fails loudly here instead of silently.
const store = reactive({
  activeCommentId: null,
  comments: [],
  config: {},
  currentContent: '',
  currentDocBranch: 'main',
  currentFile: 'Lifecycle.md',
  editorRevision: 0,
  files: [],
  flatDocList: [],
  fileIndex: {},
  findHotkeys: {},
  isDirty: false,
  isExternalRepo: false,
  mergeBranch: null,
  refPanes: [],
  rightPanelCollapsed: true,
  rightPanelTab: 'comments',
  showAiEdits: false,
  showWritingReview: false,
  workspacePath: '/tmp/ws',
  commentingActive: false,
  addComment: vi.fn(),
  addRefPane: vi.fn(),
  confirmDelete: vi.fn(),
  moveFile: vi.fn(),
  navBack: vi.fn(),
  openFile: vi.fn(),
  renameFile: vi.fn(),
  saveFile: vi.fn(async () => {}),
  setActiveComment: vi.fn(),
  setStaleCommentIds: vi.fn(),
  setEditorFlush: vi.fn(),
  confirm: vi.fn(async () => true),
})
vi.mock('../../src/store', () => ({ useAppStore: () => store }))

const Editor = (await import('../../src/components/editor/Editor.vue')).default

it('opening a heading-only document does not mark it dirty', async () => {
  // files_new writes exactly "# Lifecycle\n".  Milkdown appends a synthetic
  // trailing paragraph, so the first serialization is "# Lifecycle\n\n" — the
  // same bytes plus the editor's caret affordance, not a user edit.  This is
  // the desktop lifecycle test's "a freshly created document is clean".
  store.isDirty = false
  store.currentContent = '# Lifecycle\n'
  const wrapper = mount(Editor, {
    global: {
      stubs: { InDocFindBar: true, ForkDocModal: true, SaveVersionModal: true },
    },
    attachTo: document.body,
  })
  try {
    await vi.waitFor(() => expect(wrapper.find('.ProseMirror').exists()).toBe(true))
    // Wait for the editor's first serialization to land, so the assertion is
    // about the dirty flag rather than about mount timing.
    await vi.waitFor(() => expect(store.currentContent).toBe('# Lifecycle\n\n'), {
      timeout: 5000,
    })
    expect(store.isDirty).toBe(false)
    expect(wrapper.find('.unsaved-label').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
}, 20000)
