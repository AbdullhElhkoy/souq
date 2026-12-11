import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/verification_card.dart'
    show DocumentPicker, pickVerificationDocument;

/// The rider's own card: name, vehicle, plate and a photo.
///
/// Until it is complete the platform cannot verify the rider, and the screen
/// says what is still missing.
class RiderProfileScreen extends StatefulWidget {
  const RiderProfileScreen({super.key, this.pickPhoto = pickVerificationDocument});

  final DocumentPicker pickPhoto;

  @override
  State<RiderProfileScreen> createState() => _RiderProfileScreenState();
}

class _RiderProfileScreenState extends State<RiderProfileScreen> {
  final _name = TextEditingController();
  final _vehicle = TextEditingController();
  final _plate = TextEditingController();
  RiderProfile? _profile;
  String? _error;
  bool _saving = false;
  bool _loaded = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    _vehicle.dispose();
    _plate.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final profile = await context.read<ApiClient>().riderProfile();
      if (!mounted) return;
      setState(() {
        _profile = profile;
        _error = null;
        if (!_loaded) {
          _name.text = profile.fullName;
          _vehicle.text = profile.vehicle;
          _plate.text = profile.vehiclePlate;
          _loaded = true;
        }
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _save() async {
    final messenger = ScaffoldMessenger.of(context);
    final api = context.read<ApiClient>();
    setState(() => _saving = true);
    try {
      final profile = await api.updateRiderProfile(
        fullName: _name.text.trim(),
        vehicle: _vehicle.text.trim(),
        vehiclePlate: _plate.text.trim(),
      );
      if (!mounted) return;
      setState(() => _profile = profile);
      messenger.showSnackBar(const SnackBar(content: Text('اتحفظ')));
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _pickPhoto() async {
    final messenger = ScaffoldMessenger.of(context);
    final api = context.read<ApiClient>();
    final picked = await widget.pickPhoto();
    if (picked == null) return;
    try {
      final profile = await api.updateRiderProfile(
        photoBytes: picked.bytes,
        photoFilename: picked.filename,
        photoContentType: picked.contentType,
      );
      if (!mounted) return;
      setState(() => _profile = profile);
      messenger.showSnackBar(const SnackBar(content: Text('الصورة اتحفظت')));
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final profile = _profile;
    return Scaffold(
      appBar: AppBar(title: const Text('بياناتك كمندوب')),
      body: profile == null
          ? Center(
              child: _error == null
                  ? const CircularProgressIndicator()
                  : Text(_error!),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (profile.missing.isNotEmpty)
                  Card(
                    color: Colors.amber.shade100,
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Text(
                        'ناقص قبل التفعيل: ${profile.missing.join('، ')}',
                        style: TextStyle(color: Colors.brown.shade900),
                      ),
                    ),
                  ),
                const SizedBox(height: 12),
                TextField(
                  controller: _name,
                  decoration: const InputDecoration(labelText: 'الاسم بالكامل'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _vehicle,
                  decoration: const InputDecoration(labelText: 'نوع المركبة'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _plate,
                  decoration: const InputDecoration(labelText: 'رقم اللوحة'),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    CircleAvatar(
                      radius: 28,
                      backgroundImage: profile.photoUrl == null
                          ? null
                          : NetworkImage(
                              context.read<ApiClient>().photoUrl(profile.photoUrl!),
                              headers: context.read<ApiClient>().authHeaders(),
                            ),
                      child: profile.photoUrl == null
                          ? const Icon(Icons.person_outline)
                          : null,
                    ),
                    const SizedBox(width: 12),
                    OutlinedButton.icon(
                      onPressed: _pickPhoto,
                      icon: const Icon(Icons.photo_camera_outlined),
                      label: const Text('صورة شخصية'),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
                FilledButton.icon(
                  onPressed: _saving ? null : _save,
                  icon: const Icon(Icons.save_outlined),
                  label: Text(_saving ? 'بيتحفظ...' : 'حفظ'),
                ),
                const SizedBox(height: 8),
                Text(
                  'الصورة بتظهر للمشتري والتاجر بس، ووقت الرحلة الشغالة فقط. '
                  'الرقم بيتشال بعد التسليم.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ),
    );
  }
}
