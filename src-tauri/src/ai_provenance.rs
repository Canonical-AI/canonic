// AI provenance metadata for agent-authored Markdown edits.
//
// Shared on-disk format with the renderer (keep the two in sync):
//
//   <raw markdown body>\n\n<!-- canonic-ai:v1 HASH JSON -->\n
//
// * Exactly two LF characters are appended even when the body already ends in
//   LF, then the marker line, then a single trailing LF.
// * HASH is 8 lowercase hex digits: FNV-1a over the body's UTF-16 code units
//   (initial 0x811c9dc5, `hash ^= unit; hash = hash.wrapping_mul(0x01000193)`).
// * JSON is the compact sorted/merged range list `[[start,end],...]`, with
//   start inclusive / end exclusive UTF-16 offsets into the exact raw body.
// * No ranges means no footer at all (never emit an empty range list).

/// Prefix of the reserved provenance footer line.
pub const FOOTER_PREFIX: &str = "<!-- canonic-ai:v1 ";
/// Suffix of the reserved provenance footer line.
pub const FOOTER_SUFFIX: &str = " -->";

/// A parsed document: the exact body with any recognized footer stripped, plus
/// the validated provenance ranges that footer carried (empty when absent or
/// stale).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Parsed<'a> {
    pub body: &'a str,
    pub ranges: Vec<(usize, usize)>,
}

// Deterministic bounded Myers diff: line-level first, then character-level
// refinement inside each changed block. Budgets keep worst-case work bounded;
// when a budget is exceeded we fall back to matching the common prefix/suffix
// instead of declaring the whole document changed.

/// Max edit distance explored at line granularity.
const LINE_MAX_D: usize = 512;
/// Max edit distance explored inside one changed block (chars).
const CHAR_MAX_D: usize = 256;
/// Blocks larger than this skip Myers and only match prefix/suffix chars.
const MAX_BLOCK_CHARS: usize = 20_000;

pub fn fnv1a_utf16_hex(body: &str) -> String {
    let mut hash: u32 = 0x811c_9dc5;
    for unit in body.encode_utf16() {
        hash ^= unit as u32;
        hash = hash.wrapping_mul(0x0100_0193);
    }
    format!("{:08x}", hash)
}

/// UTF-16 offset of every char boundary, plus the total length at the end.
pub fn utf16_offsets(body: &str) -> Vec<usize> {
    let mut offsets = Vec::with_capacity(body.chars().count() + 1);
    let mut off = 0usize;
    offsets.push(0);
    for ch in body.chars() {
        off += ch.len_utf16();
        offsets.push(off);
    }
    offsets
}

/// Drop invalid/empty ranges, sort, and merge overlapping or adjacent ones.
/// Boundaries that split a surrogate pair are discarded.
pub fn normalize_ranges(body: &str, ranges: &[(usize, usize)]) -> Vec<(usize, usize)> {
    let offsets = utf16_offsets(body);
    let len = *offsets.last().unwrap_or(&0);
    let mut cleaned: Vec<(usize, usize)> = ranges
        .iter()
        .copied()
        .filter(|&(s, e)| s < e && e <= len)
        .filter(|&(s, e)| offsets.binary_search(&s).is_ok() && offsets.binary_search(&e).is_ok())
        .collect();
    cleaned.sort_unstable();

    let mut merged: Vec<(usize, usize)> = Vec::with_capacity(cleaned.len());
    for (s, e) in cleaned {
        match merged.last_mut() {
            Some(last) if s <= last.1 => last.1 = last.1.max(e),
            _ => merged.push((s, e)),
        }
    }
    merged
}

/// Persist annotated content: body + two LFs + footer + one LF. Empty range
/// lists produce the untouched body (no footer).
pub fn annotate(body: &str, ranges: &[(usize, usize)]) -> String {
    let ranges = normalize_ranges(body, ranges);
    if ranges.is_empty() {
        return body.to_string();
    }
    let payload = ranges
        .iter()
        .map(|(s, e)| format!("[{s},{e}]"))
        .collect::<Vec<_>>()
        .join(",");
    format!(
        "{body}\n\n{FOOTER_PREFIX}{} [{payload}]{FOOTER_SUFFIX}\n",
        fnv1a_utf16_hex(body)
    )
}

