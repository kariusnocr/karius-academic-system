/// A heading-aware academic text chunk ready for FTS5 + dense vector indexing.
final class TextChunkDraft {
  const TextChunkDraft({
    required this.chunkIndex,
    required this.pageNo,
    required this.heading,
    required this.locator,
    required this.text,
  });

  final int chunkIndex;
  final int pageNo;
  final String heading;
  final String locator;
  final String text;
}

/// Deterministic heading-aware academic text chunker matching KAS v3.0 chunk targets.
final class AcademicTextChunker {
  const AcademicTextChunker({
    this.targetChars = 900,
    this.overlapChars = 120,
    this.maxChunksPerDoc = 400,
  });

  final int targetChars;
  final int overlapChars;
  final int maxChunksPerDoc;

  static final RegExp _headingRe = RegExp(r'^\s{0,3}(#{1,6})\s+(.+?)\s*$');

  List<TextChunkDraft> split(String text, {int defaultPageNo = 1}) {
    final normalized = text.replaceAll('\r\n', '\n').trim();
    if (normalized.isEmpty) return const [];

    final paragraphs = normalized.split(RegExp(r'\n{2,}'));
    final chunks = <TextChunkDraft>[];
    var currentHeading = '';
    final buffer = StringBuffer();

    void flush() {
      final body = buffer.toString().trim();
      buffer.clear();
      if (body.isEmpty || chunks.length >= maxChunksPerDoc) return;
      final idx = chunks.length;
      final locator = currentHeading.isEmpty
          ? 'chunk:$idx'
          : 'heading:$currentHeading#chunk:$idx';
      chunks.add(
        TextChunkDraft(
          chunkIndex: idx,
          pageNo: defaultPageNo,
          heading: currentHeading,
          locator: locator,
          text: body,
        ),
      );
    }

    for (final rawPara in paragraphs) {
      if (chunks.length >= maxChunksPerDoc) break;
      final para = rawPara.trim();
      if (para.isEmpty) continue;

      final firstLine = para.split('\n').first;
      final headingMatch = _headingRe.firstMatch(firstLine);
      if (headingMatch != null) {
        if (buffer.isNotEmpty) {
          flush();
        }
        currentHeading = headingMatch.group(2)!.trim();
      }

      if (buffer.length + para.length + 2 > targetChars && buffer.isNotEmpty) {
        final tail = buffer.toString();
        flush();
        if (overlapChars > 0 && tail.length > overlapChars) {
          buffer.write(tail.substring(tail.length - overlapChars).trimLeft());
          buffer.write('\n\n');
        }
      }

      if (para.length > targetChars) {
        // Hard-split oversized single paragraphs cleanly along whitespace when possible.
        var start = 0;
        while (start < para.length && chunks.length < maxChunksPerDoc) {
          var end = (start + targetChars).clamp(0, para.length);
          if (end < para.length) {
            final space = para.lastIndexOf(' ', end);
            if (space > start + (targetChars ~/ 2)) {
              end = space;
            }
          }
          if (buffer.isNotEmpty) {
            flush();
          }
          buffer.write(para.substring(start, end).trim());
          flush();
          if (end >= para.length) break;
          start = (end - overlapChars).clamp(start + 1, para.length);
        }
      } else {
        if (buffer.isNotEmpty) buffer.write('\n\n');
        buffer.write(para);
      }
    }

    if (buffer.isNotEmpty && chunks.length < maxChunksPerDoc) {
      flush();
    }
    return chunks;
  }
}
