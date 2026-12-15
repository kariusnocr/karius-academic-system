//! Versioned C ABI boundary (`kas_ffi`) for KAS NEXT (M2.5 PoC).
//!
//! Safety & Governance invariants (`.agents/rules/03-rust-ffi-and-cross-platform.md`):
//! - Coarse-grained batch operations with JSON envelopes (zero raw-struct layout drift).
//! - No panics may unwind across `extern "C"` (`std::panic::catch_unwind` on every entrypoint).
//! - Explicit ownership: every `*mut c_char` returned by `kas_ffi_*` MUST be freed via
//!   `kas_ffi_string_free`.
//! - Cancellation tokens use opaque heap-allocated `Arc<AtomicBool>` handles managed through
//!   `kas_ffi_cancel_token_{new,cancel,free}`.

use std::collections::HashMap;
use std::ffi::{CStr, CString};
use std::os::raw::c_char;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

use kas_file_engine::{
    diff_texts_bounded, hash_files_batch, regex_search_linear, HashAlgorithm,
    DEFAULT_MAX_DIFF_BYTES,
};
use kas_vector_engine::{knn_search_flat_f32, local_vi_nfc_embed, LOCAL_EMBED_DIM};
use serde::{Deserialize, Serialize};

/// Breaking FFI contract version verified by Dart `kas_ffi` upon library load.
pub const FFI_API_VERSION: u32 = 1;

static NEXT_TOKEN_ID: AtomicU64 = AtomicU64::new(1);

fn token_registry() -> &'static Mutex<HashMap<u64, Arc<AtomicBool>>> {
    static REGISTRY: OnceLock<Mutex<HashMap<u64, Arc<AtomicBool>>>> = OnceLock::new();
    REGISTRY.get_or_init(|| Mutex::new(HashMap::new()))
}

#[derive(Debug, Serialize)]
struct FfiEnvelope<T: Serialize> {
    api_version: u32,
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    error_code: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error_message: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    data: Option<T>,
}

#[derive(Debug, Deserialize)]
struct BatchHashRequest {
    paths: Vec<String>,
    #[serde(default = "default_hash_algorithm")]
    algorithm: HashAlgorithm,
}

fn default_hash_algorithm() -> HashAlgorithm {
    HashAlgorithm::Sha256
}

#[derive(Debug, Deserialize)]
struct DiffTextsRequest {
    old_text: String,
    new_text: String,
    #[serde(default = "default_max_diff_bytes")]
    max_input_bytes: usize,
    #[serde(default = "default_max_output_lines")]
    max_output_lines: usize,
}

fn default_max_diff_bytes() -> usize {
    DEFAULT_MAX_DIFF_BYTES
}

fn default_max_output_lines() -> usize {
    50_000
}

#[derive(Debug, Deserialize)]
struct RegexSearchRequest {
    pattern: String,
    haystack: String,
    #[serde(default)]
    case_insensitive: bool,
    #[serde(default = "default_max_matches")]
    max_matches: usize,
}

fn default_max_matches() -> usize {
    10_000
}

#[derive(Debug, Deserialize)]
struct EmbedLocalViNfcRequest {
    texts: Vec<String>,
    #[serde(default = "default_local_embed_dim")]
    dim: usize,
}

fn default_local_embed_dim() -> usize {
    LOCAL_EMBED_DIM
}

#[derive(Debug, Serialize)]
struct EmbedLocalViNfcResponse {
    model: String,
    dim: usize,
    vectors: Vec<Vec<f32>>,
}

/// Returns the compiled FFI ABI version (`FFI_API_VERSION`).
#[no_mangle]
pub extern "C" fn kas_ffi_api_version() -> u32 {
    FFI_API_VERSION
}

