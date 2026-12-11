import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../state/session.dart';
import '../widgets/error_retry.dart';
import 'stores_screen.dart';

/// Step one after login: which city are we shopping in.
class CityScreen extends StatefulWidget {
  const CityScreen({super.key});

  @override
  State<CityScreen> createState() => _CityScreenState();
}

class _CityScreenState extends State<CityScreen> {
  late Future<List<City>> _cities;

  @override
  void initState() {
    super.initState();
    _cities = context.read<ApiClient>().cities();
  }

  void _reload() {
    setState(() {
      _cities = context.read<ApiClient>().cities();
    });
  }

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();

    return Scaffold(
      appBar: AppBar(
        title: const Text('اختار مدينتك'),
        actions: [
          IconButton(
            tooltip: session.user?.displayName ?? 'خروج',
            onPressed: session.signOut,
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: FutureBuilder<List<City>>(
        future: _cities,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return ErrorRetry(message: '${snapshot.error}', onRetry: _reload);
          }
          final cities = snapshot.data ?? const <City>[];
          if (cities.isEmpty) {
            return const Center(child: Text('مفيش مدن متاحة دلوقتي'));
          }
          return ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: cities.length,
            separatorBuilder: (_, _) => const SizedBox(height: 8),
            itemBuilder: (context, index) {
              final city = cities[index];
              return Card(
                child: ListTile(
                  leading: const Icon(Icons.location_city),
                  title: Text(city.name),
                  trailing: const Icon(Icons.chevron_left),
                  onTap: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => StoresScreen(city: city),
                    ),
                  ),
                ),
              );
            },
          );
        },
      ),
    );
  }
}
