//! High-speed SIMD-friendly vector search & Vietnamese NFC local embedding engine (`ADR-012`).
//!
//! Responsibilities:
//! - Exact bit-compatible port of `ai/rag.py:local_tfidf_embed` (`local_vi_nfc:256` with Blake2b-64
//!   signed feature hashing + Vietnamese NFC unigrams/bigrams/char-3grams + ASCII recall bridge).
//! - Unrolled 8-wide SIMD-vectorizable dot-product top-K KNN search directly over contiguous
//!   L2-normalized `f32` buffers (auto-vectorized to AVX2/SSE4.2 on x86_64 and NEON on arm64-v8a).

use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap};

use blake2::digest::{Update, VariableOutput};
use blake2::Blake2bVar;
use serde::{Deserialize, Serialize};
use unicode_normalization::UnicodeNormalization;

pub const LOCAL_EMBED_DIM: usize = 256;

const STOPWORDS_ASCII: &[&str] = &[
    "va", "cua", "la", "trong", "cho", "voi", "cac", "nhung", "mot", "duoc", "khi", "tu", "den",
    "nay", "do", "nhu", "ve", "theo", "tai", "co", "khong", "da", "se", "dang", "hay", "hoac",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "about",
];

const STOPWORDS_NFC: &[&str] = &[
    "và", "của", "là", "trong", "cho", "với", "các", "những", "một", "được", "khi", "từ", "đến",
    "này", "đó", "như", "về", "theo", "tại", "có", "không", "đã", "sẽ", "đang", "hay", "hoặc",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "about",
];

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VectorKnnHit {
    pub chunk_id: i64,
    pub score: f32,
}

#[derive(Debug, Clone, Copy)]
struct HeapEntry {
    score: f32,
    chunk_id: i64,
}

impl PartialEq for HeapEntry {
    fn eq(&self, other: &Self) -> bool {
        self.chunk_id == other.chunk_id && self.score.to_bits() == other.score.to_bits()
    }
}

impl Eq for HeapEntry {}

// Min-heap ordering: smallest score pops first so we retain top-K highest scores in O(N log K).
impl PartialOrd for HeapEntry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for HeapEntry {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .score
            .total_cmp(&self.score)
            .then_with(|| self.chunk_id.cmp(&other.chunk_id))
    }
}

/// Computes an L2-normalized `local_vi_nfc` embedding vector matching `ai/rag.py:local_tfidf_embed`.
pub fn local_vi_nfc_embed(text: &str, dim: usize) -> Vec<f32> {
    if dim == 0 {
        return Vec::new();
    }
    let nfc_tokens = tokenize_nfc(text);
    let ascii_tokens = tokenize_ascii(text);
    if nfc_tokens.is_empty() && ascii_tokens.is_empty() {
        return vec![0.0; dim];
    }

    let mut features: HashMap<String, f64> = HashMap::with_capacity(nfc_tokens.len() * 4);
    let mut add = |key: String, w: f64| {
        *features.entry(key).or_insert(0.0) += w;
    };

    // Channel 1: NFC unigrams, char-3grams, and bigrams preserving all 6 Vietnamese tones.
    for tok in &nfc_tokens {
        add(format!("wn:{tok}"), 2.6);
        let chars: Vec<char> = tok.chars().collect();
        if chars.len() >= 3 {
            for win in chars.windows(3) {
                let tri: String = win.iter().collect();
                add(format!("cn:{tri}"), 1.1);
            }
        }
    }
    for pair in nfc_tokens.windows(2) {
        add(format!("bn:{}_{}", pair[0], pair[1]), 3.0);
    }

    // Channel 2: Low-weight ASCII recall bridge for accentless Vietnamese queries.
    for atok in &ascii_tokens {
        add(format!("wa:{atok}"), 0.25);
    }

    let mut vec = vec![0.0f64; dim];
    for (feat, raw_w) in features {
        let Ok(mut hasher) = Blake2bVar::new(8) else {
            continue;
        };
        hasher.update(feat.as_bytes());
        let mut digest = [0u8; 8];
        let _ = hasher.finalize_variable(&mut digest);
        let idx = (u32::from_le_bytes([digest[0], digest[1], digest[2], digest[3]]) as usize) % dim;
        let sign = if (digest[4] & 1) == 0 { 1.0 } else { -1.0 };
        let weight = if raw_w < 1.0 { raw_w } else { 1.0 + raw_w.ln() };
        vec[idx] += sign * weight;
    }

    l2_normalize_f64_to_f32(&vec)
}