/// Allocates a new cancellation token and returns its non-zero opaque handle.
/// Returns `0` on internal mutex poisoning error.
#[no_mangle]
pub extern "C" fn kas_ffi_cancel_token_new() -> u64 {
    let result = catch_unwind(|| {
        let id = NEXT_TOKEN_ID.fetch_add(1, Ordering::Relaxed);
        let flag = Arc::new(AtomicBool::new(false));
        match token_registry().lock() {
            Ok(mut guard) => {
                guard.insert(id, flag);
                id
            }
            Err(_) => 0,
        }
    });
    result.unwrap_or(0)
}

/// Signals cancellation on a previously allocated token handle.
/// Returns `1` if found and cancelled, `0` otherwise.
#[no_mangle]
pub extern "C" fn kas_ffi_cancel_token_cancel(handle: u64) -> u8 {
    if handle == 0 {
        return 0;
    }
    let result = catch_unwind(|| {
        let guard = match token_registry().lock() {
            Ok(g) => g,
            Err(_) => return 0,
        };
        if let Some(flag) = guard.get(&handle) {
            flag.store(true, Ordering::Relaxed);
            1
        } else {
            0
        }
    });
    result.unwrap_or(0)
}

/// Releases a cancellation token handle from the registry.
#[no_mangle]
pub extern "C" fn kas_ffi_cancel_token_free(handle: u64) {
    if handle == 0 {
        return;
    }
    let _ = catch_unwind(|| {
        if let Ok(mut guard) = token_registry().lock() {
            guard.remove(&handle);
        }
    });
}

/// Coarse-grained batch file hashing.
///
/// # Safety
/// `request_json` must be a valid NUL-terminated UTF-8 C string.
/// The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_hash_files_batch(
    request_json: *const c_char,
    cancel_handle: u64,
) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        let raw = read_c_str(request_json)?;
        let req: BatchHashRequest =
            serde_json::from_str(&raw).map_err(|e| ("INVALID_JSON", e.to_string()))?;
        let cancel_arc = lookup_cancel_flag(cancel_handle);
        let report = hash_files_batch(&req.paths, req.algorithm, cancel_arc.as_deref(), |_, _| {});
        Ok(report)
    }))
}

/// Bounded Myers line diff.
///
/// # Safety
/// `request_json` must be a valid NUL-terminated UTF-8 C string.
/// The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_diff_texts(request_json: *const c_char) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        let raw = read_c_str(request_json)?;
        let req: DiffTextsRequest =
            serde_json::from_str(&raw).map_err(|e| ("INVALID_JSON", e.to_string()))?;
        diff_texts_bounded(
            &req.old_text,
            &req.new_text,
            req.max_input_bytes,
            req.max_output_lines,
        )
        .map_err(|e| (e.code(), e.to_string()))
    }))
}

/// Linear-time regular expression search (ReDoS-immune).
///
/// # Safety
/// `request_json` must be a valid NUL-terminated UTF-8 C string.
/// The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_regex_search(request_json: *const c_char) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        let raw = read_c_str(request_json)?;
        let req: RegexSearchRequest =
            serde_json::from_str(&raw).map_err(|e| ("INVALID_JSON", e.to_string()))?;
        regex_search_linear(
            &req.pattern,
            &req.haystack,
            req.case_insensitive,
            req.max_matches,
        )
        .map_err(|e| (e.code(), e.to_string()))
    }))
}

/// Batch Vietnamese NFC local embedding (`local_vi_nfc:<dim>`).
///
/// # Safety
/// `request_json` must be a valid NUL-terminated UTF-8 C string.
/// The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_embed_local_vi_nfc(request_json: *const c_char) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        let raw = read_c_str(request_json)?;
        let req: EmbedLocalViNfcRequest =
            serde_json::from_str(&raw).map_err(|e| ("INVALID_JSON", e.to_string()))?;
        if req.dim == 0 || req.dim > 8192 {
            return Err((
                "INVALID_DIMENSION",
                format!("dim must be in 1..=8192, got {}", req.dim),
            ));
        }
        let vectors: Vec<Vec<f32>> = req
            .texts
            .iter()
            .map(|t| local_vi_nfc_embed(t, req.dim))
            .collect();
        Ok(EmbedLocalViNfcResponse {
            model: format!("local_vi_nfc:{}", req.dim),
            dim: req.dim,
            vectors,
        })
    }))
}

