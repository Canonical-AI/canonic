import { expect, it } from 'vitest'
import { Schema } from 'prosemirror-model'
import { EditorState } from 'prosemirror-state'
import { EditorView } from 'prosemirror-view'
import { history, undo, redo } from 'prosemirror-history'
import { findReplacePlugin, findReplaceSet, findReplaceCycle, findReplaceClear, findReplaceState } from '../../src/components/editor/findReplacePlugin.js'

it('moves the visible search highlight and refreshes matches after replacing, undoing and redoing', () => {
  const schema = new Schema({ nodes: { doc: { content: 'paragraph+' }, paragraph: { content: 'text*', toDOM: () => ['p', 0] }, text: {} } })
  const doc = schema.node('doc', null, ['red fox', 'blue fox'].map(t => schema.node('paragraph', null, schema.text(t))))
  const host = document.body.appendChild(document.createElement('div'))
  const view = new EditorView(host, { state: EditorState.create({ doc, plugins: [history(), findReplacePlugin()] }) })
  const hits = () => [...host.querySelectorAll('.find-match')].map(el => el.textContent)
  const paragraphs = () => [...host.querySelectorAll('p')].map(el => el.textContent)
  try {
    findReplaceSet(view, 'fox', {})
    expect(hits()).toEqual(['fox', 'fox'])
    findReplaceCycle(view, 1)
    expect(host.querySelector('.find-match-current').closest('p').textContent).toBe('blue fox')
    const state = findReplaceState(view)
    const { from, to } = state.matches[state.current]
    view.dispatch(view.state.tr.insertText('hare', from, to))
    expect(paragraphs()).toEqual(['red fox', 'blue hare'])
    expect(hits()).toEqual(['fox'])
    expect(undo(view.state, view.dispatch)).toBe(true)
    expect(hits()).toEqual(['fox', 'fox'])
    expect(redo(view.state, view.dispatch)).toBe(true)
    expect(paragraphs()).toEqual(['red fox', 'blue hare'])
    findReplaceClear(view)
    expect(hits()).toEqual([])
  } finally { view.destroy(); host.remove() }
})
