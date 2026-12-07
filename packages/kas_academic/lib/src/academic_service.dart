import 'dart:convert';

import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';

final class AcademicDocumentRecord {
  const AcademicDocumentRecord({
    required this.docUid,
    required this.itemId,
    required this.name,
    required this.parentPath,
    required this.mimeType,
    required this.sizeBytes,
    required this.sha256,
    required this.contentStatus,
    required this.isStarred,
    required this.readingStatus,
    required this.readingLocator,
    required this.readingProgress,
  });

  final String docUid;
  final String itemId;
  final String name;
  final String parentPath;
  final String mimeType;
  final int sizeBytes;
  final String sha256;
  final String contentStatus;
  final bool isStarred;
  final String readingStatus;
  final String readingLocator;
  final double readingProgress;

  Map<String, Object?> toJson() => {
        'doc_uid': docUid,
        'item_id': itemId,
        'name': name,
        'parent_path': parentPath,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
        'sha256': sha256,
        'content_status': contentStatus,
        'is_starred': isStarred,
        'reading_status': readingStatus,
        'reading_locator': readingLocator,
        'reading_progress': readingProgress,
      };
}

final class AcademicAnnotationRecord {
  const AcademicAnnotationRecord({
    required this.annId,
    required this.docUid,
    required this.locator,
    required this.quoteText,
    required this.noteMd,
    required this.color,
    required this.createdAt,
  });

  final String annId;
  final String docUid;
  final String locator;
  final String quoteText;
  final String noteMd;
  final String color;
  final String createdAt;
}

final class AcademicDashboardMetrics {
  const AcademicDashboardMetrics({
    required this.documentCount,
    required this.missingDocumentCount,
    required this.noteCount,
    required this.linkCount,
    required this.annotationCount,
    required this.flashcardCount,
    required this.dueFlashcardCount,
    required this.tagCount,
    required this.collectionCount,
  });

  final int documentCount;
  final int missingDocumentCount;
  final int noteCount;
  final int linkCount;
  final int annotationCount;
  final int flashcardCount;
  final int dueFlashcardCount;
  final int tagCount;
  final int collectionCount;

  Map<String, Object?> toJson() => {
        'documents': documentCount,
        'missing_documents': missingDocumentCount,
        'notes': noteCount,
        'knowledge_links': linkCount,
        'annotations': annotationCount,
        'flashcards': flashcardCount,
        'due_flashcards': dueFlashcardCount,
        'tags': tagCount,
        'collections': collectionCount,
      };
}

/// Core Academic Store service (Documents, Reading Progress, Tags, Collections, Annotations, Citations).
final class AcademicLibraryService {
  AcademicLibraryService(this._db, {KasIdGenerator? idGenerator})
      : _ids = idGenerator ?? KasIdGenerator();

  final KasDriftDatabase _db;
  final KasIdGenerator _ids;

  Future<List<AcademicDocumentRecord>> listDocuments({
    String? searchQuery,
    String? readingStatus,
    bool starredOnly = false,
    String? tagName,
    String? collectionId,
    int limit = 200,
  }) async {
    Set<String>? ftsItemIds;
    if (searchQuery != null && searchQuery.trim().isNotEmpty) {
      ftsItemIds =
          (await _db.searchItemIdsFts(searchQuery, limit: limit)).toSet();
      if (ftsItemIds.isEmpty) return const [];
    }

    final sql = StringBuffer('''
SELECT d.doc_uid, d.item_id, d.size, d.sha256, d.content_status, d.is_starred,
       d.reading_status, d.reading_locator, d.reading_progress,
       COALESCE(i.name, d.item_id) AS name,
       COALESCE(i.parent_path, '') AS parent_path,
       COALESCE(i.mime_type, 'application/octet-stream') AS mime_type
FROM documents d
LEFT JOIN items i ON i.id = d.item_id
''');

    final conditions = <String>[];
    final vars = <Variable<Object>>[];

    if (tagName != null && tagName.trim().isNotEmpty) {
      sql.write(
        'JOIN document_tags dt ON dt.doc_uid = d.doc_uid '
        'JOIN tags t ON t.tag_id = dt.tag_id ',
      );
      conditions.add('t.name = ?');
      vars.add(Variable.withString(tagName.trim()));
    }
    if (collectionId != null && collectionId.trim().isNotEmpty) {
      sql.write('JOIN collection_items ci ON ci.doc_uid = d.doc_uid ');
      conditions.add('ci.col_id = ?');
      vars.add(Variable.withString(collectionId.trim()));
    }
    if (readingStatus != null && readingStatus.trim().isNotEmpty) {
      conditions.add('d.reading_status = ?');
      vars.add(Variable.withString(readingStatus.trim()));
    }
    if (starredOnly) {
      conditions.add('d.is_starred = 1');
    }

    if (conditions.isNotEmpty) {
      sql.write('WHERE ${conditions.join(' AND ')} ');
    }
    sql.write('ORDER BY d.is_starred DESC, d.updated_at DESC LIMIT ?');
    vars.add(Variable.withInt(limit));

    final rows = await _db.customSelect(sql.toString(), variables: vars).get();
    final out = <AcademicDocumentRecord>[];
    for (final r in rows) {
      final itemId = r.read<String>('item_id');
      if (ftsItemIds != null && !ftsItemIds.contains(itemId)) continue;
      out.add(
        AcademicDocumentRecord(
          docUid: r.read<String>('doc_uid'),
          itemId: itemId,
          name: r.read<String>('name'),
          parentPath: r.read<String>('parent_path'),
          mimeType: r.read<String>('mime_type'),
          sizeBytes: r.read<int>('size'),
          sha256: r.read<String>('sha256'),
          contentStatus: r.read<String>('content_status'),
          isStarred: r.read<int>('is_starred') == 1,
          readingStatus: r.read<String>('reading_status'),
          readingLocator: r.read<String>('reading_locator'),
          readingProgress: r.read<double>('reading_progress'),
        ),
      );
    }
    return out;
  }

