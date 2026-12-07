import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:kas_core/kas_core.dart';
import 'package:kas_mcp/kas_mcp.dart';

import 'plugin_manifest.dart';

final class InstalledPlugin {
  InstalledPlugin({
    required this.manifest,
    required this.directory,
    this.enabled = false,
    Set<String> grantedCapabilities = const {},
  }) : grantedCapabilities = Set<String>.from(grantedCapabilities);

  final PluginManifest manifest;
  final Directory directory;
  bool enabled;
  final Set<String> grantedCapabilities;

  CapabilityEnforcer get enforcer => CapabilityEnforcer(
        pluginId: manifest.pluginId,
        grantedCapabilities: enabled ? grantedCapabilities : const {},
      );
}

final class LegacyPluginMigrationPlan {
  const LegacyPluginMigrationPlan({
    required this.convertedDeclarativeManifest,
    required this.requiresManualTier2Review,
    required this.warnings,
  });

  final PluginManifest? convertedDeclarativeManifest;
  final bool requiresManualTier2Review;
  final List<String> warnings;
}

/// Least-Privilege Capability-Based Plugin Manager (`ADR-015`):
/// - `discoverPlugins()` ONLY reads static `manifest.json` files — disabled plugins NEVER run.
/// - `enablePlugin()` requires explicit user approval for every requested capability.
/// - **Tier 1 (Declarative):** Smart Rules, Naming Rules, and Export Templates (Windows + Android).
/// - **Tier 2 (Out-of-Process Isolated Worker):** Subprocess JSON-RPC with timeout, crash isolation,
///   automatic Untrusted Content Fencing / IPI scanning, and instant kill on revocation.
final class KasPluginManager {
  KasPluginManager({
    this.allowExternalProcessTier = true,
  });

  /// Must be `false` on Android (`ADR-015` — Android supports Tier 1 Declarative only).
  final bool allowExternalProcessTier;

  final Map<String, InstalledPlugin> _plugins = {};
  final Map<String, Process> _activeWorkers = {};

  List<InstalledPlugin> get installedPlugins =>
      List.unmodifiable(_plugins.values);

  InstalledPlugin? getPlugin(String pluginId) => _plugins[pluginId];

  /// Discovers plugins strictly by parsing static `manifest.json` files.
  /// Guarantees the disabled-plugin invariant: ZERO processes spawned, ZERO code loaded.
  Future<List<Result<InstalledPlugin>>> discoverPlugins(
    Directory pluginsDir,
  ) async {
    final results = <Result<InstalledPlugin>>[];
    if (!pluginsDir.existsSync()) return results;

    await for (final entity in pluginsDir.list(followLinks: false)) {
      if (entity is! Directory) continue;
      final manifestFile =
          File('${entity.path}${Platform.pathSeparator}manifest.json');
      if (!manifestFile.existsSync()) continue;
      final parsed = PluginManifest.parseJsonString(
        await manifestFile.readAsString(),
      );
      if (parsed.isErr) {
        results.add(Err(parsed.failureOrNull!));
        continue;
      }
      final manifest = parsed.valueOrNull!;
      final existing = _plugins[manifest.pluginId];
      final installed = existing ??
          InstalledPlugin(
            manifest: manifest,
            directory: entity,
            enabled: false,
          );
      _plugins[manifest.pluginId] = installed;
      results.add(Ok(installed));
    }
    return results;
  }

  /// Registers an in-memory manifest (convenient for testing or built-in declarative presets).
  InstalledPlugin registerManifest(
    PluginManifest manifest, {
    Directory? directory,
  }) {
    final installed = InstalledPlugin(
      manifest: manifest,
      directory: directory ?? Directory.current,
      enabled: false,
    );
    _plugins[manifest.pluginId] = installed;
    return installed;
  }

  /// Explicitly enables [pluginId] ONLY if the user grants all requested capabilities
  /// and the current platform allows its tier (`ADR-015`).
  Result<InstalledPlugin> enablePlugin({
    required String pluginId,
    required Set<String> approvedCapabilities,
  }) {
    final plugin = _plugins[pluginId];
    if (plugin == null) {
      return Err(KasNotFoundFailure('Plugin not found: $pluginId'));
    }
    if (plugin.manifest.tier == PluginTier.externalProcess &&
        !allowExternalProcessTier) {
      return const Err(
        KasPermissionFailure(
          'Tier 2 external_process plugins are disabled on this platform (Android allows Tier 1 Declarative only).',
          code: 'TIER2_UNSUPPORTED_PLATFORM',
        ),
      );
    }

    final missing =
        plugin.manifest.capabilities.difference(approvedCapabilities);
    if (missing.isNotEmpty) {
      return Err(
        KasPermissionFailure(
          'User has not approved required capabilities for "$pluginId": ${missing.join(', ')}',
          code: 'CAPABILITY_APPROVAL_REQUIRED',
        ),
      );
    }

    plugin.enabled = true;
    plugin.grantedCapabilities
      ..clear()
      ..addAll(plugin.manifest.capabilities);
    return Ok(plugin);
  }

