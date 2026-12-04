import { describe, expect, it } from 'vitest'
import { unified } from 'unified'
import remarkParse from 'remark-parse'
import remarkGfm from 'remark-gfm'
import { Schema } from 'prosemirror-model'
import { EditorState } from 'prosemirror-state'
import { history, undo, redo } from 'prosemirror-history'
import { encodeAiMarkdown, readAiMarkdown, normalizeAiMarkdown, replaceAiMarkdown } from '../../src/utils/ai-markdown.js'
import { generateDiff, countDiff } from '../../src/utils/diff.js'
import { createAiProvenancePlugin, AI_INSERT_META, applyRawAiRanges, serializeAiRanges } from '../../src/components/editor/aiProvenancePlugin.js'

const parse = (md) => unified().use(remarkParse).use(remarkGfm).parse(md)
const schema = new Schema({
  nodes: { doc: { content: 'paragraph+' }, paragraph: { content: 'text*' }, text: {} },
  marks: { canonic_ai: { inclusive: false } },
})
const document = (text) => schema.node('doc', null, [schema.node('paragraph', null, [schema.text(text)])])
const sections = (state) => {
  const result = []
  state.doc.descendants((node) => {
    if (node.isText && node.marks.some((mark) => mark.type === schema.marks.canonic_ai)) result.push(node.text)
  })
  return result
}

it('stores raw UTF-16 offsets in a Markdown comment and detects stale positions', () => {
  const body = 'A 🍊 and **pear**.\n'
  const source = encodeAiMarkdown(body, [[2, 4], [11, 15]])
  expect(source).toContain('\n\n<!-- canonic-ai:v1 ')
  expect(readAiMarkdown(source)).toMatchObject({ body, ranges: [[2, 4], [11, 15]] })
  expect(readAiMarkdown(source.replace('A 🍊', 'No 🍊'))).toMatchObject({ body: body.replace('A 🍊', 'No 🍊'), ranges: [] })
  expect(encodeAiMarkdown(body, [])).toBe(body)
})

it('normalizes whitespace without moving attribution onto another word', () => {
  const body = 'yes  \r\nAI  '
  const normalized = normalizeAiMarkdown(encodeAiMarkdown(body, [[7, 9]]))
  expect(readAiMarkdown(normalized)).toMatchObject({ body: 'yes\nAI\n', ranges: [[4, 6]] })
})

it('workspace replacement preserves ranges outside exact matches and does not edit the footer', () => {
  const body = 'A blue sky and a blue sea'
  const source = encodeAiMarkdown(body, [[2, 10], [17, 25]])
  const result = readAiMarkdown(replaceAiMarkdown(source, /(?<shade>blue)/, '$<shade>ish'))
  expect(result.body).toBe(body.replace(/(?<shade>blue)/, '$<shade>ish'))
  expect(result.ranges.map(([a, b]) => result.body.slice(a, b))).toEqual([' sky', 'blue sea'])
  expect(replaceAiMarkdown(source, /canonic-ai/g, '')).toBe(source)
})

it('does not count the metadata footer as a prose change in checkpoint diffs', () => {
  const body = 'A blue sky\n'
  const source = encodeAiMarkdown(body, [[2, 6]])
  expect(countDiff(body, source)).toEqual({ added: 0, removed: 0 })
  expect(generateDiff(body, source)).toBe('(AI attribution changed)')
  expect(generateDiff(body, source + 'additional text')).not.toBe('(no changes)')
})

it('projects attribution through links, emphasis, escapes, entities and emoji', () => {
  const body = '[pear](https://example.test/pear) **apple** 🍊 &amp; \\*'
  const begin = body.indexOf('pear', body.indexOf('https:'))
  const doc = applyRawAiRanges(document('pear apple 🍊 & *'), body, [[begin, begin + 4], [body.indexOf('apple'), body.length]], parse)
  expect(sections({ doc })).toEqual(['apple 🍊 & *'])
  const ranges = serializeAiRanges(doc, body, parse)
  expect(ranges.map(([start, end]) => body.slice(start, end))).toEqual(['apple', ' 🍊 &amp; \\*'])
})

describe('authoring transactions', () => {
  it('marks accepted AI but not newly typed text inside it, and restores marks on undo/redo', () => {
    let state = EditorState.create({ doc: document('Start '), plugins: [history(), createAiProvenancePlugin()] })
    const dispatch = (tr) => { state = state.apply(tr) }
    dispatch(state.tr.insertText('blue sky', 7).setMeta(AI_INSERT_META, true))
    expect(sections(state)).toEqual(['blue sky'])
    dispatch(state.tr.insertText('pink', 7, 11).setTime(Date.now() + 1000))
    expect(sections(state)).toEqual([' sky'])
    expect(undo(state, dispatch)).toBe(true)
    expect(sections(state)).toEqual(['blue sky'])
    expect(redo(state, dispatch)).toBe(true)
    expect(sections(state)).toEqual([' sky'])
    dispatch(state.tr.insertText('ocean', 12, 15).setTime(Date.now() + 2000))
    expect(sections(state)).toEqual([' '])
    dispatch(state.tr.insertText('-', 11, 12).setTime(Date.now() + 3000))
    expect(sections(state)).toEqual([])
  })

  it('does not attribute regular paste or a human insertion and removes a same-text replacement', () => {
    let state = EditorState.create({ doc: document('a'), plugins: [createAiProvenancePlugin()] })
    state = state.apply(state.tr.insertText(' food', 2).setMeta(AI_INSERT_META, true))
    state = state.apply(state.tr.insertText('x', 5))
    expect(sections(state)).toEqual([' fo', 'od'])
    state = state.apply(state.tr.insertText('o', 6, 7))
    expect(sections(state)).toEqual([' fo', 'd'])
  })
})
