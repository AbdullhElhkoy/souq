import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../phone.dart';
import '../state/session.dart';

/// Two steps on one screen: ask for a code, then type it.
class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _phoneController = TextEditingController();
  final _codeController = TextEditingController();
  bool _codeSent = false;
  String? _localError;

  @override
  void dispose() {
    _phoneController.dispose();
    _codeController.dispose();
    super.dispose();
  }

  Future<void> _sendCode() async {
    final phone = normalizePhone(_phoneController.text);
    if (phone.length < 8) {
      setState(() => _localError = 'اكتب رقم موبايل صح');
      return;
    }
    setState(() => _localError = null);
    final session = context.read<Session>();
    final ok = await session.requestCode(phone);
    if (!mounted) return;
    if (ok) {
      setState(() => _codeSent = true);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('بعتنالك كود على الموبايل')),
      );
    }
  }

  Future<void> _verify() async {
    final phone = normalizePhone(_phoneController.text);
    final code = _codeController.text.trim();
    if (code.isEmpty) {
      setState(() => _localError = 'اكتب الكود اللي وصلك');
      return;
    }
    setState(() => _localError = null);
    // on success the root widget swaps to the city screen by itself
    await context.read<Session>().verifyCode(phone: phone, code: code);
  }

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();
    final error = _localError ?? session.error;

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const SizedBox(height: 24),
                  Icon(
                    Icons.storefront,
                    size: 64,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  const SizedBox(height: 12),
                  Text(
                    'سوق',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.headlineMedium,
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'اطلب من محلات مدينتك، والدليفري يجيبلك',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodyMedium,
                  ),
                  const SizedBox(height: 32),
                  TextField(
                    controller: _phoneController,
                    keyboardType: TextInputType.phone,
                    enabled: !_codeSent,
                    textDirection: TextDirection.ltr,
                    decoration: const InputDecoration(
                      labelText: 'رقم الموبايل',
                      hintText: '01001234567',
                      border: OutlineInputBorder(),
                      prefixIcon: Icon(Icons.phone_android),
                    ),
                  ),
                  if (_codeSent) ...[
                    const SizedBox(height: 16),
                    TextField(
                      controller: _codeController,
                      keyboardType: TextInputType.number,
                      textDirection: TextDirection.ltr,
                      autofocus: true,
                      decoration: const InputDecoration(
                        labelText: 'كود التحقق',
                        hintText: '6 أرقام',
                        border: OutlineInputBorder(),
                        prefixIcon: Icon(Icons.password),
                      ),
                    ),
                  ],
                  if (error != null) ...[
                    const SizedBox(height: 16),
                    Text(
                      error,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ],
                  const SizedBox(height: 24),
                  FilledButton(
                    onPressed:
                        session.busy ? null : (_codeSent ? _verify : _sendCode),
                    child: session.busy
                        ? const SizedBox(
                            height: 20,
                            width: 20,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(_codeSent ? 'تأكيد الكود' : 'أرسل الكود'),
                  ),
                  if (_codeSent)
                    TextButton(
                      onPressed: session.busy
                          ? null
                          : () => setState(() => _codeSent = false),
                      child: const Text('غيّر الرقم'),
                    ),
                  const SizedBox(height: 16),
                  Text(
                    'الكود بيظهر في شاشة السيرفر وقت التطوير، مفيش رسايل بتتبعت.',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