/// Footer split off the anchored end of a document.
struct FooterRaw<'a> {
    body: &'a str,
    hash: &'a str,
    json: &'a str,
}

/// Split the last footer-shaped line iff it is structurally one of ours:
/// `\n\n<!-- canonic-ai:v1 <8 lowercase hex> <json> -->\n`.
fn split_footer(content: &str) -> Option<FooterRaw<'_>> {
    let without_last_lf = content.strip_suffix('\n')?;
    let line_start = without_last_lf.rfind('\n')? + 1;
    let line = &without_last_lf[line_start..];
    let inner = line
        .strip_prefix(FOOTER_PREFIX)?
        .strip_suffix(FOOTER_SUFFIX)?;
    let (hash, json) = inner.split_once(' ')?;
    let hash_ok = hash.len() == 8 && hash.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    if !hash_ok || !json.starts_with("[[") || !json.ends_with("]]") {
        return None;
    }
    // Our writer always appends exactly two LFs before the marker.
    if line_start < 2 {
        return None;
    }
    let bytes = content.as_bytes();
    if bytes[line_start - 1] != b'\n' || bytes[line_start - 2] != b'\n' {
        return None;
    }
    Some(FooterRaw {
        body: &content[..line_start - 2],
        hash,
        json,
    })
}

/// Strict compact parser for `[[start,end],...]` (no whitespace).
fn parse_pairs(json: &str) -> Option<Vec<(usize, usize)>> {
    let inner = json.strip_prefix("[[")?.strip_suffix("]]")?;
    if inner.is_empty() {
        return Some(Vec::new());
    }
    let mut out = Vec::new();
    for part in inner.split("],[") {
        let (a, b) = part.split_once(',')?;
        let digits = |s: &str| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit());
        if !digits(a) || !digits(b) {
            return None;
        }
        out.push((a.parse().ok()?, b.parse().ok()?));
    }
    Some(out)
}

/// Validate offsets against the exact body and canonicalize. Stale
/// (out-of-bounds, unsorted, overlapping, surrogate-splitting) ranges fail
/// closed: None, never a guess.
fn validate_ranges(body: &str, raw: &[(usize, usize)]) -> Option<Vec<(usize, usize)>> {
    let offsets = utf16_offsets(body);
    let len = *offsets.last().unwrap_or(&0);
    let mut prev_end = 0usize;
    for &(s, e) in raw {
        if s >= e || e > len || s < prev_end {
            return None;
        }
        if offsets.binary_search(&s).is_err() || offsets.binary_search(&e).is_err() {
            return None;
        }
        prev_end = e;
    }
    Some(normalize_ranges(body, raw))
}

/// Split a document into its exact body and the footer ranges we trust.
///
/// A structurally valid reserved footer is always stripped (even when its
/// checksum is stale); stale ranges simply yield no ranges rather than
/// blocking reads or reusing bad offsets.
pub fn parse(content: &str) -> Parsed<'_> {
    let Some(footer) = split_footer(content) else {
        return Parsed {
            body: content,
            ranges: Vec::new(),
        };
    };
    // Malformed payload means this is not a footer we wrote: leave user text be.
    let Some(raw_ranges) = parse_pairs(footer.json) else {
        return Parsed {
            body: content,
            ranges: Vec::new(),
        };
    };
    let checksum_ok = fnv1a_utf16_hex(footer.body) == footer.hash;
    let ranges = if checksum_ok {
        validate_ranges(footer.body, &raw_ranges).unwrap_or_default()
    } else {
        Vec::new()
    };
    Parsed {
        body: footer.body,
        ranges,
    }
}

pub fn strip_footer(content: &str) -> &str {
    parse(content).body
}

