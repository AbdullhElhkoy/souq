import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';

/// A file the account picked, ready to upload.
class PickedDocument {
  const PickedDocument({
    required this.filename,
    required this.bytes,
    required this.contentType,
  });

  final String filename;
  final List<int> bytes;
  final String contentType;
}

typedef DocumentPicker = Future<PickedDocument?> Function();

/// Opens the phone's file picker and reads the chosen PDF or image.
Future<PickedDocument?> pickVerificationDocument() async {
  final files = await FilePicker.pickFiles(
    type: FileType.custom,
    allowedExtensions: const ['pdf', 'jpg', 'jpeg', 'png', 'webp'],
  );
  if (files.isEmpty) return null;
  final file = files.first;
  final bytes = await file.xFile.readAsBytes();
  final name = file.name.toLowerCase();
  final contentType = name.endsWith('.pdf')
      ? 'application/pdf'
      : name.endsWith('.png')
          ? 'image/png'
          : name.endsWith('.webp')
              ? 'image/webp'
              : 'image/jpeg';
  return PickedDocument(
    filename: file.name,
    bytes: bytes,
    contentType: contentType,
  );
}

/// What a seller or a rider is shown about their own review: the state, the
/// reason if it was refused, what is still missing, the checks that run out
/// soon, and the one paper they have on file.
///
/// The app never gets a link to that paper: it is private on the server and
/// only the platform team can open it.
class VerificationCard extends StatefulWidget {
  const VerificationCard({
    super.key,
    required this.verification,
    this.pickDocument = pickVerificationDocument,
    this.onChanged,
  });

  final Verification verification;
  final DocumentPicker pickDocument;
  final VoidCallback? onChanged;

  @override
  State<VerificationCard> createState() => _VerificationCardState();
}

class _VerificationCardState extends State<VerificationCard> {
  bool _uploading = false;

  String get _kindForRole =>
      widget.verification.role == 'driver' ? 'police_clearance' : 'commercial_register';

  Future<void> _upload() async {
    final messenger = ScaffoldMessenger.of(context);
    final api = context.read<ApiClient>();
    final picked = await widget.pickDocument();
    if (picked == null) return;
    setState(() => _uploading = true);
    try {
      await api.uploadDocument(
            kind: _kindForRole,
            bytes: picked.bytes,
            filename: picked.filename,
            contentType: picked.contentType,
          );
      messenger.showSnackBar(
        const SnackBar(content: Text('الورقة وصلت، مستنية مراجعة فريق سوق')),
      );
      widget.onChanged?.call();
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final verification = widget.verification;
    final theme = Theme.of(context);
    final missing = verification.missingLabels;
    final expiring = verification.expiring;
    final document = verification.document;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  verification.isVerified
                      ? Icons.verified_outlined
                      : Icons.pending_actions_outlined,
                  color: verification.isVerified
                      ? Colors.green.shade700
                      : theme.colorScheme.primary,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'حالة الحساب: ${verification.statusLabel}',
                    style: theme.textTheme.titleMedium,
                  ),
                ),
              ],
            ),
            if (verification.reason.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                'السبب: ${verification.reason}',
                style: theme.textTheme.bodyMedium
                    ?.copyWith(color: theme.colorScheme.error),
              ),
            ],
            if (!verification.isVerified && missing.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text('ناقص قبل التفعيل:', style: theme.textTheme.labelLarge),
              const SizedBox(height: 4),
              ...missing.map(
                (label) => Padding(
                  padding: const EdgeInsets.only(bottom: 2),
                  child: Row(
                    children: [
                      const Icon(Icons.circle, size: 6),
                      const SizedBox(width: 6),
                      Expanded(child: Text(label)),
                    ],
                  ),
                ),
              ),
            ],
            if (expiring.isNotEmpty) ...[
              const SizedBox(height: 8),
              ...expiring.map((check) => Padding(
                    padding: const EdgeInsets.only(bottom: 2),
                    child: Text(
                      check.expired
                          ? '${check.label} انتهى، جدده قبل ما تقبل طلبات جديدة'
                          : '${check.label} بينتهي بعد ${check.daysLeft} يوم',
                      style: theme.textTheme.bodySmall
                          ?.copyWith(color: Colors.orange.shade800),
                    ),
                  )),
            ],
            const Divider(height: 24),
            if (document == null)
              Text('مفيش ورقة مرفوعة لسه.', style: theme.textTheme.bodyMedium)
            else
              Text(
                document.purgedAt != null
                    ? 'الورقة (${document.kindLabel}) اتحذفت بعد التفعيل، '
                        'والبيانات محفوظة عند فريق سوق.'
                    : 'الورقة: ${document.kindLabel} - ${document.originalName}'
                        '${document.review == 'accepted' ? ' (مقبولة)' : document.review == 'rejected' ? ' (مرفوضة)' : ' (تحت المراجعة)'}',
                style: theme.textTheme.bodyMedium,
              ),
            const SizedBox(height: 8),
            Text(
              'مفيش حد في التطبيق بيشوف الورقة غير فريق سوق، وملهاش لينك عام. '
              'بتتحذف تلقائياً بعد أسبوع من التفعيل.',
              style: theme.textTheme.bodySmall,
            ),
            const SizedBox(height: 8),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: OutlinedButton.icon(
                onPressed: _uploading ? null : _upload,
                icon: const Icon(Icons.upload_file_outlined),
                label: Text(
                  _uploading
                      ? 'بيترفع...'
                      : document == null
                          ? 'ارفع الورقة'
                          : 'استبدل الورقة',
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
