import 'package:material_ui/material_ui.dart';

/// The sub-order states, with Arabic labels.
const Map<String, String> statusLabels = {
  'new': 'جديد',
  'paid': 'مدفوع',
  'accepted': 'المحل قبل الطلب',
  'ready': 'جاهز للاستلام',
  'with_driver': 'مع الدليفري',
  'delivered': 'اتسلم',
  'closed_after_rating': 'مقفول',
  'rejected': 'المحل رفض',
  'refunded': 'اترجعت فلوسه',
  'cancelled': 'ملغي',
};

String statusLabel(String status) => statusLabels[status] ?? status;

class StatusChip extends StatelessWidget {
  const StatusChip({super.key, required this.status});

  final String status;

  Color _background(ColorScheme scheme) {
    switch (status) {
      case 'new':
      case 'paid':
        return scheme.secondaryContainer;
      case 'accepted':
      case 'ready':
        return scheme.tertiaryContainer;
      case 'with_driver':
        return scheme.primaryContainer;
      case 'delivered':
      case 'closed_after_rating':
        return scheme.primary;
      case 'rejected':
      case 'refunded':
      case 'cancelled':
        return scheme.errorContainer;
      default:
        return scheme.surfaceContainerHighest;
    }
  }

  Color _foreground(ColorScheme scheme) {
    if (status == 'delivered' || status == 'closed_after_rating') {
      return scheme.onPrimary;
    }
    if (status == 'rejected' || status == 'refunded' || status == 'cancelled') {
      return scheme.onErrorContainer;
    }
    return scheme.onSurface;
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: _background(scheme),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        statusLabel(status),
        style: Theme.of(context)
            .textTheme
            .labelMedium
            ?.copyWith(color: _foreground(scheme)),
      ),
    );
  }
}
