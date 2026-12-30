/// Maps the backend's `error.code` to copy a person can act on.
/// Unknown codes fall back to the server's own message (for 4xx) or a
/// generic line that includes the request id so support can find it.
const Map<String, String> apiErrorMessages = {
  'UNAUTHORIZED': 'Your session has expired. Please sign in again.',
  'FORBIDDEN': "You don't have permission to do that.",
  'RATE_LIMITED': 'Too many attempts. Please wait a bit and try again.',
  'INVALID_OTP': 'That code is not correct. Check it and try again.',
  'OTP_EXPIRED': 'That code has expired. Ask for a new one.',
  'INSUFFICIENT_BALANCE': "There isn't enough saved in this goal for that amount.",
  'CONTACT_IS_SELF': 'Your emergency contact must be someone else, not your own number.',
  'CONTACT_EXISTS': 'You already added a contact with this number.',
  'CONTACT_LIMIT_REACHED': 'You have reached the maximum number of emergency contacts.',
  'CONTACT_NOT_VERIFIED': 'This contact has not been verified yet. Verify it from your profile.',
  'CONTACT_NOT_YET_ACTIVE':
      'This contact was added recently. For your safety it can be used after a short waiting period.',
  'APPROVAL_LOCKED': 'This request was locked after too many wrong codes. Cancel it and start a new one.',
  'RESEND_LIMIT_REACHED': 'The code was re-sent too many times. Cancel this request and start a new one.',
  'PAYLOAD_TOO_LARGE': 'That request was too large to send.',
  'IDEMPOTENCY_KEY_REQUIRED': 'Something went wrong on our side. Please update the app and try again.',
  'INVALID_IDEMPOTENCY_KEY': 'Something went wrong on our side. Please update the app and try again.',
};

String describeApiError({
  required int statusCode,
  String? code,
  String? serverMessage,
  List<dynamic>? validationErrors,
  String? requestId,
}) {
  final mapped = code == null ? null : apiErrorMessages[code];
  if (mapped != null) return mapped;

  if (code == 'VALIDATION_ERROR' && validationErrors != null && validationErrors.isNotEmpty) {
    final first = validationErrors.first;
    if (first is Map) {
      final loc = first['loc'];
      final field = loc is List && loc.isNotEmpty ? loc.last.toString().replaceAll('_', ' ') : null;
      final msg = first['msg']?.toString();
      if (msg != null) return field == null ? msg : '$field: $msg';
    }
  }

  if (statusCodeIsClientError(statusCode) && serverMessage != null && serverMessage.isNotEmpty) {
    return serverMessage;
  }
  final ref = requestId == null ? '' : ' (ref: $requestId)';
  return 'Something went wrong on our side. Please try again.$ref';
}

bool statusCodeIsClientError(int statusCode) => statusCode >= 400 && statusCode < 500;
