# Canonic functional coverage

**What can we trust?** The running Linux desktop app passed five journeys covering open, save/restart, and recovery from conflicting edits. That is strong evidence for document persistence and conflict handling, **not** for the whole editor.

## 1. Manage my documents (CRUD)

| User action | Tested in the running desktop app? | What the evidence actually covers |
|---|---|---|
| **Create** a new document | **No** | Store tests create and list a file through a mocked backend. A mounted wiki-link test creates and opens a linked document. The desktop tests start with files already on disk; they do not click **New document**. |
| **Read** an existing document | **Yes** | Open a seeded document from the workspace, see its original text, and verify Save is disabled before editing. Reopen after restart and read the saved text. |
| **Update** and save | **Yes** | Type a new paragraph, see Unsaved, save, then quit and reopen. Compare exact Markdown bytes, verify the neighboring document is unchanged, and verify Save did not create a Git checkpoint. Rename is tested at the store level, not in this desktop journey. |
| **Delete** and recover | **No** | A test calls `files.delete` on the **mock** backend. It does not prove that deleting from the UI moves a real file to Trash, that Cancel preserves it, or that Restore brings its contents back. |

## 2. Write and revise

| User action | Strongest evidence | Still unproven in the running app |
|---|---|---|
| Type ordinary text and start a paragraph | **Desktop:** first edit becomes dirty; paragraph separation persists across save and restart. | Replace a text selection, paste multiline text, and preserve blank lines through another save. |
| Find text, replace it, undo and redo | **Editor view:** matches highlight, replacement changes the paragraph, undo/redo updates matches. | Drive the visible controls and shortcuts; save and reopen the result. |
| Insert and follow wiki-links | **Mounted editor:** insert via picker, round-trip Markdown, navigate; read-only links cannot create a file. | Navigate in the packaged app and reopen the saved document. |
| Apply formatting, edit tables, paste images, add comments | **Partial:** image storage, comment anchors and slash-command logic have lower-layer tests. | Use the toolbar, edit table cells, paste an image, or attach a comment to a selection and verify the result after reopening. |
| Keep a draft when another tool edits the file | **Desktop:** reload the correct document without losing another tab’s draft; verify both reference-pane conflict choices against disk. | Quit with an unresolved conflict and recover the draft after restart. |

**Highest-value missing journey:** click **New document**, name it, write and save it, reopen it, send it to Trash, then restore it. Verify the sidebar and actual file contents at each step. This closes the missing Create and Delete evidence in one user workflow.

**Outside the core:** setup, agent sessions, sharing, backup and updates have component, store or Rust coverage. These results do not establish two-device sharing, a real backup restore, or an installed-app update.

**Results snapshot:** PR #103, revision `b4bbec5`. **5 desktop journeys**, **30 native Rust tests**, **359 JavaScript tests in 32 files** passed. The JavaScript suite ran on four platforms; those are repeat runs of the same cases. [Desktop results](https://github.com/Canonical-AI/canonic/actions/runs/47140765510) · [Rust and JavaScript results](https://github.com/Canonical-AI/canonic/actions/runs/47140765712).

## Evidence by test layer

<details>
<summary><strong>Desktop — what each of the five journeys actually checked</strong></summary>

| Journey | Passing assertions |
|---|---|
| Open | Seeded workspace opens; selected document renders its original text; Save is disabled until edited. |
| Save and restart | Type, see Unsaved, save, verify exact Markdown bytes and untouched neighbor; Git commit count stays unchanged. Relaunch, reopen, see edit once and no dirty indicator. |
| Wrong-file reload | Edit A, rewrite A externally, switch to B and type. Opening A’s notice preserves both drafts. Reload A; return to B and save its intact draft. Compare bytes of both files. |
| Conflict: Keep | Edit the reference pane and rewrite its file externally. Past autosave, local draft remains visible and external bytes remain on disk. Keep writes the local version without modifying the neighbor or adding a Git commit. |
| Conflict: Reload | Same conflict; Reload displays the external version, discards the local edit, and does not rewrite the file. Neighbor and commit count unchanged. |

</details>

