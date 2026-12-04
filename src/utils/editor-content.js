/**
 * Decide whether an editor serialization is a real content change or just the
 * structural normalization every document goes through when it is loaded.
 *
 * Milkdown appends an empty trailing paragraph so the caret can move below a
 * final block.  For a document that ends in a heading (a freshly created
 * document is exactly `# Title\n`), serializing that synthetic paragraph adds a
 * blank line: `# Title\n` becomes `# Title\n\n`.  The bytes on disk did not
 * change, so that normalization must not mark the document dirty — otherwise
 * every new document opens with Save enabled and an "Unsaved" badge.
 *
 * Only trailing blank lines are ignored.  Any other difference — including
 * blank lines between blocks — is a real edit.
 */
export function isTrailingBlankOnly(previous, next) {
    const before = (previous || "").replace(/\n+$/, "");
    const after = (next || "").replace(/\n+$/, "");
    return before === after;
}
