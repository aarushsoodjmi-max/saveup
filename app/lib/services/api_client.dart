import 'dart:convert';
import 'dart:math';
import 'package:http/http.dart' as http;
import '../core/constants/api_constants.dart';
import '../core/errors/api_error_messages.dart';
import 'token_storage.dart';

class ApiException implements Exception {
  final int statusCode;

  /// Ready to show to the person.
  final String message;

  /// The backend's machine-readable `error.code`, e.g. `CONTACT_NOT_VERIFIED`.
  final String? code;
  final Map<String, dynamic> details;

  /// Quote this to support for unexpected errors.
  final String? requestId;

  ApiException(this.statusCode, this.message, {this.code, this.details = const {}, this.requestId});

  @override
  String toString() => 'ApiException($statusCode${code == null ? '' : ' $code'}): $message';
}

class ApiClient {
  static final ApiClient _instance = ApiClient._();
  factory ApiClient() => _instance;
  ApiClient._();

  final _client = http.Client();

  /// The refresh currently in flight, shared by every request that hits a 401
  /// at the same time. Refresh tokens rotate, so two parallel refreshes with the
  /// same token would look like token theft to the server.
  Future<bool>? _refreshing;

  /// A fresh key for one user action (a deposit, a withdrawal request, ...).
  /// Reuse the same key when retrying that action so it can only happen once.
  static String newIdempotencyKey() {
    final rng = Random.secure();
    final bytes = List<int>.generate(16, (_) => rng.nextInt(256));
    return 'app-${bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join()}';
  }

  // ── Internal helpers ──────────────────────────────────────────────────────

  Future<Map<String, String>> _headers({bool auth = true}) async {
    final h = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };
    if (auth) {
      final token = await TokenStorage.getAccessToken();
      if (token != null) h['Authorization'] = 'Bearer $token';
    }
    return h;
  }

  dynamic _decode(http.Response res) {
    if (res.statusCode == 204) return null;
    final body = utf8.decode(res.bodyBytes);
    if (res.statusCode >= 200 && res.statusCode < 300) {
      return body.isNotEmpty ? jsonDecode(body) : null;
    }
    // Backend envelope: {"success": false, "error": {"code", "message", "details"}, "request_id"}
    String? code;
    String? serverMessage;
    String? requestId = res.headers['x-request-id'];
    var details = <String, dynamic>{};
    try {
      final err = jsonDecode(body);
      if (err is Map) {
        requestId = err['request_id']?.toString() ?? requestId;
        final e = err['error'];
        if (e is Map) {
          code = e['code']?.toString();
          serverMessage = e['message']?.toString();
          if (e['details'] is Map) details = Map<String, dynamic>.from(e['details'] as Map);
        }
      }
    } catch (_) {}
    final errors = details['errors'];
    throw ApiException(
      res.statusCode,
      describeApiError(
        statusCode: res.statusCode,
        code: code,
        serverMessage: serverMessage,
        validationErrors: errors is List ? errors : null,
        requestId: requestId,
      ),
      code: code,
      details: details,
      requestId: requestId,
    );
  }

  /// Retry with refreshed access token on 401.
  Future<dynamic> _withRefresh(Future<http.Response> Function(Map<String, String>) call) async {
    var headers = await _headers();
    var res = await call(headers);
    if (res.statusCode == 401 && headers.containsKey('Authorization')) {
      // Another request may already have refreshed while this one was in flight.
      final current = await TokenStorage.getAccessToken();
      final alreadyRefreshed = current != null && 'Bearer $current' != headers['Authorization'];
      if (alreadyRefreshed || await _tryRefresh()) {
        headers = await _headers();
        res = await call(headers);
      }
    }
    return _decode(res);
  }

  Future<bool> _tryRefresh() {
    final inFlight = _refreshing;
    if (inFlight != null) return inFlight;
    final attempt = _doRefresh().whenComplete(() => _refreshing = null);
    _refreshing = attempt;
    return attempt;
  }

  Future<bool> _doRefresh() async {
    try {
      final rt = await TokenStorage.getRefreshToken();
      if (rt == null) return false;
      final res = await _client.post(
        Uri.parse('${ApiConstants.baseUrl}${ApiConstants.refresh}'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'refresh_token': rt}),
      );
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body);
        await TokenStorage.saveTokens(
          accessToken: data['access_token'],
          refreshToken: data['refresh_token'],
        );
        return true;
      }
      // Only a definite rejection ends the session; a 5xx or no network must not log the person out.
      if (res.statusCode == 400 || res.statusCode == 401) await TokenStorage.clearAll();
      return false;
    } catch (_) {
      return false;
    }
  }

  // ── Public API ────────────────────────────────────────────────────────────

  Future<dynamic> get(String path, {bool auth = true}) => _withRefresh(
        (h) => _client.get(
          Uri.parse('${ApiConstants.baseUrl}$path'),
          headers: auth ? h : {'Accept': 'application/json'},
        ),
      );

  /// [idempotencyKey] is required by the backend for anything that moves money.
  Future<dynamic> post(
    String path,
    Map<String, dynamic> body, {
    bool auth = true,
    String? idempotencyKey,
  }) =>
      _withRefresh(
        (h) => _client.post(
          Uri.parse('${ApiConstants.baseUrl}$path'),
          headers: {
            ...(auth ? h : {'Content-Type': 'application/json'}),
            if (idempotencyKey != null) 'Idempotency-Key': idempotencyKey,
          },
          body: jsonEncode(body),
        ),
      );

  Future<dynamic> put(String path, Map<String, dynamic> body) => _withRefresh(
        (h) => _client.put(
          Uri.parse('${ApiConstants.baseUrl}$path'),
          headers: h,
          body: jsonEncode(body),
        ),
      );

  Future<dynamic> patch(String path, Map<String, dynamic> body) => _withRefresh(
        (h) => _client.patch(
          Uri.parse('${ApiConstants.baseUrl}$path'),
          headers: h,
          body: jsonEncode(body),
        ),
      );

  Future<dynamic> delete(String path) => _withRefresh(
        (h) => _client.delete(
          Uri.parse('${ApiConstants.baseUrl}$path'),
          headers: h,
        ),
      );
}
