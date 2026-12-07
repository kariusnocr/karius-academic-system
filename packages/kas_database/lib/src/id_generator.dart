import 'dart:math';

/// Time-sortable cryptographically random ID generator (UUIDv7 / >=74-bit entropy).
///
/// Fixes legacy PK collision bugs (`R-13`: 0-bit random `tpl_`/`gview_`, 8-bit random `note_`,
/// and 1-second `undo_batches.batch_id` collisions) while remaining format-compatible.
final class KasIdGenerator {
  KasIdGenerator({Random? random}) : _random = random ?? Random.secure();

  final Random _random;

  /// Generates a standard 32-hex time-sortable identifier (48-bit UTC ms + 80-bit random).
  String newHex32({DateTime? nowUtc}) {
    final ms = (nowUtc ?? DateTime.now().toUtc()).millisecondsSinceEpoch;
    final bytes = List<int>.filled(16, 0);
    bytes[0] = (ms >> 40) & 0xFF;
    bytes[1] = (ms >> 32) & 0xFF;
    bytes[2] = (ms >> 24) & 0xFF;
    bytes[3] = (ms >> 16) & 0xFF;
    bytes[4] = (ms >> 8) & 0xFF;
    bytes[5] = ms & 0xFF;
    for (var i = 6; i < 16; i++) {
      bytes[i] = _random.nextInt(256);
    }
    // Set UUIDv7 version (0111) and RFC 4122 variant (10xx) bits.
    bytes[6] = (bytes[6] & 0x0F) | 0x70;
    bytes[8] = (bytes[8] & 0x3F) | 0x80;

    final sb = StringBuffer();
    for (final b in bytes) {
      sb.write(b.toRadixString(16).padLeft(2, '0'));
    }
    return sb.toString();
  }

  /// Generates a canonical hyphenated UUIDv7 string (used for `vault_id` and `device_id`).
  String newUuidV7({DateTime? nowUtc}) {
    final hex = newHex32(nowUtc: nowUtc);
    return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-'
        '${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
  }

  String newDocUid({DateTime? nowUtc}) => newHex32(nowUtc: nowUtc);
  String newNoteId({DateTime? nowUtc}) => 'note_${newHex32(nowUtc: nowUtc)}';
  String newAnnotationId({DateTime? nowUtc}) =>
      'ann_${newHex32(nowUtc: nowUtc)}';
  String newFlashcardId({DateTime? nowUtc}) => 'fc_${newHex32(nowUtc: nowUtc)}';
  String newCanvasId({DateTime? nowUtc}) =>
      'canvas_${newHex32(nowUtc: nowUtc)}';
  String newCollectionId({DateTime? nowUtc}) =>
      'col_${newHex32(nowUtc: nowUtc)}';
  String newTemplateId({DateTime? nowUtc}) => 'tpl_${newHex32(nowUtc: nowUtc)}';
  String newGraphViewId({DateTime? nowUtc}) =>
      'gview_${newHex32(nowUtc: nowUtc)}';
  String newUndoBatchId(String kind, {DateTime? nowUtc}) =>
      '${kind}_${newHex32(nowUtc: nowUtc)}';
}