<details>
<summary><strong>Native backend — 30 passing tests</strong></summary>

- `commands::tests::safe_join_allows_nested_relative`
- `commands::tests::safe_join_blocks_absolute`
- `commands::tests::safe_join_blocks_parent_traversal`
- `commands::tests::sanitize_path_handles_empty_and_dot`
- `commands::tests::take_utf8_carries_split_codepoint`
- `commands::tests::take_utf8_emits_valid_prefix_and_carries_tail`
- `commands::tests::take_utf8_passes_clean_ascii`
- `diff::tests::count_diff_basic`
- `diff::tests::generate_diff_marks_changes`
- `diff::tests::large_input_falls_back_to_coarse`
- `discovery::tests::browse_and_list`
- `discovery::tests::self_discovery`
- `mcp::tests::epoch_to_iso_known_value`
- `mcp::tests::is_authorized_denies_when_server_not_started`
- `mcp::tests::normalize_lexical_resolves_dot_and_dotdot`
- `mcp::tests::presented_token_parses_bearer_header`
- `mcp::tests::presented_token_prefers_nonempty_query`
- `mcp::tests::resolve_path_requires_open_workspace`
- `server::tests::choose_lan_ip_falls_back_to_vpn_when_no_physical`
- `server::tests::choose_lan_ip_none_when_empty`
- `server::tests::choose_lan_ip_prefers_physical_private_over_vpn`
- `server::tests::choose_lan_ip_skips_bridge_and_awdl`
- `server::tests::embedded_comment_text_cannot_break_out_of_script`
- `server::tests::escape_html_escapes_metacharacters`
- `server::tests::merge_incoming_comments_appends_reply_and_dedupes`
- `server::tests::render_doc_page_comment_enabled_has_widget`
- `server::tests::render_doc_page_strips_active_content`
- `server::tests::share_covers_directory_scope_is_prefix`
- `server::tests::share_covers_file_scope_is_exact`
- `server::tests::share_covers_workspace_respects_exclusions`

</details>

<details>
<summary><strong>JavaScript — browse 32 suites, then expand individual cases</strong></summary>

These case names come from a serial reporter run with the same frontend source, tests and configuration as the hosted revision. Store and mocked-bridge tests are not desktop evidence.

<details>
<summary>integration/agent-session.test.js — 23 passed</summary>

- agent session store agentSession is null initially
- agent session store startAgentSession() sets agentSession and opens file
- agent session store cancelAgentSession() clears agentSession and calls IPC cancel
- agent session store submitAgentAction() calls IPC submit with content and clears session
- agent session store addAgentComment() adds comment with isAgent:true to comments array
- agent session store actionPickerOpen defaults to false
- agent session store openActionPicker() sets actionPickerOpen to true
- agent session store closeActionPicker() sets actionPickerOpen to false
- agent session store onSessionDone callback clears agentSession
- agent session store onSessionCancel callback clears agentSession
- agent session store addAgentComment() ignores comments for non-current file
- agent session store cancelAgentSession() also resets actionPickerOpen
- agent session store submitAgentAction() resets actionPickerOpen
- agent session store cancelAgentSession() does nothing when no session active
- agent session store agentActivity is null initially
- agent session store onActivity callback sets agentActivity from activityType
- agent session store onActivity callback uses custom label when provided
- agent session store onComment sets agentActivity to writing_comment
- agent session store startAgentSession() clears previous agentActivity
- agent session store onSessionDone clears agentActivity
- agent session store onSessionCancel clears agentActivity
- agent session store resolves workspace from recentWorkspaces when file is absolute and wsParam missing
- agent session store opens file under current workspace when wsParam matches existing workspacePath

</details>

<details>
<summary>integration/ai-agent.test.js — 12 passed</summary>

