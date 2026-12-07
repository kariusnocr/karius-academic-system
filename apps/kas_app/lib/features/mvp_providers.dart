import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kas_academic/kas_academic.dart';
import 'package:kas_brain/kas_brain.dart';
import 'package:kas_database/kas_database.dart';

/// Provides the active single-writer [KasDriftDatabase] for the Flutter MVP shell.
///
/// Defaults to an isolated in-memory Drift SQLite v10 instance for instant tests & preview,
/// and can be overridden at startup with `KasDriftDatabase.openFile(...)` per `vault_id`.
final kasDatabaseProvider = Provider<KasDriftDatabase>((ref) {
  final db = KasDriftDatabase.inMemory();
  ref.onDispose(db.close);
  return db;
});

final knowledgeGraphEngineProvider = Provider<KnowledgeGraphEngine>(
  (ref) => KnowledgeGraphEngine(ref.watch(kasDatabaseProvider)),
);

final academicLibraryServiceProvider = Provider<AcademicLibraryService>(
  (ref) => AcademicLibraryService(ref.watch(kasDatabaseProvider)),
);

/// Monotonic revision counter bumped after DB writes to refresh MVP FutureProviders cleanly.
final mvpDataRevisionProvider = StateProvider<int>((ref) => 0);

final dashboardMetricsProvider =
    FutureProvider<AcademicDashboardMetrics>((ref) async {
  ref.watch(mvpDataRevisionProvider);
  return ref.watch(academicLibraryServiceProvider).computeDashboardMetrics();
});

final mvpDocumentsProvider =
    FutureProvider<List<AcademicDocumentRecord>>((ref) async {
  ref.watch(mvpDataRevisionProvider);
  return ref.watch(academicLibraryServiceProvider).listDocuments();
});

final mvpNotesProvider = FutureProvider<List<BrainNoteRecord>>((ref) async {
  ref.watch(mvpDataRevisionProvider);
  return ref.watch(knowledgeGraphEngineProvider).listNotes();
});

final mvpSearchQueryProvider = StateProvider<String>((ref) => '');

final mvpSearchResultsProvider = FutureProvider<
    ({List<AcademicDocumentRecord> documents, List<BrainNoteRecord> notes})>(
  (ref) async {
    ref.watch(mvpDataRevisionProvider);
    final query = ref.watch(mvpSearchQueryProvider).trim();
    if (query.isEmpty) {
      return (
        documents: const <AcademicDocumentRecord>[],
        notes: const <BrainNoteRecord>[]
      );
    }
    final db = ref.watch(kasDatabaseProvider);
    final lib = ref.watch(academicLibraryServiceProvider);
    final brain = ref.watch(knowledgeGraphEngineProvider);

    final docs = await lib.listDocuments(searchQuery: query);
    final noteIds = await db.searchNoteIdsFts(query);
    final notes = <BrainNoteRecord>[];
    for (final nid in noteIds) {
      final res = await brain.getNote(nid);
      if (res.isOk) notes.add(res.valueOrNull!);
    }
    return (documents: docs, notes: notes);
  },
);
