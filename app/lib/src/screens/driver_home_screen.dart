import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/session.dart';

/// The rider side is the next piece of work. Until it exists, a rider who logs
/// in sees this instead of the buyer's screens, which would be wrong for them.
class DriverHomeScreen extends StatelessWidget {
  const DriverHomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();

    return Scaffold(
      appBar: AppBar(
        title: const Text('الدليفري'),
        actions: [
          IconButton(
            tooltip: 'خروج',
            onPressed: session.signOut,
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.delivery_dining, size: 56),
              const SizedBox(height: 16),
              Text(
                'شاشة الدليفري لسه بتتبني',
                style: Theme.of(context).textTheme.titleMedium,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              Text(
                'حسابك مسجل كدليفري. الـ API فيه كل حاجة محتاجها '
                '(تسليم الطلب وتحصيل فلوسك)، والشاشة هي الخطوة اللي جاية.',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodyMedium,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
