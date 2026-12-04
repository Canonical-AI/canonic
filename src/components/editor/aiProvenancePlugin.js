import { Plugin, PluginKey } from 'prosemirror-state'
import { Transform } from 'prosemirror-transform'
import { isHistoryTransaction } from 'prosemirror-history'
import { decodeString } from 'micromark-util-decode-string'
import { $mark } from '@milkdown/utils'
import { commonmark, codeBlockSchema } from '@milkdown/preset-commonmark'
import { mergeAiRanges } from '../../utils/ai-markdown.js'

export const AI_INSERT_META = 'canonic-ai-insert'
export const AI_VISIBLE_META = 'canonic-ai-visible'
const key = new PluginKey('canonicAiProvenance')
const markName = 'canonic_ai'

// Code text can be agent-authored too. Keep all other formatting prohibited
// inside fenced code blocks, just as in the original schema.
const provenanceCodeBlock = codeBlockSchema.extendSchema((schema) => (ctx) => ({ ...schema(ctx), marks: markName }))
export const commonmarkWithAiProvenance = commonmark.map((plugin) =>
  plugin === codeBlockSchema.node ? provenanceCodeBlock.node : plugin === codeBlockSchema.ctx ? provenanceCodeBlock.ctx : plugin,
)

export const aiProvenanceMark = $mark(markName, () => ({
  inclusive: false,
  toDOM: () => ['span', { 'data-canonic-ai': '' }, 0],
  parseMarkdown: { match: () => false, runner: () => {} },
  toMarkdown: { match: (mark) => mark.type.name === markName, runner: () => false },
}))

export function withoutAiMarks(doc) {
  const mark = doc.type.schema.marks[markName]
  return mark && doc.rangeHasMark(0, doc.content.size, mark)
    ? new Transform(doc).removeMark(0, doc.content.size, mark).doc
    : doc
}

// Leaving the mark on the actual editor document lets its steps share the
// edit's undo/redo event. The mark never becomes an inline Markdown tag.
export function createAiProvenancePlugin(visible = false) {
  return new Plugin({
    key,
    state: { init: () => visible, apply: (tr, previous) => tr.getMeta(AI_VISIBLE_META) ?? previous },
    props: { attributes: (state) => key.getState(state) ? { class: 'canonic-show-ai' } : {} },
    appendTransaction(transactions, _old, state) {
      const type = state.schema.marks[markName]
      if (!type) return null
      const usable = transactions.filter((tr) => tr.docChanged && !isHistoryTransaction(tr) && !tr.getMeta(key))
      if (!usable.length) return null
      const out = state.tr
      transactions.forEach((tr, index) => {
        if (!usable.includes(tr)) return
        const ai = tr.getMeta(AI_INSERT_META)
        tr.mapping.maps.forEach((step, stepIndex) => {
          step.forEach((_oldStart, _oldEnd, newStart, newEnd) => {
            if (newEnd <= newStart) return
            const later = tr.mapping.slice(stepIndex + 1)
            let start = later.map(newStart, 1), end = later.map(newEnd, -1)
            for (let i = index + 1; i < transactions.length; i++) {
              start = transactions[i].mapping.map(start, 1)
              end = transactions[i].mapping.map(end, -1)
            }
            if (end <= start) return
            if (ai) out.addMark(start, end, type.create())
            else out.removeMark(start, end, type)
          })
        })
      })
      return out.docChanged ? out.setMeta(key, true) : null
    },
  })
}