/// Zero-copy SIMD-vectorizable top-K KNN search over contiguous L2-normalized `f32` vectors.
///
/// # Safety
/// - When `count > 0`, `chunk_ids` must point to at least `count` contiguous `i64` elements,
///   `matrix` must point to at least `count * dim` contiguous `f32` elements, and `query`
///   must point to at least `dim` contiguous `f32` elements.
/// - The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_vector_knn_f32(
    chunk_ids: *const i64,
    matrix: *const f32,
    count: usize,
    dim: usize,
    query: *const f32,
    top_k: usize,
    min_score: f32,
) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        if count == 0 || top_k == 0 {
            return Ok(Vec::new());
        }
        if dim == 0 || dim > 8192 {
            return Err((
                "INVALID_DIMENSION",
                format!("dim must be in 1..=8192, got {dim}"),
            ));
        }
        if chunk_ids.is_null() || matrix.is_null() || query.is_null() {
            return Err((
                "NULL_POINTER",
                "chunk_ids, matrix, and query pointers must be non-null when count > 0".to_string(),
            ));
        }
        let total_floats = count
            .checked_mul(dim)
            .ok_or(("OVERFLOW", "count * dim overflowed usize".to_string()))?;

        let ids_slice = std::slice::from_raw_parts(chunk_ids, count);
        let matrix_slice = std::slice::from_raw_parts(matrix, total_floats);
        let query_slice = std::slice::from_raw_parts(query, dim);

        Ok(knn_search_flat_f32(
            ids_slice,
            matrix_slice,
            dim,
            query_slice,
            top_k,
            min_score,
        ))
    }))
}

#[derive(Debug, Deserialize)]
struct EvalFprPair {
    reference: String,
    hypothesis: String,
    #[serde(default = "default_min_fpr")]
    min_fpr: f64,
}

fn default_min_fpr() -> f64 {
    0.92
}

#[derive(Debug, Deserialize)]
struct EvalFprBatchRequest {
    pairs: Vec<EvalFprPair>,
}

#[derive(Debug, Serialize)]
struct EvalFprItemResult {
    reference_chars: usize,
    hypothesis_chars: usize,
    char_edits: usize,
    word_edits: usize,
    cer: f64,
    wer: f64,
    char_ratio: f64,
    fpr: f64,
    missing_numbers: Vec<String>,
    omission_suspected: bool,
    pass: bool,
}

fn collapse_ws(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut in_ws = false;
    for ch in input.trim().chars() {
        if ch.is_whitespace() {
            if !in_ws {
                out.push(' ');
                in_ws = true;
            }
        } else {
            out.push(ch);
            in_ws = false;
        }
    }
    out
}

fn levenshtein_slice<T: PartialEq>(a: &[T], b: &[T]) -> usize {
    if a.is_empty() {
        return b.len();
    }
    if b.is_empty() {
        return a.len();
    }
    let (short, long) = if a.len() <= b.len() { (a, b) } else { (b, a) };
    let mut prev: Vec<usize> = (0..=short.len()).collect();
    let mut curr = vec![0_usize; short.len() + 1];
    for item_l in long {
        curr[0] = prev[0] + 1;
        for (j, item_s) in short.iter().enumerate() {
            let cost = usize::from(item_l != item_s);
            let del = prev[j + 1] + 1;
            let ins = curr[j] + 1;
            let sub = prev[j] + cost;
            curr[j + 1] = del.min(ins).min(sub);
        }
        std::mem::swap(&mut prev, &mut curr);
    }
    prev[short.len()]
}

fn extract_numbers(text: &str) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut nums = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        if chars[i].is_ascii_digit() {
            let start = i;
            i += 1;
            while i < chars.len() {
                let is_sep = (chars[i] == '.' || chars[i] == ',')
                    && i + 1 < chars.len()
                    && chars[i + 1].is_ascii_digit();
                if chars[i].is_ascii_digit() || is_sep {
                    i += 1;
                } else {
                    break;
                }
            }
            nums.push(chars[start..i].iter().collect());
        } else {
            i += 1;
        }
    }
    nums
}

