import { expect, it } from 'vitest'
import { isTrailingBlankOnly } from '../../src/utils/editor-content.js'

it('treats the synthetic trailing paragraph as normalization, not an edit', () => {
  expect(isTrailingBlankOnly('# Lifecycle\n', '# Lifecycle\n\n')).toBe(true)
  expect(isTrailingBlankOnly('# Lifecycle', '# Lifecycle\n\n')).toBe(true)
  expect(isTrailingBlankOnly('', '\n')).toBe(true)
})

it('keeps real content changes dirty', () => {
  expect(isTrailingBlankOnly('# Lifecycle\n', '# Lifecycle\n\nBody\n')).toBe(false)
  expect(isTrailingBlankOnly('# Lifecycle\n\nBody\n', '# Lifecycle\n\nBody!\n')).toBe(false)
  // Blank lines between blocks are content, not trailing normalization.
  expect(isTrailingBlankOnly('# A\n\nB\n', '# A\n\n\nB\n')).toBe(false)
  // Removing a trailing block is an edit.
  expect(isTrailingBlankOnly('# A\n\nB\n', '# A\n')).toBe(false)
})
