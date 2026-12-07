import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:pdfrx/pdfrx.dart';

/// Cross-platform PDFium Reader built on `pdfrx` (Apache-2.0/BSD, replacing legacy AGPL-3.0 `pymupdf`, ADR-013).
final class KasPdfReaderView extends StatefulWidget {
  const KasPdfReaderView({
    super.key,
    required this.docUid,
    this.localFilePath,
    this.locator,
  });

  final String docUid;
  final String? localFilePath;
  final String? locator;

  static int? parseInitialPage(String? locator) {
    if (locator == null || locator.isEmpty) return null;
    final m =
        RegExp(r'page[:=](\d+)', caseSensitive: false).firstMatch(locator);
    if (m == null) return null;
    final parsed = int.tryParse(m.group(1)!);
    return (parsed != null && parsed >= 1) ? parsed : null;
  }

  @override
  State<KasPdfReaderView> createState() => _KasPdfReaderViewState();
}

final class _KasPdfReaderViewState extends State<KasPdfReaderView> {
  final PdfViewerController _controller = PdfViewerController();

  @override
  Widget build(BuildContext context) {
    final path = widget.localFilePath;
    final hasFile = path != null && path.isNotEmpty && File(path).existsSync();
    final initialPage = KasPdfReaderView.parseInitialPage(widget.locator) ?? 1;

    if (!hasFile) {
      return Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            children: [
              const Icon(Icons.picture_as_pdf_outlined, size: 32),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      'Trình đọc PDF pdfrx (PDFium — BSD/Apache-2.0)',
                      style: Theme.of(context).textTheme.titleSmall,
                    ),
                    const SizedBox(height: 4),
                    Text(
                      'Sẵn sàng mở trang $initialPage cho tài liệu ${widget.docUid} khi tệp PDF tồn tại cục bộ.',
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      );
    }

    return SizedBox(
      height: 560,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: PdfViewer.file(
          path,
          controller: _controller,
          initialPageNumber: initialPage,
        ),
      ),
    );
  }
}