  Future<Result<void>> updateReadingState({
    required String docUid,
    String? readingStatus,
    String? readingLocator,
    double? readingProgress,
    bool? isStarred,
  }) async {
    final existing = await _db.customSelect(
      'SELECT doc_uid FROM documents WHERE doc_uid = ?',
      variables: [Variable.withString(docUid)],
    ).get();
    if (existing.isEmpty) {
      return Err(KasNotFoundFailure('Document not found: $docUid'));
    }
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      '''
UPDATE documents
SET reading_status = COALESCE(?, reading_status),
    reading_locator = COALESCE(?, reading_locator),
    reading_progress = COALESCE(?, reading_progress),
    is_starred = COALESCE(?, is_starred),
    updated_at = ?
WHERE doc_uid = ?
''',
      [
        readingStatus,
        readingLocator,
        readingProgress,
        isStarred == null ? null : (isStarred ? 1 : 0),
        now,
        docUid,
      ],
    );
    return const Ok(null);
  }

  Future<int> attachTagToDocument({
    required String docUid,
    required String tagName,
    String color = '#2B4C7E',
    String parentTag = '',
  }) async {
    final clean = tagName.trim();
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    return _db.transaction(() async {
      await _db.customStatement(
        'INSERT OR IGNORE INTO tags(name, color, parent_tag, created_at) VALUES (?, ?, ?, ?)',
        [clean, color, parentTag, now],
      );
      final tagId = (await _db.customSelect(
        'SELECT tag_id FROM tags WHERE name = ?',
        variables: [Variable.withString(clean)],
      ).getSingle())
          .read<int>('tag_id');
      await _db.customStatement(
        'INSERT OR IGNORE INTO document_tags(doc_uid, tag_id, created_at) VALUES (?, ?, ?)',
        [docUid, tagId, now],
      );
      return tagId;
    });
  }

  Future<String> createCollection({
    required String name,
    String description = '',
    Map<String, Object?> filter = const {},
  }) async {
    final colId = _ids.newCollectionId();
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      '''
INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at)
VALUES (?, ?, ?, ?, ?, ?)
''',
      [colId, name.trim(), description, jsonEncode(filter), now, now],
    );
    return colId;
  }

  Future<void> addDocumentToCollection({
    required String colId,
    required String docUid,
  }) async {
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      'INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)',
      [colId, docUid, now],
    );
  }

  Future<AcademicAnnotationRecord> addAnnotation({
    required String docUid,
    String itemId = '',
    required String locator,
    required String quoteText,
    String noteMd = '',
    String color = 'yellow',
  }) async {
    final annId = _ids.newAnnotationId();
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      '''
INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
''',
      [annId, docUid, itemId, locator, quoteText, noteMd, color, now, now],
    );
    return AcademicAnnotationRecord(
      annId: annId,
      docUid: docUid,
      locator: locator,
      quoteText: quoteText,
      noteMd: noteMd,
      color: color,
      createdAt: now,
    );
  }

  Future<List<AcademicAnnotationRecord>> listAnnotations(String docUid) async {
    final rows = await _db.customSelect(
      'SELECT * FROM annotations WHERE doc_uid = ? ORDER BY created_at ASC',
      variables: [Variable.withString(docUid)],
    ).get();
    return rows
        .map(
          (r) => AcademicAnnotationRecord(
            annId: r.read<String>('ann_id'),
            docUid: r.read<String>('doc_uid'),
            locator: r.read<String>('locator'),
            quoteText: r.read<String>('quote_text'),
            noteMd: r.read<String>('note_md'),
            color: r.read<String>('color'),
            createdAt: r.read<String>('created_at'),
          ),
        )
        .toList(growable: false);
  }

  Future<void> upsertCitation({
    required String docUid,
    required String citeKey,
    required String title,
    List<String> authors = const [],
    int year = 0,
    String doi = '',
    String isbn = '',
    String venue = '',
    String publisher = '',
    String? bibtexRaw,
  }) async {
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    final bib = (bibtexRaw != null && bibtexRaw.trim().isNotEmpty)
        ? bibtexRaw.trim()
        : _generateBibtex(
            citeKey: citeKey,
            title: title,
            authors: authors,
            year: year,
            doi: doi,
            venue: venue,
          );
    await _db.customStatement(
      '''
INSERT OR REPLACE INTO citations(
  doc_uid, cite_key, doi, isbn, arxiv_id, title, authors_json, year,
  venue, publisher, url, bibtex_raw, source_api, updated_at
) VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, ?, '', ?, 'kas_next', ?)
''',
      [
        docUid,
        citeKey,
        doi,
        isbn,
        title,
        jsonEncode(authors),
        year,
        venue,
        publisher,
        bib,
        now
      ],
    );
  }

  Future<String> exportBibtex({List<String>? docUids}) async {
    final rows = (docUids == null || docUids.isEmpty)
        ? await _db
            .customSelect(
                'SELECT bibtex_raw FROM citations ORDER BY cite_key ASC')
            .get()
        : await _db.customSelect(
            'SELECT bibtex_raw FROM citations WHERE doc_uid IN (${List.filled(docUids.length, '?').join(', ')}) ORDER BY cite_key ASC',
            variables: [for (final u in docUids) Variable.withString(u)],
          ).get();
    return rows
        .map((r) => r.read<String>('bibtex_raw'))
        .where((b) => b.isNotEmpty)
        .join('\n\n');
  }

  Future<AcademicDashboardMetrics> computeDashboardMetrics(
      {DateTime? nowUtc}) async {
    final nowIso = FsrsScheduleOutput.formatUtcIsoSeconds(
        (nowUtc ?? DateTime.now()).toUtc());
    Future<int> count(String sql,
            [List<Variable<Object>> vars = const []]) async =>
        (await _db.customSelect(sql, variables: vars).getSingle())
            .read<int>('c');

    return AcademicDashboardMetrics(
      documentCount: await count('SELECT COUNT(*) AS c FROM documents'),
      missingDocumentCount: await count(
          "SELECT COUNT(*) AS c FROM documents WHERE content_status = 'missing'"),
      noteCount: await count('SELECT COUNT(*) AS c FROM notes'),
      linkCount: await count('SELECT COUNT(*) AS c FROM knowledge_links'),
      annotationCount: await count('SELECT COUNT(*) AS c FROM annotations'),
      flashcardCount: await count(
          'SELECT COUNT(*) AS c FROM flashcards WHERE suspended = 0'),
      dueFlashcardCount: await count(
        "SELECT COUNT(*) AS c FROM flashcards WHERE suspended = 0 AND (due_at = '' OR due_at <= ?)",
        [Variable.withString(nowIso)],
      ),
      tagCount: await count('SELECT COUNT(*) AS c FROM tags'),
      collectionCount: await count('SELECT COUNT(*) AS c FROM collections'),
    );
  }

  static String _generateBibtex({
    required String citeKey,
    required String title,
    required List<String> authors,
    required int year,
    required String doi,
    required String venue,
  }) {
    final lines = <String>['@article{$citeKey,'];
    lines.add('  title = {$title},');
    if (authors.isNotEmpty) {
      lines.add('  author = {${authors.join(' and ')}},');
    }
    if (year > 0) lines.add('  year = {$year},');
    if (venue.isNotEmpty) lines.add('  journal = {$venue},');
    if (doi.isNotEmpty) lines.add('  doi = {$doi},');
    lines.add('}');
    return lines.join('\n');
  }
}