/// A newly created doc: the agent authored every character, so mark it all.
pub fn annotate_created(body: &str) -> String {
    let len = body.encode_utf16().count();
    if len == 0 {
        return body.to_string();
    }
    annotate(body, &[(0, len)])
}

/// Apply an agent write: compute authoritative ranges from the pre-write
/// content, strip any footer the agent echoed, mark inserted/replaced chars,
/// retain previously marked survivors, and re-annotate.
pub fn apply_agent_write(pre_content: &str, agent_input: &str) -> String {
    let pre = parse(pre_content);
    let agent = parse(agent_input);
    let ranges = write_ranges(pre.body, &pre.ranges, agent.body);
    annotate(agent.body, &ranges)
}

// ── Diff mapping ─────────────────────────────────────────────────────────────

struct Mapping {
    /// For each old char: its index in the new body, when it survived.
    old_to_new: Vec<Option<usize>>,
    /// For each new char: true when it was inserted or replaced.
    new_marked: Vec<bool>,
}

fn write_ranges(old: &str, prior: &[(usize, usize)], new: &str) -> Vec<(usize, usize)> {
    if old == new {
        return normalize_ranges(new, prior);
    }
    let map = diff_mapping(old, new);
    let old_offsets = utf16_offsets(old);
    let new_offsets = utf16_offsets(new);

    // UTF-16 ranges in char indices, then back to UTF-16 offsets.
    let mut char_ranges: Vec<(usize, usize)> = Vec::new();

    let mut j = 0usize;
    while j < map.new_marked.len() {
        if map.new_marked[j] {
            let start = j;
            while j < map.new_marked.len() && map.new_marked[j] {
                j += 1;
            }
            char_ranges.push((start, j));
        } else {
            j += 1;
        }
    }

    for &(us, ue) in prior {
        let (Ok(cs), Ok(ce)) = (
            old_offsets.binary_search(&us),
            old_offsets.binary_search(&ue),
        ) else {
            continue;
        };
        let mut run: Option<(usize, usize)> = None;
        for oi in cs..ce {
            match map.old_to_new.get(oi).copied().flatten() {
                Some(ni) => match run {
                    Some((start, end)) if end == ni => run = Some((start, ni + 1)),
                    Some((start, end)) => {
                        char_ranges.push((start, end));
                        run = Some((ni, ni + 1));
                    }
                    None => run = Some((ni, ni + 1)),
                },
                // Deleted char: survivors on either side stay contiguous in
                // the new body, so the open run simply continues.
                None => {}
            }
        }
        if let Some(run) = run {
            char_ranges.push(run);
        }
    }

    normalize_ranges(
        new,
        &char_ranges
            .into_iter()
            .map(|(s, e)| (new_offsets[s], new_offsets[e]))
            .collect::<Vec<_>>(),
    )
}

fn diff_mapping(old: &str, new: &str) -> Mapping {
    let old_chars: Vec<char> = old.chars().collect();
    let new_chars: Vec<char> = new.chars().collect();
    let mut map = Mapping {
        old_to_new: vec![None; old_chars.len()],
        new_marked: vec![true; new_chars.len()],
    };

    let old_lines: Vec<&str> = old.split_inclusive('\n').collect();
    let new_lines: Vec<&str> = new.split_inclusive('\n').collect();
    let old_line_at = line_char_offsets(&old_lines);
    let new_line_at = line_char_offsets(&new_lines);

    let line_matches = myers_matches(&old_lines, &new_lines, LINE_MAX_D)
        .unwrap_or_else(|| prefix_suffix_matches(&old_lines, &new_lines));

    let (mut oi, mut ni) = (0usize, 0usize);
    for &(mo, mn) in line_matches.iter() {
        refine_block(
            &old_chars[old_line_at[oi]..old_line_at[mo]],
            &new_chars[new_line_at[ni]..new_line_at[mn]],
            old_line_at[oi],
            new_line_at[ni],
            &mut map,
        );
        let (os, ns) = (old_line_at[mo], new_line_at[mn]);
        let line_len = old_lines[mo].chars().count();
        for k in 0..line_len {
            map.old_to_new[os + k] = Some(ns + k);
            map.new_marked[ns + k] = false;
        }
        oi = mo + 1;
        ni = mn + 1;
    }
    refine_block(
        &old_chars[old_line_at[oi]..],
        &new_chars[new_line_at[ni]..],
        old_line_at[oi],
        new_line_at[ni],
        &mut map,
    );
    map
}