fn round6(v: f64) -> f64 {
    (v * 1_000_000.0).round() / 1_000_000.0
}

fn eval_single_fpr(pair: &EvalFprPair) -> EvalFprItemResult {
    let ref_norm = collapse_ws(&pair.reference);
    let hyp_norm = collapse_ws(&pair.hypothesis);

    let ref_chars: Vec<char> = ref_norm.chars().collect();
    let hyp_chars: Vec<char> = hyp_norm.chars().collect();
    let char_edits = levenshtein_slice(&ref_chars, &hyp_chars);
    let cer = if ref_chars.is_empty() && hyp_chars.is_empty() {
        0.0
    } else if ref_chars.is_empty() {
        1.0
    } else {
        char_edits as f64 / ref_chars.len() as f64
    };

    let ref_words: Vec<&str> = if ref_norm.is_empty() {
        Vec::new()
    } else {
        ref_norm.split(' ').collect()
    };
    let hyp_words: Vec<&str> = if hyp_norm.is_empty() {
        Vec::new()
    } else {
        hyp_norm.split(' ').collect()
    };
    let word_edits = levenshtein_slice(&ref_words, &hyp_words);
    let wer = if ref_words.is_empty() && hyp_words.is_empty() {
        0.0
    } else if ref_words.is_empty() {
        1.0
    } else {
        word_edits as f64 / ref_words.len() as f64
    };

    let char_ratio = if ref_chars.is_empty() {
        1.0
    } else {
        hyp_chars.len() as f64 / ref_chars.len() as f64
    };

    let ref_nums = extract_numbers(&ref_norm);
    let hyp_nums = extract_numbers(&hyp_norm);
    let mut hyp_counts: HashMap<&str, usize> = HashMap::new();
    for n in &hyp_nums {
        *hyp_counts.entry(n.as_str()).or_insert(0) += 1;
    }
    let mut ref_counts: HashMap<&str, usize> = HashMap::new();
    for n in &ref_nums {
        *ref_counts.entry(n.as_str()).or_insert(0) += 1;
    }
    let mut missing_numbers = Vec::new();
    for n in &ref_nums {
        let rc = ref_counts.get(n.as_str()).copied().unwrap_or(0);
        let hc = hyp_counts.get(n.as_str()).copied().unwrap_or(0);
        if hc < rc && missing_numbers.len() < 20 {
            missing_numbers.push(n.clone());
        }
    }

    let fpr = ((1.0 - cer.min(1.0)) * char_ratio.min(1.0)).clamp(0.0, 1.0);
    let omission_suspected = char_ratio < pair.min_fpr
        || (!ref_nums.is_empty() && (missing_numbers.len() as f64 / ref_nums.len() as f64) > 0.1);
    let pass = (!omission_suspected) && fpr >= pair.min_fpr;

    EvalFprItemResult {
        reference_chars: ref_chars.len(),
        hypothesis_chars: hyp_chars.len(),
        char_edits,
        word_edits,
        cer: round6(cer),
        wer: round6(wer),
        char_ratio: round6(char_ratio),
        fpr: round6(fpr),
        missing_numbers,
        omission_suspected,
        pass,
    }
}

/// Coarse-grained native Rust batch Faithful Preservation Rate (FPR) & CER/WER evaluator (`ADR-013` Pha 2 / `R7`).
///
/// # Safety
/// `request_json` must be a valid NUL-terminated UTF-8 C string.
/// The returned pointer must be released with `kas_ffi_string_free`.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_eval_fpr_batch(request_json: *const c_char) -> *mut c_char {
    ffi_guard(AssertUnwindSafe(|| {
        let raw = read_c_str(request_json)?;
        let req: EvalFprBatchRequest =
            serde_json::from_str(&raw).map_err(|e| ("INVALID_JSON", e.to_string()))?;
        let results: Vec<EvalFprItemResult> = req.pairs.iter().map(eval_single_fpr).collect();
        Ok(results)
    }))
}

