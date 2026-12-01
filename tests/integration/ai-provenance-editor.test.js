import { expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, reactive, ref } from 'vue'
import { MilkdownProvider, useInstance } from '@milkdown/vue'
import { editorViewCtx } from '@milkdown/core'
import { ProsemirrorAdapterProvider } from '@prosemirror-adapter/vue'
import { TextSelection } from 'prosemirror-state'
import { mkdtemp, writeFile, readFile, rm } from 'node:fs/promises'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import git from 'isomorphic-git'
import MilkdownEditor from '../../src/components/editor/MilkdownEditor.vue'
import { encodeAiMarkdown, readAiMarkdown } from '../../src/utils/ai-markdown.js'

const store = reactive({ showAiEdits: false, showWritingReview: false, fileIndex: {}, setStaleCommentIds() {} })
vi.mock('../../src/store', () => ({ useAppStore: () => store }))

async function open(source) {
  let getEditor
  let saved
  const editor = ref(null)
  const Probe = defineComponent({
    setup() {
      getEditor = useInstance()[1]
      return () => null
    },
  })
  const wrapper = mount(defineComponent({
    setup: () => () => h(ProsemirrorAdapterProvider, null, () => h(MilkdownProvider, null, () => [
      h(MilkdownEditor, { ref: editor, content: source, comments: [], onUpdate: (value) => { saved = value } }),
      h(Probe),
    ])),
  }), { attachTo: document.body })
  try {
    await vi.waitFor(() => expect(wrapper.find('.ProseMirror').exists()).toBe(true))
    const view = getEditor().action((ctx) => ctx.get(editorViewCtx))
    return { wrapper, view, flush() { editor.value.flushContent(); return saved } }
  } catch (error) {
    wrapper.unmount()
    throw error
  }
}

it('shows Writing Review on an open document without changing its content', async () => {
  store.showWritingReview = true // keep the mode enabled across document switches
  const editor = await open('It was very useful, we were all surprised.')
  try {
    await vi.waitFor(() => expect(editor.wrapper.find('.canonic-review-filler').exists()).toBe(true))
    expect(editor.wrapper.get('.canonic-review-filler').text()).toBe('very')
    expect(editor.wrapper.get('.canonic-review-sentence').attributes('title')).toMatch(/comma splice/i)
    expect(editor.flush()).toBeUndefined()
    store.showWritingReview = false
    await nextTick()
    expect(editor.wrapper.find('.canonic-review-filler').exists()).toBe(false)
    expect(editor.flush()).toBeUndefined()
  } finally {
    store.showWritingReview = false
    editor.wrapper.unmount()
  }
})

it('accepts actual autocomplete, toggles its display without an edit, and loads attribution from a Git checkpoint', async () => {
  store.showAiEdits = false
  const dir = await mkdtemp(path.join(os.tmpdir(), 'canonic-provenance-'))
  const filename = 'draft.md'
  const initial = '# Intent\n\nKeep this [[Notes]] and **this**.\n\n```js\nconst x = 1;\n```\n\nDraft:\n'
  const codeStart = initial.indexOf('const')
  const source = encodeAiMarkdown(initial, [[codeStart, codeStart + 5]])
  const first = await open(source)
  try {
    const { wrapper, view } = first
    expect(wrapper.get('pre [data-canonic-ai]').text()).toBe('const')
    const end = view.state.doc.content.size - 1
    const completion = view.state.plugins.find((plugin) => plugin.key.startsWith('inlineCompletion$'))
    view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc, end)).setMeta(completion, {
      type: 'show', text: ' blue sky', pos: end,
    }))
    expect(wrapper.get('.inline-completion-ghost').text()).toBe('blue sky')
    expect(first.flush()).toBeUndefined()
    expect(view.someProp('handleKeyDown', (handler) => handler(view, new KeyboardEvent('keydown', { key: 'Tab' })))).toBe(true)
    const selection = view.state.selection
    store.showAiEdits = true
    await nextTick()
    expect(wrapper.get('.ProseMirror').classes()).toContain('canonic-show-ai')
    expect(view.state.selection.eq(selection)).toBe(true)
    expect(wrapper.get('p [data-canonic-ai]').element.textContent).toBe(' blue sky')
    const saved = first.flush()
    const raw = readAiMarkdown(saved)
    expect(raw.ranges.map(([a, b]) => raw.body.slice(a, b))).toEqual(['const', ' blue sky'])
    expect(raw.body).not.toContain('canonic-ai')
    expect(raw.body).toContain('**this**')

    await git.init({ fs, dir })
    await writeFile(path.join(dir, filename), saved)
    await git.add({ fs, dir, filepath: filename })
    const oid = await git.commit({ fs, dir, message: 'Checkpoint AI edits', author: { name: 'Test', email: 'test@example.test' } })
    const { blob } = await git.readBlob({ fs, dir, oid, filepath: filename })
    const snapshot = Buffer.from(blob).toString('utf8')
    expect(snapshot).toBe(await readFile(path.join(dir, filename), 'utf8'))
    store.showAiEdits = false
    await nextTick()
    expect(wrapper.get('.ProseMirror').classes()).not.toContain('canonic-show-ai')
    expect(first.flush()).toBe(saved)
    first.wrapper.unmount()

    const second = await open(snapshot)
    try {
      const pos = second.view.state.doc.content.size - 1
      second.view.dispatch(second.view.state.tr.insertText('pink', pos - 8, pos - 4))
      const next = readAiMarkdown(second.flush())
      expect(next.ranges.map(([a, b]) => next.body.slice(a, b))).toEqual(['const', ' ', ' sky'])
    } finally {
      second.wrapper.unmount()
    }
  } finally {
    if (first.wrapper.exists()) first.wrapper.unmount()
    await rm(dir, { recursive: true, force: true })
  }
})
