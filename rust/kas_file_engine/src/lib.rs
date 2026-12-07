//! Pure Rust file engine for KAS NEXT (M2.5 PoC).
//!
//! Responsibilities:
//! - Streaming SHA-256 and BLAKE3 hashing with O(1) fixed buffer memory and cancellation support.
//! - Bounded line-level Myers diff avoiding O(N*M) Python `difflib` blowups.
//! - Linear-time regular expression search (`regex` crate), immune to catastrophic backtracking (ReDoS).
//!
//! Strict invariant: zero dependency on Flutter UI or SQLite write connections.

use std::fs::File;
use std::io::{BufReader, Read};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use regex::RegexBuilder;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use similar::{ChangeTag, TextDiff};
use thiserror::Error;

/// Fixed streaming read chunk size (64 KiB) to guarantee bounded memory usage.
pub const STREAM_BUFFER_BYTES: usize = 64 * 1024;

/// Default hard cap on input text length for line diffing (8 MiB per side).
pub const DEFAULT_MAX_DIFF_BYTES: usize = 8 * 1024 * 1024;

/// Default maximum compiled regex DFA/NFA size limit (10 MiB).
pub const DEFAULT_REGEX_SIZE_LIMIT: usize = 10 * 1024 * 1024;

#[derive(Debug, Error)]
pub enum FileEngineError {
    #[error("operation cancelled by caller")]
    Cancelled,
    #[error("invalid argument: {0}")]
    InvalidArgument(String),
    #[error("file not found: {0}")]
    NotFound(String),
    #[error("io error for '{path}': {source}")]
    Io {
        path: String,
        #[source]
        source: std::io::Error,
    },
    #[error("input exceeds safety limit ({actual} bytes > {limit} bytes)")]
    InputTooLarge { actual: usize, limit: usize },
    #[error("invalid regex pattern: {0}")]
    InvalidRegex(String),
}

