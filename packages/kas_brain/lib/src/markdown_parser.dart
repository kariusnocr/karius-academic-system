import 'dart:convert';

import 'package:crypto/crypto.dart';

/// Parsed Obsidian-compatible wikilink or typed semantic relation (`ops/knowledge_graph.py` parity).
final class ParsedWikilink {
  const ParsedWikilink({
    required this.target,
    required this.relation,
    required this.isEmbed,
    this.heading = '',
    this.alias = '',
    this.contextSnippet = '',
  });

  final String target;
  final String relation;
  final bool isEmbed;
  final String heading;
  final String alias;
  final String contextSnippet;
}

/// Extracted flashcard candidate from Second Brain Markdown (`ops/spaced_repetition.py` parity).
final class ExtractedFlashcard {
  const ExtractedFlashcard({
    required this.cardType,
    required this.frontMd,
    required this.backMd,
  });

  final String cardType; // 'qa' | 'cloze'
  final String frontMd;
  final String backMd;
}

final class ParsedNoteMarkdown {
  const ParsedNoteMarkdown({
    required this.noteType,
    required this.aliases,
    required this.tags,
    required this.properties,
    required this.bodyWithoutFrontmatter,
    required this.links,
    required this.headings,
    required this.wordCount,
  });

  final String noteType;
  final List<String> aliases;
  final List<String> tags;
  final Map<String, Object?> properties;
  final String bodyWithoutFrontmatter;
  final List<ParsedWikilink> links;
  final List<String> headings;
  final int wordCount;
}

/// Pure Dart Obsidian-compatible Markdown, Frontmatter, Wikilink, Tag, and Flashcard parser.
final class BrainMarkdownParser {
  const BrainMarkdownParser._();

  static const Set<String> validNoteTypes = {
    'fleeting',
    'literature',
    'permanent',
    'moc',
    'daily',
    'concept',
  };

  static const Map<String, String> typedRelationAliases = {
    'references': 'references',
    'ref': 'references',
    'tham_khao': 'references',
    'supports': 'supports',
    'ung_ho': 'supports',
    'chung_minh': 'supports',
    'contradicts': 'contradicts',
    'phan_bien': 'contradicts',
    'doi_lap': 'contradicts',
    'extends': 'extends',
    'mo_rong': 'extends',
    'phat_trien': 'extends',
    'part_of': 'part_of',
    'thuoc': 'part_of',
    'moc': 'part_of',
    'annotates': 'annotates',
    'chu_thich': 'annotates',
    'cites': 'cites',
    'trich_dan': 'cites',
    'related': 'related',
    'lien_quan': 'related',
  };

  static final RegExp _frontmatterRe =
      RegExp(r'^---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)');
  static final RegExp _fencedCodeRe = RegExp(r'```[\s\S]*?```|~~~[\s\S]*?~~~');
  static final RegExp _inlineCodeRe = RegExp(r'`[^`\n]+`');
  static final RegExp _wikilinkRe = RegExp(
    r'(?:([A-Za-z_][A-Za-z0-9_-]{1,24})\s*::\s*)?'
    r'(!?)\[\['
    r'([^\]|#\r\n]+?)'
    r'(?:#([^\]|\r\n]+))?'
    r'(?:\|([^\]\r\n]+))?'
    r'\]\]',
  );
  static final RegExp _inlineTagRe = RegExp(
    r'(?<![A-Za-z0-9_/#])#([A-Za-z0-9_\u00C0-\u1EF9][A-Za-z0-9_\-/\u00C0-\u1EF9]{0,80})',
  );
  static final RegExp _hexColorRe =
      RegExp(r'^[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?$');
  static final RegExp _headingRe =
      RegExp(r'^#{1,6}\s+(.+?)\s*$', multiLine: true);
  static final RegExp _blockQaRe = RegExp(
    r'^Q:\s*(.+?)\r?\nA:\s*(.+?)(?=\r?\n\r?\n|\r?\nQ:|\Z)',
    multiLine: true,
    dotAll: true,
  );
  static final RegExp _inlineQaRe = RegExp(
    r'^(?:[-*]\s+)?([^:\n]{4,180}?)\s*::\s*(.+?)\s*$',
    multiLine: true,
  );
  static final RegExp _clozeAnkiRe =
      RegExp(r'\{\{c\d+::([^}|]+?)(?:::([^}]+))?\}\}');
  static final RegExp _clozeMarkRe = RegExp(r'==([^=\n]{2,120})==');

