<div align="center">

<img src="src-tauri/icons/icon.png" alt="Canonic" width="88" height="88" />

# Canonic

**A local-first Markdown writing app with Git history.**

Write notes, drafts, and specs as plain `.md` files in a folder you own. Save
checkpoints with real Git history, open the same files in any editor, and keep
AI optional — it stays off until you configure a provider.

[Quickstart](#quickstart) · [Docs](docs/HOWTO.md) · [Install](#install) · [Storage & privacy](docs/STORAGE.md) · [Help test the alpha](https://github.com/Canonical-AI/canonic/issues/100) · [Report a bug](https://github.com/Canonical-AI/canonic/issues)

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/Canonical-AI/canonic?label=release&color=orange)](https://github.com/Canonical-AI/canonic/releases/latest)
[![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey.svg)](#install)
[![Built with Rust + Tauri](https://img.shields.io/badge/built%20with-Rust%20%2B%20Tauri-dea584.svg)](https://tauri.app/)

</div>

***

## Why Canonic

Most writing tools give you one save button and no memory. The result is
`strategy-final-v3-APPROVED.md`, decisions buried in comment threads, and no way
to answer "what changed, and why?"

Canonic treats a **checkpoint as a commit**. Every document gets a history you
can read, diffs you can scan, and named versions you can return to. Underneath,
your workspace is an ordinary folder of Markdown files with an ordinary `.git`
directory — so `git log` works in a terminal, any editor can open the files, and
you can walk away with your work at any time.

## What you get

* **Plain Markdown, no lock-in.** Files stay readable in Obsidian, VS Code, or
  `cat`. Nothing is stored in a proprietary format or a database.
* **Checkpoints you choose.** Saving writes the file; committing snapshots it
  with a message. Your history records decisions, not keystrokes.
* **History, diffs, named versions.** A per-document commit log, parent-vs-commit
  diffs, and named versions like "approved by stakeholders".
* **Draft branches per document.** Fork a document, work on it, merge it back
  when it is ready — in workspaces Canonic created.
* **Works with existing repos.** Point Canonic at a folder that already has a
  `.git` directory and it adapts to that repo's branch model.
* **Review in the file.** Inline comments anchored to selected text, plus a
  temporary share link for reviewers on your network.
* **Writing surface.** GFM tables, Mermaid diagrams, wiki-links, slash menu,
  workspace search, find & replace across the workspace.
* **Optional AI.** Chat, ghost-text completion, and coding agents — all off or
  unconfigured until you set them up. See [AI is optional](#ai-is-optional).

## Quickstart

1. **Install** — run the [one-liner](#install) or grab an installer from
   [Releases](https://github.com/Canonical-AI/canonic/releases/latest).
2. **Open something to write in.**
   * No folder handy? Click **Try a demo** on the first-run screen. It opens a
     pre-filled sample workspace with simulated comments, needs no account or
     API key, and is thrown away when you exit.
   * Otherwise click **Open folder** and pick a folder — an empty one, a notes
     directory, or an existing Git repo. Canonic only reads `.md` files.
3. **Write, then checkpoint.** Save with `Cmd/Ctrl+S`. When the document is worth
   remembering, commit it with `Cmd/Ctrl+Shift+S` and a message. Open the
   **History** tab in the right panel to see the commit and its diff.

Four shortcuts that carry most of the workflow:

| Shortcut | Action |
| --- | --- |
| `Cmd/Ctrl+S` | Save the file to disk |
| `Cmd/Ctrl+Shift+S` | Commit a checkpoint |
| `Cmd/Ctrl+F` | Find in the current document |
| `Cmd/Ctrl+Shift+F` | Find & replace across the workspace |

Full walkthrough — branches, comments, sharing, settings, every shortcut:
**[docs/HOWTO.md](docs/HOWTO.md)**.

## Install

### One-liner (macOS and Linux)

```bash
curl -fsSL https://raw.githubusercontent.com/Canonical-AI/canonic/main/install.sh | sh
```

Detects your OS, architecture, and (on Linux) your distro, then downloads the
matching build:

* **macOS** (Apple Silicon) → `/Applications/canonic.app` from the universal `.dmg`
* **Linux** (glibc, x64 / arm64) → `~/.local/bin/canonic` (AppImage)
* **Arch / Alpine** (x64 / arm64) → Flatpak `ai.canonic.app`

To install a specific release, pass any tag from the
[Releases](https://github.com/Canonical-AI/canonic/releases) page:

```bash
curl -fsSL https://raw.githubusercontent.com/Canonical-AI/canonic/main/install.sh | sh -s -- --version TAG
```

### macOS (Homebrew)

```bash
brew tap Canonical-AI/tap
brew install --cask canonic
```

### Linux packages

**AppImage** (most glibc distros — Ubuntu, Fedora, …):

```bash
chmod +x canonic_*.AppImage
./canonic_*.AppImage
```

**Flatpak** (Arch, Alpine, postmarketOS, and any musl-libc distro):

```bash
flatpak remote-add --if-not-exists --user flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user canonic_*.flatpak
flatpak run ai.canonic.app
```

**Debian / Ubuntu** (`.deb`) and **Fedora / RHEL** (`.rpm`):

```bash
sudo apt install ./canonic_*.deb
sudo dnf install ./canonic_*.rpm
```

### Direct download

Take the build for your platform from
**[Releases → latest](https://github.com/Canonical-AI/canonic/releases/latest)**:

* **macOS** — `.dmg` (universal: Apple Silicon and Intel; the one-liner installer is only tested on Apple Silicon)
* **Windows** — `.exe` (x64)
* **Linux x64** — `.AppImage`, `.deb`, `.rpm`, `.flatpak`
* **Linux arm64** — `.AppImage`, `.deb`, `.rpm`, `.flatpak`

If macOS or Windows warns on first launch, allow the app in **System Settings →
Privacy & Security** (macOS) or via **More info → Run anyway** (Windows). This is
an alpha build; expect rough edges and file an issue when you hit one.

## Where your files live

| What | Where |
| --- | --- |
| Documents | The folder you opened — plain `.md` files |
| Checkpoint history | That folder's `.git` directory (a normal Git repo) |
| Named versions and per-document branches | `.canonic/` inside the workspace |
| App settings, provider keys, recent workspaces | `~/.config/canonic/config.json` and `workspaces.json` |
| Automatic backups | Off by default; when enabled, Git bundles in `.canonic-backups/` |

No account, no sync service, and no Canonic-hosted copy of your writing.
**[docs/STORAGE.md](docs/STORAGE.md)** covers exactly what is stored, what leaves
your machine (and when), how sharing works, and how to remove everything.

## AI is optional

Canonic is a writing app first. Every AI feature is inert until you configure it,
and none of it is required for writing, checkpoints, history, or comments.

* **No AI traffic by default.** No API key is bundled, there is no Canonic
  backend, and AI features send nothing until you configure a provider. (The only
  default network call is the update check against GitHub — see
  [storage & privacy](docs/STORAGE.md).)
* **Chat and ghost text use your own provider key.** Requests go from the app
  directly to the provider you configure (OpenRouter by default; OpenAI, Mistral,
  Groq, DeepSeek, or a custom OpenAI-compatible base URL). Ghost-text completion
  is disabled until you turn it on in Settings.
* **Coding agents are bring-your-own-CLI.** The Implementation panel runs
  `claude`, `codex`, `gemini`, `opencode`, or `pi` in an embedded terminal if you
  already have it installed. Canonic exposes its workspace through a local MCP
  server bound to `127.0.0.1` with a per-launch token.
* **You can turn tools off.** Settings → AI Capabilities toggles workspace
  indexing, doc reading, web search, comment posting, and edit suggestions per
  tool.

<details>
<summary><b>Recorded demo: a document, then the optional Implementation panel (28s)</b></summary>

<br />

![A short recording of Canonic: a spec document open in the editor, then a Claude Code session started from the Implementation panel](docs/canonic-demo.gif)

This recording shows the editor and the optional coding-agent panel. The writing
and Git workflow above needs none of it.

</details>

## Canonic Skill

**[canonic-skill](https://github.com/Canonical-AI/canonic-skill)** is a separate,
optional companion repo: an agent CLI extension that hands a Markdown document to
Canonic, waits for you to review or edit it, then resumes with your edits as the
source of truth.

```bash
# Claude Code
npx skills add Canonical-AI/canonic-skill --local

# Gemini CLI
gemini extensions install https://github.com/Canonical-AI/canonic-skill --auto-update
```

Other agents: see [canonic-skill/INSTALL.md](https://github.com/Canonical-AI/canonic-skill/blob/main/INSTALL.md).
A common pattern is a `.docs` folder in a code repo (`/canonic init .docs/`).

## What Canonic is not

Being explicit saves everyone time:

* **Not an Obsidian plugin.** There is no Obsidian plugin, and Canonic does not
  run inside Obsidian. It is a standalone desktop app that happens to read the
  same Markdown files.
* **No Notion import.** There is no Notion importer, converter, or sync. You
  point Canonic at a folder of Markdown; bringing existing Notion pages over is
  on you.
* **Not a cloud service.** No account, no hosted workspace, no background sync.
  Sharing is a temporary link served from your machine on your local network.
* **Not real-time collaboration.** No multiplayer cursors or live co-editing;
  review happens asynchronously through checkpoints, diffs, and comments.
* **Not a project tracker.** No assignees, sprints, or due dates.

## Build from source

Requirements:

* **Node 20+** and `npm`
* **Rust stable** with [Tauri's platform prerequisites](https://tauri.app/start/prerequisites/)

```bash
git clone https://github.com/Canonical-AI/canonic.git
cd canonic
npm install
npm run dev     # Tauri dev server with hot reload
npm run build   # production bundle in src-tauri/target/release/bundle/
npm test        # vitest unit + integration tests
```

### Contributing

Read **[docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)** first — it covers coding
standards, commit style, the spec-driven rule, the demo-mode rule, and how the
PR test matrix and release pipeline work.

Quick rules:

* Target the **`dev`** branch in pull requests, never `main`.
* Run `npm test` before pushing; all tests must pass.
* Every new feature gets a Given / When / Then spec in
  [docs/specs/REQUIREMENTS.md](docs/specs/REQUIREMENTS.md).
* Every new feature must also work in demo mode (`src/demo/config.json`).
* Docs-only and CI-only PRs should carry the `no-release` label so merging does
  not cut a release.

## Tech stack

| Layer | Technology |
| --- | --- |
| Editor | [Milkdown](https://milkdown.dev/) (ProseMirror) with a WYSIWYG Markdown schema |
| UI | [Vue 3](https://vuejs.org/) + [Vite](https://vitejs.dev/), [Pinia](https://pinia.vuejs.org/) |
| Desktop shell | [Tauri](https://tauri.app/) (Rust) |
| Version control | [isomorphic-git](https://isomorphic-git.org/) — real Git objects, no CLI required |
| Search | [FlexSearch](https://github.com/nextapps-de/flexsearch) |
| AI (optional) | Any OpenAI-compatible provider via OpenRouter, OpenAI, Mistral, Groq, DeepSeek, or a custom base URL |

## A closer look

![Canonic with a spec document open: workspace tree on the left, Markdown editor with a GFM table in the centre](docs/screenshot.png)

## Support

Canonic is free and open source (MIT). If it is useful to you:

<a href="https://buymeacoffee.com/johnjazzi"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00.svg?logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee" /></a>

## License

MIT — see [LICENSE](LICENSE).

***

<div align="center">

Built with care for people who think before they build.

</div>