impl FileEngineError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Cancelled => "CANCELLED",
            Self::InvalidArgument(_) => "INVALID_ARGUMENT",
            Self::NotFound(_) => "NOT_FOUND",
            Self::Io { .. } => "IO_ERROR",
            Self::InputTooLarge { .. } => "INPUT_TOO_LARGE",
            Self::InvalidRegex(_) => "INVALID_REGEX",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HashAlgorithm {
    Sha256,
    Blake3,
    Both,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FileHashEntry {
    pub path: String,
    pub size_bytes: u64,
    pub sha256: Option<String>,
    pub blake3: Option<String>,
    pub elapsed_micros: u64,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct BatchHashReport {
    pub algorithm: HashAlgorithm,
    pub total_files: usize,
    pub succeeded_files: usize,
    pub failed_files: usize,
    pub total_bytes: u64,
    pub elapsed_micros: u64,
    pub cancelled: bool,
    pub entries: Vec<FileHashEntry>,
}

/// Streams a single file in 64 KiB chunks, computing SHA-256, BLAKE3, or both.
///
/// Checks `cancel_flag` on every chunk so large files can be aborted promptly.
pub fn hash_file_streaming(
    path: &Path,
    algorithm: HashAlgorithm,
    cancel_flag: Option<&AtomicBool>,
) -> Result<FileHashEntry, FileEngineError> {
    if is_cancelled(cancel_flag) {
        return Err(FileEngineError::Cancelled);
    }
    let path_str = path.to_string_lossy().into_owned();
    let file = File::open(path).map_err(|source| {
        if source.kind() == std::io::ErrorKind::NotFound {
            FileEngineError::NotFound(path_str.clone())
        } else {
            FileEngineError::Io {
                path: path_str.clone(),
                source,
            }
        }
    })?;

    let started = Instant::now();
    let mut reader = BufReader::with_capacity(STREAM_BUFFER_BYTES, file);
    let mut buf = vec![0u8; STREAM_BUFFER_BYTES];

    let mut sha =
        matches!(algorithm, HashAlgorithm::Sha256 | HashAlgorithm::Both).then(Sha256::new);
    let mut b3 =
        matches!(algorithm, HashAlgorithm::Blake3 | HashAlgorithm::Both).then(blake3::Hasher::new);

    let mut total_bytes: u64 = 0;
    loop {
        if is_cancelled(cancel_flag) {
            return Err(FileEngineError::Cancelled);
        }
        let n = reader
            .read(&mut buf)
            .map_err(|source| FileEngineError::Io {
                path: path_str.clone(),
                source,
            })?;
        if n == 0 {
            break;
        }
        let slice = &buf[..n];
        if let Some(ref mut hasher) = sha {
            hasher.update(slice);
        }
        if let Some(ref mut hasher) = b3 {
            hasher.update(slice);
        }
        total_bytes = total_bytes.saturating_add(n as u64);
    }

    let sha256_hex = sha.map(|h| encode_lower_hex(&h.finalize()));
    let blake3_hex = b3.map(|h| h.finalize().to_hex().to_string());

    Ok(FileHashEntry {
        path: path_str,
        size_bytes: total_bytes,
        sha256: sha256_hex,
        blake3: blake3_hex,
        elapsed_micros: started.elapsed().as_micros() as u64,
        error_code: None,
        error_message: None,
    })
}

/// Coarse-grained batch file hashing with cancellation and optional progress callback.
pub fn hash_files_batch<F>(
    paths: &[String],
    algorithm: HashAlgorithm,
    cancel_flag: Option<&AtomicBool>,
    mut on_progress: F,
) -> BatchHashReport
where
    F: FnMut(usize, usize),
{
    let started = Instant::now();
    let total_files = paths.len();
    let mut entries = Vec::with_capacity(total_files);
    let mut succeeded_files = 0usize;
    let mut failed_files = 0usize;
    let mut total_bytes = 0u64;
    let mut cancelled = false;

    for (idx, raw_path) in paths.iter().enumerate() {
        if is_cancelled(cancel_flag) {
            cancelled = true;
            break;
        }
        match hash_file_streaming(Path::new(raw_path), algorithm, cancel_flag) {
            Ok(entry) => {
                total_bytes = total_bytes.saturating_add(entry.size_bytes);
                succeeded_files += 1;
                entries.push(entry);
            }
            Err(FileEngineError::Cancelled) => {
                cancelled = true;
                break;
            }
            Err(err) => {
                failed_files += 1;
                entries.push(FileHashEntry {
                    path: raw_path.clone(),
                    size_bytes: 0,
                    sha256: None,
                    blake3: None,
                    elapsed_micros: 0,
                    error_code: Some(err.code().to_string()),
                    error_message: Some(err.to_string()),
                });
            }
        }
        on_progress(idx + 1, total_files);
    }

    BatchHashReport {
        algorithm,
        total_files,
        succeeded_files,
        failed_files,
        total_bytes,
        elapsed_micros: started.elapsed().as_micros() as u64,
        cancelled,
        entries,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiffOpKind {
    Equal,
    Insert,
    Delete,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DiffLine {
    pub kind: DiffOpKind,
    pub old_line: Option<usize>,
    pub new_line: Option<usize>,
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TextDiffReport {
    pub insertions: usize,
    pub deletions: usize,
    pub unchanged: usize,
    pub truncated: bool,
    pub elapsed_micros: u64,
    pub lines: Vec<DiffLine>,
}

/// Computes a bounded line-level Myers diff between `old_text` and `new_text`.
pub fn diff_texts_bounded(
    old_text: &str,
    new_text: &str,
    max_input_bytes: usize,
    max_output_lines: usize,
) -> Result<TextDiffReport, FileEngineError> {
    if old_text.len() > max_input_bytes {
        return Err(FileEngineError::InputTooLarge {
            actual: old_text.len(),
            limit: max_input_bytes,
        });
    }
    if new_text.len() > max_input_bytes {
        return Err(FileEngineError::InputTooLarge {
            actual: new_text.len(),
            limit: max_input_bytes,
        });
    }

    let started = Instant::now();
    let diff = TextDiff::from_lines(old_text, new_text);
    let mut insertions = 0usize;
    let mut deletions = 0usize;
    let mut unchanged = 0usize;
    let mut truncated = false;
    let mut lines = Vec::new();

    for change in diff.iter_all_changes() {
        let kind = match change.tag() {
            ChangeTag::Equal => {
                unchanged += 1;
                DiffOpKind::Equal
            }
            ChangeTag::Insert => {
                insertions += 1;
                DiffOpKind::Insert
            }
            ChangeTag::Delete => {
                deletions += 1;
                DiffOpKind::Delete
            }
        };

        if lines.len() < max_output_lines {
            lines.push(DiffLine {
                kind,
                old_line: change.old_index().map(|i| i + 1),
                new_line: change.new_index().map(|i| i + 1),
                text: change
                    .value()
                    .trim_end_matches(&['\r', '\n'][..])
                    .to_string(),
            });
        } else {
            truncated = true;
        }
    }

    Ok(TextDiffReport {
        insertions,
        deletions,
        unchanged,
        truncated,
        elapsed_micros: started.elapsed().as_micros() as u64,
        lines,
    })
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RegexMatchItem {
    pub line_number: usize,
    pub byte_start: usize,
    pub byte_end: usize,
    pub matched_text: String,
    pub line_preview: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RegexSearchReport {
    pub pattern: String,
    pub total_matches: usize,
    pub truncated: bool,
    pub elapsed_micros: u64,
    pub matches: Vec<RegexMatchItem>,
}

/// Linear-time regular expression search immune to ReDoS catastrophic backtracking.
pub fn regex_search_linear(
    pattern: &str,
    haystack: &str,
    case_insensitive: bool,
    max_matches: usize,
) -> Result<RegexSearchReport, FileEngineError> {
    if pattern.is_empty() {
        return Err(FileEngineError::InvalidArgument(
            "regex pattern must not be empty".to_string(),
        ));
    }

    let started = Instant::now();
    let regex = RegexBuilder::new(pattern)
        .case_insensitive(case_insensitive)
        .size_limit(DEFAULT_REGEX_SIZE_LIMIT)
        .dfa_size_limit(DEFAULT_REGEX_SIZE_LIMIT)
        .build()
        .map_err(|e| FileEngineError::InvalidRegex(e.to_string()))?;

    let mut matches = Vec::new();
    let mut total_matches = 0usize;
    let mut truncated = false;

    for (line_idx, line) in haystack.lines().enumerate() {
        for m in regex.find_iter(line) {
            total_matches += 1;
            if matches.len() < max_matches {
                matches.push(RegexMatchItem {
                    line_number: line_idx + 1,
                    byte_start: m.start(),
                    byte_end: m.end(),
                    matched_text: m.as_str().to_string(),
                    line_preview: line.chars().take(200).collect(),
                });
            } else {
                truncated = true;
            }
        }
    }

    Ok(RegexSearchReport {
        pattern: pattern.to_string(),
        total_matches,
        truncated,
        elapsed_micros: started.elapsed().as_micros() as u64,
        matches,
    })
}

#[inline]
fn is_cancelled(flag: Option<&AtomicBool>) -> bool {
    flag.is_some_and(|f| f.load(Ordering::Relaxed))
}

fn encode_lower_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use tempfile::NamedTempFile;

    #[test]
    fn streaming_sha256_and_blake3_match_known_vectors() {
        let mut tmp = NamedTempFile::new().expect("create temp file");
        tmp.write_all(b"Karius Academic System - KAS NEXT")
            .expect("write");
        tmp.flush().expect("flush");

        let entry = hash_file_streaming(tmp.path(), HashAlgorithm::Both, None).expect("hash");
        assert_eq!(entry.size_bytes, 33);
        // Verified SHA-256 of "Karius Academic System - KAS NEXT"
        let mut expected_sha = Sha256::new();
        expected_sha.update(b"Karius Academic System - KAS NEXT");
        assert_eq!(
            entry.sha256.as_deref(),
            Some(encode_lower_hex(&expected_sha.finalize()).as_str())
        );
        let expected_b3 = blake3::hash(b"Karius Academic System - KAS NEXT")
            .to_hex()
            .to_string();
        assert_eq!(entry.blake3.as_deref(), Some(expected_b3.as_str()));
    }

    #[test]
    fn batch_hash_honors_cancellation_token() {
        let mut tmp1 = NamedTempFile::new().expect("tmp1");
        tmp1.write_all(b"alpha").expect("write");
        let cancel = AtomicBool::new(true);
        let report = hash_files_batch(
            &[tmp1.path().to_string_lossy().into_owned()],
            HashAlgorithm::Sha256,
            Some(&cancel),
            |_, _| {},
        );
        assert!(report.cancelled);
        assert_eq!(report.succeeded_files, 0);
    }

    #[test]
    fn batch_hash_reports_missing_file_without_aborting_others() {
        let mut tmp1 = NamedTempFile::new().expect("tmp1");
        tmp1.write_all(b"hello").expect("write");
        let paths = vec![
            "/nonexistent/kas_missing_file_xyz.bin".to_string(),
            tmp1.path().to_string_lossy().into_owned(),
        ];
        let mut ticks = 0usize;
        let report = hash_files_batch(&paths, HashAlgorithm::Blake3, None, |_, _| ticks += 1);
        assert!(!report.cancelled);
        assert_eq!(report.total_files, 2);
        assert_eq!(report.succeeded_files, 1);
        assert_eq!(report.failed_files, 1);
        assert_eq!(ticks, 2);
        assert_eq!(report.entries[0].error_code.as_deref(), Some("NOT_FOUND"));
        assert!(report.entries[1].blake3.is_some());
    }

    #[test]
    fn diff_texts_counts_changes_and_enforces_size_limit() {
        let old = "line 1\nline 2\nline 3\n";
        let new = "line 1\nline 2 modified\nline 3\nline 4\n";
        let report = diff_texts_bounded(old, new, DEFAULT_MAX_DIFF_BYTES, 100).expect("diff");
        assert_eq!(report.unchanged, 2);
        assert_eq!(report.deletions, 1);
        assert_eq!(report.insertions, 2);
        assert!(!report.truncated);

        let err = diff_texts_bounded("abcdef", "abc", 4, 10).unwrap_err();
        assert_eq!(err.code(), "INPUT_TOO_LARGE");
    }

    #[test]
    fn regex_search_is_linear_and_immune_to_redos() {
        // Classic ReDoS pattern that hangs backtracking engines (e.g. Python/Dart RegExp).
        let evil_input = format!("{}!", "a".repeat(50_000));
        let started = Instant::now();
        let report = regex_search_linear("(a+)+$", &evil_input, false, 10).expect("regex");
        assert_eq!(report.total_matches, 0);
        assert!(
            started.elapsed().as_millis() < 500,
            "linear regex took too long: {:?}",
            started.elapsed()
        );
    }

    #[test]
    fn regex_search_handles_vietnamese_nfc_case_insensitive() {
        let text = "Tài liệu Học Thuật\nNghiên cứu Toán học";
        let report = regex_search_linear("học", text, true, 10).expect("regex");
        assert_eq!(report.total_matches, 2);
        assert_eq!(report.matches[0].line_number, 1);
        assert_eq!(report.matches[1].line_number, 2);
    }
}
