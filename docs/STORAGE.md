# Storage, network, and privacy

What Canonic writes to disk, what leaves your machine, and how to remove it.
Everything here describes the current alpha; if the app and this page disagree,
the app wins and the page needs a fix — please open an issue.

**Short version:** your documents are ordinary Markdown files in a folder you
choose. There is no Canonic account, no Canonic-hosted copy of your writing, and
no analytics. The only outbound traffic is the provider you configure for AI
(only when you use AI) and the update check against GitHub.

## Where things are stored

### Your workspace

A workspace is a folder you pick. Canonic reads and writes `.md` files in it and
shows nothing else.

| Path | Contents |
| --- | --- |
| `<workspace>/**/*.md` | Your documents, plain UTF-8 Markdown |
| `<workspace>/.git/` | Checkpoint history — a normal Git repository |
| `<workspace>/.canonic/versions.json` | Named versions (labels pointing at commits) |
| `<workspace>/.canonic/doc-branches.json` | Per-document draft branches |
| `<workspace>/.canonic/sessions.json` | Local agent session history |
| `<workspace>/.canonic/backup.json` | Per-workspace backup override, if you set one |
| `<workspace>/.canonic-backups/*.bundle` | Automatic backups, if enabled |

Checkpoints are real Git commits, made per document: Canonic stages the file you
are committing, not the whole tree. Because it is a real repo, `git log`,
`git diff`, `git checkout`, and any other Git tool work on your history. Deleting
`.canonic/` loses named versions and session history, not your documents or their
commits.

If you open a folder that already contains a `.git` directory, Canonic uses that
repository and its branches instead of creating per-document branches.

### Application data

| Path | Contents |
| --- | --- |
| `~/.config/canonic/config.json` | Settings, provider list, **API keys in plaintext**, backup settings |
| `~/.config/canonic/workspaces.json` | Recent workspace paths (up to 8) |
| `~/.config/canonic/comments/` | Peer comments queued locally while a peer is offline |

On Windows the same files live under `%USERPROFILE%\.config\canonic\`. Set
`CANONIC_CONFIG_DIR` to relocate the whole config directory — useful for portable
setups or for keeping keys off a synced home directory.

`config.json` is not encrypted. Its permissions are your OS defaults, and it
contains whatever provider keys you entered, so:

* Keep it out of any folder you sync or back up publicly.
* Prefer a provider key scoped to that provider over a shared master key.
* On macOS/Linux, `chmod 600 ~/.config/canonic/config.json` restricts it to your
  user account. **File → Open Config File** opens it for editing; **Reload Config**
  re-reads it without a restart.

### Backups

Automatic backup is **off by default**. When you enable it, Canonic writes a Git
bundle (`canonic-backup-<timestamp>.bundle`) — a single file containing the
workspace's full history — every 30 minutes by default, keeping the most recent
20. The default location is `.canonic-backups/` inside the workspace; you can set
a different path globally (Settings → Backup) or per workspace (`.canonic/backup.json`).

Bundles are complete copies of your history. If a bundle sits on a synced drive
or a shared machine, treat it exactly like the workspace itself.

## What leaves your machine

| Destination | When | What is sent |
| --- | --- | --- |
| Your AI provider (OpenRouter by default, or OpenAI / Mistral / Groq / DeepSeek / a custom base URL) | Only when you send a chat message or accept a completion request | The prompt: your message, the document context the assistant is given, and your API key as a bearer token |
| `github.com` | Update check when you open a workspace (on by default), and when you ask it to check | Standard HTTPS request for `releases/latest/download/latest.json` |
| Peers on your local network | Only while you have a share session running | The shared documents, comments, and the share token in the URL |

There is no Canonic analytics SDK, crash reporter, or telemetry endpoint. The
app's telemetry command is a no-op in the current build, and telemetry is off in
the default config.

### AI requests

Canonic has no AI proxy or backend. Requests go from your machine directly to the
provider base URL you configured, authenticated with the key you stored. Nothing
is sent until you use an AI feature:

* **Chat** requires a configured provider key. With no key, the panel reports that
  no key is configured and sends nothing.
* **Ghost-text completion** is disabled by default (`completion.enabled: false`)
  and needs a provider and model selected before it runs.
* **Coding agents** run your own CLI. They see your workspace through a local MCP
  server, described below.

Settings → AI Capabilities lets you disable individual tools (workspace indexing,
document reading, file listing, web search, comment posting, edit suggestions),
which limits what the assistant can do with your files.

### The local MCP server (coding agents)

When you start an agent session, Canonic runs an MCP server bound to `127.0.0.1`
on a random port with a token minted for that launch. It is not reachable from
other machines, it refuses requests carrying a non-localhost `Origin`, and it
stops when the app exits.

Canonic also writes its MCP entry into the agent's own config so the agent can
find the server:

| Agent | Config file |
| --- | --- |
| Claude Code | `~/.claude.json` |
| Gemini CLI | `~/.gemini/settings.json` |
| Codex | `~/.codex/config.toml` |
| OpenCode | `~/.config/opencode/opencode.json` |
| Pi | `~/.pi/agent/mcp.json` |

Those edits are made to files outside Canonic's own config directory. If you
would rather manage them yourself, remove the `canonic` entry from the agent's
config.

### Sharing

Sharing is off by default, opt-in per session, and local to your network. You can
also turn on auto-share in Settings, which re-opens the same share when a
workspace is opened again.

* Clicking **Share** starts a small HTTP server bound to all interfaces
  (`0.0.0.0`) on a random high port in the 13800–23799 range, and announces the
  session over mDNS (`_canonic._tcp`) so peers on the same network can find it.
* Every request must carry the session token embedded in the link. Wrong or
  missing token → `403`.
* Scope is limited to what you chose: one file, one directory, or the workspace.
  Paths listed under Settings → Sharing → excluded paths are never served.
* **Stop sharing** shuts the server down and invalidates the link immediately.
* Anyone who has the link *and* can reach your machine on the network can read the
  shared documents (and comment, if you granted comment access). Share on networks
  you trust, and stop the session when the review is done.

There is no internet relay or tunnel in the current build: sharing works between
machines that can route to each other directly.

## Removing your data

1. **Remove the app data:** Settings → Danger Zone shows the uninstall command
   (`rm -rf ~/.config/canonic`), which removes settings, provider keys, recent
   workspace paths, and queued comments. You can also delete that folder by hand.
2. **Remove a workspace:** delete the folder. Your documents and their Git history
   live there, not in the app.
3. **Remove agent integration:** delete the `canonic` entry from the agent config
   files listed above.
4. **Remove the app itself:** drag it to the Trash (macOS), or use your package
   manager / delete the AppImage (Linux), or Add/Remove Programs (Windows).

## Limits worth knowing

* **No encryption at rest.** Documents, config, and backups are plain files.
  Disk encryption (FileVault, BitLocker, LUKS) and normal file permissions are
  your protection.
* **History is durable.** Deleting text in a document does not erase earlier
  commits, and neither does deleting a branch — the objects remain in `.git`
  until the repository is rewritten or recreated. Treat a committed secret as
  exposed.
* **Peer comments are stored locally.** Comments you write while a peer is
  offline queue under `~/.config/canonic/comments/` and are delivered when the
  peer is reachable again.
* **The demo workspace is throwaway.** **Try a demo** builds a temporary
  workspace from bundled sample content and removes it when you exit; nothing you
  write there is meant to be kept.