// Amdast positions refer to source, while editor positions refer to rendered
// text. Visit source leaves in order, never treating emphasis delimiters, hrefs,
// fences or table delimiters as authorable characters.
function projectSource(body, tree, wikiPattern) {
  const offsets = []
  const text = []
  function visit(node) {
    const start = node.position?.start.offset
    const end = node.position?.end.offset
    if (node.type === 'text' || node.type === 'inlineCode' || (node.type === 'code' && node.lang !== 'mermaid')) {
      if (start == null || end == null || !node.value) return
      let cursor = start
      if (node.type === 'inlineCode') cursor += /^`+/.exec(body.slice(start, end))?.[0].length ?? 0
      if (node.type === 'code' && /^(?:`{3,}|~{3,})/.test(body.slice(start, end))) {
        cursor = body.indexOf('\n', cursor) + 1 || end
      }
      const skipped = node.type === 'text' && wikiPattern
        ? Array.from(node.value.matchAll(wikiPattern()), (match) => [match.index, match.index + match[0].length])
        : []
      let wiki = 0
      for (let i = 0; i < node.value.length && cursor < end;) {
        const char = String.fromCodePoint(body.codePointAt(cursor))
        let value = char
        let size = char.length
        if (node.type === 'text' && (char === '\\' || char === '&')) {
          const token = /^(?:\\[!-/:-@\[-`{-~]|&(?:#[xX][0-9A-Fa-f]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});)/.exec(body.slice(cursor, Math.min(end, cursor + 34)))?.[0]
          if (token) {
            const decoded = decodeString(token)
            if (decoded !== token) { value = decoded; size = token.length }
          }
        } else if (char === '\r' || char === '\n') {
          size = char === '\r' && body[cursor + 1] === '\n' ? 2 : 1
          value = node.type === 'inlineCode' ? ' ' : '\n'
        }
        if (size !== value.length && node.value.slice(i, i + value.length) !== value) {
          // An entity/escape is normally consumed whole. If not, only fall
          // back to literal matching within this same AST leaf.
          value = char
          size = char.length
        }
        if (node.value.startsWith(value, i)) {
          if (i >= (skipped[wiki]?.[1] ?? Infinity)) wiki++
          if (i < (skipped[wiki]?.[0] ?? Infinity)) {
            text.push(value)
            for (let unit = 0; unit < value.length; unit++) offsets.push([cursor, cursor + size])
          }
          i += value.length
        }
        cursor += size
      }
      return
    }
    for (const child of node.children || []) visit(child)
  }
  visit(tree)
  return { text: text.join(''), offsets }
}

function projection(doc, body, parse, wikiPattern) {
  const nodes = []
  const text = []
  let offset = 0
  doc.descendants((node, pos) => {
    if (!node.isText) return
    text.push(node.text)
    nodes.push({ node, pos, offset })
    offset += node.text.length
  })
  const source = projectSource(body, parse(body), wikiPattern)
  return source.text === text.join('') ? { nodes, offsets: source.offsets } : null
}

export function applyRawAiRanges(doc, body, ranges, parse, wikiPattern) {
  const type = doc.type.schema.marks[markName]
  if (!ranges.length || !type) return doc
  const result = projection(doc, body, parse, wikiPattern)
  if (!result) return doc
  const tr = new Transform(doc)
  let range = 0
  for (const { node, pos, offset } of result.nodes) {
    let run = -1
    for (let i = 0; i <= node.text.length; i++) {
      const source = i < node.text.length && result.offsets[offset + i]
      if (source) while (ranges[range]?.[1] <= source[0]) range++
      const marked = source && ranges[range]?.[0] < source[1] && ranges[range]?.[1] > source[0]
      if (marked && run < 0) run = i
      if (!marked && run >= 0) {
        tr.addMark(pos + run, pos + i, type.create())
        run = -1
      }
    }
  }
  return tr.doc
}

export function serializeAiRanges(doc, body, parse, wikiPattern) {
  const type = doc.type.schema.marks[markName]
  if (!type || !doc.rangeHasMark(0, doc.content.size, type)) return []
  const result = projection(doc, body, parse, wikiPattern)
  if (!result) return []
  const ranges = []
  for (const { node, offset } of result.nodes) {
    if (!type.isInSet(node.marks)) continue
    for (let i = 0; i < node.text.length; i++) {
      const [start, end] = result.offsets[offset + i]
      const last = ranges.at(-1)
      if (last && start <= last[1]) last[1] = Math.max(last[1], end)
      else ranges.push([start, end])
    }
  }
  return mergeAiRanges(ranges)
}
