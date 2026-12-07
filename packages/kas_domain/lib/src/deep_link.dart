import 'package:kas_core/kas_core.dart';

/// Parsed deep links supported by KAS NEXT (`ADR-007`).
///
/// Supported schemes:
/// - `kas://vault/<slug>/content/<doc_uid>#<locator>`
/// - `kas://vault/<slug>/note/<note_id>`
/// - `kas://pair?url=<peer_url>&pin=<one_time_pin>`
sealed class KasDeepLink {
  const KasDeepLink();

  /// Converts a parsed deep link into an internal `go_router` location path.
  String toAppRoute();

  static Result<KasDeepLink> parse(String rawUri) {
    final trimmed = rawUri.trim();
    if (trimmed.isEmpty) {
      return const Err(KasValidationFailure('Deep link URI must not be empty'));
    }
    final uri = Uri.tryParse(trimmed);
    if (uri == null || uri.scheme.toLowerCase() != 'kas') {
      return Err(KasValidationFailure('Unsupported deep link scheme: $rawUri'));
    }

    final host = uri.host.toLowerCase();
    final segments =
        uri.pathSegments.where((s) => s.isNotEmpty).toList(growable: false);

    if (host == 'vault') {
      if (segments.length == 3 && segments[1] == 'content') {
        final slug = Uri.decodeComponent(segments[0]);
        final docUid = Uri.decodeComponent(segments[2]);
        final locator =
            uri.fragment.isEmpty ? null : Uri.decodeComponent(uri.fragment);
        if (slug.isEmpty || docUid.isEmpty) {
          return const Err(
              KasValidationFailure('Vault slug and doc_uid are required'));
        }
        return Ok(KasContentDeepLink(
            vaultSlug: slug, docUid: docUid, locator: locator));
      }
      if (segments.length == 3 && segments[1] == 'note') {
        final slug = Uri.decodeComponent(segments[0]);
        final noteId = Uri.decodeComponent(segments[2]);
        if (slug.isEmpty || noteId.isEmpty) {
          return const Err(
              KasValidationFailure('Vault slug and note_id are required'));
        }
        return Ok(KasNoteDeepLink(vaultSlug: slug, noteId: noteId));
      }
      return Err(KasValidationFailure('Malformed kas://vault link: $rawUri'));
    }

    if (host == 'pair') {
      final peerUrl = uri.queryParameters['url']?.trim() ?? '';
      final pin = uri.queryParameters['pin']?.trim() ?? '';
      if (peerUrl.isEmpty || pin.isEmpty) {
        return const Err(KasValidationFailure(
            'kas://pair requires both url and pin parameters'));
      }
      return Ok(KasPairDeepLink(peerUrl: peerUrl, oneTimePin: pin));
    }

    return Err(KasValidationFailure('Unknown kas:// target host: $host'));
  }
}

final class KasContentDeepLink extends KasDeepLink {
  const KasContentDeepLink({
    required this.vaultSlug,
    required this.docUid,
    this.locator,
  });

  final String vaultSlug;
  final String docUid;
  final String? locator;

  @override
  String toAppRoute() {
    final encodedVault = Uri.encodeQueryComponent(vaultSlug);
    final encodedDoc = Uri.encodeComponent(docUid);
    final locatorPart = locator == null || locator!.isEmpty
        ? ''
        : '&locator=${Uri.encodeQueryComponent(locator!)}';
    return '/library/doc/$encodedDoc?vault=$encodedVault$locatorPart';
  }
}

final class KasNoteDeepLink extends KasDeepLink {
  const KasNoteDeepLink({
    required this.vaultSlug,
    required this.noteId,
  });

  final String vaultSlug;
  final String noteId;

  @override
  String toAppRoute() {
    final encodedVault = Uri.encodeQueryComponent(vaultSlug);
    final encodedNote = Uri.encodeComponent(noteId);
    return '/notes/$encodedNote?vault=$encodedVault';
  }
}

final class KasPairDeepLink extends KasDeepLink {
  const KasPairDeepLink({
    required this.peerUrl,
    required this.oneTimePin,
  });

  final String peerUrl;
  final String oneTimePin;

  @override
  String toAppRoute() =>
      '/settings/sync?peer=${Uri.encodeQueryComponent(peerUrl)}';
}
