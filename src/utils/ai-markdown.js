const PREFIX = '\n\n<!-- canonic-ai:v1 '
const FOOTER = /^([0-9a-f]{8}) (\[.*\]) -->\n?$/

function fingerprint(body) {
  let hash = 0x811c9dc5
  for (let i = 0; i < body.length; i++) hash = Math.imul(hash ^ body.charCodeAt(i), 0x01000193)
  return (hash >>> 0).toString(16).padStart(8, '0')
}

function splitsSurrogate(body, index) {
  const a = body.charCodeAt(index - 1)
  const b = body.charCodeAt(index)
  return a >= 0xd800 && a <= 0xdbff && b >= 0xdc00 && b <= 0xdfff
}

function validRange(body, pair) {
  if (!Array.isArray(pair) || pair.length !== 2) return false
  const [start, end] = pair
  return Number.isSafeInteger(start) && Number.isSafeInteger(end) && start >= 0 && end > start && end <= body.length &&
    !splitsSurrogate(body, start) && !splitsSurrogate(body, end)
}

export function mergeAiRanges(ranges) {
  const result = []
  for (const [start, end] of ranges.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
    const last = result.at(-1)
    if (last && start <= last[1]) last[1] = Math.max(last[1], end)
    else result.push([start, end])
  }
  return result
}

export function encodeAiMarkdown(body, ranges) {
  const merged = mergeAiRanges(ranges.filter((pair) => validRange(body, pair)))
  if (!merged.length) return body
  return `${body}${PREFIX}${fingerprint(body)} ${JSON.stringify(merged)} -->\n`
}

export function readAiMarkdown(source) {
  const start = source.lastIndexOf(PREFIX)
  const match = start < 0 ? null : FOOTER.exec(source.slice(start + PREFIX.length))
  if (!match) return { body: source, ranges: [] }
  let ranges
  try { ranges = JSON.parse(match[2]) } catch { return { body: source, ranges: [] } }
  if (!Array.isArray(ranges) || !ranges.every((pair) => Array.isArray(pair) && pair.length === 2 && pair.every(Number.isSafeInteger))) {
    return { body: source, ranges: [] }
  }
  const body = source.slice(0, start)
  if (match[1] !== fingerprint(body) || !ranges.every((pair, index) => validRange(body, pair) && (index === 0 || ranges[index - 1][1] < pair[0]))) {
    return { body, ranges: [] }
  }
  return { body, ranges }
}

// The workspace-wide replace path edits source rather than ProseMirror. Keep
// each untouched source interval, including the parts of an AI span on either side.
export function replaceAiMarkdown(source, regex, replacement) {
  const { body, ranges } = readAiMarkdown(source)
  if (!ranges.length) {
    const result = body.replace(regex, replacement)
    return result === body ? source : result
  }
  const kept = []
  let old = 0, next = 0, matchIndex = 0, rangeIndex = 0
  function keep(to) {
    while (ranges[rangeIndex]?.[0] < to) {
      const [start, end] = ranges[rangeIndex]
      if (end > old) kept.push([next + Math.max(start, old) - old, next + Math.min(end, to) - old])
      if (end > to) break
      rangeIndex++
    }
    next += to - old
    old = to
  }
  const result = body.replace(regex, (match, ...args) => {
    const groups = typeof args.at(-1) === 'object' ? args.pop() : undefined
    args.pop() // original document
    const index = args.pop()
    keep(index)
    old += match.length
    matchIndex++
    const value = replacement.replace(/\$([$&`']|[0-9]{1,2}|<[^>]*>)/g, (token, key) => {
      if (key === '$') return '$'
      if (key === '&') return match
      if (key === '`') return body.slice(0, index)
      if (key === "'") return body.slice(index + match.length)
      if (key[0] === '<') return groups ? groups[key.slice(1, -1)] ?? '' : token
      const capture = Number(key)
      if (capture > 0 && capture <= args.length) return args[capture - 1] ?? ''
      const firstDigit = Number(key[0])
      return key.length === 2 && firstDigit > 0 && firstDigit <= args.length ? (args[firstDigit - 1] ?? '') + key[1] : token
    })
    next += value.length
    return value
  })
  if (!matchIndex) return source
  keep(body.length)
  return encodeAiMarkdown(result, kept)
}

// Keep the editor's existing line-ending and whitespace policy. Project source
// offsets through that cleanup before writing the checksum and footer.
export function normalizeAiMarkdown(source) {
  const { body, ranges } = readAiMarkdown(source)
  if (!ranges.length) return body.replace(/\r\n/g, '\n').replace(/[ \t]+$/gm, '').trimEnd() + '\n'
  const removed = []
  let count = 0
  const clean = body.replace(/\r(?=\n)|[ \t]+(?=\r?$)/gm, (value, index) => {
    removed.push({ index, size: value.length, before: count })
    count += value.length
    return ''
  }).trimEnd()
  function map(offset) {
    let lo = 0, hi = removed.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (removed[mid].index < offset) lo = mid + 1
      else hi = mid
    }
    const item = removed[lo - 1]
    return Math.min(clean.length, item ? offset - item.before - Math.min(item.size, offset - item.index) : offset)
  }
  return encodeAiMarkdown(clean + '\n', ranges.map(([start, end]) => [map(start), map(end)]))
}
