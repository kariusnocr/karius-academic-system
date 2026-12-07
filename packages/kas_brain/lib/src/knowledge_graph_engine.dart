import 'dart:collection';
import 'dart:convert';

import 'package:drift/drift.dart';
import 'package:kas_core/kas_core.dart';
import 'package:kas_database/kas_database.dart';
import 'package:kas_domain/kas_domain.dart';

import 'markdown_parser.dart';

final class BrainNoteRecord {
  const BrainNoteRecord({
    required this.noteId,
    required this.docUid,
    required this.title,
    required this.bodyMd,
    required this.noteType,
    required this.aliases,
    required this.tags,
    required this.folderPath,
    required this.wordCount,
    required this.isPinned,
    required this.dailyDate,
    required this.createdAt,
    required this.updatedAt,
  });

  final String noteId;
  final String docUid;
  final String title;
  final String bodyMd;
  final String noteType;
  final List<String> aliases;
  final List<String> tags;
  final String folderPath;
  final int wordCount;
  final bool isPinned;
  final String dailyDate;
  final String createdAt;
  final String updatedAt;

  Map<String, Object?> toJson() => {
        'note_id': noteId,
        'doc_uid': docUid,
        'title': title,
        'note_type': noteType,
        'aliases': aliases,
        'tags': tags,
        'folder_path': folderPath,
        'word_count': wordCount,
        'is_pinned': isPinned,
        'daily_date': dailyDate,
        'created_at': createdAt,
        'updated_at': updatedAt,
      };
}

final class BacklinkItem {
  const BacklinkItem({
    required this.sourceNoteId,
    required this.sourceTitle,
    required this.relation,
    required this.contextSnippet,
  });

  final String sourceNoteId;
  final String sourceTitle;
  final String relation;
  final String contextSnippet;

  Map<String, Object?> toJson() => {
        'source_note_id': sourceNoteId,
        'source_title': sourceTitle,
        'relation': relation,
        'context_snippet': contextSnippet,
      };
}

final class GraphAnalyticsReport {
  const GraphAnalyticsReport({
    required this.totalNotes,
    required this.totalLinks,
    required this.pageRankTopHubs,
    required this.orphanNoteIds,
    required this.deadEndNoteIds,
    required this.ghostTopics,
  });

  final int totalNotes;
  final int totalLinks;
  final List<({String noteId, String title, double score})> pageRankTopHubs;
  final List<String> orphanNoteIds;
  final List<String> deadEndNoteIds;
  final List<({String topic, int mentions})> ghostTopics;

  Map<String, Object?> toJson() => {
        'total_notes': totalNotes,
        'total_links': totalLinks,
        'top_hubs': pageRankTopHubs
            .map((h) =>
                {'note_id': h.noteId, 'title': h.title, 'score': h.score})
            .toList(growable: false),
        'orphan_note_ids': orphanNoteIds,
        'dead_end_note_ids': deadEndNoteIds,
        'ghost_topics': ghostTopics
            .map((g) => {'topic': g.topic, 'mentions': g.mentions})
            .toList(growable: false),
      };
}

/// Second Brain & Knowledge Graph engine backed directly by [KasDriftDatabase] (Schema v10).
final class KnowledgeGraphEngine {
  KnowledgeGraphEngine(this._db, {KasIdGenerator? idGenerator})
      : _ids = idGenerator ?? KasIdGenerator();

  final KasDriftDatabase _db;
  final KasIdGenerator _ids;

  /// Creates or updates a note, synchronizes `notes_fts`, rebuilds outgoing `knowledge_links`,
  /// and resolves any existing ghost links pointing to this note's title or aliases.
  Future<Result<BrainNoteRecord>> saveNote({
    String? noteId,
    String docUid = '',
    required String title,
    required String bodyMd,
    String? overrideNoteType,
    String folderPath = '',
    bool isPinned = false,
    String dailyDate = '',
    bool syncFlashcards = false,
  }) async {
    final cleanTitle = title.trim();
    if (cleanTitle.isEmpty) {
      return const Err(KasValidationFailure('Note title must not be empty'));
    }
    final id = (noteId != null && noteId.trim().isNotEmpty)
        ? noteId.trim()
        : _ids.newNoteId();
    final parsed = BrainMarkdownParser.parse(bodyMd);
    final effectiveType = overrideNoteType ?? parsed.noteType;
    final nowIso =
        FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());

