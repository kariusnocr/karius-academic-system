import 'dart:convert';
import 'dart:isolate';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:kas_core/kas_core.dart';
import 'package:kas_domain/kas_domain.dart';

/// Pure-Dart baseline implementation of [VectorEnginePort] (`ADR-012`, Candidate C).
///
/// Used both as the measured benchmark baseline against `rust/kas_vector_engine`
/// and as a zero-native-dependency fallback when `libkas_ffi` is unavailable.
///
/// Implements exact RFC 7693 Blake2b-64 signed feature hashing matching
/// `ai/rag.py:local_tfidf_embed` (`local_vi_nfc:<dim>`).
final class DartVectorEngine implements VectorEnginePort {
  const DartVectorEngine();

  @override
  String get engineName => 'dart_vector_baseline';

  @override
  bool get isNativeBacked => false;

  @override
  Future<Result<VectorEmbedBatch>> embedLocalViNfc({
    required List<String> texts,
    int dim = 256,
  }) async {
    if (dim <= 0 || dim > 8192) {
      return Err(
        KasValidationFailure(
          'dim must be in 1..8192, got $dim',
          code: 'INVALID_DIMENSION',
        ),
      );
    }
    final batch = await Isolate.run(() {
      final vectors = <Float32List>[
        for (final text in texts) _localViNfcEmbedSync(text, dim),
      ];
      return VectorEmbedBatch(
        modelId: 'local_vi_nfc:$dim',
        dim: dim,
        vectors: vectors,
      );
    });
    return Ok(batch);
  }

  @override
  Future<Result<List<VectorKnnHit>>> knnSearchFlat({
    required Int64List chunkIds,
    required Float32List matrix,
    required int dim,
    required Float32List query,
    int topK = 20,
    double minScore = 0.0,
  }) async {
    final count = chunkIds.length;
    if (count == 0 || topK <= 0) {
      return const Ok(<VectorKnnHit>[]);
    }
    if (dim <= 0 || dim > 8192) {
      return Err(
        KasValidationFailure(
          'dim must be in 1..8192, got $dim',
          code: 'INVALID_DIMENSION',
        ),
      );
    }
    if (query.length != dim || matrix.length < count * dim) {
      return Err(
        KasValidationFailure(
          'Matrix/query dimensions do not match count=$count dim=$dim',
          code: 'DIMENSION_MISMATCH',
        ),
      );
    }

    final hits = await Isolate.run(
      () => knnSearchFlatSync(
        chunkIds: chunkIds,
        matrix: matrix,
        dim: dim,
        query: query,
        topK: topK,
        minScore: minScore,
      ),
    );
    return Ok(hits);
  }

  /// Synchronous exact top-K dot-product scan over contiguous `Float32List` rows.
  static List<VectorKnnHit> knnSearchFlatSync({
    required Int64List chunkIds,
    required Float32List matrix,
    required int dim,
    required Float32List query,
    required int topK,
    required double minScore,
  }) {
    final count = chunkIds.length;
    if (count == 0 || topK <= 0) return const [];

    // Maintain a bounded list of top-K entries (K is small, typically 10..50).
    final topScores = Float64List(topK);
    final topIds = Int64List(topK);
    var filled = 0;
    var worstIdx = 0;
    var worstScore = double.infinity;

    for (var row = 0; row < count; row++) {
      final base = row * dim;
      var s0 = 0.0;
      var s1 = 0.0;
      var s2 = 0.0;
      var s3 = 0.0;
      var j = 0;
      final limit = dim - (dim & 3);
      while (j < limit) {
        s0 += matrix[base + j] * query[j];
        s1 += matrix[base + j + 1] * query[j + 1];
        s2 += matrix[base + j + 2] * query[j + 2];
        s3 += matrix[base + j + 3] * query[j + 3];
        j += 4;
      }
      var score = (s0 + s1) + (s2 + s3);
      while (j < dim) {
        score += matrix[base + j] * query[j];
        j++;
      }

      if (score < minScore || !score.isFinite) continue;

      if (filled < topK) {
        topScores[filled] = score;
        topIds[filled] = chunkIds[row];
        if (score < worstScore) {
          worstScore = score;
          worstIdx = filled;
        }
        filled++;
      } else if (score > worstScore) {
        topScores[worstIdx] = score;
        topIds[worstIdx] = chunkIds[row];
        var nextWorst = topScores[0];
        var nextIdx = 0;
        for (var k = 1; k < topK; k++) {
          if (topScores[k] < nextWorst) {
            nextWorst = topScores[k];
            nextIdx = k;
          }
        }
        worstScore = nextWorst;
        worstIdx = nextIdx;
      }
    }

    final out = <VectorKnnHit>[
      for (var i = 0; i < filled; i++)
        VectorKnnHit(chunkId: topIds[i], score: topScores[i]),
    ];
    out.sort((a, b) {
      final cmp = b.score.compareTo(a.score);
      return cmp != 0 ? cmp : a.chunkId.compareTo(b.chunkId);
    });
    return out;
  }