- ai-agent IPC bridge chat() is invoked with messages, system prompt, model, and apiKey
- ai-agent IPC bridge onChunk() accumulates streamed text
- ai-agent IPC bridge onDone() fires after stream completes
- ai-agent IPC bridge onError() fires with error message
- ai-agent IPC bridge removeListeners() is called before each new chat request
- ai-agent IPC bridge streaming response rebuilds full message from chunks
- ai-agent toolbox read_document tool: files.read() is available for tool-use responses
- ai-agent toolbox read_document returns null for missing files without throwing
- ai-agent toolbox agent can post a comment via store.addComment()
- ai-agent toolbox agent comment persists as plain JSON over IPC
- ai-agent toolbox no API key produces a graceful error response
- ai-agent toolbox search.query is available for web-search-style document queries

</details>

<details>
<summary>integration/ai-control.test.js — 42 passed</summary>

- AI Control store agent configuration agentPresets starts empty
- AI Control store agent configuration loadAgentPresets populates presets from IPC
- AI Control store agent configuration loadConfiguredAgents populates configured agents from presets + custom
- AI Control store agent configuration addCustomAgent adds to configuredAgents
- AI Control store agent configuration removeCustomAgent removes from configuredAgents
- AI Control store agent configuration setActiveAgent switches active agent and resets session
- AI Control store flavor and target setActiveFlavor changes flavor
- AI Control store flavor and target setTargetDir updates target directory
- AI Control store flavor and target pickTargetDirectory opens picker and sets dir
- AI Control store session control startControlSession creates session and sets running status
- AI Control store session control startControlSession adds context injection messages
- AI Control store session control startControlSession sets error status on failure
- AI Control store session control startControlSession surfaces install hint when CLI not installed
- AI Control store session control handleControlStdout appends to stream buffer
- AI Control store session control handleControlStdout ignores wrong session
- AI Control store session control handleControlExit finalizes message and sets ended status
- AI Control store session control handleControlError sets error status
- AI Control store session control stopControlSession calls IPC stop
- AI Control store session control openInTerminal calls IPC with session info
- AI Control store session control openInTerminal passes the captured agent session id for exact resume
- AI Control store session control sendControlMessage on a running session writes to stdin (no resume)
- AI Control store session control sendControlMessage on an exited single-shot session resumes, keeping the thread
- AI Control store session control sendControlMessage errors (no fresh spawn) when no resumable id was captured
- AI Control store structured output parsing parses Claude stream-json: session id, assistant text, tool_use, real tokens
- AI Control store structured output parsing Claude result event reports final usage without duplicating streamed text
- AI Control store structured output parsing parses Codex JSONL agent_message and token_count
- AI Control store structured output parsing parses Pi schema: skips streaming deltas, captures model + final text + real tokens
- AI Control store structured output parsing surfaces Pi tool_execution events as tool-call + result, skips updates
- AI Control store structured output parsing does not double a tool call that appears in both tool_execution_start and message_end
- AI Control store structured output parsing parses Gemini single-JSON output: response text + summed new tokens, no raw dump
- AI Control store structured output parsing parses OpenCode --format json: text parts, tool_use, session id + tokens
- AI Control store structured output parsing reassembles a JSONL event split across two stdout chunks
- AI Control store structured output parsing falls back to char estimate when no usage is reported
- AI Control store inline context injection (Pi) injects workspace + files + comments inline and skips the MCP tool hint
- AI Control store inline context injection (Pi) does not auto-register the MCP server for inject-context agents
- AI Control store session history loadControlHistory reads from IPC
- AI Control store session history deleteControlHistoryEntry removes from IPC and local state
- AI Control store MCP registration checkMcpRegistration returns IPC result
- AI Control store MCP registration registerMcp calls IPC with agentId and port
- AI Control store MCP registration optOutMcp calls IPC
- AI Control store demo mode demo mode loads configured agents and history
- AI Control store demo mode disableDemoMode clears AI control state

</details>

<details>
<summary>integration/auto-update.test.js — 15 passed</summary>