  static ParsedNoteMarkdown parse(String rawMarkdown) {
    final properties = <String, Object?>{};
    final aliases = <String>[];
    final tagSet = <String>{};
    var noteType = 'permanent';
    var body = rawMarkdown;

    final fmMatch = _frontmatterRe.firstMatch(rawMarkdown);
    if (fmMatch != null) {
      body = rawMarkdown.substring(fmMatch.end);
      final fmBlock = fmMatch.group(1) ?? '';
      for (final rawLine in fmBlock.split('\n')) {
        final line = rawLine.trim();
        if (line.isEmpty || line.startsWith('#')) continue;
        final colonIdx = line.indexOf(':');
        if (colonIdx <= 0) continue;
        final key = line.substring(0, colonIdx).trim().toLowerCase();
        final val = line.substring(colonIdx + 1).trim();
        if (key == 'type' && validNoteTypes.contains(val.toLowerCase())) {
          noteType = val.toLowerCase();
        } else if (key == 'aliases') {
          aliases.addAll(_parseInlineList(val));
        } else if (key == 'tags') {
          tagSet.addAll(_parseInlineList(val)
              .map((t) => t.replaceFirst(RegExp(r'^#'), '')));
        } else {
          properties[key] = _stripQuotes(val);
        }
      }
    }

    final noCode =
        body.replaceAll(_fencedCodeRe, '').replaceAll(_inlineCodeRe, '');

    // Extract wikilinks & typed semantic links with context snippets.
    final links = <ParsedWikilink>[];
    for (final m in _wikilinkRe.allMatches(noCode)) {
      final rawRel =
          (m.group(1) ?? '').trim().toLowerCase().replaceAll('-', '_');
      final isEmbed = (m.group(2) ?? '') == '!';
      final target = (m.group(3) ?? '').trim();
      final heading = (m.group(4) ?? '').trim();
      final alias = (m.group(5) ?? '').trim();
      if (target.isEmpty) continue;

      final relation =
          rawRel.isNotEmpty && typedRelationAliases.containsKey(rawRel)
              ? typedRelationAliases[rawRel]!
              : (isEmbed ? 'embed' : 'wikilink');

      final snippetStart = (m.start - 40) < 0 ? 0 : m.start - 40;
      final snippetEnd =
          (m.end + 40) > noCode.length ? noCode.length : m.end + 40;
      final snippet = noCode
          .substring(snippetStart, snippetEnd)
          .replaceAll(RegExp(r'\s+'), ' ')
          .trim();

      links.add(
        ParsedWikilink(
          target: target,
          relation: relation,
          isEmbed: isEmbed,
          heading: heading,
          alias: alias,
          contextSnippet: snippet,
        ),
      );
    }

    // Extract inline hierarchical tags (excluding hex colors).
    for (final m in _inlineTagRe.allMatches(noCode)) {
      final tag = m.group(1)!.trim();
      if (tag.isEmpty || _hexColorRe.hasMatch(tag)) continue;
      tagSet.add(tag);
    }

    final headings = _headingRe
        .allMatches(noCode)
        .map((m) => m.group(1)!.trim())
        .toList(growable: false);

    final trimmed = body.trim();
    final wordCount =
        trimmed.isEmpty ? 0 : trimmed.split(RegExp(r'\s+')).length;

    return ParsedNoteMarkdown(
      noteType: noteType,
      aliases: aliases,
      tags: tagSet.toList(growable: false)..sort(),
      properties: properties,
      bodyWithoutFrontmatter: body,
      links: links,
      headings: headings,
      wordCount: wordCount,
    );
  }