fn line_char_offsets(lines: &[&str]) -> Vec<usize> {
    let mut offsets = Vec::with_capacity(lines.len() + 1);
    let mut acc = 0usize;
    offsets.push(0);
    for line in lines {
        acc += line.chars().count();
        offsets.push(acc);
    }
    offsets
}

fn refine_block(old: &[char], new: &[char], old_base: usize, new_base: usize, map: &mut Mapping) {
    if new.is_empty() {
        return;
    }
    if old.is_empty() {
        for k in 0..new.len() {
            map.new_marked[new_base + k] = true;
        }
        return;
    }
    let matches = if old.len() + new.len() <= MAX_BLOCK_CHARS {
        myers_matches(old, new, CHAR_MAX_D)
    } else {
        None
    };
    // Budget exceeded: match equal boundaries instead of marking everything.
    let matches = matches.unwrap_or_else(|| prefix_suffix_matches(old, new));
    if matches.is_empty() {
        for k in 0..new.len() {
            map.new_marked[new_base + k] = true;
        }
        return;
    }
    for (oi, ni) in matches {
        map.old_to_new[old_base + oi] = Some(new_base + ni);
        map.new_marked[new_base + ni] = false;
    }
}

/// Deterministic Myers: matched index pairs, or None when the edit distance
/// exceeds `max_d`.
fn myers_matches<T: PartialEq>(a: &[T], b: &[T], max_d: usize) -> Option<Vec<(usize, usize)>> {
    let (n, m) = (a.len(), b.len());
    if n == 0 || m == 0 {
        return Some(Vec::new());
    }
    let limit = max_d.min(n + m);
    let off = limit as isize + 1;
    let width = 2 * limit + 3;
    let mut v = vec![0isize; width];
    let mut trace: Vec<Vec<isize>> = Vec::with_capacity(limit + 1);

    for d in 0..=limit {
        let d_i = d as isize;
        let mut k = -d_i;
        while k <= d_i {
            let idx = (k + off) as usize;
            let mut x = if k == -d_i || (k != d_i && v[idx - 1] < v[idx + 1]) {
                v[idx + 1]
            } else {
                v[idx - 1] + 1
            };
            let mut y = x - k;
            while x < n as isize && y < m as isize && a[x as usize] == b[y as usize] {
                x += 1;
                y += 1;
            }
            v[idx] = x;
            if x >= n as isize && y >= m as isize {
                trace.push(v.clone());
                return Some(backtrack(&trace, d, n, m));
            }
            k += 2;
        }
        trace.push(v.clone());
    }
    None
}

fn backtrack(trace: &[Vec<isize>], d_found: usize, n: usize, m: usize) -> Vec<(usize, usize)> {
    let limit = trace[0].len() / 2 - 1;
    let off = limit as isize + 1;
    let mut x = n as isize;
    let mut y = m as isize;

    let mut matches: Vec<(usize, usize)> = Vec::new();
    for d in (0..=d_found).rev() {
        let v = &trace[d];
        let k = x - y;
        if d == 0 {
            while x > 0 && y > 0 {
                x -= 1;
                y -= 1;
                matches.push((x as usize, y as usize));
            }
            break;
        }
        let d_i = d as isize;
        let ki = (k + off) as usize;
        let (prev_k, prev_x) = if k == -d_i || (k != d_i && v[ki - 1] < v[ki + 1]) {
            (k + 1, v[ki + 1])
        } else {
            (k - 1, v[ki - 1])
        };
        let prev_y = prev_x - prev_k;
        while x > prev_x && y > prev_y {
            x -= 1;
            y -= 1;
            matches.push((x as usize, y as usize));
        }
        x = prev_x;
        y = prev_y;
    }
    matches.reverse();
    matches
}