- auto-update store downloadUpdate simulates progress to ready in demo mode without IPC
- auto-update store installUpdate clears the prompt and greets in demo mode without IPC
- auto-update store downloadUpdate invokes the IPC download in live mode
- auto-update store installUpdate invokes the IPC install in live mode and stashes the target version
- auto-update store dismissUpdateNotice hides the persistent sidebar widget
- auto-update store releaseNotesUrl points at the GitHub tag for the pending update
- auto-update store releaseNotesUrl prefers the just-updated version after a restart
- auto-update store openReleaseNotes opens the release URL via the bridge
- auto-update store checkRecentlyUpdated greets when the running version matches the stashed target
- auto-update store checkRecentlyUpdated does not greet if the update did not land, and clears the marker
- auto-update store checkRecentlyUpdated is a no-op when no update was pending
- auto-update store applyUpdateInfo marks a critical update mandatory with advisory
- auto-update store applyUpdateInfo leaves a normal update non-mandatory
- auto-update store updateMandatory/advisoryUrl clear when the update info is cleared
- auto-update store openAdvisory opens the advisory URL via the bridge

</details>

<details>
<summary>integration/backup.test.js — 17 passed</summary>

- backup store loadBackupConfig populates backupConfig from backend
- backup store loadBackupConfig in demo mode uses defaults + demo history
- backup store saveBackupConfig calls backend and updates local state
- backup store runBackup executes and updates lastRun + history
- backup store runBackup in demo mode simulates backup without IPC
- backup store runBackup skipped returns without updating
- backup store loadBackupHistory fetches from backend
- backup store restoreBackup calls backend and returns branch
- backup store restoreBackup in demo mode returns success without IPC
- backup store deleteBackup removes from list and calls backend
- backup store deleteBackup in demo mode removes from list without IPC
- backup store onCompleted listener updates lastRun
- backup store loadWorkspaceBackupConfig detects workspace override
- backup store loadWorkspaceBackupConfig with no override leaves global path
- backup store saveWorkspaceBackupConfig sets override
- backup store saveWorkspaceBackupConfig clears override
- backup store loadBackupConfig in demo mode resets hasWorkspaceOverride

</details>

<details>
<summary>integration/browser-comments.test.js — 7 passed</summary>

- browser comments — in-app ingest, replies, version stamping registers a comments:received listener on setup
- browser comments — in-app ingest, replies, version stamping reloads comments when a comment arrives for the open file
- browser comments — in-app ingest, replies, version stamping ignores comments for a different file
- browser comments — in-app ingest, replies, version stamping addReply appends a one-level reply and persists
- browser comments — in-app ingest, replies, version stamping addReply on a missing comment is a no-op
- browser comments — in-app ingest, replies, version stamping addComment stamps the current commit oid for version filtering
- browser comments — in-app ingest, replies, version stamping addComment keeps an explicit commitOid

</details>

<details>
<summary>integration/comments.test.js — 13 passed</summary>

- comments store addComment() adds to store and persists via IPC
- comments store resolveComment() marks comment resolved and persists
- comments store deleteComment() removes comment and persists
- comments store deleteAgentComments() removes only agent comments and persists
- comments store deleteAgentComments() returns 0 and skips persist when no agent comments
- comments store confirm() opens dialog state and resolves true when confirmed
- comments store confirm() resolves false when cancelled
- comments store confirm() reopened while pending cancels prior request
- comments store loadComments() reads from IPC and populates store
- comments store setStaleCommentIds() stores ids the editor reports as stale
- comments store setStaleCommentIds(null) clears the set
- comments store loadComments() clears stale flags from the previous doc
- comments store persisted data is serializable plain JSON (no Proxy)

</details>

<details>
<summary>integration/demo-cleanup.test.js — 3 passed</summary>

- demo workspace cleanup registers the demo dir with main when demo mode loads
- demo workspace cleanup cleans up the demo dir when leaving demo mode
- demo workspace cleanup does not call cleanup when demo mode was never active

</details>

<details>
<summary>integration/directories.test.js — 8 passed</summary>

- directory CRUD mkdir creates directory on disk
- directory CRUD mkdir creates .gitkeep so empty directory is tracked
- directory CRUD can create a file inside a directory
- directory CRUD newDoc inside a directory uses correct path
- directory CRUD createFile() with a path creates the parent folder
- directory CRUD renameFile() works for nested paths
- directory CRUD list returns files from nested directory
- directory CRUD delete removes file from nested directory

</details>

<details>
<summary>integration/documents.test.js — 13 passed</summary>

