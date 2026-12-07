import 'dart:convert';

import 'package:kas_core/kas_core.dart';

enum PluginTier {
  /// Pure data-driven extensions (Smart Rules, Naming Rules, Export/Citation Templates).
  /// Runs 100% safely on Windows 11 SAC AND Android without arbitrary code execution.
  declarative('declarative'),

  /// Out-of-process isolated worker communicating over stdio JSON-RPC / MCP (Desktop only).
  externalProcess('external_process');

  const PluginTier(this.wireName);
  final String wireName;

  static PluginTier parse(String raw) => switch (raw.trim().toLowerCase()) {
        'external_process' || 'tier2' => PluginTier.externalProcess,
        _ => PluginTier.declarative,
      };
}

enum CapabilityRiskLevel { read, write, network, externalProcess }

/// Fine-grained least-privilege plugin capability (`ADR-015`).
final class PluginCapability {
  const PluginCapability._(this.id, this.risk);

  final String id;
  final CapabilityRiskLevel risk;

  static const PluginCapability vaultMetadataRead =
      PluginCapability._('vault.metadata.read', CapabilityRiskLevel.read);
  static const PluginCapability vaultNotesWrite =
      PluginCapability._('vault.notes.write', CapabilityRiskLevel.write);
  static const PluginCapability smartRulesRegister =
      PluginCapability._('smart_rules.register', CapabilityRiskLevel.read);
  static const PluginCapability namingRulesRegister =
      PluginCapability._('naming_rules.register', CapabilityRiskLevel.read);
  static const PluginCapability exportTemplate =
      PluginCapability._('export.template', CapabilityRiskLevel.read);
  static const PluginCapability mcpToolRegister = PluginCapability._(
      'mcp.tool.register', CapabilityRiskLevel.externalProcess);

  /// Parses standard capabilities or scoped `network.egress:<host>` permissions.
  static Result<PluginCapability> parse(String raw) {
    final s = raw.trim();
    switch (s) {
      case 'vault.metadata.read':
        return const Ok(vaultMetadataRead);
      case 'vault.notes.write':
        return const Ok(vaultNotesWrite);
      case 'smart_rules.register':
        return const Ok(smartRulesRegister);
      case 'naming_rules.register':
        return const Ok(namingRulesRegister);
      case 'export.template':
        return const Ok(exportTemplate);
      case 'mcp.tool.register':
        return const Ok(mcpToolRegister);
    }
    if (s.startsWith('network.egress:')) {
      final host = s.substring('network.egress:'.length).trim();
      if (host.isEmpty || host.contains('*') || host.contains('/')) {
        return Err(
          KasValidationFailure(
            'Wildcard or malformed network.egress capability is forbidden: $s',
            code: 'INVALID_CAPABILITY',
          ),
        );
      }
      return Ok(PluginCapability._(s, CapabilityRiskLevel.network));
    }
    return Err(
      KasValidationFailure(
        'Unknown plugin capability: $s',
        code: 'UNKNOWN_CAPABILITY',
      ),
    );
  }

  @override
  bool operator ==(Object other) => other is PluginCapability && other.id == id;

  @override
  int get hashCode => id.hashCode;

  @override
  String toString() => id;
}

/// Static data-only plugin manifest (`manifest.json`).
///
/// Reading a manifest NEVER executes code, guaranteeing the disabled-plugin invariant (`ADR-015`).
final class PluginManifest {
  const PluginManifest({
    required this.apiVersion,
    required this.pluginId,
    required this.name,
    required this.version,
    required this.tier,
    required this.capabilities,
    this.description = '',
    this.sha256Checksum = '',
    this.entryCommand = const [],
    this.declarativeRules = const {},
  });

  static const int currentApiVersion = 1;

  final int apiVersion;
  final String pluginId;
  final String name;
  final String version;
  final PluginTier tier;
  final Set<String> capabilities;
  final String description;
  final String sha256Checksum;
  final List<String> entryCommand;
  final Map<String, Object?> declarativeRules;