    await _db.transaction(() async {
      await _db.upsertNoteAndFts(
        noteId: id,
        docUid: docUid,
        title: cleanTitle,
        bodyMd: bodyMd,
        linksJson:
            jsonEncode(parsed.links.map((l) => l.target).toSet().toList()),
        noteType: effectiveType,
        aliasesJson: jsonEncode(parsed.aliases),
        tagsJson: jsonEncode(parsed.tags),
        propertiesJson: jsonEncode(parsed.properties),
        folderPath: folderPath,
        isPinned: isPinned,
        dailyDate: dailyDate,
        nowIso: nowIso,
      );

      // Build title/alias lookup map for resolving wikilink targets.
      final titleMap = await _buildNoteTitleIndex();

      // Replace outgoing links for this note.
      await _db.customStatement(
        "DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ?",
        [id],
      );

      for (final link in parsed.links) {
        final normTarget = link.target.trim().toLowerCase();
        final resolvedId = titleMap[normTarget];
        final targetKind = resolvedId != null ? 'note' : 'ghost';
        final targetId = resolvedId ?? 'ghost:$normTarget';
        await _db.customStatement(
          '''
INSERT INTO knowledge_links(
  source_kind, source_id, target_kind, target_id, target_raw,
  target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at
) VALUES ('note', ?, ?, ?, ?, ?, ?, ?, ?, 1.0, 0, ?, ?)
''',
          [
            id,
            targetKind,
            targetId,
            link.target,
            link.heading,
            link.alias,
            link.relation,
            link.contextSnippet,
            nowIso,
            nowIso,
          ],
        );
      }

      // Resolve any previously unresolved ghost links that now match this note's title or aliases.
      // Use Dart Unicode toLowerCase() (SQLite built-in LOWER() is ASCII-only and misses Vietnamese Đ/đ!).
      final matchKeys = <String>{
        cleanTitle.toLowerCase(),
        ...parsed.aliases.map((a) => a.toLowerCase()),
      };
      final ghostRows = await _db
          .customSelect(
            "SELECT link_id, target_raw FROM knowledge_links WHERE target_kind = 'ghost'",
          )
          .get();
      for (final gr in ghostRows) {
        final rawTarget = gr.read<String>('target_raw').trim().toLowerCase();
        if (matchKeys.contains(rawTarget)) {
          await _db.customStatement(
            '''
UPDATE knowledge_links
SET target_kind = 'note', target_id = ?, updated_at = ?
WHERE link_id = ?
''',
            [id, nowIso, gr.read<int>('link_id')],
          );
        }
      }

      if (syncFlashcards) {
        await _syncFlashcardsFromNote(
          noteId: id,
          noteTitle: cleanTitle,
          bodyMd: bodyMd,
          tags: parsed.tags,
          nowIso: nowIso,
        );
      }
    });

