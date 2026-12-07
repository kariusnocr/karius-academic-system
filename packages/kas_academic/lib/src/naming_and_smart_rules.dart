import 'package:kas_database/kas_database.dart';

/// Deterministic ISO Archival Naming V8 formatter (safe across Windows NTFS & Android storage).
final class AcademicNamingV8 {
  const AcademicNamingV8._();

  static final RegExp _illegalFsChars = RegExp(r'[<>:"/\\|?*\x00-\x1F]+');

  /// Formats a clean archival filename: `YYYY_Author_Title_Tag.ext`.
  static String formatFileName({
    int? year,
    String author = '',
    required String title,
    String tag = '',
    required String extension,
    bool asciiSlug = false,
    int maxBaseLength = 120,
  }) {
    final parts = <String>[];
    if (year != null && year >= 1900 && year <= 2100) {
      parts.add('$year');
    }
    for (final raw in [author, title, tag]) {
      final cleaned = _sanitizeSegment(raw, asciiSlug: asciiSlug);
      if (cleaned.isNotEmpty) parts.add(cleaned);
    }
    var base = parts.isEmpty ? 'untitled' : parts.join('_');
    if (base.length > maxBaseLength) {
      base = base.substring(0, maxBaseLength).replaceAll(RegExp(r'_+$'), '');
    }
    final cleanExt =
        extension.trim().replaceFirst(RegExp(r'^\.+'), '').toLowerCase();
    return cleanExt.isEmpty ? base : '$base.$cleanExt';
  }

  static String _sanitizeSegment(String input, {required bool asciiSlug}) {
    var s = input.trim().replaceAll(_illegalFsChars, ' ');
    if (asciiSlug) {
      s = VietnameseText.stripAccents(s);
    }
    s = s.replaceAll(RegExp(r'\s+'), '_').replaceAll(RegExp(r'_+'), '_');
    return s.replaceAll(RegExp(r'^_+|_+$'), '');
  }
}

/// Declarative Smart Rule (Tier-1 extension compatible with Windows SAC & Android per ADR-015).
final class SmartRule {
  const SmartRule({
    required this.ruleId,
    required this.name,
    this.extensionEquals,
    this.nameContains,
    this.pathPrefix,
    this.minSizeBytes,
    this.assignTags = const [],
    this.suggestFolder,
  });

  final String ruleId;
  final String name;
  final String? extensionEquals;
  final String? nameContains;
  final String? pathPrefix;
  final int? minSizeBytes;
  final List<String> assignTags;
  final String? suggestFolder;

  bool matches({
    required String relPath,
    required String fileName,
    required int sizeBytes,
  }) {
    if (extensionEquals != null && extensionEquals!.isNotEmpty) {
      final dot = fileName.lastIndexOf('.');
      final ext = dot < 0 ? '' : fileName.substring(dot + 1).toLowerCase();
      if (ext != extensionEquals!.toLowerCase().replaceFirst('.', '')) {
        return false;
      }
    }
    if (nameContains != null && nameContains!.isNotEmpty) {
      final hay = VietnameseText.stripAccents(fileName);
      final needle = VietnameseText.stripAccents(nameContains!);
      if (!hay.contains(needle)) return false;
    }
    if (pathPrefix != null && pathPrefix!.isNotEmpty) {
      if (!relPath.startsWith(pathPrefix!)) return false;
    }
    if (minSizeBytes != null && sizeBytes < minSizeBytes!) {
      return false;
    }
    return true;
  }
}

final class SmartRuleMatchResult {
  const SmartRuleMatchResult({
    required this.matchedRuleIds,
    required this.tagsToAssign,
    this.suggestedFolder,
  });

  final List<String> matchedRuleIds;
  final List<String> tagsToAssign;
  final String? suggestedFolder;
}

final class SmartRulesEvaluator {
  const SmartRulesEvaluator._();

  static SmartRuleMatchResult evaluate({
    required List<SmartRule> rules,
    required String relPath,
    required String fileName,
    required int sizeBytes,
  }) {
    final ids = <String>[];
    final tags = <String>{};
    String? folder;
    for (final rule in rules) {
      if (rule.matches(
          relPath: relPath, fileName: fileName, sizeBytes: sizeBytes)) {
        ids.add(rule.ruleId);
        tags.addAll(rule.assignTags);
        folder ??= rule.suggestFolder;
      }
    }
    return SmartRuleMatchResult(
      matchedRuleIds: ids,
      tagsToAssign: tags.toList(growable: false)..sort(),
      suggestedFolder: folder,
    );
  }
}
