import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { Schema } from 'prosemirror-model'
import { EditorState, Selection } from 'prosemirror-state'
import { Decoration, DecorationSet, EditorView } from 'prosemirror-view'
import {
  createWritingReviewPlugin,
  collectWritingReviewIssues,
  WRITING_REVIEW_KEY,
} from '../../src/components/editor/writingReviewPlugin.js'

// Minimal schema with the node/mark names Milkdown's commonmark preset uses.
const schema = new Schema({
  nodes: {
    doc: { content: 'block+' },
    paragraph: {
      group: 'block',
      content: 'inline*',
      toDOM: () => ['p', 0],
    },
    code_block: {
      group: 'block',
      content: 'text*',
      marks: '',
      code: true,
      toDOM: () => ['pre', ['code', 0]],
    },
    text: { group: 'inline' },
  },
  marks: {
    code: {
      code: true,
      toDOM: () => ['code', 0],
    },
  },
})

function paragraph(text, marks = []) {
  return schema.node('paragraph', null, text ? [schema.text(text, marks)] : [])
}

function docOf(...blocks) {
  return schema.node('doc', null, blocks)
}

function plainDoc(text) {
  return docOf(paragraph(text))
}

function issuesOf(doc) {
  return collectWritingReviewIssues(doc)
}

function classesOf(decorationSet) {
  return decorationSet
    .find()
    .map((deco) => deco.type.attrs?.class || '')
    .filter(Boolean)
}

describe('collectWritingReviewIssues (local rules)', () => {
  it('flags common filler words with a helpful tooltip', () => {
    const doc = plainDoc('This is very good and really clear.')
    const issues = issuesOf(doc)
    const fillers = issues.filter((issue) => issue.kind === 'filler')

    expect(fillers).toHaveLength(2)
    expect(fillers[0].text.toLowerCase()).toBe('very')
    expect(fillers[0].className).toBe('canonic-review-filler')
    expect(fillers[0].message).toMatch(/filler/i)
    expect(fillers[0].message).toMatch(/very/)
  })

  it('flags wordy phrases and suggests a shorter replacement', () => {
    const doc = plainDoc('We met in order to review the plan.')
    const [issue] = issuesOf(doc).filter((item) => item.kind === 'filler')

    expect(issue).toBeTruthy()
    expect(issue.text.toLowerCase()).toBe('in order to')
    expect(issue.message).toContain('"to"')
  })

  it('flags a long sentence as a possible run-on, clearly labelled heuristic', () => {
    const longSentence =
      'The team reviewed the proposal carefully and discussed every section of the plan while noting several open questions about the timeline, the budget, the staffing model, and the eventual launch date for the project.'
    const issues = issuesOf(plainDoc(longSentence)).filter(
      (issue) => issue.kind === 'sentence'
    )

    expect(issues).toHaveLength(1)
    expect(issues[0].className).toBe('canonic-review-sentence')
    expect(issues[0].message).toMatch(/possible run-on or long sentence/i)
    expect(issues[0].message).toMatch(/heuristic/i)
    expect(issues[0].message).toMatch(/not a definitive error/i)
  })

  it('flags a simple comma splice without flagging a subordinating clause', () => {
    const problems = (text) => issuesOf(plainDoc(text)).filter((issue) => issue.kind === 'sentence')
    expect(problems('I was writing, she was reading.')[0]?.message).toMatch(/comma splice/i)
    expect(problems('When I was writing, she was reading.')).toEqual([])
    expect(problems('I was writing, and she was reading.')).toEqual([])
  })

  it('does not flag a short, ordinary sentence as a run-on', () => {
    const issues = issuesOf(plainDoc('The plan is clear and short.'))
    expect(issues.filter((issue) => issue.kind === 'sentence')).toHaveLength(0)
  })

  it('skips code blocks and inline code entirely', () => {
    const doc = docOf(
      paragraph('This is very good.'),
      schema.node('code_block', null, [
        schema.text('This is very good and in order to test.'),
      ]),
      schema.node('paragraph', null, [
        schema.text('Use '),
        schema.text('very', [schema.marks.code.create()]),
        schema.text(' carefully.'),
      ])
    )

    const fillers = issuesOf(doc).filter((issue) => issue.kind === 'filler')
    expect(fillers).toHaveLength(1)
    expect(fillers[0].text.toLowerCase()).toBe('very')

    const flaggedText = fillers.map((issue) => issue.text.toLowerCase())
    expect(flaggedText).not.toContain('in order to')
  })

  it('returns positions that address the flagged text in the document', () => {
    const doc = plainDoc('This is very good.')
    const [issue] = issuesOf(doc).filter((item) => item.kind === 'filler')

    expect(doc.textBetween(issue.from, issue.to)).toBe('very')
  })

  it('caps the number of reported issues so a large document stays bounded', () => {
    const many = new Array(500).fill('This is very good.').join(' ')
    const issues = issuesOf(plainDoc(many))
    expect(issues.length).toBeLessThanOrEqual(400)
  })
})