  /// Synchronous `local_vi_nfc:<dim>` embedding matching `ai/rag.py:local_tfidf_embed`.
  static Float32List embedLocalViNfcSync(String text, {int dim = 256}) =>
      _localViNfcEmbedSync(text, dim);
}

const Set<String> _stopwordsAscii = {
  'va',
  'cua',
  'la',
  'trong',
  'cho',
  'voi',
  'cac',
  'nhung',
  'mot',
  'duoc',
  'khi',
  'tu',
  'den',
  'nay',
  'do',
  'nhu',
  've',
  'theo',
  'tai',
  'co',
  'khong',
  'da',
  'se',
  'dang',
  'hay',
  'hoac',
  'the',
  'and',
  'for',
  'with',
  'that',
  'this',
  'from',
  'are',
  'was',
  'were',
  'into',
  'about',
};

const Set<String> _stopwordsNfc = {
  'và',
  'của',
  'là',
  'trong',
  'cho',
  'với',
  'các',
  'những',
  'một',
  'được',
  'khi',
  'từ',
  'đến',
  'này',
  'đó',
  'như',
  'về',
  'theo',
  'tại',
  'có',
  'không',
  'đã',
  'sẽ',
  'đang',
  'hay',
  'hoặc',
  'the',
  'and',
  'for',
  'with',
  'that',
  'this',
  'from',
  'are',
  'was',
  'were',
  'into',
  'about',
};

final RegExp _nfcWordRe = RegExp(r'[\p{L}\p{N}]+', unicode: true);
final RegExp _asciiWordRe = RegExp(r'[a-z0-9]+');

Float32List _localViNfcEmbedSync(String text, int dim) {
  final nfcTokens = _tokenizeNfc(text);
  final asciiTokens = _tokenizeAscii(text);
  if (nfcTokens.isEmpty && asciiTokens.isEmpty) {
    return Float32List(dim);
  }

  final features = <String, double>{};
  void add(String key, double w) {
    features[key] = (features[key] ?? 0.0) + w;
  }

  for (final tok in nfcTokens) {
    add('wn:$tok', 2.6);
    if (tok.length >= 3) {
      for (var i = 0; i <= tok.length - 3; i++) {
        add('cn:${tok.substring(i, i + 3)}', 1.1);
      }
    }
  }
  for (var i = 0; i < nfcTokens.length - 1; i++) {
    add('bn:${nfcTokens[i]}_${nfcTokens[i + 1]}', 3.0);
  }
  for (final atok in asciiTokens) {
    add('wa:$atok', 0.25);
  }

  final vec = Float64List(dim);
  for (final entry in features.entries) {
    final digest = _blake2b8(utf8.encode(entry.key));
    final idx =
        (digest[0] | (digest[1] << 8) | (digest[2] << 16) | (digest[3] << 24)) %
            dim;
    final sign = (digest[4] & 1) == 0 ? 1.0 : -1.0;
    final rawW = entry.value;
    final weight = rawW < 1.0 ? rawW : (1.0 + math.log(rawW));
    vec[idx] += sign * weight;
  }

  var normSq = 0.0;
  for (var i = 0; i < dim; i++) {
    normSq += vec[i] * vec[i];
  }
  final norm = math.sqrt(normSq);
  final out = Float32List(dim);
  if (norm <= 1e-12) return out;
  final inv = 1.0 / norm;
  for (var i = 0; i < dim; i++) {
    out[i] = vec[i] * inv;
  }
  return out;
}

List<String> _tokenizeNfc(String text) {
  final lower = text.toLowerCase();
  final out = <String>[];
  for (final m in _nfcWordRe.allMatches(lower)) {
    final tok = m.group(0)!;
    if (tok.length >= 2 && !_stopwordsNfc.contains(tok)) {
      out.add(tok);
    }
  }
  return out;
}

List<String> _tokenizeAscii(String text) {
  final stripped = _stripVietnameseAccents(text);
  final out = <String>[];
  for (final m in _asciiWordRe.allMatches(stripped)) {
    final tok = m.group(0)!;
    if (tok.length >= 2 && !_stopwordsAscii.contains(tok)) {
      out.add(tok);
    }
  }
  return out;
}