- document CRUD createFile() creates a new md file and opens it
- document CRUD createFile() appears in file list
- document CRUD openFile() loads content into store
- document CRUD openFile() indexes content for search
- document CRUD openFile() loads associated comments
- document CRUD saveFile() writes content and clears dirty flag
- document CRUD preserves newer edits when a slow save finishes (switch tab: false)
- document CRUD preserves newer edits when a slow save finishes (switch tab: true)
- document CRUD commitFile() commits the current file and reloads log
- document CRUD renameFile() moves content to new path and updates currentFile
- document CRUD delete via files.delete removes file from mock store
- document CRUD createBranch() creates branch and refreshes
- document CRUD checkoutBranch() switches branch and reloads file

</details>

<details>
<summary>integration/editor-find-view.test.js — 1 passed</summary>

- moves the visible search highlight and refreshes matches after replacing, undoing and redoing

</details>

<details>
<summary>integration/editor-tabs.test.js — 12 passed</summary>

- editor tabs default tabs enabled and positioned at bottom
- editor tabs opening files appends tabs in open order
- editor tabs re-opening an already-tabbed file does not duplicate it
- editor tabs closeTab() removes a non-active tab without changing active doc
- editor tabs closeTab() on active tab activates the next neighbor
- editor tabs closeTab() on active tab with no right neighbor activates previous
- editor tabs closeTab() on the only tab clears active doc
- editor tabs closing a tab keeps unsaved edits buffered for re-open
- editor tabs renameFile() rewrites the tab path in place
- editor tabs deleteFile() drops the tab
- editor tabs openWorkspace() clears tabs
- editor tabs config tabsEnabled=false disables tabs in the store

</details>

<details>
<summary>integration/external-change-sync.test.js — 18 passed</summary>

- external change sync (primary editor) reloads a clean doc on files:index-update and remounts the editor
- external change sync (primary editor) reloads a clean doc on git:branch-updated (checkout/merge)
- external change sync (primary editor) reloads a doc the agent just saved before a branch-only update
- external change sync (primary editor) preserves a dirty buffer and shows the notice on index updates
- external change sync (primary editor) preserves a dirty buffer during a branch update
- external change sync (primary editor) does not nag when a dirty buffer already matches disk
- external change sync (primary editor) RACE: switching tabs during the read never writes A's content into B
- external change sync (primary editor) RACE: typing during the read wins over the disk result
- external change sync (primary editor) RACE: a save invalidates a watcher read that started before it
- external change sync (primary editor) RACE: an agent doc update invalidates the watcher read in flight
- external change sync (primary editor) applies a doc:external-update to the active doc and clears its notice
- external change sync (primary editor) ignores a doc:external-update that targets another document
- external change sync (primary editor) reloadCurrentFromDisk reloads the notice's own file and clears dirty state + buffer
- external change sync (primary editor) reloadCurrentFromDisk never reloads another doc's bytes into the tab the user switched to
- external change sync (primary editor) reloadCurrentFromDisk aborts when the user types while the reload read is pending
- external change sync (primary editor) ExternalChangeToast names the changed file and reloads it when it is active
- external change sync (primary editor) ExternalChangeToast offers Open instead of Reload when the notice is for another doc
- external change sync (primary editor) ExternalChangeToast auto-dismisses after 8s and clears the timer on unmount

</details>

<details>
<summary>integration/file-tree-navigation.test.js — 29 passed</summary>

