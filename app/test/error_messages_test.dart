import 'package:flutter_test/flutter_test.dart';

import 'package:app/core/constants/api_enums.dart';
import 'package:app/core/errors/api_error_messages.dart';

void main() {
  group('describeApiError', () {
    test('maps known backend codes to friendly copy', () {
      final msg = describeApiError(statusCode: 409, code: 'CONTACT_NOT_VERIFIED', serverMessage: 'x');
      expect(msg, contains('verified'));
    });

    test('shows the server message for other client errors', () {
      final msg = describeApiError(statusCode: 400, code: 'SOMETHING_NEW', serverMessage: 'Try later');
      expect(msg, 'Try later');
    });

    test('hides server errors behind a generic line with the request id', () {
      final msg = describeApiError(statusCode: 500, serverMessage: 'boom', requestId: 'abc-123');
      expect(msg, contains('abc-123'));
      expect(msg, isNot(contains('boom')));
    });

    test('reports the first validation problem with its field', () {
      final msg = describeApiError(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        validationErrors: [
          {
            'loc': ['body', 'target_amount'],
            'msg': 'must be greater than 0',
          },
        ],
      );
      expect(msg, 'target amount: must be greater than 0');
    });
  });

  group('ApiEnums', () {
    test('withdrawal reasons no longer include the old app-only codes', () {
      expect(ApiEnums.withdrawalReasons, isNot(contains('MEDICAL_EMERGENCY')));
      expect(ApiEnums.withdrawalReasons, contains('MEDICAL'));
    });
  });
}