/// Unrolled 8-wide dot product enabling LLVM auto-vectorization (AVX2/SSE4.2/NEON).
#[inline]
pub fn dot_product_f32(a: &[f32], b: &[f32]) -> f32 {
    debug_assert_eq!(a.len(), b.len());
    let (chunks_a, rem_a) = a.as_chunks::<8>();
    let (chunks_b, rem_b) = b.as_chunks::<8>();

    let mut acc = [0.0f32; 8];
    for (ca, cb) in chunks_a.iter().zip(chunks_b.iter()) {
        acc[0] += ca[0] * cb[0];
        acc[1] += ca[1] * cb[1];
        acc[2] += ca[2] * cb[2];
        acc[3] += ca[3] * cb[3];
        acc[4] += ca[4] * cb[4];
        acc[5] += ca[5] * cb[5];
        acc[6] += ca[6] * cb[6];
        acc[7] += ca[7] * cb[7];
    }

    let mut sum = (acc[0] + acc[1]) + (acc[2] + acc[3]) + (acc[4] + acc[5]) + (acc[6] + acc[7]);
    for (&x, &y) in rem_a.iter().zip(rem_b.iter()) {
        sum += x * y;
    }
    sum
}

/// Exact top-K KNN search over a flat contiguous matrix of L2-normalized vectors (`count * dim`).
pub fn knn_search_flat_f32(
    chunk_ids: &[i64],
    matrix_f32: &[f32],
    dim: usize,
    query_unit: &[f32],
    top_k: usize,
    min_score: f32,
) -> Vec<VectorKnnHit> {
    let count = chunk_ids.len();
    if count == 0 || dim == 0 || top_k == 0 || query_unit.len() != dim {
        return Vec::new();
    }
    if matrix_f32.len() < count.saturating_mul(dim) {
        return Vec::new();
    }

    let mut heap: BinaryHeap<HeapEntry> = BinaryHeap::with_capacity(top_k + 1);
    for (row_idx, &chunk_id) in chunk_ids.iter().enumerate() {
        let start = row_idx * dim;
        let row = &matrix_f32[start..start + dim];
        let score = dot_product_f32(row, query_unit);
        if score < min_score || !score.is_finite() {
            continue;
        }
        if heap.len() < top_k {
            heap.push(HeapEntry { score, chunk_id });
        } else if let Some(worst) = heap.peek() {
            if score > worst.score {
                heap.pop();
                heap.push(HeapEntry { score, chunk_id });
            }
        }
    }

    let mut out: Vec<VectorKnnHit> = heap
        .into_iter()
        .map(|e| VectorKnnHit {
            chunk_id: e.chunk_id,
            score: e.score,
        })
        .collect();
    out.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| a.chunk_id.cmp(&b.chunk_id))
    });
    out
}

fn l2_normalize_f64_to_f32(vec: &[f64]) -> Vec<f32> {
    let norm_sq: f64 = vec.iter().map(|v| v * v).sum();
    let norm = norm_sq.sqrt();
    if norm <= 1e-12 {
        return vec![0.0f32; vec.len()];
    }
    let inv = 1.0 / norm;
    vec.iter().map(|&v| (v * inv) as f32).collect()
}

fn tokenize_nfc(text: &str) -> Vec<String> {
    let normalized: String = text.nfc().collect::<String>().to_lowercase();
    let mut tokens = Vec::new();
    let mut current = String::new();

    for ch in normalized.chars() {
        if ch.is_alphanumeric() {
            current.push(ch);
        } else if !current.is_empty() {
            if current.chars().count() >= 2 && !STOPWORDS_NFC.contains(&current.as_str()) {
                tokens.push(std::mem::take(&mut current));
            } else {
                current.clear();
            }
        }
    }
    if !current.is_empty()
        && current.chars().count() >= 2
        && !STOPWORDS_NFC.contains(&current.as_str())
    {
        tokens.push(current);
    }
    tokens
}