- file tree keyboard navigation flatVisibleTree lists only root-level items when all directories are collapsed
- file tree keyboard navigation flatVisibleTree shows children when a directory is expanded
- file tree keyboard navigation flatVisibleTree shows deeply nested children when both parent and child are expanded
- file tree keyboard navigation focusTree / blurTree focusTree sets treeFocused and resets focusIndex to 0
- file tree keyboard navigation focusTree / blurTree blurTree clears treeFocused
- file tree keyboard navigation navigateTree moves down the list
- file tree keyboard navigation navigateTree wraps around at the bottom
- file tree keyboard navigation navigateTree moves up the list
- file tree keyboard navigation navigateTree wraps around at the top
- file tree keyboard navigation leftOnTree collapses an expanded directory
- file tree keyboard navigation leftOnTree moves focus to parent for a file inside a folder
- file tree keyboard navigation leftOnTree stays at root when left is pressed on a root-level file
- file tree keyboard navigation rightOnTree expands a collapsed directory
- file tree keyboard navigation rightOnTree moves to the first child of an already expanded directory
- file tree keyboard navigation rightOnTree opens a file when right is pressed on a file
- file tree keyboard navigation openFocused toggles a directory when focused
- file tree keyboard navigation openFocused opens a file when focused
- file tree keyboard navigation treeFilterMatches returns empty when filter text is empty
- file tree keyboard navigation treeFilterMatches finds matching files by name (case-insensitive)
- file tree keyboard navigation treeFilterMatches finds matching directories by name
- file tree keyboard navigation treeFilterMatches caps results at 5
- file tree keyboard navigation treeFilterMatches searches nested directories
- file tree keyboard navigation treeFilterMatches resets focusIndex on filter change
- file tree keyboard navigation navigateToPath expands ancestor directories and focuses the target
- file tree keyboard navigation navigateToPath focuses a root-level item without expanding anything
- file tree keyboard navigation navigateToPath falls back to index 0 when target does not exist
- file tree keyboard navigation trashFocused / undoLastTrash trashFocused removes a file and pushes to undo stack
- file tree keyboard navigation trashFocused / undoLastTrash undoLastTrash pops the stack
- file tree keyboard navigation trashFocused / undoLastTrash undoLastTrash is a no-op when stack is empty

</details>

<details>
<summary>integration/find-replace.test.js — 13 passed</summary>

- workspace find/replace searchViewOpen defaults to false
- workspace find/replace openWorkspaceSearchResult closes searchViewOpen
- workspace find/replace openFile closes searchViewOpen
- workspace find/replace wsSearch slice exists with defaults
- workspace find/replace runWorkspaceSearch calls IPC and stores results
- workspace find/replace empty query does not call IPC
- workspace find/replace replaceAll dirties open file
- workspace find/replace replaceAll on closed file writes to unsavedBuffer
- workspace find/replace replaceAll skips cross-branch matches
- workspace find/replace demo mode runWorkspaceSearch uses in-memory files
- workspace find/replace demo mode replaceAll is read-only
- find keybindings config defaults include find shortcuts
- find keybindings custom hotkeys from config override defaults

</details>

<details>
<summary>integration/images.test.js — 10 passed</summary>

- image assets saveAsset() writes binary to assets/ dir and returns canonic-asset URL
- image assets saveAsset() normalises jpeg extension to jpg
- image assets saveAsset() returns null when not in a workspace
- image assets saveAsset() returns null and skips write in demo mode
- image assets saveAsset() returns null when IPC write fails
- image assets maybeDeleteAsset() deletes asset file when not tracked in git
- image assets maybeDeleteAsset() keeps asset when tracked in git
- image assets maybeDeleteAsset() no-ops in demo mode
- image assets maybeDeleteAsset() no-ops when no workspace
- image assets maybeDeleteAsset() ignores non-canonic-asset URLs

</details>

<details>
<summary>integration/peers.test.js — 14 passed</summary>

- peers store favoritePeer() calls IPC and adds id to favoritedPeerIds
- peers store unfavoritePeer() calls IPC and removes id from favoritedPeerIds
- peers store favoritedPeers computed returns favorited peers even if offline
- peers store discoveredPeers is reactive — favoritedPeers updates online status
- peers store connectPeerManual() validates via IPC and adds the peer to discoveredPeers
- peers store connectPeerManual() upserts rather than duplicating an existing peer
- peers store connectPeerManual() rejects an empty address without calling IPC
- peers store connectPeerManual() in demo mode fabricates a peer without IPC
- peer file viewer store openPeerFile() stores peer content and pre-loads comments
- peer file viewer store openPeerFile(null) clears content, comments, and activeCommentId
- peer file viewer store addPeerComment() prepends to peerFileComments
- peer file viewer store updatePeerComment() patches an existing comment by id
- peer file viewer store setActiveComment() sets activeCommentId
- peer file viewer store setActiveComment() can be cleared by setting null