fn prefix_suffix_matches<T: PartialEq>(a: &[T], b: &[T]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let prefix = a.iter().zip(b.iter()).take_while(|(x, y)| x == y).count();
    for i in 0..prefix {
        out.push((i, i));
    }
    let max_suffix = a.len().min(b.len()).saturating_sub(prefix);
    let mut suffix = 0usize;
    while suffix < max_suffix && a[a.len() - 1 - suffix] == b[b.len() - 1 - suffix] {
        suffix += 1;
    }
    for k in 0..suffix {
        out.push((a.len() - 1 - k, b.len() - 1 - k));
    }
    out.sort_unstable();
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn u16len(s: &str) -> usize {
        s.encode_utf16().count()
    }

    #[test]
    fn fnv1a_matches_known_utf16_vector() {
        // Golden value computed independently over UTF-16 code units.
        assert_eq!(fnv1a_utf16_hex("# T\n\nCafé 🚀 done"), "540e037c");
        assert_eq!(fnv1a_utf16_hex(""), "811c9dc5");
    }

    #[test]
    fn annotate_uses_two_lfs_and_single_trailing_lf() {
        let body = "end\n";
        let out = annotate(body, &[(0, 1)]);
        assert_eq!(
            out,
            format!(
                "end\n\n\n<!-- canonic-ai:v1 {} [[0,1]] -->\n",
                fnv1a_utf16_hex(body)
            )
        );
        assert!(out.ends_with(" -->\n"));
        assert!(!out.ends_with(" -->\n\n"));
    }

    #[test]
    fn no_ranges_emits_no_footer() {
        assert_eq!(annotate("plain text", &[]), "plain text");
        assert_eq!(annotate_created(""), "");
    }

    #[test]
    fn ranges_are_sorted_and_adjacent_are_merged() {
        let body = "abcdefghij";
        let out = annotate(body, &[(2, 5), (0, 2), (9, 9), (7, 8)]);
        assert_eq!(
            out,
            format!(
                "{body}\n\n<!-- canonic-ai:v1 {} [[0,5],[7,8]] -->\n",
                fnv1a_utf16_hex(body)
            )
        );
    }

    #[test]
    fn parse_roundtrips_unicode_body_and_ranges() {
        let body = "# T\n\nCafé 🚀 done";
        let ranges = [(0, 2), (5, 9)];
        let out = annotate(body, &ranges);
        let p = parse(&out);
        assert_eq!(p.body, body);
        assert_eq!(p.ranges, vec![(0, 2), (5, 9)]);
        assert_eq!(utf16_offsets("a🚀b"), vec![0, 1, 3, 4]);
        assert_eq!(u16len(body), 17);
    }

    #[test]
    fn stale_checksum_still_strips_footer_but_drops_ranges() {
        let body = "hello world";
        let out = annotate(body, &[(0, 5)]);
        let stale = out.replace(&fnv1a_utf16_hex(body), "deadbeef");
        let p = parse(&stale);
        assert_eq!(p.body, body);
        assert!(p.ranges.is_empty(), "stale ranges must fail closed");
    }

    #[test]
    fn structurally_invalid_reserved_text_is_left_alone() {
        // Not an 8-hex hash -> not a footer we wrote; never strip user text.
        let bad_hash = "hi\n\n<!-- canonic-ai:v1 123 [[0,1]] -->\n";
        assert_eq!(parse(bad_hash).body, bad_hash);

        // Hash shape is right but the JSON payload is malformed.
        let bad_json = "hi\n\n<!-- canonic-ai:v1 deadbeef not-json -->\n";
        assert_eq!(parse(bad_json).body, bad_json);
    }

    #[test]
    fn out_of_bounds_ranges_fail_closed() {
        let body = "abc";
        let content = format!(
            "{body}\n\n<!-- canonic-ai:v1 {} [[0,99]] -->\n",
            fnv1a_utf16_hex(body)
        );
        let p = parse(&content);
        assert_eq!(p.body, body);
        assert!(p.ranges.is_empty());
    }

    #[test]
    fn ranges_that_split_a_surrogate_pair_fail_closed() {
        let body = "a🚀b";
        let content = format!(
            "{body}\n\n<!-- canonic-ai:v1 {} [[2,3]] -->\n",
            fnv1a_utf16_hex(body)
        );
        let p = parse(&content);
        assert_eq!(p.body, body);
        assert!(p.ranges.is_empty(), "must not split surrogate pairs");
    }

    #[test]
    fn unsorted_or_overlapping_ranges_fail_closed() {
        let body = "abcdefghij";
        for bad in ["[[5,7],[0,2]]", "[[0,6],[4,8]]"] {
            let content = format!(
                "{body}\n\n<!-- canonic-ai:v1 {} {} -->\n",
                fnv1a_utf16_hex(body),
                bad
            );
            let p = parse(&content);
            assert_eq!(p.body, body);
            assert!(p.ranges.is_empty(), "bad ranges {bad} must fail closed");
        }
    }

    #[test]
    fn parse_anchors_the_last_footer_only() {
        // Body itself ends with a footer-shaped line; the real footer is last.
        let inner = "x\n\n<!-- canonic-ai:v1 deadbeef [[0,1]] -->\n";
        let content = format!(
            "{inner}\n\n<!-- canonic-ai:v1 {} [[0,1]] -->\n",
            fnv1a_utf16_hex(inner)
        );
        let p = parse(&content);
        assert_eq!(p.body, inner);
        assert_eq!(p.ranges, vec![(0, 1)]);
    }

    #[test]
    fn identical_rewrite_adds_no_new_marks_and_keeps_prior_ranges() {
        let body = "alpha beta gamma";
        let pre = annotate(body, &[(6, 10)]);
        let out = apply_agent_write(&pre, body);
        assert_eq!(out, pre, "rewriting identical clean content is idempotent");
        let p = parse(&out);
        assert_eq!(p.body, body);
        assert_eq!(p.ranges, vec![(6, 10)]);
    }

    #[test]
    fn separate_edits_are_marked_as_separate_ranges() {
        let body = "one two three four";
        let out = apply_agent_write(body, "ONE two three FOUR");
        let p = parse(&out);
        assert_eq!(p.body, "ONE two three FOUR");
        assert_eq!(p.ranges, vec![(0, 3), (14, 18)]);
    }

    #[test]
    fn deletion_only_does_not_mark_unchanged_words() {
        let body = "keep this line\nremove me\nkeep end\n";
        let pre = annotate(body, &[(25, 33)]);
        let out = apply_agent_write(&pre, "keep this line\nkeep end\n");
        let p = parse(&out);
        assert_eq!(p.body, "keep this line\nkeep end\n");
        assert_eq!(
            p.ranges,
            vec![(15, 23)],
            "only the shifted survivor remains"
        );
    }

    #[test]
    fn prior_range_survives_an_unrelated_insertion() {
        let body = "aaa bbb ccc";
        let pre = annotate(body, &[(8, 11)]);
        let out = apply_agent_write(&pre, "zzz aaa bbb ccc");
        let p = parse(&out);
        assert_eq!(p.body, "zzz aaa bbb ccc");
        assert_eq!(p.ranges, vec![(0, 4), (12, 15)]);
    }

    #[test]
    fn replacing_a_word_marks_only_the_replacement() {
        let body = "red green blue";
        let pre = annotate(body, &[(4, 9)]);
        let out = apply_agent_write(&pre, "red GREY blue");
        let p = parse(&out);
        assert_eq!(p.body, "red GREY blue");
        assert_eq!(p.ranges, vec![(4, 8)]);
    }

    #[test]
    fn prior_range_is_split_when_part_of_it_is_deleted() {
        let body = "aaa keep END";
        let pre = annotate(body, &[(4, 12)]);
        let out = apply_agent_write(&pre, "aaa keep");
        let p = parse(&out);
        assert_eq!(p.body, "aaa keep");
        assert_eq!(p.ranges, vec![(4, 8)]);
    }

    #[test]
    fn create_marks_the_whole_body() {
        let body = "Hello 🚀\nworld";
        let out = annotate_created(body);
        let p = parse(&out);
        assert_eq!(p.body, body);
        assert_eq!(p.ranges, vec![(0, u16len(body))]);
        assert_eq!(u16len(body), 14);
    }

    #[test]
    fn agent_supplied_footer_is_stripped_and_ranges_are_recomputed() {
        let agent = annotate("new line", &[(7, 8)]);
        let out = apply_agent_write("old body", &agent);
        let p = parse(&out);
        assert_eq!(p.body, "new line");
        assert_ne!(p.ranges, vec![(7, 8)]);
        // "old body" -> "new line" keeps only the shared space, so the
        // recomputed marks are the two replaced words around it.
        assert_eq!(p.ranges, vec![(0, 3), (4, 8)]);
    }

    #[test]
    fn stale_agent_footer_is_still_stripped_before_diffing() {
        let body = "brand new body";
        let stale = annotate(body, &[(0, 5)]).replace(&fnv1a_utf16_hex(body), "0000beef");
        // Identical body, stale echoed metadata: output must be the clean body
        // with no footer at all (the stale ranges are never trusted).
        assert_eq!(apply_agent_write(body, &stale), body);
    }

    #[test]
    fn inserted_unicode_uses_utf16_offsets() {
        let out = apply_agent_write("ab", "ab🚀");
        let p = parse(&out);
        assert_eq!(p.body, "ab🚀");
        assert_eq!(p.ranges, vec![(2, 4)]);
    }

    #[test]
    fn stale_pre_metadata_is_not_retained() {
        let body = "hello";
        let stale = format!("{body}\n\n<!-- canonic-ai:v1 deadbeef [[0,3]] -->\n");
        let out = apply_agent_write(&stale, body);
        assert_eq!(out, body, "no trusted ranges -> no footer");
    }

    #[test]
    fn myers_matches_agree_with_bruteforce_lcs() {
        fn lcs_len(a: &[char], b: &[char]) -> usize {
            let mut dp = vec![vec![0usize; b.len() + 1]; a.len() + 1];
            for i in (0..a.len()).rev() {
                for j in (0..b.len()).rev() {
                    dp[i][j] = if a[i] == b[j] {
                        dp[i + 1][j + 1] + 1
                    } else {
                        dp[i + 1][j].max(dp[i][j + 1])
                    };
                }
            }
            dp[0][0]
        }

        let mut state = 0x1234_5678_9abc_def0u64;
        let mut next = || {
            state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
            (state >> 33) as usize
        };
        for _ in 0..600 {
            let na = next() % 9;
            let nb = next() % 9;
            let a: Vec<char> = (0..na).map(|_| ['a', 'b', 'c'][next() % 3]).collect();
            let b: Vec<char> = (0..nb).map(|_| ['a', 'b', 'c'][next() % 3]).collect();
            let matches = myers_matches(&a, &b, 64).expect("small inputs fit the budget");
            assert_eq!(matches.len(), lcs_len(&a, &b), "a={a:?} b={b:?}");
            for (k, &(oi, ni)) in matches.iter().enumerate() {
                assert_eq!(a[oi], b[ni]);
                if k > 0 {
                    assert!(oi > matches[k - 1].0 && ni > matches[k - 1].1);
                }
            }
        }
    }

    #[test]
    fn diff_budget_fallback_preserves_equal_boundaries() {
        let old = format!("{}foo{}", "x".repeat(30_000), "y".repeat(30_000));
        let new = format!("{}bar{}", "x".repeat(30_000), "y".repeat(30_000));
        let out = apply_agent_write(&old, &new);
        let p = parse(&out);
        assert_eq!(p.body, new);
        assert_eq!(p.ranges, vec![(30_000, 30_003)]);
    }
}
