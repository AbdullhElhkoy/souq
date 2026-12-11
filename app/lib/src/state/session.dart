import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../api/api_client.dart';
import '../models/models.dart';

/// Who is logged in, and the tokens that prove it.
///
/// Tokens live in SharedPreferences so a phone restart does not log the buyer
/// out. On start, `restore()` asks the API who the token belongs to.
class Session extends ChangeNotifier {
  Session({required this.api});

  final ApiClient api;

  static const _accessKey = 'souq.access';
  static const _refreshKey = 'souq.refresh';

  AppUser? _user;
  bool _restoring = true;
  bool _busy = false;
  String? _error;

  AppUser? get user => _user;
  bool get isSignedIn => _user != null;
  bool get restoring => _restoring;
  bool get busy => _busy;
  String? get error => _error;

  Future<void> restore() async {
    _restoring = true;
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    final access = prefs.getString(_accessKey);
    final refresh = prefs.getString(_refreshKey);
    if (access != null && refresh != null) {
      api.useTokens(access: access, refresh: refresh);
      try {
        _user = await api.me();
      } on ApiException {
        await _forget(prefs);
      }
    }
    _restoring = false;
    notifyListeners();
  }

  Future<bool> requestCode(String phone) async {
    _setBusy(true);
    try {
      await api.requestOtp(phone);
      _error = null;
      return true;
    } on ApiException catch (e) {
      _error = e.message;
      return false;
    } finally {
      _setBusy(false);
    }
  }

  Future<bool> verifyCode({required String phone, required String code}) async {
    _setBusy(true);
    try {
      final result = await api.verifyOtp(phone: phone, code: code);
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_accessKey, result.tokens.access);
      await prefs.setString(_refreshKey, result.tokens.refresh);
      _user = result.user;
      _error = null;
      return true;
    } on ApiException catch (e) {
      _error = e.message;
      return false;
    } finally {
      _setBusy(false);
      notifyListeners();
    }
  }

  Future<void> signOut() async {
    final prefs = await SharedPreferences.getInstance();
    await _forget(prefs);
    notifyListeners();
  }

  Future<void> _forget(SharedPreferences prefs) async {
    api.clearSession();
    _user = null;
    await prefs.remove(_accessKey);
    await prefs.remove(_refreshKey);
  }

  void _setBusy(bool value) {
    _busy = value;
    notifyListeners();
  }
}
