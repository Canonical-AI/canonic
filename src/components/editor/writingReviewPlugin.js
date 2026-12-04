import { Plugin, PluginKey } from 'prosemirror-state'
import { Decoration, DecorationSet } from 'prosemirror-view'

/**
 * Local, offline writing review.
 *
 * This plugin only decorates text with two classes:
 *   - canonic-review-filler   common filler words and wordy phrases
 *   - canonic-review-sentence possible run-on / long sentence (heuristic)
 *
 * It never changes the document. Presentation (UI, CSS, toggle) is owned by
 * the caller. Enable it with:
 *
 *   tr.setMeta(WRITING_REVIEW_KEY, true).setMeta('addToHistory', false)
 *
 * and disable it with the same meta set to false.
 */
export const WRITING_REVIEW_KEY = new PluginKey('canonic-writing-review')

export const REVIEW_FILLER_CLASS = 'canonic-review-filler'
export const REVIEW_SENTENCE_CLASS = 'canonic-review-sentence'

const DEFAULT_DEBOUNCE_MS = 300
const MAX_ISSUES = 400
const MAX_BLOCK_CHARS = 20000
const MAX_TOTAL_CHARS = 250000
const LONG_SENTENCE_WORDS = 30
const LONG_SENTENCE_CHARS = 220

// High-confidence filler / wordiness only. Hedges and judgement calls stay out.
const FILLER_TERMS = [
  { phrase: 'due to the fact that', replacement: 'because' },
  { phrase: 'at this point in time', replacement: 'now' },
  { phrase: 'it is important to note that', replacement: null },
  { phrase: 'for the purpose of', replacement: 'to' },
  { phrase: 'a large number of', replacement: 'many' },
  { phrase: 'in the event that', replacement: 'if' },
  { phrase: 'in order to', replacement: 'to' },
  { phrase: 'with regard to', replacement: 'about' },
  { phrase: 'needless to say', replacement: null },
  { phrase: 'actually', replacement: null },
  { phrase: 'basically', replacement: null },
  { phrase: 'literally', replacement: null },
  { phrase: 'really', replacement: null },
  { phrase: 'simply', replacement: null },
  { phrase: 'truly', replacement: null },
  { phrase: 'quite', replacement: null },
  { phrase: 'just', replacement: null },
  { phrase: 'very', replacement: null },
].sort((a, b) => b.phrase.length - a.phrase.length)

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

const FILLER_PATTERN = new RegExp(
  `\\b(?:${FILLER_TERMS.map((term) => escapeRegExp(term.phrase)).join('|')})\\b`,
  'gi'
)

function isCodeNode(node) {
  return Boolean(
    node.type.spec?.code ||
      node.type.name === 'code_block' ||
      node.type.name === 'codeBlock'
  )
}

function isInlineCodeMark(mark) {
  return Boolean(mark.type.spec?.code || mark.type.name === 'code')
}

function fillerMessage(term, matchedText) {
  if (term.replacement) {
    return `Possible wordy phrase: "${matchedText}" can usually be shortened to "${term.replacement}".`
  }
  return `Possible filler: "${matchedText}" often adds little. Consider removing it or choosing a more precise word.`
}

function sentenceMessage(wordCount) {
  return `Possible run-on or long sentence (${wordCount} words). Consider splitting it into shorter sentences. This is a heuristic, not a definitive error.`
}

/**
 * Collect the visible text of a textblock as one string plus a map back to
 * document positions. Inline code is replaced by a space so matches cannot
 * run into or out of code.
 */
function collectTextPieces(block, blockPos) {
  let text = ''
  const pieces = []

  block.descendants((node, relPos) => {
    if (!node.isText && !node.isLeaf) return true
    if (!node.isText || node.marks.some(isInlineCodeMark)) {
      text += ' '
      pieces.push({ text: ' ', from: null })
      return false
    }
    pieces.push({ text: node.text, from: blockPos + 1 + relPos })
    text += node.text
    return false
  })

  return { text, pieces }
}