  /// Immediately disables [pluginId], revokes all capabilities, and terminates any Tier 2 worker.
  Future<void> disablePlugin(String pluginId) async {
    final plugin = _plugins[pluginId];
    if (plugin != null) {
      plugin.enabled = false;
      plugin.grantedCapabilities.clear();
    }
    final worker = _activeWorkers.remove(pluginId);
    if (worker != null) {
      worker.kill(ProcessSignal.sigkill);
      await worker.exitCode.timeout(
        const Duration(seconds: 2),
        onTimeout: () => -1,
      );
    }
  }

  /// Tier 1 Execution: Evaluates declarative Smart Rules for an enabled plugin holding `smart_rules.register`.
  Result<List<String>> evaluateDeclarativeSmartRules({
    required String pluginId,
    required String filename,
    required String textPreview,
  }) {
    final plugin = _plugins[pluginId];
    if (plugin == null) {
      return Err(KasNotFoundFailure('Plugin not found: $pluginId'));
    }
    if (!plugin.enabled) {
      return const Err(
        KasPermissionFailure(
          'Disabled plugin cannot execute.',
          code: 'PLUGIN_DISABLED',
        ),
      );
    }
    final cap = plugin.enforcer.require(PluginCapability.smartRulesRegister.id);
    if (cap.isErr) return Err(cap.failureOrNull!);

    final rawRules =
        (plugin.manifest.declarativeRules['smart_rules'] as List<dynamic>? ??
            const []);
    final matchedTags = <String>[];
    final haystack = '${filename.toLowerCase()} ${textPreview.toLowerCase()}';
    for (final r in rawRules) {
      if (r is! Map) continue;
      final contains = '${r['contains'] ?? ''}'.trim().toLowerCase();
      final addTag = '${r['add_tag'] ?? ''}'.trim();
      if (contains.isNotEmpty &&
          addTag.isNotEmpty &&
          haystack.contains(contains)) {
        matchedTags.add(addTag);
      }
    }
    return Ok(matchedTags);
  }

  /// Tier 1 Execution: Renders a declarative Export/Citation Template (`export.template` capability).
  Result<String> renderDeclarativeExportTemplate({
    required String pluginId,
    required String templateName,
    required Map<String, String> variables,
  }) {
    final plugin = _plugins[pluginId];
    if (plugin == null) {
      return Err(KasNotFoundFailure('Plugin not found: $pluginId'));
    }
    if (!plugin.enabled) {
      return const Err(
        KasPermissionFailure(
          'Disabled plugin cannot execute.',
          code: 'PLUGIN_DISABLED',
        ),
      );
    }
    final cap = plugin.enforcer.require(PluginCapability.exportTemplate.id);
    if (cap.isErr) return Err(cap.failureOrNull!);

    final templates =
        (plugin.manifest.declarativeRules['export_templates'] as Map?) ??
            const {};
    final rawTemplate = templates[templateName];
    if (rawTemplate is! String) {
      return Err(
        KasNotFoundFailure(
            'Export template "$templateName" not found in $pluginId'),
      );
    }
    var rendered = rawTemplate;
    variables.forEach((k, v) {
      rendered = rendered.replaceAll('{{$k}}', v);
    });
    return Ok(rendered);
  }

