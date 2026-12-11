import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/error_retry.dart';

/// The pages the platform runs on: terms, the prohibited list, privacy.
///
/// A seller or a rider sees which ones they have accepted, and can accept the
/// ones their account needs before the platform can verify them.
class PoliciesScreen extends StatefulWidget {
  const PoliciesScreen({super.key, this.audience});

  /// `seller` or `rider` when the screen is opened from that side.
  final String? audience;

  @override
  State<PoliciesScreen> createState() => _PoliciesScreenState();
}

class _PoliciesScreenState extends State<PoliciesScreen> {
  List<Policy>? _policies;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = context.read<ApiClient>();
    try {
      // `mine` carries what this account has already accepted
      final policies = widget.audience == null
          ? await api.policies(audience: null)
          : await api.myPolicies();
      if (!mounted) return;
      setState(() {
        _policies = widget.audience == null
            ? policies
            : policies
                .where((p) =>
                    p.audience == widget.audience || p.audience == 'all')
                .toList();
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _open(Policy policy) async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => PolicyDetailScreen(policy: policy),
      ),
    );
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final policies = _policies;
    return Scaffold(
      appBar: AppBar(title: const Text('سياسات سوق')),
      body: policies == null
          ? (_error == null
              ? const Center(child: CircularProgressIndicator())
              : ErrorRetry(message: _error!, onRetry: _load))
          : ListView.separated(
              padding: const EdgeInsets.all(16),
              itemCount: policies.length + 1,
              separatorBuilder: (_, _) => const SizedBox(height: 8),
              itemBuilder: (context, index) {
                if (index == 0) return const DraftBanner();
                final policy = policies[index - 1];
                return Card(
                  child: ListTile(
                    leading: const Icon(Icons.description_outlined),
                    title: Text(policy.titleAr),
                    subtitle: Text(
                      policy.requiresAcceptance
                          ? (policy.accepted
                              ? 'وافقت عليها'
                              : 'مطلوب توافق عليها قبل التفعيل')
                          : 'للقراءة',
                    ),
                    trailing: policy.accepted
                        ? const Icon(Icons.check_circle, color: Colors.green)
                        : const Icon(Icons.chevron_left),
                    onTap: () => _open(policy),
                  ),
                );
              },
            ),
    );
  }
}

/// One page of rules, with an accept button when it is one of the terms.
class PolicyDetailScreen extends StatefulWidget {
  const PolicyDetailScreen({super.key, required this.policy});

  final Policy policy;

  @override
  State<PolicyDetailScreen> createState() => _PolicyDetailScreenState();
}

class _PolicyDetailScreenState extends State<PolicyDetailScreen> {
  String _body = '';
  bool _accepted = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _body = widget.policy.bodyAr;
    _accepted = widget.policy.accepted;
    if (_body.isEmpty) _loadBody();
  }

  Future<void> _loadBody() async {
    try {
      final policy = await context.read<ApiClient>().policy(widget.policy.slug);
      if (!mounted) return;
      setState(() => _body = policy.bodyAr);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _body = e.message);
    }
  }

  Future<void> _accept() async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    try {
      await context.read<ApiClient>().acceptPolicy(widget.policy.slug);
      if (!mounted) return;
      setState(() => _accepted = true);
      messenger.showSnackBar(const SnackBar(content: Text('تم، سجلنا موافقتك')));
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(widget.policy.titleAr)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (widget.policy.isDraft) ...[
            const DraftBanner(),
            const SizedBox(height: 12),
          ],
          if (_body.isEmpty)
            const Center(child: CircularProgressIndicator())
          else
            Text(_body, style: const TextStyle(height: 1.7)),
          if (widget.policy.requiresAcceptance) ...[
            const SizedBox(height: 24),
            if (_accepted)
              const ListTile(
                leading: Icon(Icons.check_circle, color: Colors.green),
                title: Text('وافقت على الصفحة دي'),
              )
            else
              FilledButton.icon(
                onPressed: _busy ? null : _accept,
                icon: const Icon(Icons.check),
                label: Text(_busy ? 'بيتسجل...' : 'أوافق على الشروط'),
              ),
          ],
        ],
      ),
    );
  }
}

/// Every policy page is a draft until a lawyer has read it, and the app says so.
class DraftBanner extends StatelessWidget {
  const DraftBanner({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      color: Colors.amber.shade100,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          children: [
            Icon(Icons.edit_note, color: Colors.brown.shade700),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                'مسودة - الصفحات دي محتاجة مراجعة قانونية قبل النشر.',
                style: theme.textTheme.bodyMedium
                    ?.copyWith(color: Colors.brown.shade900),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