describe('writing review plugin state', () => {
  it('is disabled by default and produces no decorations', () => {
    const plugin = createWritingReviewPlugin()
    const state = EditorState.create({ doc: plainDoc('This is very good.'), plugins: [plugin] })
    const review = WRITING_REVIEW_KEY.getState(state)

    expect(review.enabled).toBe(false)
    expect(review.decorations.find()).toHaveLength(0)
    expect(plugin.props.decorations.call(plugin, state).find()).toHaveLength(0)
  })

  it('does not decorate while disabled, even after edits', () => {
    const plugin = createWritingReviewPlugin()
    let state = EditorState.create({ doc: plainDoc('This is very good.'), plugins: [plugin] })
    state = state.apply(state.tr.insertText(' really', 19))

    expect(WRITING_REVIEW_KEY.getState(state).decorations.find()).toHaveLength(0)
  })

  it('enables and clears through setMeta without changing the document', () => {
    const plugin = createWritingReviewPlugin()
    let state = EditorState.create({ doc: plainDoc('This is very good.'), plugins: [plugin] })
    const before = state.doc

    state = state.apply(
      state.tr.setMeta(WRITING_REVIEW_KEY, true).setMeta('addToHistory', false)
    )
    expect(WRITING_REVIEW_KEY.getState(state).enabled).toBe(true)
    expect(state.doc.eq(before)).toBe(true)

    state = state.apply(
      state.tr.setMeta(WRITING_REVIEW_KEY, false).setMeta('addToHistory', false)
    )
    expect(WRITING_REVIEW_KEY.getState(state).enabled).toBe(false)
    expect(WRITING_REVIEW_KEY.getState(state).decorations.find()).toHaveLength(0)
    expect(state.doc.eq(before)).toBe(true)
  })

  it('ignores stale results from an older scan and accepts newer ones', () => {
    const plugin = createWritingReviewPlugin()
    let state = EditorState.create({ doc: plainDoc('This is very good.'), plugins: [plugin] })
    const before = state.doc
    state = state.apply(state.tr.setMeta(WRITING_REVIEW_KEY, true))

    const fresh = DecorationSet.create(state.doc, [
      Decoration.inline(9, 13, { class: 'canonic-review-filler', title: 'filler' }),
    ])
    state = state.apply(
      state.tr.setMeta(WRITING_REVIEW_KEY, {
        type: 'results',
        decorations: fresh,
        requestId: 2,
      })
    )
    expect(WRITING_REVIEW_KEY.getState(state).decorations.find()).toHaveLength(1)

    state = state.apply(
      state.tr.setMeta(WRITING_REVIEW_KEY, {
        type: 'results',
        decorations: DecorationSet.empty,
        requestId: 1,
      })
    )
    expect(WRITING_REVIEW_KEY.getState(state).decorations.find()).toHaveLength(1)

    state = state.apply(
      state.tr.setMeta(WRITING_REVIEW_KEY, {
        type: 'results',
        decorations: DecorationSet.empty,
        requestId: 3,
      })
    )
    expect(WRITING_REVIEW_KEY.getState(state).decorations.find()).toHaveLength(0)
    expect(state.doc.eq(before)).toBe(true)
  })

})

describe('writing review plugin with an EditorView', () => {
  let view

  function makeView(text) {
    view = new EditorView(document.createElement('div'), {
      state: EditorState.create({
        doc: plainDoc(text),
        plugins: [createWritingReviewPlugin()],
      }),
    })
    return view
  }

  function enable() {
    view.dispatch(view.state.tr.setMeta(WRITING_REVIEW_KEY, true))
  }

  function review() {
    return WRITING_REVIEW_KEY.getState(view.state)
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })

  afterEach(() => {
    view?.destroy()
    view = null
    vi.useRealTimers()
  })

  it('debounces the scan (~300ms) and then decorates matching text', () => {
    makeView('This is very good.')
    enable()

    expect(review().decorations.find()).toHaveLength(0)
    vi.advanceTimersByTime(299)
    expect(review().decorations.find()).toHaveLength(0)
    vi.advanceTimersByTime(1)

    const classes = classesOf(review().decorations)
    expect(classes).toContain('canonic-review-filler')

    const filler = view.dom.querySelector('.canonic-review-filler')
    expect(filler).toBeTruthy()
    expect(filler.getAttribute('title')).toMatch(/possible filler/i)
  })

  it('does not scan on selection-only transactions', () => {
    makeView('This is very good.')
    enable()
    vi.advanceTimersByTime(300)
    expect(review().decorations.find().length).toBeGreaterThan(0)

    const dispatch = vi.spyOn(view, 'dispatch')
    view.dispatch(view.state.tr.setSelection(Selection.atEnd(view.state.doc)))
    vi.advanceTimersByTime(300)

    // Only the caller's selection transaction was dispatched; the plugin did not rescan.
    expect(dispatch).toHaveBeenCalledTimes(1)
  })

  it('maps stale decorations immediately and refreshes after an edit', () => {
    makeView('This is very good.')
    enable()
    vi.advanceTimersByTime(300)
    expect(classesOf(review().decorations)).toContain('canonic-review-filler')

    // Replace "This is very good." with "This is good."
    view.dispatch(view.state.tr.insertText('This is good.', 1, 19))
    expect(review().decorations.find()).toHaveLength(0)
    expect(view.state.doc.textContent).toBe('This is good.')

    vi.advanceTimersByTime(300)
    expect(review().decorations.find()).toHaveLength(0)
  })

  it('cancels a pending scan when disabled', () => {
    makeView('This is very good.')
    enable()
    view.dispatch(view.state.tr.setMeta(WRITING_REVIEW_KEY, false))
    vi.advanceTimersByTime(300)

    expect(review().enabled).toBe(false)
    expect(review().decorations.find()).toHaveLength(0)
  })

  it('clears timers on destroy', () => {
    makeView('This is very good.')
    enable()
    view.destroy()
    view = null

    expect(() => vi.advanceTimersByTime(300)).not.toThrow()
  })
})