  /// Tier 2 Execution: Invokes an isolated out-of-process worker over NDJSON stdio with
  /// hard timeout, crash isolation, and mandatory Layer-3 Untrusted Content Fencing (`ADR-015`).
  Future<Result<({String fencedOutput, bool ipiSuspected})>>
      invokeExternalWorker({
    required String pluginId,
    required String method,
    required Map<String, Object?> params,
    Duration timeout = const Duration(seconds: 5),
  }) async {
    final plugin = _plugins[pluginId];
    if (plugin == null) {
      return Err(KasNotFoundFailure('Plugin not found: $pluginId'));
    }
    if (!plugin.enabled) {
      return const Err(
        KasPermissionFailure(
          'Disabled Tier 2 plugin cannot be invoked.',
          code: 'PLUGIN_DISABLED',
        ),
      );
    }
    if (plugin.manifest.tier != PluginTier.externalProcess) {
      return const Err(
        KasValidationFailure(
          'Plugin is not a Tier 2 external_process plugin.',
          code: 'WRONG_PLUGIN_TIER',
        ),
      );
    }
    final cap = plugin.enforcer.require(PluginCapability.mcpToolRegister.id);
    if (cap.isErr) return Err(cap.failureOrNull!);

    final cmd = plugin.manifest.entryCommand;
    Process? proc;
    try {
      proc = await Process.start(
        cmd.first,
        cmd.sublist(1),
        workingDirectory: plugin.directory.path,
        includeParentEnvironment: false, // Isolate host env secrets!
        environment: {
          'PATH': Platform.environment['PATH'] ?? '',
          'KAS_PLUGIN_ID': pluginId,
        },
      );
      _activeWorkers[pluginId] = proc;

      final payload = jsonEncode({
        'jsonrpc': '2.0',
        'id': 1,
        'method': method,
        'params': params,
      });
      proc.stdin.writeln(payload);
      await proc.stdin.flush();
      await proc.stdin.close();

      final stdoutFuture = utf8.decoder.bind(proc.stdout).join();
      final stderrFuture = utf8.decoder.bind(proc.stderr).join();
      final exitCode = await proc.exitCode.timeout(timeout);
      final outStr = await stdoutFuture.timeout(timeout);
      final errStr = await stderrFuture.timeout(timeout);

      if (exitCode != 0) {
        return Err(
          KasNativeFailure(
            KasLogRedactor.redact(
              'Isolated Tier 2 plugin "$pluginId" crashed with exitCode=$exitCode: $errStr',
            ),
            code: 'PLUGIN_WORKER_CRASHED',
          ),
        );
      }

      // Layer 3 Defense: Fence & IPI-scan ALL output coming from external plugin workers!
      final scan = UntrustedContentFencer.fenceAndScan(outStr.trim());
      return Ok((
        fencedOutput: scan.fencedContent,
        ipiSuspected: scan.suspected,
      ));
    } on TimeoutException {
      proc?.kill(ProcessSignal.sigkill);
      return Err(
        KasNativeFailure(
          'Isolated Tier 2 plugin "$pluginId" exceeded timeout (${timeout.inMilliseconds} ms) and was terminated.',
          code: 'PLUGIN_WORKER_TIMEOUT',
        ),
      );
    } on Object catch (e) {
      proc?.kill(ProcessSignal.sigkill);
      return Err(
        KasNativeFailure(
          KasLogRedactor.redact('Tier 2 plugin worker error: $e'),
          code: 'PLUGIN_WORKER_ERROR',
        ),
      );
    } finally {
      _activeWorkers.remove(pluginId);
    }
  }

  /// Semi-automatic migration helper for KAS v3.0 plugins (`ADR-015` §3):
  /// - Converts pure declarative `smart_rules` into a Tier 1 manifest (disabled by default).
  /// - Detects arbitrary Python code and flags manual Tier 2 review without ever executing it.
  static LegacyPluginMigrationPlan migrateLegacyV3Plugin({
    required String pluginId,
    required String name,
    List<Map<String, Object?>> legacySmartRules = const [],
    bool containsArbitraryPythonCode = false,
  }) {
    final warnings = <String>[];
    if (containsArbitraryPythonCode) {
      warnings.add(
        'Legacy v3.0 plugin "$pluginId" contains in-process Python code. Arbitrary in-process execution is forbidden by ADR-015; convert custom logic to a Tier 2 out-of-process MCP/stdio worker.',
      );
    }

    PluginManifest? converted;
    if (legacySmartRules.isNotEmpty) {
      converted = PluginManifest(
        apiVersion: PluginManifest.currentApiVersion,
        pluginId: pluginId,
        name: name,
        version: '1.0.0-migrated',
        tier: PluginTier.declarative,
        capabilities: {PluginCapability.smartRulesRegister.id},
        description:
            'Migrated from KAS v3.0 declarative smart_rules (disabled until approved).',
        declarativeRules: {'smart_rules': legacySmartRules},
      );
    }

    return LegacyPluginMigrationPlan(
      convertedDeclarativeManifest: converted,
      requiresManualTier2Review: containsArbitraryPythonCode,
      warnings: warnings,
    );
  }
}