const Map<int, String> _vnAccentMap = {
  0x00E0: 'a', 0x00E1: 'a', 0x1EA3: 'a', 0x00E3: 'a', 0x1EA1: 'a',
  0x0103: 'a', 0x1EB1: 'a', 0x1EAF: 'a', 0x1EB3: 'a', 0x1EB5: 'a', 0x1EB7: 'a',
  0x00E2: 'a', 0x1EA7: 'a', 0x1EA5: 'a', 0x1EA9: 'a', 0x1EAB: 'a', 0x1EAD: 'a',
  0x00E8: 'e', 0x00E9: 'e', 0x1EBB: 'e', 0x1EBD: 'e', 0x1EB9: 'e',
  0x00EA: 'e', 0x1EC1: 'e', 0x1EBF: 'e', 0x1EC3: 'e', 0x1EC5: 'e', 0x1EC7: 'e',
  0x00EC: 'i', 0x00ED: 'i', 0x1EC9: 'i', 0x0129: 'i', 0x1ECB: 'i',
  0x00F2: 'o', 0x00F3: 'o', 0x1ECF: 'o', 0x00F5: 'o', 0x1ECD: 'o',
  0x00F4: 'o', 0x1ED3: 'o', 0x1ED1: 'o', 0x1ED5: 'o', 0x1ED7: 'o', 0x1ED9: 'o',
  0x01A1: 'o', 0x1EDD: 'o', 0x1EDB: 'o', 0x1EDF: 'o', 0x1EE1: 'o', 0x1EE3: 'o',
  0x00F9: 'u', 0x00FA: 'u', 0x1EE7: 'u', 0x0169: 'u', 0x1EE5: 'u',
  0x01B0: 'u', 0x1EEB: 'u', 0x1EE9: 'u', 0x1EED: 'u', 0x1EEF: 'u', 0x1EF1: 'u',
  0x1EF3: 'y', 0x00FD: 'y', 0x1EF7: 'y', 0x1EF9: 'y', 0x1EF5: 'y',
  0x0111: 'd', // đ
};

String _stripVietnameseAccents(String input) {
  final sb = StringBuffer();
  for (final rune in input.toLowerCase().runes) {
    if (rune >= 0x0300 && rune <= 0x036F) continue;
    final mapped = _vnAccentMap[rune];
    if (mapped != null) {
      sb.write(mapped);
    } else {
      sb.writeCharCode(rune);
    }
  }
  return sb.toString();
}

// RFC 7693 Blake2b with digest_size = 8 bytes (unkeyed), using native 64-bit Dart VM ints.
const List<int> _blake2bIv = [
  0x6a09e667f3bcc908,
  -0x4498517a7b3558c5, // 0xbb67ae8584caa73b
  0x3c6ef372fe94f82b,
  -0x5ab00ac5a0e2c90f, // 0xa54ff53a5f1d36f1
  0x510e527fade682d1,
  -0x64fa9773d4c193e1, // 0x9b05688c2b3e6c1f
  0x1f83d9abfb41bd6b,
  0x5be0cd19137e2179,
];

const List<List<int>> _blake2bSigma = [
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
  [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
  [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
  [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
  [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
  [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
  [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
  [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
  [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
  [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
  [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
];

int _rotr64(int x, int n) => (x >>> n) | (x << (64 - n));

Uint8List _blake2b8(List<int> input) {
  final h = Int64List.fromList(_blake2bIv);
  // Parameter block: fanout=1, depth=1, digestLength=8 => 0x01010008
  h[0] ^= 0x01010008;

  final len = input.length;
  final block = Uint8List(128);
  var offset = 0;
  var t = 0;

  while (len - offset > 128) {
    block.setRange(0, 128, input, offset);
    offset += 128;
    t += 128;
    _blake2bCompress(h, block, t, false);
  }

  final rem = len - offset;
  block.fillRange(0, 128, 0);
  if (rem > 0) {
    block.setRange(0, rem, input, offset);
  }
  t += rem;
  _blake2bCompress(h, block, t, true);

  final out = Uint8List(8);
  final bd = ByteData.sublistView(out);
  bd.setInt64(0, h[0], Endian.little);
  return out;
}

void _blake2bCompress(Int64List h, Uint8List block, int t, bool last) {
  final v = Int64List(16);
  for (var i = 0; i < 8; i++) {
    v[i] = h[i];
    v[i + 8] = _blake2bIv[i];
  }
  v[12] ^= t;
  if (last) {
    v[14] = ~v[14];
  }

  final m = Int64List(16);
  final bd = ByteData.sublistView(block);
  for (var i = 0; i < 16; i++) {
    m[i] = bd.getInt64(i * 8, Endian.little);
  }

  void g(int a, int b, int c, int d, int x, int y) {
    v[a] = v[a] + v[b] + x;
    v[d] = _rotr64(v[d] ^ v[a], 32);
    v[c] = v[c] + v[d];
    v[b] = _rotr64(v[b] ^ v[c], 24);
    v[a] = v[a] + v[b] + y;
    v[d] = _rotr64(v[d] ^ v[a], 16);
    v[c] = v[c] + v[d];
    v[b] = _rotr64(v[b] ^ v[c], 63);
  }

  for (var r = 0; r < 12; r++) {
    final s = _blake2bSigma[r];
    g(0, 4, 8, 12, m[s[0]], m[s[1]]);
    g(1, 5, 9, 13, m[s[2]], m[s[3]]);
    g(2, 6, 10, 14, m[s[4]], m[s[5]]);
    g(3, 7, 11, 15, m[s[6]], m[s[7]]);
    g(0, 5, 10, 15, m[s[8]], m[s[9]]);
    g(1, 6, 11, 12, m[s[10]], m[s[11]]);
    g(2, 7, 8, 13, m[s[12]], m[s[13]]);
    g(3, 4, 9, 14, m[s[14]], m[s[15]]);
  }

  for (var i = 0; i < 8; i++) {
    h[i] ^= v[i] ^ v[i + 8];
  }
}
