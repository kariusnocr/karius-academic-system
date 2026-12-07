import 'dart:convert';
import 'dart:io';

import 'package:kas_cli/kas_cli.dart';
import 'package:test/test.dart';

void main() {
  test(
      'kas doctor --kho --json reports native Rust engine and custom vault slug',
      () async {
    final out = StringBuffer();
    final err = StringBuffer();
    final code = await runKasCli(
      ['--kho', 'toan_hoc', '--json', 'doctor'],
      out: out,
      err: err,
    );
    expect(code, 0, reason: err.toString());
    final decoded = jsonDecode(out.toString()) as Map<String, dynamic>;
    expect(decoded['active_vault_slug'], 'toan_hoc');
    expect(decoded['target_schema_version'], 10);
    expect(decoded['native_ffi_active'], isTrue);
    expect(decoded['file_engine'], 'rust_ffi_v1');
  });

  test('kas hash --algo both --json hashes temp file cleanly', () async {
    final tmp = await Directory.systemTemp.createTemp('kas_cli_hash_');
    addTearDown(() => tmp.delete(recursive: true));
    final f = File('${tmp.path}/sample.md');
    await f.writeAsString('# Karius Academic System\n');

    final out = StringBuffer();
    final err = StringBuffer();
    final code = await runKasCli(
      ['--json', 'hash', '--algo', 'both', f.path],
      out: out,
      err: err,
    );
    expect(code, 0, reason: err.toString());
    final decoded = jsonDecode(out.toString()) as Map<String, dynamic>;
    expect(decoded['succeeded_files'], 1);
    final entry =
        (decoded['entries'] as List<dynamic>).first as Map<String, dynamic>;
    expect(entry['sha256'], isNotEmpty);
    expect(entry['blake3'], isNotEmpty);
  });

  test('kas deeplink resolves content URI with fragment locator', () async {
    final out = StringBuffer();
    final err = StringBuffer();
    final code = await runKasCli(
      ['deeplink', 'kas://vault/test/content/uid123#page:5'],
      out: out,
      err: err,
    );
    expect(code, 0, reason: err.toString());
    expect(out.toString().trim(),
        '/library/doc/uid123?vault=test&locator=page%3A5');
  });

  test('kas migrate & kas db-check migrate legacy v9 fixture and verify health',
      () async {
    final fixture = File('../../migration/fixtures/kas_v9_full.db');
    if (!fixture.existsSync()) {
      Process.runSync(
          'python3', ['../../migration/fixtures/generate_fixtures.py']);
    }
    final tmp = await Directory.systemTemp.createTemp('kas_cli_mig_');
    addTearDown(() => tmp.delete(recursive: true));

    final targetDb = '${tmp.path}/kas_next.db';
    final backupDir = '${tmp.path}/backups';

    final out = StringBuffer();
    final err = StringBuffer();
    final migCode = await runKasCli(
      ['--json', 'migrate', '--backup-dir', backupDir, fixture.path, targetDb],
      out: out,
      err: err,
    );
    expect(migCode, 0, reason: err.toString());
    final migJson = jsonDecode(out.toString()) as Map<String, dynamic>;
    final integrity = migJson['integrity'] as Map<String, dynamic>;
    expect(integrity['passed'], isTrue);
    expect(integrity['target_schema_version'], 10);

    final outCheck = StringBuffer();
    final errCheck = StringBuffer();
    final checkCode = await runKasCli(
      ['--json', 'db-check', targetDb],
      out: outCheck,
      err: errCheck,
    );
    expect(checkCode, 0, reason: errCheck.toString());
    final checkJson = jsonDecode(outCheck.toString()) as Map<String, dynamic>;
    expect(checkJson['healthy'], isTrue);
    expect(checkJson['user_version'], 10);
  });

  test('kas vault-ls lists local vault entries and blocks traversal', () async {
    final tmp = await Directory.systemTemp.createTemp('kas_cli_vault_');
    addTearDown(() => tmp.delete(recursive: true));
    File('${tmp.path}/bai_giang.pdf').writeAsStringSync('pdf');

    final out = StringBuffer();
    final err = StringBuffer();
    final code = await runKasCli(
      ['--json', 'vault-ls', tmp.path],
      out: out,
      err: err,
    );
    expect(code, 0, reason: err.toString());
    final decoded = jsonDecode(out.toString()) as Map<String, dynamic>;
    final entries =
        (decoded['entries'] as List<dynamic>).cast<Map<String, dynamic>>();
    expect(entries.single['rel_path'], 'bai_giang.pdf');

    final errTrav = StringBuffer();
    final travCode = await runKasCli(
      ['vault-ls', tmp.path, '../../etc'],
      out: StringBuffer(),
      err: errTrav,
    );
    expect(travCode, isNot(0));
    expect(errTrav.toString(), contains('VAULT_JAIL_VIOLATION'));
  });

  test(
      'kas index, note-add, search, and graph work end-to-end on real SQLite v10',
      () async {
    final tmp = await Directory.systemTemp.createTemp('kas_cli_m5_');
    addTearDown(() => tmp.delete(recursive: true));

    final vaultDir = Directory('${tmp.path}/vault')..createSync();
    File('${vaultDir.path}/Giải tích 1.pdf')
        .writeAsStringSync('pdf-content-v1');
    final dbPath = '${tmp.path}/kas_next.db';

    // 1. Index local vault
    final idxOut = StringBuffer();
    final idxErr = StringBuffer();
    expect(
      await runKasCli(['--json', 'index', vaultDir.path, dbPath],
          out: idxOut, err: idxErr),
      0,
      reason: idxErr.toString(),
    );
    final idxJson = jsonDecode(idxOut.toString()) as Map<String, dynamic>;
    expect(idxJson['files_indexed'], 1);

    // 2. Add two linked Second Brain notes
    expect(
      await runKasCli(
        ['--json', 'note-add', dbPath, 'Giải tích', 'Xem [[Định lý kẹp]].'],
        out: StringBuffer(),
        err: StringBuffer(),
      ),
      0,
    );
    expect(
      await runKasCli(
        [
          '--json',
          'note-add',
          dbPath,
          'Định lý kẹp',
          'Cơ sở tìm giới hạn dãy số.'
        ],
        out: StringBuffer(),
        err: StringBuffer(),
      ),
      0,
    );

    // 3. Unified Vietnamese FTS5 search (accentless)
    final searchOut = StringBuffer();
    expect(
      await runKasCli(['--json', 'search', dbPath, 'giai tich'],
          out: searchOut, err: StringBuffer()),
      0,
    );
    final searchJson = jsonDecode(searchOut.toString()) as Map<String, dynamic>;
    expect((searchJson['documents'] as List<dynamic>).length, 1);
    expect((searchJson['notes'] as List<dynamic>).length, 1);

    // 4. Knowledge Graph analytics
    final graphOut = StringBuffer();
    expect(
      await runKasCli(['--json', 'graph', dbPath],
          out: graphOut, err: StringBuffer()),
      0,
    );
    final graphJson = jsonDecode(graphOut.toString()) as Map<String, dynamic>;
    expect(graphJson['total_notes'], 2);
    expect(graphJson['total_links'], 1);
  });

  test('kas mcp config generates read_only 1-click IDE MCP configuration',
      () async {
    final out = StringBuffer();
    final err = StringBuffer();
    final code = await runKasCli(
      ['--vault', 'toan-cao-cap', 'mcp', 'config'],
      out: out,
      err: err,
    );
    expect(code, 0, reason: err.toString());
    final cfg = jsonDecode(out.toString()) as Map<String, dynamic>;
    final servers = cfg['mcpServers'] as Map<String, dynamic>;
    final kas = servers['karius-academic-system'] as Map<String, dynamic>;
    expect(kas['args'], containsAll(['mcp', 'serve', '--stdio', 'read_only']));
  });
}
