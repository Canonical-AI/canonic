// Prepare an isolated Git workspace for the desktop save/reopen smoke test.
import { mkdtemp, readFile, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { execFileSync } from 'node:child_process'
import assert from 'node:assert/strict'

const [action, folder] = process.argv.slice(2)
const seed = '# Editor smoke\n\nOriginal paragraph.\n'
const updated = seed + '\nDesktop save verified.\n'
const neighbor = '# Neighbor\n\nThis document must not change.\n'
const git = (root, ...args) => execFileSync('git', ['-C', root, ...args], { encoding: 'utf8' })
if (action === 'init' && !folder) {
  const root = await mkdtemp(join(tmpdir(), 'canonic-editor-smoke-'))
  await writeFile(join(root, 'Review.md'), seed)
  await writeFile(join(root, 'Neighbor.md'), neighbor)
  git(root, 'init', '-q')
  git(root, 'add', '--', 'Review.md', 'Neighbor.md')
  git(root, '-c', 'user.name=Canonic QA', '-c', 'user.email=qa@example.invalid', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Seed editor smoke workspace')
  console.log(root)
} else if (action === 'verify' && folder) {
  const root = resolve(folder)
  assert.equal(await readFile(join(root, 'Review.md'), 'utf8'), updated, 'Review.md must contain the saved paragraph exactly once')
  assert.equal(await readFile(join(root, 'Neighbor.md'), 'utf8'), neighbor, 'Neighbor.md must remain unchanged')
  console.log('PASS: saved Markdown and untouched neighbor match on disk.')
} else {
  console.error('Usage: node scripts/editor-smoke.mjs init | verify <workspace>')
  process.exitCode = 2
}