  /// Extracts flashcards (`Q:/A:`, `Q :: A`, `{{c1::...}}`, `==cloze==`) matching legacy `spaced_repetition.py`.
  static List<ExtractedFlashcard> extractFlashcards({
    required String noteTitle,
    required String rawMarkdown,
  }) {
    final parsed = parse(rawMarkdown);
    final noCode = parsed.bodyWithoutFrontmatter.replaceAll(_fencedCodeRe, '');
    final cards = <ExtractedFlashcard>[];
    final seen = <String>{};

    void addCard(String type, String front, String back) {
      final f = front.trim();
      final b = back.trim();
      if (f.length < 3 || b.isEmpty) return;
      final key = '$type|${f.toLowerCase()}';
      if (!seen.add(key)) return;
      cards.add(
        ExtractedFlashcard(
          cardType: type,
          frontMd: f.length > 600 ? f.substring(0, 600) : f,
          backMd: b.length > 1000 ? b.substring(0, 1000) : b,
        ),
      );
    }

    // 1. Multi-line `Q: ...` / `A: ...`
    for (final m in _blockQaRe.allMatches(noCode)) {
      addCard('qa', m.group(1) ?? '', m.group(2) ?? '');
    }

    // 2. Inline `Question :: Answer` (excluding typed semantic graph links and Anki clozes)
    for (final m in _inlineQaRe.allMatches(noCode)) {
      if (_clozeAnkiRe.hasMatch(m.group(0) ?? '')) continue;
      final lhs = (m.group(1) ?? '').trim();
      final rhs = (m.group(2) ?? '').trim();
      final lhsKey = lhs.toLowerCase().replaceAll('-', '_');
      if (typedRelationAliases.containsKey(lhsKey) ||
          (rhs.startsWith('[[') && lhs.split(RegExp(r'\s+')).length <= 2)) {
        continue;
      }
      addCard('qa', lhs, rhs);
    }

    // 3. Cloze deletions (`{{c1::answer::hint}}` and `==answer==`)
    for (final rawLine in noCode.split('\n')) {
      final line = rawLine.trim().replaceFirst(RegExp(r'^[-*]\s+'), '').trim();
      if (line.length < 8) continue;
      if (_clozeAnkiRe.hasMatch(line)) {
        final answers = _clozeAnkiRe
            .allMatches(line)
            .map((m) => (m.group(1) ?? '').trim())
            .where((s) => s.isNotEmpty)
            .toList(growable: false);
        final masked = line.replaceAllMapped(
          _clozeAnkiRe,
          (m) => m.group(2) != null ? '[... ${m.group(2)}]' : '[...]',
        );
        addCard('cloze', '($noteTitle) $masked', answers.join(' · '));
      } else if (_clozeMarkRe.hasMatch(line)) {
        final answers = _clozeMarkRe
            .allMatches(line)
            .map((m) => (m.group(1) ?? '').trim())
            .where((s) => s.isNotEmpty)
            .toList(growable: false);
        final masked = line.replaceAll(_clozeMarkRe, '[...]');
        addCard('cloze', '($noteTitle) $masked', answers.join(' · '));
      }
    }

    return cards;
  }

  /// Deterministic card ID matching legacy `spaced_repetition.py:_deterministic_card_id` (`fc_` + SHA1[:16]).
  static String deterministicCardId({
    required String sourceKind,
    required String sourceId,
    required String frontMd,
  }) {
    final input = '$sourceKind|$sourceId|${frontMd.trim().toLowerCase()}';
    final digest = sha1.convert(utf8.encode(input)).toString();
    return 'fc_${digest.substring(0, 16)}';
  }

  /// Rewrites wikilinks pointing to [oldTitle] into [newTitle] while preserving headings & aliases.
  static String rewriteWikilinksOnRename({
    required String markdown,
    required String oldTitle,
    required String newTitle,
  }) {
    final oldLower = oldTitle.trim().toLowerCase();
    return markdown.replaceAllMapped(_wikilinkRe, (m) {
      final target = (m.group(3) ?? '').trim();
      if (target.toLowerCase() != oldLower) {
        return m.group(0)!;
      }
      final relPrefix = m.group(1) != null ? '${m.group(1)}:: ' : '';
      final embed = m.group(2) ?? '';
      final heading = m.group(4) != null ? '#${m.group(4)}' : '';
      final alias = m.group(5) != null ? '|${m.group(5)}' : '';
      return '$relPrefix$embed[[$newTitle$heading$alias]]';
    });
  }

  static List<String> _parseInlineList(String raw) {
    var s = raw.trim();
    if (s.startsWith('[') && s.endsWith(']')) {
      s = s.substring(1, s.length - 1);
    }
    if (s.trim().isEmpty) return const [];
    return s
        .split(',')
        .map((part) => _stripQuotes(part.trim()))
        .where((part) => part.isNotEmpty)
        .toList(growable: false);
  }

  static String _stripQuotes(String raw) {
    if (raw.length >= 2 &&
        ((raw.startsWith('"') && raw.endsWith('"')) ||
            (raw.startsWith("'") && raw.endsWith("'")))) {
      return raw.substring(1, raw.length - 1);
    }
    return raw;
  }
}