function resolveRange(pieces, start, end) {
  let from = null
  let to = null
  let offset = 0

  for (const piece of pieces) {
    const pieceStart = offset
    const pieceEnd = offset + piece.text.length
    if (piece.from === null && start < pieceEnd && end > pieceStart) return null
    if (from === null && start < pieceEnd && start >= pieceStart && piece.from != null) {
      from = piece.from + (start - pieceStart)
    }
    if (to === null && end > pieceStart && end <= pieceEnd && piece.from != null) {
      to = piece.from + (end - pieceStart)
    }
    if (from !== null && to !== null) break
    offset = pieceEnd
  }

  return from !== null && to !== null && to > from ? { from, to } : null
}

function collectFillerIssues(text, pieces, limit) {
  const issues = []
  if (limit <= 0) return issues

  for (const match of text.matchAll(FILLER_PATTERN)) {
    const matchedText = match[0]
    const start = match.index ?? 0
    const range = resolveRange(pieces, start, start + matchedText.length)
    if (!range) continue

    const normalized = matchedText.toLowerCase()
    const term = FILLER_TERMS.find((entry) => entry.phrase === normalized)
    if (!term) continue

    issues.push({
      kind: 'filler',
      className: REVIEW_FILLER_CLASS,
      message: fillerMessage(term, matchedText),
      text: matchedText,
      ...range,
    })
    if (issues.length >= limit) break
  }

  return issues
}

function splitSentences(text) {
  const sentences = []
  const pattern = /[^.!?]+(?:[.!?]+|$)/g
  let match

  while ((match = pattern.exec(text)) !== null) {
    const raw = match[0]
    if (!raw) {
      pattern.lastIndex += 1
      continue
    }
    const leading = raw.length - raw.trimStart().length
    const start = match.index + leading
    const end = match.index + raw.trimEnd().length
    if (end > start) {
      sentences.push({ start, end, text: text.slice(start, end) })
    }
  }

  return sentences
}

function wordCount(text) {
  return text.split(/\s+/).filter(Boolean).length
}

// Start conservatively: two pronoun-led clauses with an obvious finite verb
// separated only by a comma. Leave broader grammar judgments out of v1.
const SIMPLE_COMMA_SPLICE = /^(?:i|you|he|she|it|we|they)\s+(?:am|is|are|was|were|have|has|had|do|does|did|can|could|will|would|should|must)\b[^,;]+,\s+(?:i|you|he|she|it|we|they)\s+(?:am|is|are|was|were|have|has|had|do|does|did|can|could|will|would|should|must)\b/i

function collectSentenceIssues(text, pieces, limit) {
  const issues = []
  if (limit <= 0) return issues

  for (const sentence of splitSentences(text)) {
    const words = wordCount(sentence.text)
    const commaSplice = SIMPLE_COMMA_SPLICE.test(sentence.text)
    if (!commaSplice && words < LONG_SENTENCE_WORDS && sentence.text.length < LONG_SENTENCE_CHARS) {
      continue
    }
    const range = resolveRange(pieces, sentence.start, sentence.end)
    if (!range) continue

    issues.push({
      kind: 'sentence',
      className: REVIEW_SENTENCE_CLASS,
      message: commaSplice
        ? 'Possible comma splice. Consider using a period, semicolon, or conjunction between the clauses.'
        : sentenceMessage(words),
      text: sentence.text,
      ...range,
    })
    if (issues.length >= limit) break
  }

  return issues
}

/**
 * Bounded, synchronous scan. Returns plain issue objects so the rules can be
 * tested without an EditorView. Code blocks and inline code are skipped.
 */
export function collectWritingReviewIssues(doc, options = {}) {
  const maxIssues = options.maxIssues ?? MAX_ISSUES
  const issues = []
  let totalChars = 0
  let stopped = false

  doc.descendants((node, pos) => {
    if (stopped) return false
    if (!node.isTextblock) return !isCodeNode(node)
    if (isCodeNode(node)) return false

    const { text, pieces } = collectTextPieces(node, pos)
    totalChars += text.length
    if (totalChars > MAX_TOTAL_CHARS || text.length > MAX_BLOCK_CHARS) {
      stopped = true
      return false
    }

    const remaining = maxIssues - issues.length
    issues.push(...collectFillerIssues(text, pieces, remaining))
    if (node.type.name === 'paragraph') {
      issues.push(...collectSentenceIssues(text, pieces, maxIssues - issues.length))
    }

    if (issues.length >= maxIssues) stopped = true
    return false
  })

  return issues.slice(0, maxIssues)
}

