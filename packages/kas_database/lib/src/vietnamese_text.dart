/// Vietnamese diacritic stripping & FTS5 query normalization matching `core/utils.py:strip_accents`.
final class VietnameseText {
  const VietnameseText._();

  static const Map<String, String> _vietnameseCharMap = {
    'à': 'a',
    'á': 'a',
    'ạ': 'a',
    'ả': 'a',
    'ã': 'a',
    'â': 'a',
    'ầ': 'a',
    'ấ': 'a',
    'ậ': 'a',
    'ẩ': 'a',
    'ẫ': 'a',
    'ă': 'a',
    'ằ': 'a',
    'ắ': 'a',
    'ặ': 'a',
    'ẳ': 'a',
    'ẵ': 'a',
    'À': 'a',
    'Á': 'a',
    'Ạ': 'a',
    'Ả': 'a',
    'Ã': 'a',
    'Â': 'a',
    'Ầ': 'a',
    'Ấ': 'a',
    'Ậ': 'a',
    'Ẩ': 'a',
    'Ẫ': 'a',
    'Ă': 'a',
    'Ằ': 'a',
    'Ắ': 'a',
    'Ặ': 'a',
    'Ẳ': 'a',
    'Ẵ': 'a',
    'è': 'e',
    'é': 'e',
    'ẹ': 'e',
    'ẻ': 'e',
    'ẽ': 'e',
    'ê': 'e',
    'ề': 'e',
    'ế': 'e',
    'ệ': 'e',
    'ể': 'e',
    'ễ': 'e',
    'È': 'e',
    'É': 'e',
    'Ẹ': 'e',
    'Ẻ': 'e',
    'Ẽ': 'e',
    'Ê': 'e',
    'Ề': 'e',
    'Ế': 'e',
    'Ệ': 'e',
    'Ể': 'e',
    'Ễ': 'e',
    'ì': 'i',
    'í': 'i',
    'ị': 'i',
    'ỉ': 'i',
    'ĩ': 'i',
    'Ì': 'i',
    'Í': 'i',
    'Ị': 'i',
    'Ỉ': 'i',
    'Ĩ': 'i',
    'ò': 'o',
    'ó': 'o',
    'ọ': 'o',
    'ỏ': 'o',
    'õ': 'o',
    'ô': 'o',
    'ồ': 'o',
    'ố': 'o',
    'ộ': 'o',
    'ổ': 'o',
    'ỗ': 'o',
    'ơ': 'o',
    'ờ': 'o',
    'ớ': 'o',
    'ợ': 'o',
    'ở': 'o',
    'ỡ': 'o',
    'Ò': 'o',
    'Ó': 'o',
    'Ọ': 'o',
    'Ỏ': 'o',
    'Õ': 'o',
    'Ô': 'o',
    'Ồ': 'o',
    'Ố': 'o',
    'Ộ': 'o',
    'Ổ': 'o',
    'Ỗ': 'o',
    'Ơ': 'o',
    'Ờ': 'o',
    'Ớ': 'o',
    'Ợ': 'o',
    'Ở': 'o',
    'Ỡ': 'o',
    'ù': 'u',
    'ú': 'u',
    'ụ': 'u',
    'ủ': 'u',
    'ũ': 'u',
    'ư': 'u',
    'ừ': 'u',
    'ứ': 'u',
    'ự': 'u',
    'ử': 'u',
    'ữ': 'u',
    'Ù': 'u',
    'Ú': 'u',
    'Ụ': 'u',
    'Ủ': 'u',
    'Ũ': 'u',
    'Ư': 'u',
    'Ừ': 'u',
    'Ứ': 'u',
    'Ự': 'u',
    'Ử': 'u',
    'Ữ': 'u',
    'ỳ': 'y',
    'ý': 'y',
    'ỵ': 'y',
    'ỷ': 'y',
    'ỹ': 'y',
    'Ỳ': 'y',
    'Ý': 'y',
    'Ỵ': 'y',
    'Ỷ': 'y',
    'Ỹ': 'y',
    'đ': 'd',
    'Đ': 'd',
  };

  /// Strips combining diacritics (NFD) and precomposed Vietnamese accents (NFC) to lowercase ASCII.
  static String stripAccents(String input) {
    final sb = StringBuffer();
    for (final rune in input.runes) {
      // Skip Unicode combining diacritical marks (U+0300..U+036F) for NFD inputs.
      if (rune >= 0x0300 && rune <= 0x036F) {
        continue;
      }
      final ch = String.fromCharCode(rune);
      final mapped = _vietnameseCharMap[ch];
      sb.write(mapped ?? ch.toLowerCase());
    }
    return sb.toString();
  }

  /// Builds a safe FTS5 MATCH expression supporting both accented and accentless tokens.
  static String buildFts5Query(String rawQuery) {
    final stripped = stripAccents(rawQuery);
    final tokens = RegExp(r'[a-z0-9_]+')
        .allMatches(stripped)
        .map((m) => m.group(0)!)
        .where((t) => t.isNotEmpty)
        .toList(growable: false);
    if (tokens.isEmpty) return '';
    return tokens.map((t) => '"$t"*').join(' AND ');
  }
}