fn tokenize_ascii(text: &str) -> Vec<String> {
    let stripped = strip_vietnamese_accents(text);
    let mut tokens = Vec::new();
    let mut current = String::new();

    for ch in stripped.chars() {
        if ch.is_ascii_alphanumeric() {
            current.push(ch);
        } else if !current.is_empty() {
            if current.len() >= 2 && !STOPWORDS_ASCII.contains(&current.as_str()) {
                tokens.push(std::mem::take(&mut current));
            } else {
                current.clear();
            }
        }
    }
    if !current.is_empty() && current.len() >= 2 && !STOPWORDS_ASCII.contains(&current.as_str()) {
        tokens.push(current);
    }
    tokens
}

fn strip_vietnamese_accents(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.nfd() {
        let code = ch as u32;
        if (0x0300..=0x036F).contains(&code) {
            continue;
        }
        match ch {
            'đ' | 'Đ' => out.push('d'),
            _ => {
                for lc in ch.to_lowercase() {
                    out.push(lc);
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_vi_nfc_embed_is_l2_normalized_and_preserves_vietnamese_tones() {
        let nfc_doc = "Định lý kẹp về giới hạn dãy số";
        let nfd_doc: String = nfc_doc.nfd().collect();
        let v_nfc = local_vi_nfc_embed(nfc_doc, LOCAL_EMBED_DIM);
        let v_nfd = local_vi_nfc_embed(&nfd_doc, LOCAL_EMBED_DIM);
        let v_query_accented = local_vi_nfc_embed("định lý kẹp giới hạn", LOCAL_EMBED_DIM);
        let v_query_ascii = local_vi_nfc_embed("dinh ly kep gioi han", LOCAL_EMBED_DIM);
        let v_unrelated =
            local_vi_nfc_embed("Lập trình hệ điều hành Linux kernel", LOCAL_EMBED_DIM);

        let norm = dot_product_f32(&v_nfc, &v_nfc).sqrt();
        assert!((norm - 1.0).abs() < 1e-5);

        let max_nfd_diff = v_nfc
            .iter()
            .zip(v_nfd.iter())
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        assert!(
            max_nfd_diff < 1e-6,
            "NFD and NFC inputs must embed identically"
        );

        let sim_acc = dot_product_f32(&v_nfc, &v_query_accented);
        let sim_ascii = dot_product_f32(&v_nfc, &v_query_ascii);
        let sim_unrel = dot_product_f32(&v_nfc, &v_unrelated);

        assert!(
            sim_acc > 0.7,
            "Accented Vietnamese NFC match must have strong cosine similarity, got {sim_acc}"
        );
        assert!(
            sim_acc > sim_ascii,
            "Accented Vietnamese NFC match must score higher than ASCII-only"
        );
        assert!(
            sim_acc > sim_unrel,
            "Accented Vietnamese NFC match must outperform unrelated documents"
        );
    }

    #[test]
    fn knn_search_returns_exact_top_k_sorted_descending() {
        let dim = 16;
        let mut matrix = vec![0.0f32; 4 * dim];
        matrix[0] = 1.0; // id 10 -> dot 1.0
        matrix[dim] = 0.5; // id 20 -> dot 0.5
        matrix[2 * dim] = 0.9; // id 30 -> dot 0.9
        matrix[3 * dim] = -0.2; // id 40 -> dot -0.2

        let mut query = vec![0.0f32; dim];
        query[0] = 1.0;

        let hits = knn_search_flat_f32(&[10, 20, 30, 40], &matrix, dim, &query, 2, 0.0);
        assert_eq!(hits.len(), 2);
        assert_eq!(hits[0].chunk_id, 10);
        assert_eq!(hits[1].chunk_id, 30);
    }
}