/// Frees a UTF-8 C string previously allocated and returned by `kas_ffi_*`.
///
/// # Safety
/// `ptr` must be null or a pointer returned by a `kas_ffi_*` function that has not yet been freed.
#[no_mangle]
pub unsafe extern "C" fn kas_ffi_string_free(ptr: *mut c_char) {
    if ptr.is_null() {
        return;
    }
    let _ = catch_unwind(AssertUnwindSafe(|| {
        drop(CString::from_raw(ptr));
    }));
}

fn lookup_cancel_flag(handle: u64) -> Option<Arc<AtomicBool>> {
    if handle == 0 {
        return None;
    }
    token_registry()
        .lock()
        .ok()
        .and_then(|guard| guard.get(&handle).cloned())
}

unsafe fn read_c_str(ptr: *const c_char) -> Result<String, (&'static str, String)> {
    if ptr.is_null() {
        return Err(("NULL_POINTER", "request_json pointer was null".to_string()));
    }
    CStr::from_ptr(ptr)
        .to_str()
        .map(ToOwned::to_owned)
        .map_err(|e| ("INVALID_UTF8", e.to_string()))
}

fn ffi_guard<T, F>(f: AssertUnwindSafe<F>) -> *mut c_char
where
    T: Serialize,
    F: FnOnce() -> Result<T, (&'static str, String)>,
{
    let envelope = match catch_unwind(f) {
        Ok(Ok(data)) => FfiEnvelope {
            api_version: FFI_API_VERSION,
            ok: true,
            error_code: None,
            error_message: None,
            data: Some(data),
        },
        Ok(Err((code, msg))) => FfiEnvelope::<T> {
            api_version: FFI_API_VERSION,
            ok: false,
            error_code: Some(code.to_string()),
            error_message: Some(msg),
            data: None,
        },
        Err(_) => FfiEnvelope::<T> {
            api_version: FFI_API_VERSION,
            ok: false,
            error_code: Some("NATIVE_PANIC".to_string()),
            error_message: Some("unexpected panic caught at kas_ffi boundary".to_string()),
            data: None,
        },
    };

    let json = serde_json::to_string(&envelope).unwrap_or_else(|_| {
        r#"{"api_version":1,"ok":false,"error_code":"SERIALIZATION_ERROR","error_message":"failed to serialize response"}"#
            .to_string()
    });
    into_raw_c_string(json)
}

fn into_raw_c_string(s: String) -> *mut c_char {
    // Strip interior NULs defensively so CString::new never panics.
    let sanitized = if s.as_bytes().contains(&0) {
        s.replace('\0', "")
    } else {
        s
    };
    match CString::new(sanitized) {
        Ok(cs) => cs.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::CString;

    unsafe fn take_string(ptr: *mut c_char) -> String {
        assert!(!ptr.is_null());
        let s = CStr::from_ptr(ptr).to_string_lossy().into_owned();
        kas_ffi_string_free(ptr);
        s
    }

    #[test]
    fn ffi_api_version_and_cancel_lifecycle() {
        assert_eq!(kas_ffi_api_version(), FFI_API_VERSION);
        let h = kas_ffi_cancel_token_new();
        assert_ne!(h, 0);
        assert_eq!(kas_ffi_cancel_token_cancel(h), 1);
        kas_ffi_cancel_token_free(h);
        assert_eq!(kas_ffi_cancel_token_cancel(h), 0);
    }

    #[test]
    fn ffi_handles_null_and_invalid_json_safely() {
        unsafe {
            let null_resp = take_string(kas_ffi_diff_texts(std::ptr::null()));
            assert!(null_resp.contains(r#""ok":false"#));
            assert!(null_resp.contains("NULL_POINTER"));

            let bad = CString::new("{not-json").expect("cstr");
            let bad_resp = take_string(kas_ffi_regex_search(bad.as_ptr()));
            assert!(bad_resp.contains(r#""ok":false"#));
            assert!(bad_resp.contains("INVALID_JSON"));
        }
    }

    #[test]
    fn ffi_diff_and_regex_roundtrip() {
        unsafe {
            let diff_req =
                CString::new(r#"{"old_text":"a\nb\n","new_text":"a\nc\n"}"#).expect("cstr");
            let diff_resp = take_string(kas_ffi_diff_texts(diff_req.as_ptr()));
            assert!(diff_resp.contains(r#""ok":true"#));
            assert!(diff_resp.contains(r#""insertions":1"#));
            assert!(diff_resp.contains(r#""deletions":1"#));

            let regex_req = CString::new(
                r#"{"pattern":"kas-[0-9]+","haystack":"doc kas-42\ndoc kas-99","case_insensitive":true}"#,
            )
            .expect("cstr");
            let regex_resp = take_string(kas_ffi_regex_search(regex_req.as_ptr()));
            assert!(regex_resp.contains(r#""ok":true"#));
            assert!(regex_resp.contains(r#""total_matches":2"#));
        }
    }

    #[test]
    fn ffi_vector_embed_and_knn_roundtrip() {
        unsafe {
            let embed_req = CString::new(
                r#"{"texts":["Định lý kẹp về giới hạn dãy số","Lập trình Linux kernel"],"dim":256}"#,
            )
            .expect("cstr");
            let embed_resp = take_string(kas_ffi_embed_local_vi_nfc(embed_req.as_ptr()));
            assert!(embed_resp.contains(r#""ok":true"#));
            assert!(embed_resp.contains(r#""model":"local_vi_nfc:256""#));

            let ids = [101_i64, 202_i64];
            let v1 = local_vi_nfc_embed("Định lý kẹp về giới hạn dãy số", 256);
            let v2 = local_vi_nfc_embed("Lập trình Linux kernel", 256);
            let mut matrix = Vec::with_capacity(512);
            matrix.extend_from_slice(&v1);
            matrix.extend_from_slice(&v2);
            let query = local_vi_nfc_embed("định lý kẹp giới hạn", 256);

            let knn_resp = take_string(kas_ffi_vector_knn_f32(
                ids.as_ptr(),
                matrix.as_ptr(),
                2,
                256,
                query.as_ptr(),
                1,
                0.0,
            ));
            assert!(knn_resp.contains(r#""ok":true"#));
            assert!(knn_resp.contains(r#""chunk_id":101"#));

            let null_knn = take_string(kas_ffi_vector_knn_f32(
                std::ptr::null(),
                matrix.as_ptr(),
                2,
                256,
                query.as_ptr(),
                1,
                0.0,
            ));
            assert!(null_knn.contains(r#""ok":false"#));
            assert!(null_knn.contains("NULL_POINTER"));
        }
    }

    #[test]
    fn ffi_eval_fpr_batch_faithful_and_omission_guard() {
        unsafe {
            let req = CString::new(
                r#"{"pairs":[
                    {"reference":"Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.","hypothesis":"Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.","min_fpr":0.95},
                    {"reference":"Chương 1 (năm 1010): Lý Công Uẩn dời đô về Thăng Long gồm 214 chữ Hán.","hypothesis":"Lý Công Uẩn dời đô.","min_fpr":0.92}
                ]}"#,
            )
            .expect("cstr");
            let resp = take_string(kas_ffi_eval_fpr_batch(req.as_ptr()));
            assert!(resp.contains(r#""ok":true"#));
            assert!(resp.contains(r#""fpr":1.0"#));
            assert!(resp.contains(r#""omission_suspected":true"#));
            assert!(resp.contains(r#""1010""#));
            assert!(resp.contains(r#""214""#));

            let null_resp = take_string(kas_ffi_eval_fpr_batch(std::ptr::null()));
            assert!(null_resp.contains(r#""ok":false"#));
            assert!(null_resp.contains("NULL_POINTER"));
        }
    }
}