function buildDecorations(doc) {
  const issues = collectWritingReviewIssues(doc)
  if (!issues.length) return DecorationSet.empty

  return DecorationSet.create(
    doc,
    issues.map((issue) =>
      Decoration.inline(issue.from, issue.to, {
        class: issue.className,
        title: issue.message,
      })
    )
  )
}

function mapDecorations(decorations, tr) {
  const mapped = decorations.map(tr.mapping, tr.doc)
  const all = mapped.find()
  const kept = all.filter((decoration) => decoration.from < decoration.to)
  if (kept.length === all.length) return mapped
  return kept.length ? DecorationSet.create(tr.doc, kept) : DecorationSet.empty
}

const EMPTY_STATE = {
  enabled: false,
  decorations: DecorationSet.empty,
  requestId: 0,
}

/**
 * Create the plugin. Off by default; scans only after the caller enables it.
 *
 * `options.debounceMs` exists for tests and embedding; production should keep
 * the default 300ms.
 */
export function createWritingReviewPlugin(options = {}) {
  const debounceMs = options.debounceMs ?? DEFAULT_DEBOUNCE_MS
  let timer = null
  let requestSeq = 0
  let destroyed = false

  function cancelTimer() {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  function schedule(view, delay = debounceMs) {
    if (destroyed) return
    cancelTimer()
    const requestId = ++requestSeq

    timer = setTimeout(() => {
      timer = null
      if (destroyed) return
      if (requestId !== requestSeq) return

      const state = WRITING_REVIEW_KEY.getState(view.state)
      if (!state?.enabled) return

      const doc = view.state.doc
      const decorations = buildDecorations(doc)

      // The document moved while rules ran; the result is stale. Rescan the
      // current document instead of decorating ranges from the old one.
      if (destroyed) return
      if (view.state.doc !== doc || requestId !== requestSeq) {
        schedule(view, debounceMs)
        return
      }
      if (!WRITING_REVIEW_KEY.getState(view.state)?.enabled) return

      view.dispatch(
        view.state.tr
          .setMeta(WRITING_REVIEW_KEY, { type: 'results', decorations, requestId })
          .setMeta('addToHistory', false)
      )
    }, delay)
  }

  return new Plugin({
    key: WRITING_REVIEW_KEY,
    state: {
      init() {
        return { ...EMPTY_STATE }
      },
      apply(tr, prev) {
        const meta = tr.getMeta(WRITING_REVIEW_KEY)
        let decorations = prev.decorations
        let enabled = prev.enabled
        let requestId = prev.requestId

        // Map first so a document edit never leaves ranges pointing at old text.
        if (tr.docChanged) {
          decorations = mapDecorations(decorations, tr)
        }

        if (typeof meta === 'boolean') {
          if (meta !== prev.enabled) {
            enabled = meta
            decorations = DecorationSet.empty
            if (!enabled) requestId = Math.max(requestId, requestSeq)
          }
        } else if (
          meta &&
          meta.type === 'results' &&
          prev.enabled &&
          Number.isInteger(meta.requestId) &&
          meta.requestId > prev.requestId
        ) {
          decorations = meta.decorations
          requestId = meta.requestId
        }

        if (!enabled) decorations = DecorationSet.empty

        if (
          enabled === prev.enabled &&
          decorations === prev.decorations &&
          requestId === prev.requestId
        ) {
          return prev
        }

        return { enabled, decorations, requestId }
      },
    },
    props: {
      decorations(state) {
        return this.getState(state).decorations
      },
    },
    view() {
      return {
        update(view, prevState) {
          const prev = WRITING_REVIEW_KEY.getState(prevState)
          const next = WRITING_REVIEW_KEY.getState(view.state)

          if (!next?.enabled) {
            cancelTimer()
            return
          }
          if (!prev?.enabled) {
            schedule(view, debounceMs)
            return
          }
          // Selection-only transactions keep the mapped decorations and never
          // trigger a rescan.
          if (view.state.doc !== prevState.doc) {
            schedule(view, debounceMs)
          }
        },
        destroy() {
          destroyed = true
          cancelTimer()
        },
      }
    },
  })
}
