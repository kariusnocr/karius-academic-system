import 'package:flutter/services.dart';
import 'package:kas_vault/kas_vault.dart';

/// Flutter platform-channel implementation of [SafBridgeClient] backed by Android Kotlin
/// `SafChannelHandler` (`io.github.kariusnocr.kas/saf`, `ADR-009`).
final class FlutterSafBridge implements SafBridgeClient {
  const FlutterSafBridge({
    MethodChannel channel = const MethodChannel('io.github.kariusnocr.kas/saf'),
  }) : _channel = channel;

  final MethodChannel _channel;

  Future<bool> persistTreePermission(String treeUri) async {
    final res = await _channel.invokeMethod<bool>(
      'persistTreePermission',
      {'treeUri': treeUri},
    );
    return res ?? false;
  }

  @override
  Future<List<Map<String, Object?>>> listChildren({
    required String treeUri,
    required String relPath,
  }) async {
    final raw = await _channel.invokeListMethod<dynamic>(
      'listChildren',
      {'treeUri': treeUri, 'relPath': relPath},
    );
    return (raw ?? const <dynamic>[])
        .map((item) => Map<String, Object?>.from(item as Map<Object?, Object?>))
        .toList(growable: false);
  }

  @override
  Future<Map<String, Object?>?> statEntry({
    required String treeUri,
    required String relPath,
  }) async {
    final raw = await _channel.invokeMapMethod<Object?, Object?>(
      'statEntry',
      {'treeUri': treeUri, 'relPath': relPath},
    );
    return raw == null ? null : Map<String, Object?>.from(raw);
  }

  @override
  Future<Uint8List> readChunk({
    required String treeUri,
    required String relPath,
    required int offset,
    required int length,
  }) async {
    final raw = await _channel.invokeMethod<Uint8List>(
      'readChunk',
      {
        'treeUri': treeUri,
        'relPath': relPath,
        'offset': offset,
        'length': length,
      },
    );
    return raw ?? Uint8List(0);
  }

  @override
  Future<void> beginWrite({
    required String treeUri,
    required String relPath,
    required String mimeType,
    required bool overwrite,
  }) async {
    await _channel.invokeMethod<void>(
      'beginWrite',
      {
        'treeUri': treeUri,
        'relPath': relPath,
        'mimeType': mimeType,
        'overwrite': overwrite,
      },
    );
  }

  @override
  Future<void> appendWriteChunk({
    required String treeUri,
    required String relPath,
    required Uint8List bytes,
  }) async {
    await _channel.invokeMethod<void>(
      'appendWriteChunk',
      {'treeUri': treeUri, 'relPath': relPath, 'bytes': bytes},
    );
  }

  @override
  Future<Map<String, Object?>> finishWrite({
    required String treeUri,
    required String relPath,
  }) async {
    final raw = await _channel.invokeMapMethod<Object?, Object?>(
      'finishWrite',
      {'treeUri': treeUri, 'relPath': relPath},
    );
    return Map<String, Object?>.from(raw ?? const <Object?, Object?>{});
  }

  @override
  Future<Map<String, Object?>> createFolder({
    required String treeUri,
    required String relPath,
  }) async {
    final raw = await _channel.invokeMapMethod<Object?, Object?>(
      'createFolder',
      {'treeUri': treeUri, 'relPath': relPath},
    );
    return Map<String, Object?>.from(raw ?? const <Object?, Object?>{});
  }

  @override
  Future<Map<String, Object?>> moveEntry({
    required String treeUri,
    required String fromRelPath,
    required String toRelPath,
    required bool overwrite,
  }) async {
    final raw = await _channel.invokeMapMethod<Object?, Object?>(
      'moveEntry',
      {
        'treeUri': treeUri,
        'fromRelPath': fromRelPath,
        'toRelPath': toRelPath,
        'overwrite': overwrite,
      },
    );
    return Map<String, Object?>.from(raw ?? const <Object?, Object?>{});
  }

  @override
  Future<String> quarantineEntry({
    required String treeUri,
    required String relPath,
  }) async {
    final res = await _channel.invokeMethod<String>(
      'quarantineEntry',
      {'treeUri': treeUri, 'relPath': relPath},
    );
    return res ?? '.kas_quarantine/$relPath';
  }
}