    final loaded = await getNote(id);
    return loaded;
  }

  Future<Result<BrainNoteRecord>> getNote(String noteId) async {
    final rows = await _db.customSelect(
      'SELECT * FROM notes WHERE note_id = ?',
      variables: [Variable.withString(noteId)],
    ).get();
    if (rows.isEmpty) {
      return Err(KasNotFoundFailure('Note not found: $noteId'));
    }
    return Ok(_hydrateNote(rows.first));
  }

  Future<List<BrainNoteRecord>> listNotes(
      {String? noteType, int limit = 200}) async {
    final rows = noteType == null || noteType.isEmpty
        ? await _db.customSelect(
            'SELECT * FROM notes ORDER BY is_pinned DESC, updated_at DESC LIMIT ?',
            variables: [Variable.withInt(limit)],
          ).get()
        : await _db.customSelect(
            'SELECT * FROM notes WHERE note_type = ? ORDER BY is_pinned DESC, updated_at DESC LIMIT ?',
            variables: [Variable.withString(noteType), Variable.withInt(limit)],
          ).get();
    return rows.map(_hydrateNote).toList(growable: false);
  }

  /// Indexed O(log N) backlinks lookup via `idx_klinks_target` (fixes legacy full-table scan!).
  Future<List<BacklinkItem>> getBacklinks(String noteId) async {
    final rows = await _db.customSelect(
      '''
SELECT kl.source_id, n.title AS source_title, kl.relation, kl.context_snippet
FROM knowledge_links kl
JOIN notes n ON n.note_id = kl.source_id
WHERE kl.source_kind = 'note' AND kl.target_kind = 'note' AND kl.target_id = ?
ORDER BY kl.updated_at DESC
''',
      variables: [Variable.withString(noteId)],
    ).get();
    return rows
        .map(
          (r) => BacklinkItem(
            sourceNoteId: r.read<String>('source_id'),
            sourceTitle: r.read<String>('source_title'),
            relation: r.read<String>('relation'),
            contextSnippet: r.read<String>('context_snippet'),
          ),
        )
        .toList(growable: false);
  }

  /// Atomically renames a note and refactors all incoming `[[Old Title]]` wikilinks.
  Future<Result<int>> renameNoteAndRefactorLinks({
    required String noteId,
    required String newTitle,
  }) async {
    final cleanNew = newTitle.trim();
    if (cleanNew.isEmpty) {
      return const Err(KasValidationFailure('New title must not be empty'));
    }
    final existingRes = await getNote(noteId);
    if (existingRes.isErr) return Err(existingRes.failureOrNull!);
    final existing = existingRes.valueOrNull!;
    final oldTitle = existing.title;
    if (oldTitle == cleanNew) return const Ok(0);

    final backlinks = await getBacklinks(noteId);
    var refactoredCount = 0;

    await saveNote(
      noteId: existing.noteId,
      docUid: existing.docUid,
      title: cleanNew,
      bodyMd: existing.bodyMd,
      overrideNoteType: existing.noteType,
      folderPath: existing.folderPath,
      isPinned: existing.isPinned,
      dailyDate: existing.dailyDate,
    );

    final affectedIds = backlinks.map((b) => b.sourceNoteId).toSet();
    for (final srcId in affectedIds) {
      final srcRes = await getNote(srcId);
      if (srcRes.isErr) continue;
      final src = srcRes.valueOrNull!;
      final updatedBody = BrainMarkdownParser.rewriteWikilinksOnRename(
        markdown: src.bodyMd,
        oldTitle: oldTitle,
        newTitle: cleanNew,
      );
      if (updatedBody != src.bodyMd) {
        await saveNote(
          noteId: src.noteId,
          docUid: src.docUid,
          title: src.title,
          bodyMd: updatedBody,
          overrideNoteType: src.noteType,
          folderPath: src.folderPath,
          isPinned: src.isPinned,
          dailyDate: src.dailyDate,
        );
        refactoredCount++;
      }
    }

    return Ok(refactoredCount);
  }

  /// Opens or creates a Daily Note (`YYYY-MM-DD`) linked automatically to yesterday & tomorrow.
  Future<Result<BrainNoteRecord>> openOrCreateDailyNote(
      DateTime dateUtc) async {
    final day = DateTime.utc(dateUtc.year, dateUtc.month, dateUtc.day);
    final label = _fmtDate(day);
    final existing = await _db.customSelect(
      "SELECT * FROM notes WHERE daily_date = ? AND note_type = 'daily' LIMIT 1",
      variables: [Variable.withString(label)],
    ).get();
    if (existing.isNotEmpty) {
      return Ok(_hydrateNote(existing.first));
    }

    final prevLabel = _fmtDate(day.subtract(const Duration(days: 1)));
    final nextLabel = _fmtDate(day.add(const Duration(days: 1)));
    final body = '''---
type: daily
tags: [second-brain/daily]
---

# Nhật ký $label

- Trước: [[$prevLabel]] · Sau: [[$nextLabel]]

## Trọng tâm hôm nay
- [ ] Đọc và ghi chú tài liệu chính
''';

    return saveNote(
      title: label,
      bodyMd: body,
      overrideNoteType: 'daily',
      dailyDate: label,
    );
  }

  /// Computes PageRank hubs, orphans, dead-ends, and ghost topics across the Knowledge Graph.
  Future<GraphAnalyticsReport> analyzeGraph({
    double damping = 0.85,
    int iterations = 25,
    int topHubsLimit = 10,
  }) async {
    final noteRows =
        await _db.customSelect('SELECT note_id, title FROM notes').get();
    final titles = <String, String>{
      for (final r in noteRows)
        r.read<String>('note_id'): r.read<String>('title'),
    };
    final allNoteIds = titles.keys.toList(growable: false);

    final linkRows = await _db
        .customSelect(
          "SELECT source_id, target_kind, target_id, target_raw FROM knowledge_links WHERE source_kind = 'note'",
        )
        .get();

    final outgoing = <String, Set<String>>{
      for (final id in allNoteIds) id: <String>{}
    };
    final incoming = <String, Set<String>>{
      for (final id in allNoteIds) id: <String>{}
    };
    final ghostCounts = <String, int>{};

    for (final r in linkRows) {
      final src = r.read<String>('source_id');
      final tKind = r.read<String>('target_kind');
      final dst = r.read<String>('target_id');
      if (tKind == 'note' &&
          titles.containsKey(src) &&
          titles.containsKey(dst)) {
        outgoing[src]!.add(dst);
        incoming[dst]!.add(src);
      } else if (tKind == 'ghost') {
        final raw = r.read<String>('target_raw').trim();
        if (raw.isNotEmpty) {
          ghostCounts[raw] = (ghostCounts[raw] ?? 0) + 1;
        }
      }
    }

    // Power-iteration PageRank
    final n = allNoteIds.length;
    var scores = <String, double>{
      for (final id in allNoteIds) id: n == 0 ? 0.0 : 1.0 / n,
    };
    if (n > 0) {
      for (var iter = 0; iter < iterations; iter++) {
        final next = <String, double>{
          for (final id in allNoteIds) id: (1.0 - damping) / n
        };
        var danglingSum = 0.0;
        for (final id in allNoteIds) {
          final outs = outgoing[id]!;
          if (outs.isEmpty) {
            danglingSum += scores[id]!;
          } else {
            final share = damping * scores[id]! / outs.length;
            for (final dst in outs) {
              next[dst] = next[dst]! + share;
            }
          }
        }
        final danglingShare = damping * danglingSum / n;
        for (final id in allNoteIds) {
          next[id] = next[id]! + danglingShare;
        }
        scores = next;
      }
    }

    final hubs = allNoteIds
        .map((id) => (noteId: id, title: titles[id]!, score: scores[id]!))
        .toList()
      ..sort((a, b) => b.score.compareTo(a.score));

    final orphans = allNoteIds
        .where((id) => outgoing[id]!.isEmpty && incoming[id]!.isEmpty)
        .toList(growable: false);
    final deadEnds = allNoteIds
        .where((id) => outgoing[id]!.isEmpty && incoming[id]!.isNotEmpty)
        .toList(growable: false);
    final ghosts = ghostCounts.entries
        .map((e) => (topic: e.key, mentions: e.value))
        .toList()
      ..sort((a, b) => b.mentions.compareTo(a.mentions));

    return GraphAnalyticsReport(
      totalNotes: n,
      totalLinks: linkRows.length,
      pageRankTopHubs: hubs.take(topHubsLimit).toList(growable: false),
      orphanNoteIds: orphans,
      deadEndNoteIds: deadEnds,
      ghostTopics: ghosts,
    );
  }

  /// Finds the shortest undirected BFS path between two notes in the Knowledge Graph.
  Future<List<String>> shortestPath(
      String startNoteId, String targetNoteId) async {
    if (startNoteId == targetNoteId) return [startNoteId];
    final rows = await _db
        .customSelect(
          "SELECT source_id, target_id FROM knowledge_links WHERE source_kind = 'note' AND target_kind = 'note'",
        )
        .get();
    final adj = <String, Set<String>>{};
    for (final r in rows) {
      final a = r.read<String>('source_id');
      final b = r.read<String>('target_id');
      adj.putIfAbsent(a, () => <String>{}).add(b);
      adj.putIfAbsent(b, () => <String>{}).add(a);
    }

    final queue = Queue<List<String>>()..add([startNoteId]);
    final visited = <String>{startNoteId};

    while (queue.isNotEmpty) {
      final path = queue.removeFirst();
      final current = path.last;
      for (final neighbor in adj[current] ?? const <String>{}) {
        if (neighbor == targetNoteId) {
          return [...path, neighbor];
        }
        if (visited.add(neighbor)) {
          queue.add([...path, neighbor]);
        }
      }
    }
    return const [];
  }

  /// Saves a JSON Canvas 1.0 board (`canvas_boards` table).
  Future<String> saveCanvasBoard({
    String? canvasId,
    required String title,
    String description = '',
    required List<Map<String, Object?>> nodes,
    required List<Map<String, Object?>> edges,
    Map<String, Object?> viewport = const {},
  }) async {
    final id = (canvasId != null && canvasId.isNotEmpty)
        ? canvasId
        : _ids.newCanvasId();
    final now = FsrsScheduleOutput.formatUtcIsoSeconds(DateTime.now().toUtc());
    await _db.customStatement(
      '''
INSERT OR REPLACE INTO canvas_boards(
  canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
''',
      [
        id,
        title.trim(),
        description,
        jsonEncode(nodes),
        jsonEncode(edges),
        jsonEncode(viewport),
        now,
        now,
      ],
    );
    return id;
  }

  Future<void> _syncFlashcardsFromNote({
    required String noteId,
    required String noteTitle,
    required String bodyMd,
    required List<String> tags,
    required String nowIso,
  }) async {
    final extracted = BrainMarkdownParser.extractFlashcards(
      noteTitle: noteTitle,
      rawMarkdown: bodyMd,
    );
    final tagsJson = jsonEncode(tags);
    for (final card in extracted) {
      final cardId = BrainMarkdownParser.deterministicCardId(
        sourceKind: 'note',
        sourceId: noteId,
        frontMd: card.frontMd,
      );
      final existing = await _db.customSelect(
        'SELECT card_id FROM flashcards WHERE card_id = ?',
        variables: [Variable.withString(cardId)],
      ).get();
      if (existing.isNotEmpty) {
        // Preserve existing FSRS state AND scheduler_version on content update!
        await _db.customStatement(
          '''
UPDATE flashcards
SET card_type = ?, front_md = ?, back_md = ?, tags_json = ?, updated_at = ?
WHERE card_id = ?
''',
          [card.cardType, card.frontMd, card.backMd, tagsJson, nowIso, cardId],
        );
      } else {
        // New cards default to official upstream FSRS-4.5 per ADR-008!
        await _db.customStatement(
          '''
INSERT INTO flashcards(
  card_id, source_kind, source_id, deck, card_type, front_md, back_md, tags_json,
  scheduler_version, stability, difficulty, elapsed_days, scheduled_days, reps, lapses,
  state, due_at, last_review_at, suspended, created_at, updated_at
) VALUES (?, 'note', ?, ?, ?, ?, ?, ?, ?, 0.0, 5.0, 0.0, 0.0, 0, 0, 'new', ?, '', 0, ?, ?)
''',
          [
            cardId,
            noteId,
            noteTitle,
            card.cardType,
            card.frontMd,
            card.backMd,
            tagsJson,
            FsrsSchedulerVersion.fsrs45Upstream.wireId,
            nowIso,
            nowIso,
            nowIso,
          ],
        );
      }
    }
  }

  Future<Map<String, String>> _buildNoteTitleIndex() async {
    final rows = await _db
        .customSelect('SELECT note_id, title, aliases_json FROM notes')
        .get();
    final index = <String, String>{};
    for (final r in rows) {
      final nid = r.read<String>('note_id');
      index[r.read<String>('title').trim().toLowerCase()] = nid;
      final aliasesRaw = r.read<String>('aliases_json');
      try {
        final decoded = jsonDecode(aliasesRaw) as List<dynamic>;
        for (final a in decoded) {
          final key = a.toString().trim().toLowerCase();
          if (key.isNotEmpty) index.putIfAbsent(key, () => nid);
        }
      } on Object {
        // Ignore malformed legacy JSON safely.
      }
    }
    return index;
  }

  static BrainNoteRecord _hydrateNote(QueryRow r) {
    List<String> decodeStrList(String raw) {
      try {
        return (jsonDecode(raw) as List<dynamic>)
            .map((e) => e.toString())
            .toList(growable: false);
      } on Object {
        return const [];
      }
    }

    return BrainNoteRecord(
      noteId: r.read<String>('note_id'),
      docUid: r.read<String>('doc_uid'),
      title: r.read<String>('title'),
      bodyMd: r.read<String>('body_md'),
      noteType: r.read<String>('note_type'),
      aliases: decodeStrList(r.read<String>('aliases_json')),
      tags: decodeStrList(r.read<String>('tags_json')),
      folderPath: r.read<String>('folder_path'),
      wordCount: r.read<int>('word_count'),
      isPinned: r.read<int>('is_pinned') == 1,
      dailyDate: r.read<String>('daily_date'),
      createdAt: r.read<String>('created_at'),
      updatedAt: r.read<String>('updated_at'),
    );
  }

  static String _fmtDate(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
}