  static Result<PluginManifest> parseJsonString(String rawJson) {
    try {
      final decoded = jsonDecode(rawJson);
      if (decoded is! Map<String, dynamic>) {
        return const Err(
          KasValidationFailure(
            'Plugin manifest root must be a JSON object.',
            code: 'INVALID_MANIFEST',
          ),
        );
      }
      final apiVer = (decoded['api_version'] as num? ?? 0).toInt();
      if (apiVer != currentApiVersion) {
        return Err(
          KasValidationFailure(
            'Unsupported plugin manifest api_version=$apiVer (expected $currentApiVersion).',
            code: 'UNSUPPORTED_MANIFEST_VERSION',
          ),
        );
      }
      final id = (decoded['plugin_id'] as String? ?? '').trim();
      final name = (decoded['name'] as String? ?? '').trim();
      final version = (decoded['version'] as String? ?? '').trim();
      if (id.isEmpty || name.isEmpty || version.isEmpty) {
        return const Err(
          KasValidationFailure(
            'Manifest requires non-empty plugin_id, name, and version.',
            code: 'INVALID_MANIFEST',
          ),
        );
      }
      final tier =
          PluginTier.parse(decoded['tier'] as String? ?? 'declarative');
      final rawCaps = (decoded['capabilities'] as List<dynamic>? ?? const []);
      final caps = <String>{};
      for (final c in rawCaps) {
        final parsed = PluginCapability.parse('$c');
        if (parsed.isErr) return Err(parsed.failureOrNull!);
        caps.add(parsed.valueOrNull!.id);
      }
      final cmd = [
        for (final arg
            in (decoded['entry_command'] as List<dynamic>? ?? const []))
          '$arg',
      ];
      if (tier == PluginTier.externalProcess && cmd.isEmpty) {
        return const Err(
          KasValidationFailure(
            'Tier 2 external_process plugin requires non-empty entry_command.',
            code: 'INVALID_MANIFEST',
          ),
        );
      }
      final rules = (decoded['declarative'] as Map<String, dynamic>?)
              ?.cast<String, Object?>() ??
          const <String, Object?>{};

      return Ok(
        PluginManifest(
          apiVersion: apiVer,
          pluginId: id,
          name: name,
          version: version,
          tier: tier,
          capabilities: caps,
          description: (decoded['description'] as String? ?? '').trim(),
          sha256Checksum: (decoded['sha256'] as String? ?? '').trim(),
          entryCommand: cmd,
          declarativeRules: rules,
        ),
      );
    } on Object catch (e) {
      return Err(
        KasValidationFailure(
          'Failed to parse plugin manifest: $e',
          code: 'MANIFEST_PARSE_ERROR',
        ),
      );
    }
  }

  Map<String, Object?> toJson() => {
        'api_version': apiVersion,
        'plugin_id': pluginId,
        'name': name,
        'version': version,
        'tier': tier.wireName,
        'description': description,
        'sha256': sha256Checksum,
        'capabilities': capabilities.toList()..sort(),
        if (entryCommand.isNotEmpty) 'entry_command': entryCommand,
        if (declarativeRules.isNotEmpty) 'declarative': declarativeRules,
      };
}

/// Default-deny runtime capability gate (`ADR-015`).
final class CapabilityEnforcer {
  CapabilityEnforcer({
    required this.pluginId,
    required Set<String> grantedCapabilities,
  }) : _granted = Set.unmodifiable(grantedCapabilities);

  final String pluginId;
  final Set<String> _granted;

  bool hasCapability(String capabilityId) => _granted.contains(capabilityId);

  Result<void> require(String capabilityId) {
    if (_granted.contains(capabilityId)) {
      return const Ok(null);
    }
    return Err(
      KasPermissionFailure(
        'Plugin "$pluginId" lacks required capability "$capabilityId" (default-deny).',
        code: 'CAPABILITY_DENIED',
      ),
    );
  }
}
