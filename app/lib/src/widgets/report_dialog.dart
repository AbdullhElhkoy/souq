import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';

/// The report sheet: pick why, add a note, send. One target only.
///
/// Returns true when the report reached the server, so the caller can say so.
Future<bool> showReportDialog(
  BuildContext context, {
  int? storeId,
  int? productId,
  required String title,
}) async {
  assert((storeId == null) != (productId == null), 'one target only');

  final sent = await showDialog<bool>(
    context: context,
    builder: (_) => _ReportDialog(
      storeId: storeId,
      productId: productId,
      title: title,
    ),
  );
  return sent ?? false;
}

class _ReportDialog extends StatefulWidget {
  const _ReportDialog({
    required this.title,
    this.storeId,
    this.productId,
  });

  final String title;
  final int? storeId;
  final int? productId;

  @override
  State<_ReportDialog> createState() => _ReportDialogState();
}

class _ReportDialogState extends State<_ReportDialog> {
  String _reason = ReportReason.all.first.value;
  final TextEditingController _note = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<ApiClient>().sendReport(
            storeId: widget.storeId,
            productId: widget.productId,
            reason: _reason,
            note: _note.text.trim(),
          );
      if (!mounted) return;
      Navigator.of(context).pop(true);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('بلّغ عن ${widget.title}'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          DropdownButtonFormField<String>(
            initialValue: _reason,
            decoration: const InputDecoration(labelText: 'السبب'),
            items: ReportReason.all
                .map((reason) => DropdownMenuItem(
                      value: reason.value,
                      child: Text(reason.label),
                    ))
                .toList(),
            onChanged: (value) => setState(() => _reason = value ?? _reason),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _note,
            maxLength: 500,
            decoration: const InputDecoration(labelText: 'تفاصيل (اختياري)'),
          ),
          if (_error != null)
            Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(false),
          child: const Text('إلغاء'),
        ),
        FilledButton(
          onPressed: _busy ? null : _send,
          child: Text(_busy ? 'بيبعت...' : 'ابعت البلاغ'),
        ),
      ],
    );
  }
}
