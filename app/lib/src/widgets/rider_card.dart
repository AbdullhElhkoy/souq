import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api/api_client.dart';
import '../models/models.dart';

/// Who is bringing the order: photo, name, vehicle and plate, and a call button
/// while the order is running.
///
/// The number comes from the API only while the order is live; after delivery
/// the card shows everything else and no number.
class RiderCardView extends StatelessWidget {
  const RiderCardView({super.key, required this.rider});

  final RiderCard rider;

  Future<void> _call(BuildContext context) async {
    final phone = rider.phone;
    if (phone == null || phone.isEmpty) return;
    final messenger = ScaffoldMessenger.of(context);
    final launched = await launchUrl(Uri(scheme: 'tel', path: phone));
    if (!launched) {
      messenger.showSnackBar(SnackBar(content: Text(phone)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<ApiClient>();
    final theme = Theme.of(context);
    final photo = rider.photoUrl;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          children: [
            CircleAvatar(
              radius: 26,
              backgroundColor: theme.colorScheme.surfaceContainerHighest,
              backgroundImage: photo == null
                  ? null
                  : NetworkImage(
                      api.photoUrl(photo),
                      headers: api.authHeaders(),
                    ),
              child: photo == null ? const Icon(Icons.person_outline) : null,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('المندوب', style: theme.textTheme.labelMedium),
                  Text(
                    rider.name.isEmpty ? 'مندوب سوق' : rider.name,
                    style: theme.textTheme.titleMedium,
                  ),
                  Text(
                    [
                      if (rider.vehicle.isNotEmpty) rider.vehicle,
                      if (rider.vehiclePlate.isNotEmpty) rider.vehiclePlate,
                    ].join(' - '),
                    style: theme.textTheme.bodyMedium,
                  ),
                  if (rider.canCall)
                    Text(rider.phone!, style: theme.textTheme.bodyMedium)
                  else
                    Text(
                      'الرقم بيتشال بعد التسليم',
                      style: theme.textTheme.bodySmall,
                    ),
                ],
              ),
            ),
            if (rider.canCall)
              IconButton.filledTonal(
                tooltip: 'اتصل بالمندوب',
                onPressed: () => _call(context),
                icon: const Icon(Icons.call),
              ),
          ],
        ),
      ),
    );
  }
}