</details>

<details>
<summary>integration/ref-pane-external-conflict.test.js — 16 passed</summary>

- RefDocPane external-edit conflict stops autosave and offers an explicit choice when an external edit lands on a dirty pane
- RefDocPane external-edit conflict writes the local buffer only after the user picks 'Keep my edits'
- RefDocPane external-edit conflict loads the disk version and drops the local buffer on 'Reload from disk'
- RefDocPane external-edit conflict still reloads external edits silently when the pane has no unsaved edits
- RefDocPane external-edit conflict does not treat the watcher event from its own autosave as a conflict
- RefDocPane external-edit conflict keeps autosave frozen while the user keeps typing during a conflict
- RefDocPane external-edit conflict does not overwrite the external edit when the conflicted pane unmounts
- RefDocPane external-edit conflict refuses to close the pane while a conflict is unresolved
- RefDocPane external-edit conflict refuses to switch documents while a conflict is unresolved
- RefDocPane external-edit conflict restores the draft and conflict when the pane remounts
- RefDocPane external-edit conflict keeps the conflict and the draft when 'Keep my edits' fails to write
- RefDocPane external-edit conflict recovers an unsaved draft after the teardown write is rejected
- RefDocPane external-edit conflict blocks close when a save failed, and retries it
- RefDocPane external-edit conflict ignores an external-change read that resolves after the pane's own save
- RefDocPane external-edit conflict still closes normally when the pane has no conflict and its edits save
- RefDocPane external-edit conflict scopes a saved draft to its workspace

</details>

<details>
<summary>integration/setup-screen.test.js — 3 passed</summary>

- first-run setup save recovers from a rejected config write and retries without re-entering the profile
- first-run setup save keeps the final step and shows an alert when the write reports failure
- first-run setup save still returns to the profile step when the write reports field errors

</details>

<details>
<summary>integration/setup.test.js — 6 passed</summary>

- setup flow loadConfig() returns null when no config exists (first-run)
- setup flow saveConfig() writes config and updates store
- setup flow saveConfig() payload is plain JSON (not a Proxy)
- setup flow openWorkspace() initializes workspace and loads files
- setup flow openWorkspace() throws on init error
- setup flow openWorkspace() clears current file and comments

</details>

<details>
<summary>integration/split-panels.test.js — 18 passed</summary>

- split panels flatDocList flattens the file tree to path/name entries
- split panels addRefPane() opens a reference pane
- split panels addRefPane() ignores the active document
- split panels addRefPane() ignores a duplicate path
- split panels addRefPane() caps at two reference panes
- split panels removeRefPane() closes a pane
- split panels setRefPaneFile() changes the document shown in a pane
- split panels setRefPaneFile() drops the pane when the picked doc is the active doc
- split panels setActivePane() focuses a pane without swapping its content
- split panels savePaneFile() writes pane edits to disk for an arbitrary path
- split panels setRefPaneFile() carries the active marker to the new path
- split panels removeRefPane() resets the active pane back to main
- split panels openFile() refocuses the primary editor
- split panels openFile() removes a doc from the panes when it becomes active
- split panels promotes a reference pane when the active doc is deleted
- split panels renameFile() keeps the path of a referenced pane in sync
- split panels openWorkspace() resets reference panes
- split panels splitStacked persists to localStorage

</details>

<details>
<summary>integration/wiki-link-editor.test.js — 7 passed</summary>

- wiki links in the real editor inserts a wiki-link node from the picker and round-trips it
- wiki links in the real editor inserts at the start of a paragraph without consuming its text
- wiki links in the real editor dismissing the picker keeps literal [[ in the document
- wiki links in the real editor creates and opens a document when an unresolved chip is clicked
- wiki links in the real editor captures the parent document as AI context before navigating away
- wiki links in the real editor does not create documents from a read-only editor
- wiki links in the real editor opens an existing file when the index is stale instead of failing creation

</details>

<details>
<summary>integration/workspace-picker.test.js — 1 passed</summary>

- keeps workspace choices and shows the failure in the dialog until creation succeeds

</details>

<details>
<summary>unit/agent-panel.test.js — 4 passed</summary>

- store.openAgentPanel opens the right panel on the agent tab
- store.openAgentPanel selects the given agent and reviewer flavor
- store.openAgentPanel sets implementer flavor for /build
- store.openAgentPanel opens the panel without an agent (set-up fallback)

</details>

<details>
<summary>unit/comment-anchors.test.js — 10 passed</summary>

- isAnchorStale not stale when quoted text is present in the doc
- isAnchorStale stale when quoted text no longer appears in the doc
- isAnchorStale matches across block boundaries via the "\n" separator representation
- isAnchorStale resolved comments are never stale
- isAnchorStale quotes shorter than 2 chars are never stale
- isAnchorStale comments without quoted text are never stale
- isAnchorStale null doc text (editor not ready) flags nothing
- isAnchorStale empty doc makes any real quote stale
- findStaleCommentIds returns only the ids whose anchor text is missing
- findStaleCommentIds handles non-array input

</details>

<details>
<summary>unit/findReplacePlugin.test.js — 11 passed</summary>

- computeMatches returns empty array for empty query
- computeMatches returns all matches case-insensitive by default
- computeMatches respects case-sensitive option
- computeMatches respects whole-word option
- computeMatches handles regex option
- computeMatches returns empty array for invalid regex without throwing
- computeMatches escapes special chars when regex is off
- cycleIndex next wraps from last to first
- cycleIndex prev wraps from first to last
- cycleIndex moves forward in middle
- cycleIndex returns -1 when no matches

</details>

<details>
<summary>unit/hotkey.test.js — 9 passed</summary>

- matchesHotkey matches Mod-f with cmd+f on mac
- matchesHotkey matches Mod-f with ctrl+f on windows
- matchesHotkey does not match Mod-f when no modifier pressed
- matchesHotkey distinguishes Mod-f from Mod-Shift-f
- matchesHotkey matches case-insensitively on key
- matchesHotkey requires alt when binding has Alt
- matchesHotkey returns false for invalid or empty binding
- normalizeBinding lowercases tokens
- normalizeBinding handles Cmd as alias for Mod

</details>

<details>
<summary>unit/slash-menu-agents.test.js — 4 passed</summary>

- slash menu agent commands shows Review and Build at the root
- slash menu agent commands /review lists configured agents and opens the panel in reviewer mode
- slash menu agent commands /build opens the selected agent in implementer mode
- slash menu agent commands offers a set-up fallback when no agents are configured

</details>

<details>
<summary>unit/slash-today.test.js — 4 passed</summary>

- formatToday formats a date as YYYY-MM-DD
- formatToday zero-pads single-digit month and day
- formatToday uses local calendar components, not UTC
- formatToday defaults to the current date when called with no argument

</details>

<details>
<summary>unit/slash-trigger.test.js — 4 passed</summary>

- slashTriggerAllowed fires at the start of a line/block (newline or doc start)
- slashTriggerAllowed fires after a space
- slashTriggerAllowed does not fire mid-word
- slashTriggerAllowed ignores charBefore when at block start

</details>

<details>
<summary>unit/wikiLinkRemark.test.js — 6 passed</summary>

- wikiLinkRemarkPlugin parses a basic wiki link
- wikiLinkRemarkPlugin parses a wiki link with heading anchor
- wikiLinkRemarkPlugin parses a wiki link with line anchor
- wikiLinkRemarkPlugin parses multiple wiki links in one paragraph
- wikiLinkRemarkPlugin does not parse incomplete brackets
- wikiLinkRemarkPlugin trims whitespace from name

</details>

<details>
<summary>unit/window-effects.test.js — 6 passed</summary>

- window transparency platform gating applies the transparency class on macOS when enabled
- window transparency platform gating omits the transparency class on macOS when disabled
- window transparency platform gating never applies the transparency class on Windows
- window transparency platform gating never applies the transparency class on Linux
- window transparency platform gating keeps background transparency but flags compact layout when narrow
- window transparency platform gating does not add compact-layout on non-mac (no transparency anyway)

</details>

</details>
